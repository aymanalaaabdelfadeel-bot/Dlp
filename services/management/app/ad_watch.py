"""The directory connection itself: when it drops, someone is told.

Every other directory feature assumes the connection works. When it does not, the console stops
letting people sign in, the hygiene check cannot run, and the alerts on directory changes go quiet
without saying so. Silence then looks like a quiet night.

So the worker asks the directory a cheap read-only question on a short cadence. A failure raises one
alert with the error it got, repeats at a cooldown while it stays down, and a recovery sends a short
note saying it is back and how long it was gone. Nothing here writes to the directory, and nothing
fires on a site that does not use directory sign-in.
"""

from datetime import datetime

from flask import current_app

from . import alerts, audit, db, refusals, whatsapp

DEFAULT_CHECK_SECONDS = 120
DEFAULT_REPEAT_MINUTES = 60
MIN_CHECK_SECONDS, MAX_CHECK_SECONDS = 30, 3600
MIN_REPEAT, MAX_REPEAT = 5, 1440


def _row():
    row = db.q("SELECT * FROM ad_watch_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO ad_watch_settings (id,enabled,check_seconds,repeat_minutes,updated_at,updated_by) "
            "VALUES (1,1,?,?,'','')",
            (DEFAULT_CHECK_SECONDS, DEFAULT_REPEAT_MINUTES),
        )
    except db.IntegrityError:
        pass  # another request created it first
    return db.q("SELECT * FROM ad_watch_settings WHERE id=1", one=True)


def _state_row():
    row = db.q("SELECT * FROM ad_watch_state WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO ad_watch_state (id,state,since,last_ok_at,last_check_at,last_alert_at,error) "
            "VALUES (1,'unknown','','','','','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM ad_watch_state WHERE id=1", one=True)


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "check_seconds": int(row["check_seconds"]),
        "repeat_minutes": int(row["repeat_minutes"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def state():
    row = _state_row()
    return {
        "state": row["state"],
        "since": row["since"],
        "last_ok_at": row["last_ok_at"],
        "last_check_at": row["last_check_at"],
        "last_alert_at": row["last_alert_at"],
        "error": row["error"],
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the connection settings as a JSON object.")
    enabled = payload.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false.")
    try:
        check = int(payload.get("check_seconds", DEFAULT_CHECK_SECONDS))
        repeat = int(payload.get("repeat_minutes", DEFAULT_REPEAT_MINUTES))
    except (TypeError, ValueError):
        raise ValueError("The check interval and the repeat interval must be whole numbers.") from None
    if not MIN_CHECK_SECONDS <= check <= MAX_CHECK_SECONDS:
        raise refusals.Refusal(
            "ad_watch.check_interval_out_of_range",
            f"Check the directory between {MIN_CHECK_SECONDS} and {MAX_CHECK_SECONDS} seconds.",
            low=MIN_CHECK_SECONDS, high=MAX_CHECK_SECONDS,
        )
    if not MIN_REPEAT <= repeat <= MAX_REPEAT:
        raise refusals.Refusal(
            "ad_watch.repeat_out_of_range",
            f"Repeat between {MIN_REPEAT} and {MAX_REPEAT} minutes while it stays down.",
            low=MIN_REPEAT, high=MAX_REPEAT,
        )
    return {"enabled": 1 if enabled else 0, "check_seconds": check, "repeat_minutes": repeat}


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE ad_watch_settings SET enabled=?,check_seconds=?,repeat_minutes=?,updated_at=?,updated_by=? "
            "WHERE id=1",
            (values["enabled"], values["check_seconds"], values["repeat_minutes"], audit.now(), actor),
        )
        audit.log(
            actor, "ad.connection.settings.save", "directory connection",
            ("on" if values["enabled"] else "off")
            + f", every {values['check_seconds']}s, repeat every {values['repeat_minutes']}m",
        )
    return current()


def probe():
    """One read-only question to the directory. Never writes, never raises."""
    from . import ad_auth

    settings = ad_auth.current()
    if not settings["enabled"] or not settings["server"]:
        return {"configured": False, "ok": True, "error": "", "users": 0, "groups": 0}
    try:
        snapshot = ad_auth.snapshot()
    except Exception as exc:  # a refused bind, a timeout, a bad password: all the same to the console
        return {
            "configured": True,
            "ok": False,
            "error": str(exc)[:200] or exc.__class__.__name__,
            "users": 0,
            "groups": 0,
        }
    return {
        "configured": True,
        "ok": True,
        "error": "",
        "users": len(snapshot.get("users") or []),
        "groups": len(snapshot.get("groups") or []),
    }


def _minutes_between(start, end):
    try:
        first = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
        last = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return 0
    return max(0, int((last - first).total_seconds() // 60))


def _body(settings, when, error, down_for=None):
    console = current_app.config.get("PUBLIC_CONSOLE_URL", "")
    if down_for is None:
        lines = [
            "FileGuard cannot reach the directory.",
            "",
            f"  When: {when}",
            f"  What it said: {error}",
            "",
            "While this lasts: nobody signs in to the console through the directory, the directory",
            "hygiene check cannot run, and alerts on directory changes are not arriving. Files are",
            "still protected and restores still work: this is the directory side only.",
            "",
            f"It is checked every {settings['check_seconds']} seconds and will be repeated every "
            f"{settings['repeat_minutes']} minutes until it comes back.",
        ]
    else:
        lines = [
            "The directory connection is back.",
            "",
            f"  When: {when}",
            f"  It was down for about {down_for} minute(s).",
            "",
            "Directory sign-in, the hygiene check and the directory alerts are working again. Anything",
            "that happened in the directory while it was down was not reported at the time; the hygiene",
            "check on the console will show what the directory looks like now.",
        ]
    lines += ["", f"Console: {console}"]
    return "\n".join(lines) + "\n"


def _tell(settings, subject, text, sender=None, device="directory"):
    """Email, then WhatsApp. A mail failure never loses the alert."""
    mail_settings = alerts.current()
    notified = "console only"
    if mail_settings["enabled"] and mail_settings["smtp_host"] and mail_settings["recipients"]:
        try:
            (sender or alerts.deliver)(mail_settings, subject, text)
            notified = "console and email"
        except Exception as exc:
            notified = f"email failed: {str(exc)[:120]}"
            audit.log("alerting", "alert.failed", device, str(exc)[:200])
    wa_settings = whatsapp.current()
    if wa_settings["enabled"] and wa_settings["notify_signals"]:
        notified += whatsapp.note(
            whatsapp.deliver(
                wa_settings,
                subject.replace("[FileGuard] ", ""),
                text.split("\n")[0],
                device=device,
                link=current_app.config.get("PUBLIC_CONSOLE_URL", ""),
            )
        )
    return notified


def check_once(sender=None, now=None, force=False):
    """One pass: ask the directory, then say something only when the answer changed."""
    settings = current()
    if not settings["enabled"]:
        return {"checked": False, "reason": "the connection watch is off"}
    stamp = audit.now()
    previous = state()
    if not force and previous["last_check_at"]:
        elapsed = _minutes_between(previous["last_check_at"], stamp) * 60
        if elapsed < settings["check_seconds"]:
            return {"checked": False, "reason": "not due yet"}

    result = probe()
    if not result["configured"]:
        with db.transaction():
            db.q(
                "UPDATE ad_watch_state SET state='unknown',last_check_at=?,error='' WHERE id=1", (stamp,)
            )
        return {"checked": True, "configured": False, "alerted": False}

    subject = ""
    text = ""
    kind = ""
    if result["ok"]:
        recovered_from = previous["state"] == "down"
        with db.transaction():
            db.q(
                "UPDATE ad_watch_state SET state='up',since=?,last_ok_at=?,last_check_at=?,error='' WHERE id=1",
                (previous["since"] if recovered_from else stamp, stamp, stamp),
            )
            if recovered_from:
                down_for = _minutes_between(previous["since"], stamp)
                kind = "directory_up"
                subject = "[FileGuard] The directory connection is back"
                text = _body(settings, stamp, "", down_for=down_for)
                audit.log("alerting", "ad.connection.up", "directory", f"down for {down_for} minute(s)")
        if not kind:
            return {"checked": True, "ok": True, "alerted": False}
    else:
        repeat_due = True
        if previous["state"] == "down" and previous["last_alert_at"]:
            repeat_due = _minutes_between(previous["last_alert_at"], stamp) >= settings["repeat_minutes"]
        with db.transaction():
            db.q(
                "UPDATE ad_watch_state SET state='down',since=?,last_check_at=?,error=? WHERE id=1",
                (previous["since"] if previous["state"] == "down" else stamp, stamp, result["error"]),
            )
        if not repeat_due:
            return {"checked": True, "ok": False, "alerted": False}
        kind = "directory_down"
        subject = "[FileGuard] The directory connection dropped"
        text = _body(settings, stamp, result["error"])

    if kind:
        notified = _tell(settings, subject, text, sender=sender)
        detail = (
            f"Directory connection dropped: {result['error']}"
            if kind == "directory_down"
            else "Directory connection restored"
        )
        with db.transaction():
            db.q(
                "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) "
                "VALUES (?,?,?,?,0,0,?)",
                (stamp, kind, "directory", detail[:2000], notified),
            )
            if kind == "directory_down":
                db.q("UPDATE ad_watch_state SET last_alert_at=? WHERE id=1", (stamp,))
            audit.log("alerting", f"ad.connection.{kind.split('_')[-1]}", "directory", f"{detail} ({notified})")
    return {"checked": True, "ok": result["ok"], "alerted": True, "kind": kind}
