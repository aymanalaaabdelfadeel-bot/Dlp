"""The weekly note to hospital management: one page, plain words, no patient data.

The IT report is a working document: accounts, servers, thresholds. This is the other reader - the
medical director, the quality manager, the board member who signs the accreditation file - and it says
only what that reader needs: the records were protected, what was handled, and whether anything is
waiting for a decision.

It names no patient, no file and no account. It counts and it reassures honestly: a week with nothing
to report says so instead of filling space.
"""

from datetime import datetime, timedelta, timezone

from . import alerts, audit, db, drill, refusals

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DEFAULT_WEEKDAY, DEFAULT_HOUR = 0, 8
MAX_RECIPIENTS = 20


def _row():
    row = db.q("SELECT * FROM management_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO management_settings (id,enabled,weekday,hour,recipients,last_sent_at,"
            "updated_at,updated_by) VALUES (1,0,?,?,'','','','')",
            (DEFAULT_WEEKDAY, DEFAULT_HOUR),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM management_settings WHERE id=1", one=True)


def _split(value):
    return [part.strip() for part in (value or "").replace(";", ",").split(",") if part.strip()]


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "weekday": int(row["weekday"]),
        "hour": int(row["hour"]),
        "weekday_name": DAYS[int(row["weekday"])],
        "recipients": _split(row["recipients"]),
        "last_sent_at": row["last_sent_at"],
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the management summary settings as a JSON object.")
    try:
        weekday = int(payload.get("weekday", DEFAULT_WEEKDAY))
        hour = int(payload.get("hour", DEFAULT_HOUR))
    except (TypeError, ValueError):
        raise ValueError("The weekday and the hour must be whole numbers.") from None
    if not 0 <= weekday <= 6:
        raise ValueError("Pick a weekday from Monday to Sunday.")
    if not 0 <= hour <= 23:
        raise ValueError("Pick an hour from 0 to 23.")
    raw = payload.get("recipients", [])
    if isinstance(raw, str):
        raw = _split(raw)
    if not isinstance(raw, list):
        raise ValueError("Send the recipients as a list of email addresses.")
    recipients = []
    for item in raw:
        address = str(item).strip()[:160]
        if not address:
            continue
        if "@" not in address or " " in address:
            raise refusals.Refusal(
                "management.address_invalid",
                f"'{address}' does not look like an email address.",
                address=address,
            )
        recipients.append(address)
    if len(recipients) > MAX_RECIPIENTS:
        raise refusals.Refusal(
            "management.too_many_recipients", f"Keep it to {MAX_RECIPIENTS} recipients.", limit=MAX_RECIPIENTS
        )
    if payload.get("enabled") and not recipients:
        raise ValueError("Add at least one recipient before switching the management summary on.")
    return {
        "enabled": 1 if payload.get("enabled") else 0,
        "weekday": weekday,
        "hour": hour,
        "recipients": recipients,
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE management_settings SET enabled=?,weekday=?,hour=?,recipients=?,updated_at=?,"
            "updated_by=? WHERE id=1",
            (values["enabled"], values["weekday"], values["hour"], ",".join(values["recipients"]),
             audit.now(), actor),
        )
        audit.log(
            actor,
            "management.settings.save",
            f"{'on' if values['enabled'] else 'off'}, {DAYS[values['weekday']]} at "
            f"{values['hour']:02d}:00, {len(values['recipients'])} recipient(s)",
        )
    return current()


def _period():
    today = datetime.now(timezone.utc).date()
    return today - timedelta(days=6), today


def summary():
    """The week in the numbers a director can act on. Counts only: no names, no paths."""
    start, end = _period()
    start_ts = start.isoformat() + "T00:00:00Z"
    end_ts = (end + timedelta(days=1)).isoformat() + "T00:00:00Z"

    def count(table, where="", params=(), column="ts"):
        clause = f" AND {where}" if where else ""
        row = db.q(
            f"SELECT COUNT(*) AS c FROM {table} WHERE {column}>=? AND {column}<?{clause}",
            (start_ts, end_ts) + tuple(params),
            one=True,
        )
        return int(row["c"] or 0)

    protected = count("recovery_events", "kind='version_captured'")
    restored = count("recovery_events", "kind='restored'")
    deletions = count("recovery_purges", "state<>'refused'")
    incidents = count("security_alerts", "drill=0")
    acknowledged = count("security_alerts", "drill=0 AND acknowledged_by IS NOT NULL "
                                           "AND acknowledged_by<>''")
    stopped = count("security_responses", "drill=0")
    machines = db.q("SELECT COUNT(*) AS c FROM devices", one=True)["c"]
    reporting = db.q(
        "SELECT COUNT(*) AS c FROM devices WHERE last_seen>=?", (audit.since(900),), one=True
    )["c"]
    drills = drill.summary(7)
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "protected": protected,
        "restored": restored,
        "deletions": deletions,
        "incidents": incidents,
        "acknowledged": acknowledged,
        "stopped": stopped,
        "machines": int(machines or 0),
        "reporting": int(reporting or 0),
        "drills": drills["total"],
        "drills_passed": drills["passed"],
    }


def _plural(value, one, many=None):
    return one if value == 1 else (many or one + "s")


def body(data):
    """The note itself. Short sentences, no jargon, and nothing that identifies a person or a file."""
    lines = [
        f"FileGuard protection summary: {data['start']} to {data['end']}",
        "",
        "This is the weekly note for hospital management. It counts activity; it names no patient, no",
        "file and no member of staff.",
        "",
        f"Records protected: {data['protected']:,} copies of changed or deleted files were kept during",
        "the week, so they could be brought back if needed.",
    ]
    if data["restored"]:
        lines.append(
            f"Files brought back: {data['restored']:,} "
            f"{_plural(data['restored'], 'file was', 'files were')} restored after being deleted or"
            " overwritten by mistake."
        )
    else:
        lines.append("Files brought back: none were needed this week.")
    if data["deletions"]:
        lines.append(
            f"Deletions approved: {data['deletions']:,}. Each one was approved by a named member of IT"
            " and recorded."
        )
    lines += [
        "",
        f"Incidents: {data['incidents']:,} "
        f"{_plural(data['incidents'], 'alert was', 'alerts were')} raised during the week. "
        f"{data['acknowledged']:,} of them "
        f"{_plural(data['acknowledged'], 'was', 'were')} acknowledged by IT.",
    ]
    if data["stopped"]:
        lines.append(
            f"In {data['stopped']:,} case(s) the system cut off the activity automatically while the"
            " account was checked."
        )
    if data["drills"]:
        lines.append(
            f"Testing: {data['drills_passed']} of {data['drills']} fire "
            f"{_plural(data['drills'], 'drill')} passed this week, which is the hospital's own evidence"
            " that the alarm works."
        )
    lines += [
        "",
        f"Coverage: {data['machines']:,} "
        f"{_plural(data['machines'], 'machine is', 'machines are')} protected; "
        f"{data['reporting']:,} reported in during the last fifteen minutes.",
        "",
        "Nothing in this note is a compliance statement. The evidence behind it is kept in the console",
        "and can be printed for the accreditation file on request.",
        "",
        "FileGuard, Nile of Hope Hospital",
    ]
    return "\n".join(lines) + "\n"


def _due(settings, now=None):
    if not settings["enabled"]:
        return False
    now = now or datetime.now(timezone.utc)
    if now.weekday() != settings["weekday"] or now.hour < settings["hour"]:
        return False
    slot = now.replace(hour=settings["hour"], minute=0, second=0, microsecond=0)
    last = settings["last_sent_at"]
    return not last or last < slot.strftime(audit.FMT)


def send(sender=None, force=False, actor="reporting", now=None):
    settings = current()
    if not settings["recipients"]:
        raise ValueError("Add at least one recipient before sending the management summary.")
    mail = dict(alerts.current())
    mail["recipients"] = settings["recipients"]
    if not (mail["enabled"] and mail["smtp_host"]):
        raise ValueError("Turn alerts on and fill in the SMTP server first.")
    if not force and not _due(settings, now):
        return {"sent": False, "reason": "not due"}
    data = summary()
    subject = f"FileGuard protection summary {data['start']} to {data['end']}"
    try:
        if sender is None:
            alerts.deliver(mail, subject, body(data))
        else:
            sender(mail, subject, body(data))
    except Exception as exc:
        audit.log(actor, "management.failed", f"{data['start']} to {data['end']}", str(exc)[:200])
        raise refusals.Refusal(
            "management.summary_failed", f"The summary could not be sent: {exc}", detail=str(exc)
        ) from None
    served = now or datetime.now(timezone.utc)
    if not force:
        served = served.replace(hour=settings["hour"], minute=0, second=0, microsecond=0)
    with db.transaction():
        db.q("UPDATE management_settings SET last_sent_at=? WHERE id=1", (served.strftime(audit.FMT),))
        audit.log(
            actor,
            "management.sent",
            f"{data['start']} to {data['end']}, {len(settings['recipients'])} recipient(s)",
            f"{data['protected']} protected",
        )
    return {"sent": True, "summary": data}


def check_once(sender=None):
    try:
        return send(sender)
    except ValueError as exc:
        return {"sent": False, "reason": str(exc)}
