"""Offline alerts by email. The standard library sends the mail; nothing else is involved.

The management worker checks the same 90-second signal the console shows, waits the configured
number of minutes, and sends one message per machine per cooldown window. The SMTP password is
never stored in the database: it comes from the FC_SMTP_PASSWORD environment variable.
"""

import os
import re
import smtplib
import ssl
from email.message import EmailMessage

from flask import current_app

from . import audit, db, refusals

MIN_OFFLINE_SECONDS, MAX_OFFLINE_SECONDS = 20, 86400
MIN_COOLDOWN_MINUTES, MAX_COOLDOWN_MINUTES = 15, 10080
MAX_RECIPIENTS = 20
SECURITY_MODES = ("starttls", "ssl", "none")
_EMAIL = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+")


def _row():
    row = db.q("SELECT * FROM alert_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO alert_settings (id,enabled,smtp_host,smtp_port,smtp_security,smtp_username,"
            "mail_from,recipients,offline_seconds,cooldown_minutes,updated_at,updated_by) "
            "VALUES (1,0,'',587,'starttls','','','',30,60,'','')"
        )
    except db.IntegrityError:
        pass  # another request created it first
    return db.q("SELECT * FROM alert_settings WHERE id=1", one=True)


def offline_seconds():
    """The single silence threshold the console and the alert mail both use."""
    return current()["offline_seconds"]


def _human(seconds):
    if seconds < 120:
        return f"{seconds} seconds"
    minutes = int(round(seconds / 60))
    return f"{minutes} minute" if minutes == 1 else f"{minutes} minutes"


def _split(value):
    return [item.strip() for item in re.split(r"[,;\s]+", value or "") if item.strip()]


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "smtp_host": row["smtp_host"],
        "smtp_port": int(row["smtp_port"]),
        "smtp_security": row["smtp_security"],
        "smtp_username": row["smtp_username"],
        "mail_from": row["mail_from"],
        "recipients": _split(row["recipients"]),
        "offline_seconds": int(row["offline_seconds"]),
        "cooldown_minutes": int(row["cooldown_minutes"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "password_set": bool(os.environ.get("FC_SMTP_PASSWORD")),
    }


def normalize(payload):
    """Validate a save. The values reach smtplib directly, so check them here."""
    if not isinstance(payload, dict):
        raise ValueError("Send the alert settings as a JSON object.")
    enabled = payload.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false.")
    host = str(payload.get("smtp_host", "")).strip()
    if enabled and not re.fullmatch(r"[A-Za-z0-9._-]{1,255}", host):
        raise ValueError("Enter the SMTP server name, for example mail.hospital.local.")
    try:
        port = int(payload.get("smtp_port", 587))
    except (TypeError, ValueError):
        raise ValueError("The SMTP port must be a number.") from None
    if not 1 <= port <= 65535:
        raise ValueError("The SMTP port must be between 1 and 65535.")
    security = str(payload.get("smtp_security", "starttls")).strip().lower()
    if security not in SECURITY_MODES:
        raise ValueError("Choose starttls, ssl or none.")
    username = str(payload.get("smtp_username", "")).strip()[:200]
    mail_from = str(payload.get("mail_from", "")).strip()[:320]
    recipients = _split(str(payload.get("recipients", "")))[:MAX_RECIPIENTS]
    if enabled and not _EMAIL.fullmatch(mail_from or ""):
        raise ValueError("Enter the sender address, for example fileguard@hospital.local.")
    if enabled and not recipients:
        raise ValueError("Add at least one recipient address.")
    for address in recipients:
        if not _EMAIL.fullmatch(address):
            raise refusals.Refusal(
                "alerts.address_invalid", f"'{address}' is not an email address.", address=address
            )
    try:
        offline = int(payload.get("offline_seconds", 30))
        cooldown = int(payload.get("cooldown_minutes", 60))
    except (TypeError, ValueError):
        raise ValueError("The silence and cooldown values must be whole numbers.") from None
    if not MIN_OFFLINE_SECONDS <= offline <= MAX_OFFLINE_SECONDS:
        raise ValueError(
            f"Alert after {MIN_OFFLINE_SECONDS}-{MAX_OFFLINE_SECONDS} seconds of silence."
        )
    if not MIN_COOLDOWN_MINUTES <= cooldown <= MAX_COOLDOWN_MINUTES:
        raise refusals.Refusal(
            "alerts.cooldown_out_of_range",
            f"Repeat at most every {MIN_COOLDOWN_MINUTES}-{MAX_COOLDOWN_MINUTES} minutes.",
            low=MIN_COOLDOWN_MINUTES,
            high=MAX_COOLDOWN_MINUTES,
        )
    return {
        "enabled": 1 if enabled else 0,
        "smtp_host": host,
        "smtp_port": port,
        "smtp_security": security,
        "smtp_username": username,
        "mail_from": mail_from,
        "recipients": ",".join(recipients),
        "offline_seconds": offline,
        "cooldown_minutes": cooldown,
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE alert_settings SET enabled=?,smtp_host=?,smtp_port=?,smtp_security=?,smtp_username=?,"
            "mail_from=?,recipients=?,offline_seconds=?,cooldown_minutes=?,updated_at=?,updated_by=? WHERE id=1",
            (
                values["enabled"], values["smtp_host"], values["smtp_port"], values["smtp_security"],
                values["smtp_username"], values["mail_from"], values["recipients"],
                values["offline_seconds"], values["cooldown_minutes"], audit.now(), actor,
            ),
        )
        audit.log(
            actor, "alert.settings.save", "offline alerts",
            ("on" if values["enabled"] else "off") + f", {values['offline_seconds']} s silence, "
            + (values["recipients"] or "no recipients"),
        )
    return current()


# The attachment types this service actually sends. Anything else goes out as a generic binary,
# which every mail client saves rather than opens: wrong-but-safe beats a guessed type.
ATTACHMENT_TYPES = {
    ".csv": ("text", "csv"),
    ".txt": ("text", "plain"),
    ".xlsx": ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}


def attachment_type(filename):
    """(maintype, subtype) for a filename, from its extension."""
    suffix = os.path.splitext(str(filename))[1].lower()
    return ATTACHMENT_TYPES.get(suffix, ("application", "octet-stream"))


def deliver(settings, subject, body, attachments=()):
    """Send one plain-text message, optionally with attachments. Raises on any SMTP problem.

    An attachment is a (filename, bytes) pair. The weekly report uses it to keep the mail a summary
    while the per-user detail travels as an Excel workbook.
    """
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings["mail_from"]
    message["To"] = ", ".join(settings["recipients"])
    message.set_content(body)
    for filename, content in attachments:
        maintype, subtype = attachment_type(filename)
        message.add_attachment(content, maintype=maintype, subtype=subtype, filename=filename)
    password = os.environ.get("FC_SMTP_PASSWORD", "")
    if settings["smtp_security"] == "ssl":
        client = smtplib.SMTP_SSL(
            settings["smtp_host"], settings["smtp_port"], timeout=15,
            context=ssl.create_default_context(),
        )
    else:
        client = smtplib.SMTP(settings["smtp_host"], settings["smtp_port"], timeout=15)
    try:
        if settings["smtp_security"] == "starttls":
            client.ehlo()
            client.starttls(context=ssl.create_default_context())
            client.ehlo()
        if settings["smtp_username"] and password:
            client.login(settings["smtp_username"], password)
        client.send_message(message)
    finally:
        try:
            client.quit()
        except (smtplib.SMTPException, OSError):
            pass


def _state(device_id):
    return db.q(
        "SELECT device_id,state,alerted_at FROM alert_state WHERE device_id=?", (device_id,), one=True
    )


def _remember(device_id, state, detail=""):
    now = audit.now()
    if _state(device_id):
        db.q(
            "UPDATE alert_state SET state=?,alerted_at=?,detail=? WHERE device_id=?",
            (state, now, detail, device_id),
        )
    else:
        db.q(
            "INSERT INTO alert_state (device_id,state,alerted_at,detail) VALUES (?,?,?,?)",
            (device_id, state, now, detail),
        )


def _body(settings, device, silence, back=False):
    console = current_app.config.get("PUBLIC_CONSOLE_URL", "")
    if back:
        return (
            f"{device['hostname']} is reporting again.\n\n"
            f"It was silent for about {_human(silence)}. Nothing needs doing unless this was unexpected.\n"
            f"Console: {console}\n"
        )
    return (
        f"{device['hostname']} has not sent a heartbeat for about {_human(silence)}.\n\n"
        "The FileGuard worker on this machine may have stopped, the machine may be off, or the network "
        "path to the console may be down. File changes on that machine are not being recorded while it is silent.\n\n"
        f"Check: the NileHope FileGuard Recovery service on {device['hostname']}.\n"
        f"Console: {console}\n"
    )


def check_once(sender=None):
    """One pass: alert on machines that went silent, and note the ones that came back.

    Called from the management worker loop; tests call it directly with a fake sender.
    """
    settings = current()
    if not settings["enabled"] or not settings["smtp_host"] or not settings["recipients"]:
        return {"sent": 0, "failed": 0, "skipped": "alerts are off or not configured"}
    send = sender or deliver
    offline_cutoff = audit.since(settings["offline_seconds"])
    cooldown_cutoff = audit.since(settings["cooldown_minutes"] * 60)
    online_cutoff = audit.since(settings["offline_seconds"])
    sent = failed = 0

    for device in db.q(
        "SELECT id,hostname,last_seen FROM devices WHERE last_seen IS NOT NULL AND last_seen < ? "
        "ORDER BY hostname", (offline_cutoff,)
    ):
        state = _state(device["id"])
        if state and state["state"] == "offline" and state["alerted_at"] >= cooldown_cutoff:
            continue  # already told someone, and the cooldown has not passed
        silence = _seconds_since(device["last_seen"])
        try:
            send(settings, f"[FileGuard] {device['hostname']} offline for {_human(silence)}",
                 _body(settings, device, silence))
        except Exception as exc:  # SMTP, DNS, TLS, auth: record and keep going
            failed += 1
            audit.log("alerting", "alert.failed", device["hostname"], str(exc)[:200])
            _remember(device["id"], "offline", f"failed: {str(exc)[:200]}")
            continue
        sent += 1
        _remember(device["id"], "offline", f"alerted after {_human(silence)}")
        audit.log("alerting", "alert.sent", device["hostname"], f"offline {_human(silence)}")

    for device in db.q(
        "SELECT id,hostname,last_seen FROM devices WHERE last_seen >= ? ORDER BY hostname",
        (online_cutoff,),
    ):
        state = _state(device["id"])
        if not state or state["state"] != "offline":
            continue
        silence = _seconds_since(state["alerted_at"])
        try:
            send(settings, f"[FileGuard] {device['hostname']} is back online",
                 _body(settings, device, silence, back=True))
        except Exception as exc:
            failed += 1
            audit.log("alerting", "alert.failed", device["hostname"], str(exc)[:200])
            continue
        sent += 1
        _remember(device["id"], "online", "reported again")
        audit.log("alerting", "alert.recovered", device["hostname"], f"after {_human(silence)}")
    return {"sent": sent, "failed": failed}


def send_test(actor, sender=None):
    """Prove the configuration works before trusting it with a real outage."""
    settings = current()
    if not settings["enabled"] or not settings["smtp_host"] or not settings["recipients"]:
        raise ValueError("Turn alerts on, fill in the server and add a recipient first.")
    send = sender or deliver
    try:
        send(
            settings,
            "[FileGuard] Test alert",
            "This is a test from the NileHope FileGuard console. Offline alerts reach this address.\n",
        )
    except Exception as exc:
        audit.log(actor, "alert.test", "test message", "failed: " + str(exc)[:200])
        raise refusals.Refusal(
            "alerts.test_message_failed", f"The test message could not be sent: {exc}", detail=str(exc)
        ) from None
    audit.log(actor, "alert.test", "test message", "sent")
    return {"ok": True, "recipients": settings["recipients"]}


def _seconds_since(stamp):
    from datetime import datetime

    try:
        then = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        now = datetime.fromisoformat(audit.now().replace("Z", "+00:00"))
        return max(1, int((now - then).total_seconds()))
    except (TypeError, ValueError):
        return 0
