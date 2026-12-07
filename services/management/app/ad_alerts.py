"""Four directory changes worth waking someone for.

FileGuard already reacts to what happens to files. Some of the worst days start one step earlier,
in the directory: an account added to a privileged group at 2 a.m., an account created and used
before anyone notices, an account disabled and then quietly re-enabled, an administrator resetting
someone else's password.

Windows writes all of those to its Security log. The FileGuard agent reads the log and forwards the
events it is told to watch, and this module turns the four that matter into the same kind of alert
the file side produces: in the console, in the audit trail, and on the same email and WhatsApp path.

Nothing here changes the directory. It reports.
"""

import hashlib
from datetime import UTC, datetime

from . import audit, db, refusals

# The four alerts, by the Windows event IDs that carry them.
WATCHED = {
    "privileged_group_change": {
        "ids": (4728, 4732, 4756),
        "title": "An account was added to a group",
        "why": "A group membership is how someone gains rights they did not have yesterday. Outside a "
               "planned change, this is the first thing to look at after a quiet night.",
    },
    "account_created": {
        "ids": (4720,),
        "title": "A directory account was created",
        "why": "A new account is legitimate on an intake day and suspicious at any other time. Either "
               "way someone should be able to say who asked for it.",
    },
    "account_disabled_or_deleted": {
        "ids": (4725, 4726, 4740),
        "title": "A directory account was disabled, deleted or locked out",
        "why": "FileGuard's own response disables accounts, so this is how a second, quieter disable is "
               "told apart from the one the console made.",
    },
    "password_reset": {
        "ids": (4723, 4724),
        "title": "A password was changed or reset",
        "why": "A reset by an administrator on someone else's account is how an intruder keeps access "
               "after a password change is announced.",
    },
}

ALL_IDS = {event_id: name for name, spec in WATCHED.items() for event_id in spec["ids"]}
MAX_BATCH = 500


def _row():
    row = db.q("SELECT * FROM ad_alert_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q("INSERT INTO ad_alert_settings (id,enabled,watch,updated_at,updated_by) VALUES (1,0,?,?,?)",
             (",".join(str(event_id) for event_id in ALL_IDS), "", ""))
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM ad_alert_settings WHERE id=1", one=True)


def settings():
    row = _row()
    watch = [int(value) for value in str(row["watch"] or "").split(",") if value.strip().isdigit()]
    return {
        "enabled": bool(row["enabled"]),
        "watch": watch,
        "known": {str(name): list(spec["ids"]) for name, spec in WATCHED.items()},
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def save(values, actor):
    enabled = bool(values.get("enabled"))
    watch = values.get("watch")
    if watch in (None, ""):
        current = settings()["watch"]
    else:
        if not isinstance(watch, (list, tuple)):
            raise ValueError("watch must be a list of Windows event IDs.")
        current = []
        for value in watch:
            try:
                event_id = int(value)
            except (TypeError, ValueError):
                raise ValueError("Every watched event must be a Windows event ID number.") from None
            if event_id not in ALL_IDS:
                raise refusals.Refusal(
                    "ad_alerts.unknown_event", f"Event {event_id} is not one of the four directory alerts.",
                    event_id=event_id,
                )
            if event_id not in current:
                current.append(event_id)
    _row()
    db.q("UPDATE ad_alert_settings SET enabled=?,watch=?,updated_at=?,updated_by=? WHERE id=1",
         (1 if enabled else 0, ",".join(str(event_id) for event_id in sorted(current)),
          audit.now(), actor))
    audit.log(actor, "ad.alerts.settings", "directory alerts",
              f"enabled={enabled}, watching {len(current)} event id(s)")
    return settings()


def _when(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC).isoformat()
    except (TypeError, ValueError):
        return audit.now()


def normalize(payload):
    """One Windows Security log event, in the shape the agent forwards it."""
    if not isinstance(payload, dict):
        raise ValueError("A directory event must be an object.")
    try:
        event_id = int(payload.get("event_id"))
    except (TypeError, ValueError):
        raise ValueError("A directory event needs its Windows event ID.") from None
    host = str(payload.get("host") or "").strip()[:63]
    if not host:
        raise ValueError("A directory event needs the machine it was recorded on.")
    event = {
        "event_id": event_id,
        "ts": _when(payload.get("ts") or payload.get("when")),
        "host": host,
        "actor": str(payload.get("actor") or "").strip()[:120],
        "target": str(payload.get("target") or "").strip()[:160],
        "detail": str(payload.get("detail") or "").strip()[:400],
    }
    key = hashlib.sha256(
        f"{event_id}|{event['ts']}|{host}|{event['actor']}|{event['target']}|{event['detail']}".encode()
    ).hexdigest()
    return key, event


def ingest(payload, device_host=""):
    """Store what was sent, and alert on the events someone asked to be told about."""
    state = settings()
    if not state["enabled"]:
        return {"stored": 0, "alerted": 0, "enabled": False}
    items = payload.get("events") if isinstance(payload, dict) and isinstance(payload.get("events"), list) else [payload]
    if len(items) > MAX_BATCH:
        raise refusals.Refusal("ad_alerts.too_many_events", f"Send at most {MAX_BATCH} events at a time.", limit=MAX_BATCH)
    watched = set(state["watch"])
    stored = alerted = 0
    for item in items:
        if device_host and isinstance(item, dict) and not item.get("host"):
            item = {**item, "host": device_host}
        key, event = normalize(item)
        try:
            db.q(
                "INSERT INTO ad_events (event_key,ts,event_id,host,actor,target,detail,received_at,alerted) "
                "VALUES (?,?,?,?,?,?,?,?,0)",
                (key, event["ts"], event["event_id"], event["host"], event["actor"], event["target"],
                 event["detail"], audit.now()),
            )
        except db.IntegrityError:
            continue  # the same event delivered twice is stored once
        stored += 1
        if event["event_id"] not in watched:
            continue
        kind = ALL_IDS[event["event_id"]]
        spec = WATCHED[kind]
        who = event["actor"] or "an unknown account"
        what = event["target"] or "an unnamed target"
        detail = f"{spec['title']}: {who} on {what} ({event['host']}, event {event['event_id']}). {event['detail']}".strip()
        db.q(
            "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) "
            "VALUES (?,?,?,?,0,1,?)",
            (event["ts"], "ad_" + kind, event["host"], detail[:2000], "console"),
        )
        db.q("UPDATE ad_events SET alerted=1 WHERE event_key=?", (key,))
        audit.log("directory", "ad.alert", f"{kind}: {what}"[:200], detail[:300])
        alerted += 1
    return {"stored": stored, "alerted": alerted, "enabled": True}


def recent(limit=100):
    rows = db.q(
        "SELECT * FROM ad_events ORDER BY ts DESC LIMIT ?", (min(int(limit), 500),),
    )
    return [dict(row) for row in rows]
