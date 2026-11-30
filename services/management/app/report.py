"""The weekly email report: what FileGuard did in the last seven days, sent on a schedule.

One plain-text message to the same recipients as the offline alerts, on a weekday and hour the
console sets (Monday 08:00 by default). The management worker decides when it is due; nothing here
touches the agents, and a mail problem is recorded and retried on the next pass instead of being
lost.
"""

import csv
import io
from datetime import datetime, timedelta, timezone

from flask import current_app

from . import alerts, audit, db, usage

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DEFAULT_WEEKDAY, DEFAULT_HOUR = 0, 8  # Monday, 08:00
DEFAULT_TOP_N = 10
MAX_OFFLINE_EVENTS = 10


def _row():
    row = db.q("SELECT * FROM report_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO report_settings (id,enabled,weekday,hour,last_sent_at,updated_at,updated_by) "
            "VALUES (1,1,?,?,'','','')",
            (DEFAULT_WEEKDAY, DEFAULT_HOUR),
        )
    except db.IntegrityError:
        pass  # another request created it first
    return db.q("SELECT * FROM report_settings WHERE id=1", one=True)


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "weekday": int(row["weekday"]),
        "hour": int(row["hour"]),
        "weekday_name": DAYS[int(row["weekday"])],
        "top_n": int(row["top_n"]),
        "last_sent_at": row["last_sent_at"],
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the report settings as a JSON object.")
    enabled = payload.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false.")
    try:
        weekday = int(payload.get("weekday", DEFAULT_WEEKDAY))
        hour = int(payload.get("hour", DEFAULT_HOUR))
        top_n = int(payload.get("top_n", DEFAULT_TOP_N))
    except (TypeError, ValueError):
        raise ValueError("The weekday, the hour and the list size must be whole numbers.") from None
    if not 1 <= top_n <= 50:
        raise ValueError("Show between 1 and 50 people in each list.")
    if not 0 <= weekday <= 6:
        raise ValueError("Pick a weekday from Monday to Sunday.")
    if not 0 <= hour <= 23:
        raise ValueError("Pick an hour from 0 to 23.")
    return {"enabled": 1 if enabled else 0, "weekday": weekday, "hour": hour, "top_n": top_n}


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE report_settings SET enabled=?,weekday=?,hour=?,top_n=?,updated_at=?,updated_by=? WHERE id=1",
            (values["enabled"], values["weekday"], values["hour"], values["top_n"], audit.now(), actor),
        )
        audit.log(
            actor, "report.settings.save", "weekly report",
            ("on" if values["enabled"] else "off")
            + f", {DAYS[values['weekday']]} at {values['hour']:02d}:00 server time"
            + f", top {values['top_n']}",
        )
    return current()


def _period():
    """The seven days this report covers: today and the six before it, in UTC."""
    today = datetime.now(timezone.utc).date()
    return today - timedelta(days=6), today


def summary():
    """The numbers, read from the tables that already hold them."""
    start, today = _period()
    start_ts = start.isoformat() + "T00:00:00Z"
    end_ts = (today + timedelta(days=1)).isoformat() + "T00:00:00Z"

    recovery = {
        row["kind"]: row["c"]
        for row in db.q(
            "SELECT kind,COUNT(*) AS c FROM recovery_events WHERE ts>=? AND ts<? GROUP BY kind",
            (start_ts, end_ts),
        )
    }
    storage = db.q(
        "SELECT COALESCE(SUM(bytes),0) AS b, COUNT(*) AS c FROM recovery_events "
        "WHERE kind='version_captured' AND ts>=? AND ts<?",
        (start_ts, end_ts), one=True,
    )
    events = db.q(
        "SELECT result,COUNT(*) AS c FROM file_events WHERE ts>=? AND ts<? GROUP BY result",
        (start_ts, end_ts),
    )
    event_counts = {row["result"]: row["c"] for row in events}
    bursts = [
        dict(row)
        for row in db.q(
            "SELECT device,detail,file_count,ts FROM security_alerts "
            "WHERE ts>=? AND ts<? ORDER BY id DESC",
            (start_ts, end_ts),
        )
    ]
    silenced = [
        dict(row)
        for row in db.q(
            "SELECT actor,target,outcome,ts FROM audit "
            "WHERE action='alert.sent' AND ts>=? AND ts<? ORDER BY id DESC LIMIT ?",
            (start_ts, end_ts, MAX_OFFLINE_EVENTS),
        )
    ]
    top_n = current()["top_n"]
    it_activity = [
        dict(row)
        for row in db.q(
            "SELECT actor, COUNT(*) AS actions, MAX(ts) AS last_seen FROM audit "
            "WHERE ts>=? AND ts<? AND actor IS NOT NULL AND action NOT IN ('audit.export') "
            "GROUP BY actor ORDER BY actions DESC LIMIT ?",
            (start_ts, end_ts, top_n),
        )
    ]
    devices = db.q("SELECT COUNT(*) AS c FROM devices", one=True)["c"]
    online = db.q(
        "SELECT COUNT(*) AS c FROM devices WHERE last_seen >= ?", (audit.since(alerts.offline_seconds()),), one=True
    )["c"]
    return {
        "start": start.isoformat(),
        "end": today.isoformat(),
        "protected_versions": recovery.get("version_captured", 0),
        "restored": recovery.get("restored", 0),
        "issues": sum(recovery.get(k, 0) for k in ("restore_failed", "restore_conflict", "loop_suppressed", "scan_failed")),
        "deleted_approved": recovery.get("delete_approved", 0),
        "storage_bytes": int(storage["b"] or 0),
        "storage_files": int(storage["c"] or 0),
        "observed": event_counts.get("observed", 0),
        "allowed": event_counts.get("allowed", 0),
        "blocked": event_counts.get("blocked", 0),
        "offline_events": silenced,
        "burst_alerts": bursts,
        "devices": devices,
        "online": online,
        "top_n": top_n,
        "top_owners": usage.summary(top=top_n)["top"],
        "top_deletes": usage.delete_attempts(start_ts, end_ts, top_n),
        "delete_daily": usage.delete_series(start_ts, end_ts)["daily"],
        "it_activity": it_activity,
    }


def _size(value):
    size = float(value or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _bar_text(value, peak, width=24):
    """A bar that survives any mail client: no HTML, no images, no fonts to trust."""
    if not peak:
        return ""
    filled = int(round((float(value) / peak) * width))
    return "#" * max(0 if not value else 1, min(width, filled))


def body(data):
    console = current_app.config.get("PUBLIC_CONSOLE_URL", "")
    lines = [
        f"FileGuard weekly report, {data['start']} to {data['end']}",
        "",
        "What was protected",
        f"  Files protected (new recovery copies): {data['protected_versions']}",
        f"  Storage used by those copies: {_size(data['storage_bytes'])} in {data['storage_files']} files",
        f"  File changes observed by the agents: {data['observed']}",
        f"  Access checks allowed: {data['allowed']}",
        "",
        "What was recovered",
        f"  Restores completed and verified: {data['restored']}",
        f"  Approved deletes applied: {data['deleted_approved']}",
        f"  Problems to look at: {data['issues']}",
        "",
        "Machines",
        f"  Enrolled: {data['devices']}, online now: {data['online']}",
        f"  Offline notices sent this week: {len(data['offline_events'])}",
    ]
    for event in data["offline_events"]:
        lines.append(f"    {event['target']} - {event['outcome']}")
    if data["top_owners"]:
        lines += ["", f"Top {data['top_n']} people by share usage (files and bytes)"]
        for row in data["top_owners"]:
            lines.append(f"  {row['owner']}: {row['files']} files, {_size(row['bytes'])}")
    daily = data.get("delete_daily") or []
    if daily:
        peak = max((row["value"] for row in daily), default=0)
        lines += ["", "Files deleted per day (the shape of a burst, not just the total)"]
        for row in daily:
            lines.append(
                f"  {row['label']}  {row['value']:>5}  {_bar_text(row['value'], peak)}"
            )
        lines.append("  A flat line is normal work; one column far above the rest is worth a look.")
    if data["top_deletes"]:
        peak = max((int(row["files"] or 0) for row in data["top_deletes"]), default=0)
        lines += ["", f"Top {data['top_n']} people by delete activity"]
        for row in data["top_deletes"]:
            lines.append(
                f"  {row['owner']}: {row['files']} files on {row['device']} "
                f"(last {row['last_seen']}) {_bar_text(row['files'], peak)}"
            )
    if data["it_activity"]:
        lines += ["", "What the console accounts did"]
        for row in data["it_activity"]:
            lines.append(f"  {row['actor']}: {row['actions']} actions, last {row['last_seen']}")
    if data["burst_alerts"]:
        lines += ["", "Bursts of file activity"]
        for alert in data["burst_alerts"]:
            lines.append(f"  {alert['device']}: {alert['detail']}")
    lines += [
        "",
        "The per-person detail (share usage, delete activity, console actions) is attached as a CSV.",
        "Access checks describe permissions evaluated, not confirmed deletions. Recovery copies stay "
        "with the agent; the console only holds their metadata.",
        "",
        f"Console: {console}",
    ]
    return "\n".join(lines) + "\n"


def detail_csv(data):
    """The per-person detail behind the summary, as one CSV: usage, deletes, console actions."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["section", "person", "metric", "value", "detail"])
    for row in data["top_owners"]:
        writer.writerow(["share usage", row["owner"], "files", row["files"], ""])
        writer.writerow(["share usage", row["owner"], "bytes", row["bytes"], ""])
    for row in data["top_deletes"]:
        writer.writerow(["delete activity", row["owner"], "files", row["files"], row["device"]])
        writer.writerow(["delete activity", row["owner"], "last seen", row["last_seen"], row["device"]])
    for row in data["it_activity"]:
        writer.writerow(["console actions", row["actor"], "actions", row["actions"], row["last_seen"]])
    return output.getvalue().encode("utf-8")


def _due(settings, now=None):
    """True on the first worker pass at or after this week's slot, and not again until next week."""
    if not settings["enabled"]:
        return False
    now = now or datetime.now(timezone.utc)
    if now.weekday() != settings["weekday"] or now.hour < settings["hour"]:
        return False
    slot = now.replace(hour=settings["hour"], minute=0, second=0, microsecond=0)
    last = settings["last_sent_at"]
    return not last or last < slot.strftime(audit.FMT)


def send(sender=None, force=False, actor="reporting", now=None):
    """Build and send one report. `force` skips the schedule, never the SMTP settings."""
    mail_settings = alerts.current()
    if not (mail_settings["enabled"] and mail_settings["smtp_host"] and mail_settings["recipients"]):
        raise ValueError("Turn alerts on, fill in the SMTP server and add a recipient first.")
    settings = current()
    if not force and not _due(settings, now):
        return {"sent": False, "reason": "not due"}
    data = summary()
    start, end = data["start"], data["end"]
    subject = f"[FileGuard] Weekly report {start} to {end}"
    text = body(data)
    attachment = (f"fileguard-weekly-detail-{start}.csv", detail_csv(data))
    try:
        if sender is None:
            alerts.deliver(mail_settings, subject, text, attachments=[attachment])
        else:
            sender(mail_settings, subject, text)
    except Exception as exc:
        audit.log(actor, "report.failed", f"{start} to {end}", str(exc)[:200])
        raise ValueError(f"The report could not be sent: {exc}") from None
    # Record the slot this send served, not the wall clock: a clock that steps backwards or a
    # send that lands late must not make the same week look unsent.
    served = now or datetime.now(timezone.utc)
    if not force:
        served = served.replace(hour=settings["hour"], minute=0, second=0, microsecond=0)
    with db.transaction():
        db.q("UPDATE report_settings SET last_sent_at=? WHERE id=1", (served.strftime(audit.FMT),))
        audit.log(actor, "report.sent", f"{start} to {end}", f"{data['protected_versions']} protected")
    return {"sent": True, "summary": data}


def check_once(sender=None):
    """Called from the management worker loop: send it if it is due, do nothing otherwise."""
    try:
        return send(sender)
    except ValueError as exc:
        return {"sent": False, "reason": str(exc)}
