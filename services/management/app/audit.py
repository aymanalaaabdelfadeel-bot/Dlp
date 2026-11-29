"""Hash-chained audit log. Each row stores the hash of the previous row."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

from .db import IntegrityError, q

FMT = "%Y-%m-%dT%H:%M:%SZ"
GENESIS = "0" * 64


def now():
    return datetime.now(timezone.utc).strftime(FMT)


def since(seconds):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime(FMT)


def _digest(prev_hash, entry):
    # sort_keys + fixed separators = the SAME text every time, so the same hash every time
    body = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((prev_hash + body).encode("utf-8")).hexdigest()


def _source():
    """Where the entry came from: the request's IP and, when that IP is an enrolled machine, its name.

    Console actions carry the browser's address; agent actions carry the machine's own address, which
    the device table resolves to a hostname. Nothing is invented: an unknown address leaves the name
    empty rather than guessing.
    """
    try:
        from flask import has_request_context, request
    except ImportError:  # the audit log is also used by scripts with no Flask around
        return "", ""
    if not has_request_context():
        return "", ""
    ip = (request.remote_addr or "")[:45]
    if not ip:
        return "", ""
    machine = ""
    try:
        row = q("SELECT hostname FROM devices WHERE ip=? ORDER BY last_seen DESC LIMIT 1", (ip,), one=True)
        if row:
            machine = row["hostname"]
        else:
            row = q(
                "SELECT d.hostname FROM device_ip_history h JOIN devices d ON d.id=h.device_id "
                "WHERE h.ip=? ORDER BY h.seen_to DESC LIMIT 1",
                (ip,), one=True,
            )
            machine = row["hostname"] if row else ""
    except Exception:  # a lookup problem must never stop the entry being written
        machine = ""
    return machine, ip


def log(actor, action, target="-", outcome="success", dedupe=0):
    """Append one entry. 'actor' is None for anonymous visitors.
    dedupe=60 skips an identical anonymous entry written in the last 60 s (stops log flooding)."""
    target = target or "-"
    if dedupe and q("SELECT 1 AS x FROM audit WHERE actor IS NULL AND action=? AND target=? "
                    "AND outcome=? AND ts >= ? LIMIT 1", (action, target, outcome, since(dedupe)), one=True):
        return
    for _ in range(10):
        last = q("SELECT hash FROM audit ORDER BY id DESC LIMIT 1", one=True)
        prev = last["hash"] if last else GENESIS
        entry = {"ts": now(), "actor": actor, "action": action, "target": target, "outcome": outcome}
        # The chain hashes the five original fields only, so existing chains stay verifiable.
        machine, ip = _source()
        try:
            q("INSERT INTO audit (ts, actor, action, target, outcome, prev_hash, hash, source_machine, source_ip) "
              "VALUES (?,?,?,?,?,?,?,?,?)",
              (entry["ts"], actor, action, target, outcome, prev, _digest(prev, entry), machine, ip))
            return
        except IntegrityError:
            continue  # someone else appended first; read the new last hash and try again
    raise RuntimeError("audit log is too busy")


def verify():
    """Return (True, None) or (False, id_of_first_broken_entry)."""
    prev = GENESIS
    for r in q("SELECT * FROM audit ORDER BY id"):
        entry = {k: r[k] for k in ("ts", "actor", "action", "target", "outcome")}
        if r["prev_hash"] != prev or r["hash"] != _digest(prev, entry):
            return False, r["id"]
        prev = r["hash"]
    return True, None
