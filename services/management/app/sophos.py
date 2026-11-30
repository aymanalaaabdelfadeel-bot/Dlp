"""Sophos detections beside FileGuard's own, so one incident is one story.

FileGuard sees a burst of file changes and says so. Sophos sees what caused it and says so
somewhere else. Read apart, the first looks like a heavy user and the second like an antivirus
event that was handled. Read together, they are one incident: the same machine, the same minute,
one tool watching the files and the other watching the process.

Sophos Central pushes detections here (its SIEM integration posts JSON), the console keeps them,
and every detection is shown next to any FileGuard alert on the same machine inside the window.
Nothing is merged: the two records stay separate, and the page shows the pair.
"""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from flask import Blueprint, jsonify, request

from . import audit, db

MIN_WINDOW, MAX_WINDOW = 1, 1440
MAX_EVENTS = 5000
SHOWN = 60

sophos_bp = Blueprint("sophos", __name__, url_prefix="/api/sophos")


def _row():
    row = db.q("SELECT * FROM sophos_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO sophos_settings (id,enabled,token,window_minutes,updated_at,updated_by) "
            "VALUES (1,0,'',60,'','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM sophos_settings WHERE id=1", one=True)


def _masked(token):
    return f"{token[:6]}…{token[-4:]}" if len(token) > 12 else ("set" if token else "")


def settings():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "token_set": bool(row["token"]),
        "token_masked": _masked(row["token"]),
        "window_minutes": int(row["window_minutes"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "min_window": MIN_WINDOW,
        "max_window": MAX_WINDOW,
        "ingest_url": "/api/sophos/events",
    }


def save(values, actor):
    """Store the switch and the window. A token is generated once and can be replaced, never read."""
    row = _row()
    enabled = bool(values.get("enabled"))
    window = int(60 if values.get("window_minutes") in (None, "") else values["window_minutes"])
    if not MIN_WINDOW <= window <= MAX_WINDOW:
        raise ValueError(f"The correlation window must be between {MIN_WINDOW} and {MAX_WINDOW} minutes.")
    token = row["token"]
    rotated = False
    if values.get("rotate_token") or (enabled and not token):
        token = secrets.token_hex(24)
        rotated = True
    db.q(
        "UPDATE sophos_settings SET enabled=?,token=?,window_minutes=?,updated_at=?,updated_by=? WHERE id=1",
        (1 if enabled else 0, token, window, audit.now(), actor),
    )
    audit.log(actor, "sophos.settings", "Sophos correlation",
              f"enabled={enabled}, window={window}m" + (", token rotated" if rotated else ""))
    result = settings()
    if rotated:
        # Shown once, to the person who turned it on: it is what Sophos Central sends.
        result["token"] = token
    return result


def _first(payload, *names):
    for name in names:
        value = payload.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            for inner in ("name", "value", "id"):
                if isinstance(value.get(inner), str) and value[inner].strip():
                    return value[inner].strip()
    return ""


def _when(payload):
    text = _first(payload, "when", "ts", "time", "date", "createdAt")
    if text:
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC).isoformat()
        except ValueError:
            pass
    return audit.now()


def normalize(payload):
    """One detection from a Sophos Central SIEM push, or the flat shape a script can send."""
    if not isinstance(payload, dict):
        raise ValueError("A Sophos event must be an object.")
    host = _first(payload, "host", "hostname", "computer", "endpoint", "device")
    threat = _first(payload, "threat", "threatName", "name", "type")
    if not host:
        raise ValueError("A Sophos event needs the machine it happened on.")
    if not threat:
        raise ValueError("A Sophos event needs the threat it names.")
    event = {
        "ts": _when(payload),
        "host": host[:120],
        "account": _first(payload, "account", "user", "username", "userName")[:120],
        "threat": threat[:200],
        "action": _first(payload, "action", "actionTaken", "status")[:40],
        "path": _first(payload, "path", "filePath", "fileName")[:400],
        "severity": _first(payload, "severity", "priority")[:20],
    }
    key = hashlib.sha256(
        f"{event['host']}|{event['ts']}|{event['threat']}|{event['path']}".encode()
    ).hexdigest()
    return key, event


def ingest(payload, token):
    """Accept detections from Sophos Central. The shared token is the only credential here."""
    row = _row()
    if not row["enabled"]:
        raise PermissionError("Sophos correlation is switched off in the console.")
    if not row["token"] or not token or not hmac.compare_digest(str(token), row["token"]):
        raise PermissionError("The Sophos token is not valid.")
    items = payload.get("events") if isinstance(payload.get("events"), list) else [payload]
    if len(items) > 500:
        raise ValueError("Send at most 500 detections at a time.")
    stored = 0
    for item in items:
        key, event = normalize(item)
        try:
            db.q(
                "INSERT INTO sophos_events (event_key,ts,host,account,threat,action,path,severity,received_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (key, event["ts"], event["host"], event["account"], event["threat"], event["action"],
                 event["path"], event["severity"], audit.now()),
            )
            stored += 1
        except db.IntegrityError:
            continue  # the same detection delivered twice is stored once
    if stored:
        audit.log("sophos", "sophos.ingest", f"{stored} detection(s)", f"from {len(items)} received")
    return {"stored": stored, "received": len(items)}


def _window_bounds(ts):
    window = int(_row()["window_minutes"])
    try:
        moment = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        moment = datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return (moment - timedelta(minutes=window)).isoformat(), (moment + timedelta(minutes=window)).isoformat()


def alerts_for(host, ts):
    """FileGuard alerts on the same machine, inside the window. The other half of the incident."""
    start, end = _window_bounds(ts)
    rows = db.q(
        "SELECT id,ts,kind,device,detail,file_count,event_count FROM security_alerts "
        "WHERE LOWER(device)=LOWER(?) AND ts >= ? AND ts <= ? ORDER BY ts",
        (host, start, end),
    )
    return [dict(row) for row in rows]


def events(limit=SHOWN):
    """The newest detections, each with whatever FileGuard saw on that machine at the time."""
    rows = db.q("SELECT * FROM sophos_events ORDER BY ts DESC LIMIT ?", (min(limit, MAX_EVENTS),))
    out = []
    for row in rows:
        item = dict(row)
        item["alerts"] = alerts_for(row["host"], row["ts"])
        out.append(item)
    return out


def summary():
    """The line above the table: how much of this is corroborated by a FileGuard alert."""
    rows = db.q("SELECT host,ts FROM sophos_events ORDER BY ts DESC LIMIT 200")
    matched = sum(1 for row in rows if alerts_for(row["host"], row["ts"]))
    return {"recent": len(rows), "corroborated": matched, "unmatched": len(rows) - matched}


def for_alert(alert_id):
    """Detections that match one FileGuard alert, for the incident view."""
    row = db.q("SELECT ts,device FROM security_alerts WHERE id=?", (alert_id,), one=True)
    if not row:
        return []
    start, end = _window_bounds(row["ts"])
    return [
        dict(item)
        for item in db.q(
            "SELECT id,ts,host,account,threat,action,path,severity FROM sophos_events "
            "WHERE LOWER(host)=LOWER(?) AND ts >= ? AND ts <= ? ORDER BY ts",
            (row["device"], start, end),
        )
    ]


@sophos_bp.post("/events")
def receive():
    from . import ratelimit

    if not ratelimit.allow("sophos"):
        return jsonify(error="Too many events from this address"), 429
    # Header only. A token in the query string ends up in proxy logs, browser history and any
    # screenshot of the URL, and this endpoint is reachable from outside the console.
    token = request.headers.get("X-Sophos-Token", "")
    payload = request.get_json(silent=True)
    if not isinstance(payload, (dict, list)):
        return jsonify(error="Expected a JSON object or array."), 400
    if isinstance(payload, list):
        payload = {"events": payload}
    try:
        return jsonify(ingest(payload, token)), 202
    except PermissionError as exc:
        return jsonify(error=str(exc)), 401
    except ValueError as exc:
        return jsonify(error=str(exc)), 400


@sophos_bp.get("/health")
def health():
    state = settings()
    return jsonify(ok=True, enabled=state["enabled"], ingest_url=state["ingest_url"])
