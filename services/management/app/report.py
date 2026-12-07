"""The weekly email report: what FileGuard did in the last seven days, sent on a schedule.

One plain-text message to the same recipients as the offline alerts, on a weekday and hour the
console sets (Monday 08:00 by default). The management worker decides when it is due; nothing here
touches the agents, and a mail problem is recorded and retried on the next pass instead of being
lost.
"""

from datetime import datetime, timedelta, timezone

from flask import current_app

from . import alerts, audit, db, refusals, usage, xlsx

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DEFAULT_WEEKDAY, DEFAULT_HOUR = 0, 8  # Monday, 08:00
DEFAULT_TOP_N = 10
LANGUAGES = ("en", "ar", "both")
MAX_OFFLINE_EVENTS = 10
MAX_AD_EVENTS = 10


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
        "language": (row["language"] if "language" in row.keys() else "") or "en",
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
    language = str(payload.get("language") or "en").strip().lower()
    if language not in LANGUAGES:
        raise ValueError("Pick a report language: en, ar, or both.")
    return {
        "enabled": 1 if enabled else 0,
        "weekday": weekday,
        "hour": hour,
        "top_n": top_n,
        "language": language,
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE report_settings SET enabled=?,weekday=?,hour=?,top_n=?,language=?,updated_at=?,"
            "updated_by=? WHERE id=1",
            (values["enabled"], values["weekday"], values["hour"], values["top_n"], values["language"],
             audit.now(), actor),
        )
        audit.log(
            actor, "report.settings.save", "weekly report",
            ("on" if values["enabled"] else "off")
            + f", {DAYS[values['weekday']]} at {values['hour']:02d}:00 server time"
            + f", top {values['top_n']}, {values['language']}",
        )
    return current()


def _period():
    """The seven days this report covers: today and the six before it, in UTC."""
    today = datetime.now(timezone.utc).date()
    return today - timedelta(days=6), today


def _ad_section(start_ts, end_ts):
    """The directory side of the week: what the Security log alerts caught, and what the check still finds.

    The event counts are read from what the agents already forwarded, so they cost nothing. The
    hygiene findings come from a live read of the directory; if the directory cannot be reached the
    rest of the report still goes out, and the section says so instead of reading as clean.
    """
    from . import ad_alerts, ad_auth, ad_hygiene

    by_id = {}
    for row in db.q(
        "SELECT event_id,alerted,COUNT(*) AS c FROM ad_events WHERE ts>=? AND ts<? "
        "GROUP BY event_id,alerted",
        (start_ts, end_ts),
    ):
        event_id = int(row["event_id"])
        slot = by_id.setdefault(event_id, {"event_id": event_id, "total": 0, "alerted": 0})
        slot["total"] += int(row["c"] or 0)
        if row["alerted"]:
            slot["alerted"] += int(row["c"] or 0)
    for slot in by_id.values():
        kind = ad_alerts.ALL_IDS.get(slot["event_id"])
        slot["title"] = ad_alerts.WATCHED[kind]["title"] if kind else f"Event {slot['event_id']}"

    section = {
        "watching": ad_alerts.settings()["enabled"],
        "events": sum(slot["total"] for slot in by_id.values()),
        "alerted": sum(slot["alerted"] for slot in by_id.values()),
        "by_id": sorted(by_id.values(), key=lambda slot: (-slot["alerted"], -slot["total"])),
        "recent": [
            dict(row)
            for row in db.q(
                "SELECT ts,event_id,host,actor,target FROM ad_events "
                "WHERE ts>=? AND ts<? AND alerted=1 ORDER BY ts DESC LIMIT ?",
                (start_ts, end_ts, MAX_AD_EVENTS),
            )
        ],
        "hygiene": None,
        "hygiene_items": [],
        "hygiene_error": "",
    }
    try:
        state = ad_auth.snapshot()
    except Exception as exc:  # an unreachable directory must not take the report down with it
        section["hygiene_error"] = str(exc)[:200] or exc.__class__.__name__
        return section
    found = ad_hygiene.findings(
        state, ad_auth.current()["group_map"], ad_hygiene.console_accounts(), ad_hygiene.seen_accounts()
    )
    section["hygiene"] = ad_hygiene.summary(found)
    section["hygiene_items"] = [
        {
            "severity": item["severity"],
            "title": item["title"],
            "count": item["count"],
            "items": item["items"][:5],
        }
        for item in found
    ]
    return section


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
    try:
        from . import veeam as veeam_module

        veeam_summary = veeam_module.summary()
    except Exception:
        veeam_summary = {"jobs": 0, "failed": 0}
    offline_alerts = db.q(
        "SELECT COUNT(*) AS c FROM security_alerts WHERE ts>=? AND ts<? AND kind='offline'",
        (start_ts, end_ts),
        one=True,
    )["c"]
    return {
        "start": start.isoformat(),
        "end": today.isoformat(),
        "protected_versions": recovery.get("version_captured", 0),
        "restored": recovery.get("restored", 0),
        "issues": sum(recovery.get(k, 0) for k in ("restore_failed", "restore_conflict", "loop_suppressed", "scan_failed")),
        # The three numbers a surveyor asks for by name: what could not be copied, what could not be
        # put back, and which machines have stopped saying anything at all.
        "failed_copies": recovery.get("scan_failed", 0),
        "failed_restores": recovery.get("restore_failed", 0) + recovery.get("restore_conflict", 0),
        "silent_machines": max(0, devices - online),
        "veeam_jobs": veeam_summary["jobs"],
        "veeam_failed": veeam_summary["failed"],
        "offline_alerts": offline_alerts,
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
        "directory": _ad_section(start_ts, end_ts),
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
        f"  Veeam backup jobs: {data['veeam_jobs']} in all, {data['veeam_failed']} failed",
        f"  Copies that could not be made: {data['failed_copies']}",
        f"  Restores that failed: {data['failed_restores']}",
        "",
        "Machines",
        f"  Enrolled: {data['devices']}, online now: {data['online']}",
        f"  Silent now: {data['silent_machines']} of {data['devices']}",
        f"  Offline notices sent this week: {len(data['offline_events'])}",
    ]
    for event in data["offline_events"]:
        lines.append(f"    {event['target']} - {event['outcome']}")
    directory = data.get("directory") or {}
    if directory:
        lines += ["", "The directory (Active Directory)"]
        if not directory.get("watching"):
            lines.append(
                "  Directory alerts are switched off: the agents' events are not kept and nobody is "
                "told about them."
            )
        if directory.get("events"):
            lines.append(
                f"  Security log events the agents forwarded: {directory['events']}, "
                f"of which {directory['alerted']} raised an alert"
            )
            for slot in directory.get("by_id") or []:
                lines.append(
                    f"    {slot['title']} (event {slot['event_id']}): {slot['total']}, "
                    f"{slot['alerted']} alerted"
                )
            for event in directory.get("recent") or []:
                lines.append(
                    f"    {event['ts']}  {event['host']}  event {event['event_id']}  "
                    f"{event['actor'] or 'unknown'} -> {event['target'] or 'unknown'}"
                )
        else:
            lines.append(
                "  No directory events arrived this week. That is good news only if the agents are "
                "reading the Security log on the domain controllers."
            )
        hygiene = directory.get("hygiene")
        if hygiene:
            lines.append(
                f"  Directory hygiene check: {hygiene['findings']} finding(s), "
                f"{hygiene['high']} high, {hygiene['medium']} medium, {hygiene['low']} low"
            )
            for item in directory.get("hygiene_items") or []:
                lines.append(f"    [{item['severity']}] {item['title']}: {item['count']}")
                for name in item["items"]:
                    lines.append(f"      {name}")
            if not hygiene["findings"]:
                lines.append(
                    "    The groups the console trusts exist, the console accounts match the "
                    "directory, and every account FileGuard sees is a real one."
                )
        elif directory.get("hygiene_error"):
            lines.append(
                f"  Directory hygiene check could not run: {directory['hygiene_error']}. "
                "The directory findings are missing from this report, not clean."
            )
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
        "The per-person detail (share usage, delete activity, console actions) is attached as an "
        "Excel workbook.",
        "Access checks describe permissions evaluated, not confirmed deletions. Recovery copies stay "
        "with the agent; the console only holds their metadata.",
        "",
        f"Console: {console}",
    ]
    return "\n".join(lines) + "\n"


AR_DAY_NAMES = {
    "Monday": "الاثنين",
    "Tuesday": "الثلاثاء",
    "Wednesday": "الأربعاء",
    "Thursday": "الخميس",
    "Friday": "الجمعة",
    "Saturday": "السبت",
    "Sunday": "الأحد",
}


AR_MONTH_NAMES = {
    1: "يناير",
    2: "فبراير",
    3: "مارس",
    4: "أبريل",
    5: "مايو",
    6: "يونيو",
    7: "يوليو",
    8: "أغسطس",
    9: "سبتمبر",
    10: "أكتوبر",
    11: "نوفمبر",
    12: "ديسمبر",
}


def ar_date(value):
    """`2026-11-23` as `23 نوفمبر 2026`.

    A plain ISO date inside an Arabic line gets reordered by the text direction, so the reader can
    see the wrong day. Naming the month takes the ambiguity out.
    """
    try:
        year, month, day = (int(part) for part in str(value)[:10].split("-"))
        return f"{day} {AR_MONTH_NAMES[month]} {year}"
    except (ValueError, KeyError):
        return str(value)


def body_ar(data):
    """The same report in Arabic, for the people who read Arabic and not English.

    Not a word-for-word translation: the same numbers, the same claims, and the same refusal to
    claim more than FileGuard saw.
    """
    console = current_app.config.get("PUBLIC_CONSOLE_URL", "")
    lines = [
        f"تقرير FileGuard الأسبوعي، من {ar_date(data['start'])} إلى {ar_date(data['end'])}",
        "",
        "ما تم حمايته",
        f"  نسخ محفوظة من الملفات المتغيّرة أو المحذوفة: {data['protected_versions']}",
        f"  المساحة التي تشغلها هذه النسخ: {_size(data['storage_bytes'])} في {data['storage_files']} ملفًا",
        f"  تغييرات رصدها الوكلاء: {data['observed']}",
        f"  فحوص وصول سُمح بها: {data['allowed']}",
        "",
        "ما تم استعادته",
        f"  استعادات تمّت وتأكّدت: {data['restored']}",
        f"  حذف تم بموافقة: {data['deleted_approved']}",
        f"  مشكلات تحتاج نظرًا: {data['issues']}",
        f"  جوبات النسخ الاحتياطي في Veeam: {data['veeam_jobs']} إجمالًا، و{data['veeam_failed']} فاشلة",
        f"  نسخ تعذّر أخذها: {data['failed_copies']}",
        f"  استعادات فشلت: {data['failed_restores']}",
        "",
        "الأجهزة",
        f"  المسجَّلة: {data['devices']}، والمتّصلة الآن: {data['online']}",
        f"  صامتة الآن: {data['silent_machines']} من {data['devices']}",
        f"  إشعارات انقطاع أُرسلت هذا الأسبوع: {len(data['offline_events'])}",
    ]
    for event in data["offline_events"]:
        lines.append(f"    {event['target']} - {event['outcome']}")
    directory = data.get("directory") or {}
    if directory:
        lines += ["", "الدليل (Active Directory)"]
        if not directory.get("watching"):
            lines.append("  تنبيهات الدليل متوقفة: أحداث الوكلاء لا تُحفظ ولا يُبلَّغ عنها أحد.")
        if directory.get("events"):
            lines.append(
                f"  أحداث سجل الأمان التي أرسلها الوكلاء: {directory['events']}، "
                f"منها {directory['alerted']} أنتج تنبيهًا"
            )
            for slot in directory.get("by_id") or []:
                lines.append(
                    f"    {slot['title']} (الحدث {slot['event_id']}): {slot['total']}، "
                    f"منها {slot['alerted']} تنبيهًا"
                )
        else:
            lines.append(
                "  لم يصل أي حدث من الدليل هذا الأسبوع. هذه أخبار جيدة فقط إذا كان الوكلاء "
                "يقرأون سجل الأمان على متحكمات الدليل."
            )
        hygiene = directory.get("hygiene")
        if hygiene:
            lines.append(
                f"  فحص نظافة الدليل: {hygiene['findings']} ملاحظة، "
                f"{hygiene['high']} عالية، {hygiene['medium']} متوسطة، {hygiene['low']} منخفضة"
            )
            for item in directory.get("hygiene_items") or []:
                lines.append(f"    [{item['severity']}] {item['title']}: {item['count']}")
        elif directory.get("hygiene_error"):
            lines.append(
                f"  تعذّر تشغيل فحص نظافة الدليل: {directory['hygiene_error']}. "
                "نتائج الدليل ناقصة من هذا التقرير، وليست نظيفة."
            )
    if data["top_owners"]:
        lines += ["", f"أعلى {data['top_n']} أشخاص باستخدام المشاركات (ملفات وبايتات)"]
        for row in data["top_owners"]:
            lines.append(f"  {row['owner']}: {row['files']} ملفًا، {_size(row['bytes'])}")
    daily = data.get("delete_daily") or []
    if daily:
        peak = max((row["value"] for row in daily), default=0)
        lines += ["", "الملفات المحذوفة يوميًا (شكل الانفجار، لا المجموع فقط)"]
        for row in daily:
            lines.append(f"  {row['label']}  {row['value']:>5}  {_bar_text(row['value'], peak)}")
        lines.append("  الخط المستوي عمل طبيعي؛ عمود واحد أعلى بكثير من الباقي يستحق النظر.")
    if data["top_deletes"]:
        peak = max((int(row["files"] or 0) for row in data["top_deletes"]), default=0)
        lines += ["", f"أعلى {data['top_n']} أشخاص بنشاط الحذف"]
        for row in data["top_deletes"]:
            lines.append(
                f"  {row['owner']}: {row['files']} ملفًا على {row['device']} "
                f"(آخر ظهور {row['last_seen']}) {_bar_text(row['files'], peak)}"
            )
    if data["it_activity"]:
        lines += ["", "ما فعله حسابات الكونسول"]
        for row in data["it_activity"]:
            lines.append(f"  {row['actor']}: {row['actions']} إجراء، آخرها {row['last_seen']}")
    if data["burst_alerts"]:
        lines += ["", "انفجارات نشاط الملفات"]
        for alert in data["burst_alerts"]:
            lines.append(f"  {alert['device']}: {alert['detail']}")
    lines += [
        "",
        "تفصيل كل شخص (استخدام المشاركات، نشاط الحذف، إجراءات الكونسول) مرفق كملف Excel.",
        "فحوص الوصول تصف صلاحيات جرى تقييمها، وليست تأكيدًا لحذف. نسخ الاستعادة تبقى مع الوكيل، "
        "والكونسول يحتفظ ببياناتها الوصفية فقط.",
        "",
        f"الكونسول: {console}",
    ]
    return "\n".join(lines) + "\n"


def body_for(data, language="en"):
    """The report in the language the console asked for. 'both' sends English first, then Arabic."""
    if language == "ar":
        return body_ar(data)
    if language == "both":
        return body(data) + "\n" + "-" * 60 + "\n\n" + body_ar(data)
    return body(data)


def detail_rows(data):
    """The per-person detail behind the summary: one list of rows per sheet.

    The email body stays a summary a person can read on a phone; this is the part a manager or an
    auditor opens in Excel to sort and filter.
    """
    rows = [
        (
            "Summary",
            [
                ["FileGuard weekly report"],
                ["From", data["start"]],
                ["To", data["end"]],
                ["Files protected", data["protected_versions"]],
                ["Restores finished and checked", data["restored"]],
                ["Deletes approved", data["deleted_approved"]],
                ["Problems to look at", data["issues"]],
                ["Copies that could not be made", data["failed_copies"]],
                ["Restores that failed", data["failed_restores"]],
                ["Machines silent now", data["silent_machines"]],
                ["Veeam jobs", data["veeam_jobs"]],
                ["Veeam jobs failed", data["veeam_failed"]],
                ["Storage used (bytes)", data["storage_bytes"]],
                ["Files in storage", data["storage_files"]],
                ["File changes seen", data["observed"]],
                ["Access checks allowed", data["allowed"]],
                ["Machines enrolled", data["devices"]],
                ["Machines online now", data["online"]],
                [],
                [
                    "Access checks are permissions evaluated, not proof of a delete. "
                    "Recovery copies stay with the agent; the console keeps only their metadata."
                ],
            ],
        ),
        (
            "Share usage",
            [["Person", "Files", "Bytes"]]
            + [[row["owner"], row["files"], row["bytes"]] for row in data["top_owners"]],
        ),
        (
            "Delete activity",
            [["Person", "Files deleted", "Machine", "Last seen"]]
            + [
                [row["owner"], row["files"], row["device"], row["last_seen"]]
                for row in data["top_deletes"]
            ],
        ),
        (
            "Console actions",
            [["Account", "Actions", "Last seen"]]
            + [[row["actor"], row["actions"], row["last_seen"]] for row in data["it_activity"]],
        ),
    ]
    directory = data.get("directory") or {}
    if directory:
        rows.append(
            (
                "Directory events",
                [["Event", "What it was", "Count", "Alerted"]]
                + [
                    [slot["event_id"], slot["title"], slot["total"], slot["alerted"]]
                    for slot in directory.get("by_id") or []
                ],
            )
        )
        rows.append(
            (
                "Directory alerts",
                [["Account", "Event", "Target", "When", "Machine"]]
                + [
                    [
                        event["actor"],
                        event["event_id"],
                        event["target"],
                        event["ts"],
                        event["host"],
                    ]
                    for event in directory.get("recent") or []
                ],
            )
        )
        rows.append(
            (
                "Directory hygiene",
                [["Severity", "Finding", "Count", "Objects"]]
                + [
                    [item["severity"], item["title"], item["count"], ", ".join(item["items"])]
                    for item in directory.get("hygiene_items") or []
                ],
            )
        )
    return rows


def detail_xlsx(data):
    """The detail as one workbook, for the people who open it in Excel."""
    return xlsx.build(detail_rows(data))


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
    language = settings.get("language", "en") if hasattr(settings, "get") else settings["language"]
    subject = (
        f"تقرير FileGuard الأسبوعي، من {ar_date(start)} إلى {ar_date(end)}"
        if language == "ar"
        else f"[FileGuard] Weekly report {start} to {end}"
    )
    text = body_for(data, language)
    attachment = (f"fileguard-weekly-detail-{start}.xlsx", detail_xlsx(data))
    try:
        if sender is None:
            alerts.deliver(mail_settings, subject, text, attachments=[attachment])
        else:
            sender(mail_settings, subject, text)
    except Exception as exc:
        audit.log(actor, "report.failed", f"{start} to {end}", str(exc)[:200])
        raise refusals.Refusal(
            "report.send_failed", f"The report could not be sent: {exc}", detail=str(exc)
        ) from None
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
