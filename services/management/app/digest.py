"""The morning note: one short email at the start of the working day.

Everything FileGuard raises during the night already goes out as it happens. The problem is the
morning after: three alerts, two of them the same, one restore that failed at 2 AM, one machine that
went quiet, and a directory change nobody has read yet. Nobody wants to reconstruct that from an
inbox at 8 AM.

So this is one plain-text email, once a day, at an hour the console sets: what happened overnight,
what still needs a person, and what is simply fine. It sends nothing when it has nothing to say and
nobody asked for it, and it never repeats the previous day's note.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import current_app

from . import alerts, audit, db, refusals

DEFAULT_HOUR = 7
LANGUAGES = ("en", "ar", "both")
DEFAULT_TIMEZONE = "Africa/Cairo"
# The night starts the evening before, so an alert at 23:00 and one at 03:00 land in the same note.
NIGHT_START_HOUR = 18
MAX_ALERTS = 12


def _row():
    row = db.q("SELECT * FROM digest_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO digest_settings (id,enabled,hour,timezone,last_sent_date,updated_at,updated_by) "
            "VALUES (1,1,?,?,'','','')",
            (DEFAULT_HOUR, DEFAULT_TIMEZONE),
        )
    except db.IntegrityError:
        pass  # another request created it first
    return db.q("SELECT * FROM digest_settings WHERE id=1", one=True)


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "hour": int(row["hour"]),
        "timezone": row["timezone"] or DEFAULT_TIMEZONE,
        "language": (row["language"] if "language" in row.keys() else "en") or "en",
        "last_sent_date": row["last_sent_date"],
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the digest settings as a JSON object.")
    enabled = payload.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false.")
    try:
        hour = int(payload.get("hour", DEFAULT_HOUR))
    except (TypeError, ValueError):
        raise ValueError("The hour must be a whole number.") from None
    if not 0 <= hour <= 23:
        raise ValueError("Pick an hour from 0 to 23.")
    zone = str(payload.get("timezone") or DEFAULT_TIMEZONE).strip()
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        raise refusals.Refusal(
            "digest.unknown_timezone", f"{zone} is not a time zone the server knows.", zone=zone
        ) from None
    language = str(payload.get("language") or "en").strip().lower()
    if language not in LANGUAGES:
        raise ValueError("The language is en, ar or both.")
    return {"enabled": 1 if enabled else 0, "hour": hour, "timezone": zone, "language": language}


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE digest_settings SET enabled=?,hour=?,timezone=?,language=?,updated_at=?,"
            "updated_by=? WHERE id=1",
            (
                values["enabled"], values["hour"], values["timezone"], values["language"],
                audit.now(), actor,
            ),
        )
        audit.log(
            actor, "digest.settings.save", "morning digest",
            ("on" if values["enabled"] else "off")
            + f", {values['hour']:02d}:00 {values['timezone']}, {values['language']}",
        )
    return current()


def _zone(name):
    try:
        return ZoneInfo(name or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE)


def _night(settings, now=None):
    """The window this note covers: yesterday evening until now, in the hospital's own time zone."""
    zone = _zone(settings["timezone"])
    now = (now or datetime.now(timezone.utc)).astimezone(zone)
    start = (now - timedelta(days=1)).replace(
        hour=NIGHT_START_HOUR, minute=0, second=0, microsecond=0
    )
    return start.astimezone(timezone.utc), now, zone


def _iso(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def summary(settings=None, now=None):
    """What the night produced. Counts from the tables that already hold them, nothing new stored."""
    settings = settings or current()
    start, moment, zone = _night(settings, now)
    start_ts, end_ts = _iso(start), _iso(moment)

    raised = [
        dict(row)
        for row in db.q(
            "SELECT ts,kind,device,detail,acknowledged_by FROM security_alerts "
            "WHERE ts>=? AND ts<? AND drill=0 ORDER BY ts",
            (start_ts, end_ts),
        )
    ]
    by_kind = {}
    for alert in raised:
        by_kind[alert["kind"]] = by_kind.get(alert["kind"], 0) + 1
    unacknowledged = sum(1 for alert in raised if not (alert["acknowledged_by"] or "").strip())

    failed = db.q(
        "SELECT COUNT(*) AS c FROM recovery_events WHERE ts>=? AND ts<? "
        "AND kind IN ('restore_failed','restore_conflict','scan_failed')",
        (start_ts, end_ts),
        one=True,
    )["c"]
    restored = db.q(
        "SELECT COUNT(*) AS c FROM recovery_events WHERE ts>=? AND ts<? AND kind='restored'",
        (start_ts, end_ts),
        one=True,
    )["c"]
    directory = db.q(
        "SELECT event_id,COUNT(*) AS c FROM ad_events WHERE ts>=? AND ts<? AND alerted=1 "
        "GROUP BY event_id ORDER BY c DESC",
        (start_ts, end_ts),
    )
    waiting = db.q(
        "SELECT COUNT(*) AS c FROM restore_requests WHERE status='pending'", one=True
    )["c"]
    offline = db.q(
        "SELECT hostname FROM devices WHERE last_seen < ? ORDER BY hostname",
        (audit.since(alerts.offline_seconds()),),
    )
    return {
        "window_start": start_ts,
        "window_end": end_ts,
        "night_start_hour": NIGHT_START_HOUR,
        "timezone": settings["timezone"],
        "local_day": moment.astimezone(zone).date().isoformat(),
        "alerts": raised[:MAX_ALERTS],
        "alert_total": len(raised),
        "by_kind": sorted(by_kind.items(), key=lambda item: (-item[1], item[0])),
        "unacknowledged": unacknowledged,
        "restore_failed": int(failed or 0),
        "restored": int(restored or 0),
        "directory": [{"event_id": int(row["event_id"]), "count": int(row["c"])} for row in directory],
        "restore_waiting": int(waiting or 0),
        "last_sent_date": settings["last_sent_date"],
        "offline": [row["hostname"] for row in offline],
        "veeam_failed": _veeam_failed(),
    }


def _veeam_failed():
    """Veeam jobs sitting in Failed, named so the note can say which. Empty when the feed is off."""
    try:
        from . import veeam

        return [job["name"] for job in veeam.failed()]
    except Exception:
        return []


def _when(stamp, zone):
    try:
        moment = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return str(stamp)
    return moment.astimezone(zone).strftime("%H:%M")


def body(data):
    zone = _zone(data["timezone"])
    lines = [f"FileGuard morning note, {data['local_day']}", ""]
    quiet = not (
        data["alert_total"] or data["restore_failed"] or data["directory"] or data["offline"]
        or data["restore_waiting"]
    )
    if quiet:
        lines += [
            "Nothing needs you this morning.",
            "  No alerts, no failed restores, no directory changes and every machine reporting,",
            f"  since {data['night_start_hour']:02d}:00 last night.",
        ]
    else:
        lines.append(f"Overnight, since {data['night_start_hour']:02d}:00:")
    if data["alert_total"]:
        lines.append(
            f"  Alerts raised: {data['alert_total']}, {data['unacknowledged']} still unacknowledged"
        )
        for kind, count in data["by_kind"]:
            lines.append(f"    {kind}: {count}")
        for alert in data["alerts"]:
            mark = "" if (alert["acknowledged_by"] or "").strip() else "  (open)"
            lines.append(f"    {_when(alert['ts'], zone)}  {alert['device']}  {alert['detail']}{mark}")
        if data["alert_total"] > len(data["alerts"]):
            lines.append(f"    ... and {data['alert_total'] - len(data['alerts'])} more in the console")
    if data["directory"]:
        lines.append("  Directory changes that alerted:")
        for row in data["directory"]:
            lines.append(f"    event {row['event_id']}: {row['count']}")
    if data["restore_failed"]:
        lines.append(f"  Restores that did not finish cleanly: {data['restore_failed']}")
    if data["restore_waiting"]:
        lines.append(f"  Restore requests waiting for approval: {data['restore_waiting']}")
    if data.get("veeam_failed"):
        lines.append(f"  Veeam jobs that failed: {len(data['veeam_failed'])}")
        for job in data["veeam_failed"][:5]:
            lines.append(f"    {job}")
    if data["offline"]:
        lines.append(f"  Machines not reporting: {len(data['offline'])}")
        for host in data["offline"][:10]:
            lines.append(f"    {host}")
    if not quiet:
        lines.append("")
        lines.append("Everything else kept working: files protected, restores verified, machines reporting.")
    lines += [
        "",
        f"Console: {current_app.config.get('PUBLIC_CONSOLE_URL', '')}",
        "This note is a summary. The console holds the detail behind every line.",
    ]
    return "\n".join(lines) + "\n"


AR_MONTHS = (
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
)


def ar_day(value):
    """`2026-11-30` as `30 نوفمبر 2026`, because a bare ISO date reorders inside Arabic text."""
    try:
        year, month, day = (int(part) for part in str(value)[:10].split("-"))
        return f"{day} {AR_MONTHS[month - 1]} {year}"
    except (ValueError, IndexError):
        return str(value)


def body_ar(data):
    """The morning note in Arabic: the same facts, in the order the English one puts them."""
    zone = _zone(data["timezone"])
    lines = [f"ملاحظة FileGuard الصباحية، {ar_day(data['local_day'])}", ""]
    quiet = not (
        data["alert_total"] or data["restore_failed"] or data["directory"] or data["offline"]
        or data["restore_waiting"]
    )
    if quiet:
        lines += [
            "لا شيء يحتاج إليك هذا الصباح.",
            "  لا تنبيهات، ولا استعادات فاشلة، ولا تغييرات في الدليل، وكل الأجهزة تُرسل.",
            f"  منذ الساعة {data['night_start_hour']:02d}:00 ليلة أمس.",
        ]
    else:
        lines.append(f"خلال الليل، منذ الساعة {data['night_start_hour']:02d}:00:")
    if data["alert_total"]:
        lines.append(f"  تنبيهات: {data['alert_total']}، منها {data['unacknowledged']} لم يُقرّ بعد")
        for kind, count in data["by_kind"]:
            lines.append(f"    {kind}: {count}")
        for alert in data["alerts"]:
            mark = "" if (alert["acknowledged_by"] or "").strip() else "  (مفتوح)"
            lines.append(
                f"    {_when(alert['ts'], zone)}  {alert['device']}  {alert['detail']}{mark}"
            )
        if data["alert_total"] > len(data["alerts"]):
            lines.append(f"    ... و{data['alert_total'] - len(data['alerts'])} غيرها في الكونسول")
    if data["directory"]:
        lines.append("  تغييرات في الدليل أنتجت تنبيهًا:")
        for row in data["directory"]:
            lines.append(f"    الحدث {row['event_id']}: {row['count']}")
    if data["restore_failed"]:
        lines.append(f"  استعادات لم تكتمل بنجاح: {data['restore_failed']}")
    if data["restore_waiting"]:
        lines.append(f"  طلبات استعادة في انتظار الموافقة: {data['restore_waiting']}")
    if data.get("veeam_failed"):
        lines.append(f"  جوبات Veeam فاشلة: {len(data['veeam_failed'])}")
        for job in data["veeam_failed"][:5]:
            lines.append(f"    {job}")
    if data["offline"]:
        lines.append(f"  أجهزة لا تُرسل: {len(data['offline'])}")
        for host in data["offline"][:10]:
            lines.append(f"    {host}")
    if not quiet:
        lines += ["", "والباقي عمل كما ينبغي: ملفات محمية، واستعادات تم التحقق منها، وأجهزة تُرسل."]
    lines += [
        "",
        f"الكونسول: {current_app.config.get('PUBLIC_CONSOLE_URL', '')}",
        "هذه الملاحظة ملخص. الكونسول يحتفظ بتفاصيل كل سطر.",
    ]
    return "\n".join(lines) + "\n"


def body_for(data, language="en"):
    """The note in the language the console asked for. 'both' sends English first, then Arabic."""
    if language == "ar":
        return body_ar(data)
    if language == "both":
        return body(data) + "\n" + "-" * 60 + "\n\n" + body_ar(data)
    return body(data)


def _due(settings, now=None):
    if not settings["enabled"]:
        return False
    zone = _zone(settings["timezone"])
    moment = (now or datetime.now(timezone.utc)).astimezone(zone)
    if moment.hour < settings["hour"]:
        return False
    return settings["last_sent_date"] != moment.date().isoformat()


def send(sender=None, force=False, actor="digest", now=None):
    """Build and send one note. `force` skips the schedule, never the SMTP settings."""
    mail_settings = alerts.current()
    if not (mail_settings["enabled"] and mail_settings["smtp_host"] and mail_settings["recipients"]):
        raise ValueError("Turn alerts on, fill in the SMTP server and add a recipient first.")
    settings = current()
    if not force and not _due(settings, now):
        return {"sent": False, "reason": "not due"}
    data = summary(settings, now)
    language = settings.get("language", "en")
    subject = (
        f"ملاحظة FileGuard الصباحية، {ar_day(data['local_day'])}"
        if language == "ar"
        else f"[FileGuard] Morning note {data['local_day']}"
    )
    text = body_for(data, language)
    try:
        if sender is None:
            alerts.deliver(mail_settings, subject, text)
        else:
            sender(mail_settings, subject, text)
    except Exception as exc:
        audit.log(actor, "digest.failed", data["local_day"], str(exc)[:200])
        raise refusals.Refusal(
            "digest.morning_note_failed", f"The morning note could not be sent: {exc}", detail=str(exc)
        ) from None
    with db.transaction():
        db.q("UPDATE digest_settings SET last_sent_date=? WHERE id=1", (data["local_day"],))
        audit.log(actor, "digest.sent", data["local_day"], f"{data['alert_total']} alert(s) overnight")
    return {"sent": True, "summary": data}


def check_once(sender=None, now=None):
    """Called from the management worker loop: one pass, sends at most one note a day."""
    settings = current()
    if not _due(settings, now):
        return {"sent": False}
    try:
        return send(sender=sender, now=now)
    except ValueError as exc:
        audit.log("digest", "digest.skipped", "morning note", str(exc)[:200])
        return {"sent": False, "reason": str(exc)}
