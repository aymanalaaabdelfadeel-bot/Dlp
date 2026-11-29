"""Live health of the platform's own parts, for the dashboard cards.

Every card answers one question an administrator would otherwise have to dig for: is the console
answering, is the database fast, is the background worker still turning, are the agents reporting,
is anything stuck in the command queue, and is the data volume filling up. A card is one of
ok / warn / bad; the wording says what was measured, never a guess.
"""
import os
import shutil
import time
import urllib.request
from datetime import datetime, timezone

from flask import current_app, g

from . import audit, db

WORKER_FRESH = 90        # the worker wakes every 30 s; two missed rounds is a problem
WORKER_LATE = 600        # late enough that someone should look
SLOW_QUERY_MS = 250
STUCK_COMMAND = 300      # a queued command nobody collected for five minutes
DISK_WARN = 20           # percent free
DISK_BAD = 5


def _age_seconds(stamp):
    if not stamp:
        return None
    try:
        when = datetime.strptime(stamp, audit.FMT).replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None
    return max(0, int((datetime.now(timezone.utc) - when).total_seconds()))


def _card(key, state, value, detail):
    return {"key": key, "state": state, "value": value, "detail": detail}


def _database():
    started = time.perf_counter()
    try:
        db.q("SELECT COUNT(*) AS c FROM settings", one=True)
    except Exception as exc:
        return _card("database", "bad", "unreachable", str(exc)[:160])
    elapsed = int((time.perf_counter() - started) * 1000)
    driver = getattr(g, "db_driver", "unknown")
    state = "ok" if elapsed < SLOW_QUERY_MS else "warn"
    return _card("database", state, f"{elapsed} ms", f"{driver} answering a test query")


def _worker():
    row = db.q("SELECT value FROM settings WHERE key_name=?", ("_worker_heartbeat",), one=True)
    age = _age_seconds(row["value"] if row else None)
    if age is None:
        return _card(
            "worker", "bad", "never reported",
            "No heartbeat recorded. Start the worker task; expiry, alerts and the weekly report ride it.",
        )
    if age <= WORKER_FRESH:
        return _card("worker", "ok", f"{age} s ago", "Expiry, alerts and the weekly report are running.")
    if age <= WORKER_LATE:
        return _card("worker", "warn", f"{age} s ago", "Late by more than two rounds. Check the worker task.")
    return _card(
        "worker", "bad", f"{age // 60} min ago",
        "Not turning. Expiry, offline alerts and the weekly report are not running.",
    )


def _agent_intake():
    url = current_app.config.get("AGENT_HEALTH_URL")
    if not url:
        connected = current_app.config["SERVICE_ROLE"] == "all"
        return _card(
            "agent_intake", "ok" if connected else "warn",
            "in this process" if connected else "separate service",
            "No AGENT_HEALTH_URL set, so the intake cannot be probed from here."
            if not connected else "The console process also accepts agent reports.",
        )
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            ok = response.status == 200
    except OSError:
        ok = False
    return _card(
        "agent_intake", "ok" if ok else "bad",
        "answering" if ok else "no answer",
        "Agent reports and heartbeats reach the console." if ok
        else "The intake did not answer its health check. Agents cannot report until it does.",
    )


def _agents():
    total = db.q("SELECT COUNT(*) AS c FROM devices", one=True)["c"]
    if not total:
        return _card("agents", "warn", "none enrolled", "Enroll a file server to start reporting.")
    cutoff = audit.since(_offline_seconds())
    online = db.q("SELECT COUNT(*) AS c FROM devices WHERE last_seen >= ?", (cutoff,), one=True)["c"]
    offline = total - online
    if not offline:
        return _card("agents", "ok", f"{online} of {total}", "Every enrolled agent reported recently.")
    state = "warn" if online else "bad"
    return _card(
        "agents", state, f"{online} of {total}",
        f"{offline} agent(s) have not reported within {_offline_seconds()} s.",
    )


def _commands():
    rows = db.q(
        "SELECT COUNT(*) AS c, MIN(created_at) AS oldest FROM device_commands WHERE status='pending'",
        one=True,
    )
    pending = rows["c"]
    if not pending:
        return _card("commands", "ok", "empty", "No command is waiting for an agent.")
    age = _age_seconds(rows["oldest"]) or 0
    if age > STUCK_COMMAND:
        return _card(
            "commands", "warn", f"{pending} waiting",
            f"Oldest has waited {age // 60} min. The agent may not be collecting commands.",
        )
    return _card("commands", "ok", f"{pending} waiting", "Agents collect these on their next heartbeat.")


def _storage():
    path = _data_path()
    if not path:
        return None
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    free_pct = round(usage.free / usage.total * 100) if usage.total else 0
    state = "ok" if free_pct >= DISK_WARN else ("warn" if free_pct >= DISK_BAD else "bad")
    return _card(
        "storage", state, f"{_gb(usage.free)} GB free",
        f"{free_pct}% of the volume holding {path} is free.",
    )


def _data_path():
    url = current_app.config.get("DATABASE_URL", "")
    if url.startswith("sqlite:///"):
        return os.path.dirname(url[len("sqlite:///"):]) or None
    root = current_app.config.get("UPLOAD_STORAGE_ROOT")
    if root and os.path.isdir(root):
        return root
    return None


def _offline_seconds():
    from .alerts import offline_seconds

    return offline_seconds()


def _gb(value):
    return f"{value / (1024 ** 3):.1f}"


def snapshot():
    """The cards, worst first, so the dashboard never buries a problem under a healthy row."""
    cards = [card for card in (
        _database(), _worker(), _agent_intake(), _agents(), _commands(), _storage()
    ) if card]
    order = {"bad": 0, "warn": 1, "ok": 2}
    cards.sort(key=lambda card: order.get(card["state"], 3))
    worst = cards[0]["state"] if cards else "ok"
    return {"state": worst, "cards": cards, "checked_at": audit.now()}
