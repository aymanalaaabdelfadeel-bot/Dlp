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


def _card(key, state, value, detail, code="", values=None, value_code="", value_values=None):
    """One status tile. `code` and `values` let the console write the sentence in its own language;
    `detail` keeps the English wording for logs and anything else that reads it."""
    return {
        "key": key,
        "state": state,
        "value": value,
        "detail": detail,
        "code": code,
        "values": values or {},
        "value_code": value_code,
        "value_values": value_values or {},
    }


def _database():
    started = time.perf_counter()
    try:
        db.q("SELECT COUNT(*) AS c FROM settings", one=True)
    except Exception as exc:
        return _card("database", "bad", "unreachable", str(exc)[:160], code="unreachable",
                     value_code="unreachable")
    elapsed = int((time.perf_counter() - started) * 1000)
    driver = getattr(g, "db_driver", "unknown")
    state = "ok" if elapsed < SLOW_QUERY_MS else "warn"
    return _card("database", state, f"{elapsed} ms", f"{driver} answering a test query",
                 code="answering", values={"driver": driver},
                 value_code="milliseconds", value_values={"elapsed": elapsed})


def _worker():
    row = db.q("SELECT value FROM settings WHERE key_name=?", ("_worker_heartbeat",), one=True)
    age = _age_seconds(row["value"] if row else None)
    if age is None:
        return _card(
            "worker", "bad", "never reported",
            "No heartbeat recorded. Start the worker task; expiry, alerts and the weekly report ride it.",
            code="never_reported", value_code="never_reported",
        )
    if age <= WORKER_FRESH:
        return _card("worker", "ok", f"{age} s ago", "Expiry, alerts and the weekly report are running.",
                     code="running", values={"age": age},
                     value_code="seconds_ago", value_values={"age": age})
    if age <= WORKER_LATE:
        return _card("worker", "warn", f"{age} s ago", "Late by more than two rounds. Check the worker task.",
                     code="late", values={"age": age},
                     value_code="seconds_ago", value_values={"age": age})
    return _card(
        "worker", "bad", f"{age // 60} min ago",
        "Not turning. Expiry, offline alerts and the weekly report are not running.",
        code="stopped", values={"minutes": age // 60},
        value_code="minutes_ago", value_values={"minutes": age // 60},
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
            code="in_process" if connected else "not_probed",
            value_code="in_process" if connected else "separate_service",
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
        code="answering" if ok else "no_answer",
        value_code="answering" if ok else "no_answer",
    )


def _agents():
    total = db.q("SELECT COUNT(*) AS c FROM devices", one=True)["c"]
    if not total:
        return _card("agents", "warn", "none enrolled", "Enroll a file server to start reporting.",
                     code="none_enrolled", value_code="none_enrolled")
    cutoff = audit.since(_offline_seconds())
    online = db.q("SELECT COUNT(*) AS c FROM devices WHERE last_seen >= ?", (cutoff,), one=True)["c"]
    offline = total - online
    if not offline:
        return _card("agents", "ok", f"{online} of {total}", "Every enrolled agent reported recently.",
                     code="all_reporting", values={"online": online, "total": total},
                     value_code="ratio", value_values={"online": online, "total": total})
    state = "warn" if online else "bad"
    return _card(
        "agents", state, f"{online} of {total}",
        f"{offline} agent(s) have not reported within {_offline_seconds()} s.",
        code="some_offline",
        values={"offline": offline, "online": online, "total": total, "seconds": _offline_seconds()},
        value_code="ratio", value_values={"online": online, "total": total},
    )


def _commands():
    rows = db.q(
        "SELECT COUNT(*) AS c, MIN(created_at) AS oldest FROM device_commands WHERE status='pending'",
        one=True,
    )
    pending = rows["c"]
    if not pending:
        return _card("commands", "ok", "empty", "No command is waiting for an agent.", code="empty",
                     value_code="empty")
    age = _age_seconds(rows["oldest"]) or 0
    if age > STUCK_COMMAND:
        return _card(
            "commands", "warn", f"{pending} waiting",
            f"Oldest has waited {age // 60} min. The agent may not be collecting commands.",
            code="stuck", values={"pending": pending, "minutes": age // 60},
            value_code="waiting", value_values={"pending": pending},
        )
    return _card("commands", "ok", f"{pending} waiting", "Agents collect these on their next heartbeat.",
                 code="waiting", values={"pending": pending},
                 value_code="waiting", value_values={"pending": pending})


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
        code="free", values={"percent": free_pct, "path": path},
        value_code="gigabytes_free", value_values={"gb": _gb(usage.free)},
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
