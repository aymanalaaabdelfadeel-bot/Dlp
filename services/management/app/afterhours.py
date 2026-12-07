"""Access outside working hours, said out loud.

A ransomware burst is loud. A finance account opening two hundred patient files at 3 AM is quiet, and
it is exactly what the files look like on the way out. This watches the event stream the agents
already send, in the hospital's own time zone, and says when an account works while the hospital is
closed.

Night staff do not work the hospital's hours, they work their own. A per-account override gives an
account its real shift (and, if it differs, its own weekend), so a nurse on 19:00-07:00 is judged
against 19:00-07:00 and activity outside that shift still alerts. Accounts without an override use
the hospital-wide hours; the allowlists stay for the cases that should never alert at all.

It is an alert, not a block. Night shifts, month-end close, backups and IT maintenance all produce
after-hours access, which is why there is a minimum file count, a per-account cooldown, the
overrides, and two allowlists - accounts and machines - before anything is mailed.

The alert travels the same two channels a burst does: console and email, plus WhatsApp when that is
switched on.
"""

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import current_app

from . import alerts, audit, db, refusals, whatsapp

DEFAULT_TIMEZONE = "Africa/Cairo"
# Python weekday(): Monday is 0. The Egyptian weekend is Friday and Saturday.
DEFAULT_WEEKEND = (4, 5)
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MIN_FILES, MAX_FILES = 1, 5000
MIN_COOLDOWN, MAX_COOLDOWN = 15, 10080
DEFAULT_GRACE, MAX_GRACE = 15, 180
WINDOW_MINUTES = 15
MAX_ALLOW = 200


def _row():
    row = db.q("SELECT * FROM afterhours_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO afterhours_settings (id,enabled,work_start_hour,work_end_hour,weekend_days,"
            "weekend_all_day,timezone,min_files,cooldown_minutes,allow_accounts,allow_machines,"
            "updated_at,updated_by) VALUES (1,1,8,19,?,1,?,5,120,'','','','')",
            (",".join(str(day) for day in DEFAULT_WEEKEND), DEFAULT_TIMEZONE),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM afterhours_settings WHERE id=1", one=True)


def _split(value):
    return [item.strip() for item in re.split(r"[,;\n]+", value or "") if item.strip()]


def _days(value):
    days = []
    for item in (value or "").split(","):
        item = item.strip()
        if item.isdigit() and 0 <= int(item) <= 6 and int(item) not in days:
            days.append(int(item))
    return sorted(days)


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "work_start_hour": int(row["work_start_hour"]),
        "work_end_hour": int(row["work_end_hour"]),
        "weekend_days": _days(row["weekend_days"]),
        "weekend_all_day": bool(row["weekend_all_day"]),
        "timezone": row["timezone"],
        "min_files": int(row["min_files"]),
        "cooldown_minutes": int(row["cooldown_minutes"]),
        "attendance_grace_minutes": int(row["attendance_grace_minutes"] or 0),
        "allow_accounts": _split(row["allow_accounts"]),
        "allow_machines": _split(row["allow_machines"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "day_names": list(DAY_NAMES),
        "window_minutes": WINDOW_MINUTES,
        "overrides": overrides(),
    }


def overrides():
    """The accounts whose shift is not the hospital's."""
    return [
        {
            "account": row["account"],
            "work_start_hour": int(row["work_start_hour"]),
            "work_end_hour": int(row["work_end_hour"]),
            "weekend_days": _days(row["weekend_days"]),
            "note": row["note"],
        }
        for row in db.q("SELECT * FROM afterhours_overrides ORDER BY account")
    ]


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the after-hours settings as a JSON object.")
    if "enabled" in payload and not isinstance(payload["enabled"], bool):
        raise ValueError("enabled must be true or false.")
    if "weekend_all_day" in payload and not isinstance(payload["weekend_all_day"], bool):
        raise ValueError("weekend_all_day must be true or false.")
    try:
        start = int(payload.get("work_start_hour", 8))
        end = int(payload.get("work_end_hour", 19))
        minimum = int(payload.get("min_files", 5))
        cooldown = int(payload.get("cooldown_minutes", 120))
        grace = int(payload.get("attendance_grace_minutes", DEFAULT_GRACE))
    except (TypeError, ValueError):
        raise ValueError("The hours, file count and cooldown must be whole numbers.") from None
    if not 0 <= start <= 23 or not 0 <= end <= 23:
        raise ValueError("The working hours must be between 0 and 23.")
    if start == end:
        raise ValueError("The working day needs a start hour and an end hour that differ.")
    if not MIN_FILES <= minimum <= MAX_FILES:
        raise refusals.Refusal(
            "afterhours.threshold_out_of_range", f"Alert on {MIN_FILES}-{MAX_FILES} files.",
            low=MIN_FILES, high=MAX_FILES,
        )
    if not MIN_COOLDOWN <= cooldown <= MAX_COOLDOWN:
        raise refusals.Refusal(
            "afterhours.cooldown_out_of_range",
            f"Repeat at most every {MIN_COOLDOWN}-{MAX_COOLDOWN} minutes.",
            low=MIN_COOLDOWN, high=MAX_COOLDOWN,
        )
    if not 0 <= grace <= MAX_GRACE:
        raise refusals.Refusal(
            "afterhours.grace_out_of_range",
            f"The attendance grace period is 0-{MAX_GRACE} minutes.",
            high=MAX_GRACE,
        )
    timezone_name = str(payload.get("timezone", DEFAULT_TIMEZONE)).strip()[:64]
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(
            "Use a time zone name like Africa/Cairo or Europe/London, not an abbreviation."
        ) from None
    weekend = payload.get("weekend_days", list(DEFAULT_WEEKEND))
    if not isinstance(weekend, list) or any(not isinstance(day, int) or not 0 <= day <= 6 for day in weekend):
        raise ValueError("Send the weekend days as weekday numbers, Monday = 0.")
    cleaned_overrides = _clean_overrides(payload.get("overrides"))
    accounts = [str(item).strip()[:160] for item in payload.get("allow_accounts") or []][:MAX_ALLOW]
    machines = [str(item).strip()[:63] for item in payload.get("allow_machines") or []][:MAX_ALLOW]
    return {
        "enabled": 1 if payload.get("enabled") else 0,
        "work_start_hour": start,
        "work_end_hour": end,
        "weekend_days": ",".join(str(day) for day in sorted(set(weekend))),
        "weekend_all_day": 1 if payload.get("weekend_all_day", True) else 0,
        "timezone": timezone_name,
        "min_files": minimum,
        "cooldown_minutes": cooldown,
        "attendance_grace_minutes": grace,
        "allow_accounts": ",".join(item for item in accounts if item),
        "allow_machines": ",".join(item for item in machines if item),
        "overrides": cleaned_overrides,
    }


def _clean_overrides(values):
    """One shift per account. An override replaces the hospital hours, it does not add to them."""
    if values is None:
        return None
    if not isinstance(values, list):
        raise ValueError("Send the per-account shifts as a list.")
    if len(values) > 200:
        raise ValueError("Keep at most 200 per-account shifts.")
    cleaned = []
    seen = set()
    for raw in values:
        if not isinstance(raw, dict):
            raise ValueError("Each per-account shift is an object with an account and its hours.")
        account = str(raw.get("account", "")).strip()[:160]
        if not account:
            raise ValueError("Every per-account shift needs an account name.")
        if account.lower() in seen:
            raise refusals.Refusal("afterhours.duplicate_shift", f"'{account}' has two shifts; keep one.", account=account)
        seen.add(account.lower())
        try:
            start = int(raw.get("work_start_hour", 19))
            end = int(raw.get("work_end_hour", 7))
        except (TypeError, ValueError):
            raise refusals.Refusal("afterhours.shift_not_whole", f"The shift for {account} needs whole hours.", account=account) from None
        if not 0 <= start <= 23 or not 0 <= end <= 23:
            raise refusals.Refusal(
                "afterhours.shift_out_of_range", f"The shift for {account} must use hours 0-23.", account=account
            )
        if start == end:
            raise refusals.Refusal(
                "afterhours.shift_same_ends",
                f"The shift for {account} needs a start and an end that differ.",
                account=account,
            )
        days = raw.get("weekend_days")
        if days is None:
            days = list(DEFAULT_WEEKEND)
        if not isinstance(days, list) or any(
            not isinstance(day, int) or not 0 <= day <= 6 for day in days
        ):
            raise refusals.Refusal(
                "afterhours.weekend_days_invalid",
                f"Send the weekend days for {account} as weekday numbers, Monday = 0.",
                account=account,
            )
        cleaned.append(
            {
                "account": account,
                "work_start_hour": start,
                "work_end_hour": end,
                "weekend_days": sorted(set(days)),
                "note": str(raw.get("note", ""))[:120],
            }
        )
    return cleaned


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE afterhours_settings SET enabled=?,work_start_hour=?,work_end_hour=?,weekend_days=?,"
            "weekend_all_day=?,timezone=?,min_files=?,cooldown_minutes=?,allow_accounts=?,"
            "allow_machines=?,attendance_grace_minutes=?,updated_at=?,updated_by=? WHERE id=1",
            (
                values["enabled"], values["work_start_hour"], values["work_end_hour"],
                values["weekend_days"], values["weekend_all_day"], values["timezone"],
                values["min_files"], values["cooldown_minutes"], values["allow_accounts"],
                values["allow_machines"], values["attendance_grace_minutes"], audit.now(), actor,
            ),
        )
        if values["overrides"] is not None:
            db.q("DELETE FROM afterhours_overrides")
            for override in values["overrides"]:
                db.q(
                    "INSERT INTO afterhours_overrides (account,work_start_hour,work_end_hour,"
                    "weekend_days,note,updated_at,updated_by) VALUES (?,?,?,?,?,?,?)",
                    (
                        override["account"], override["work_start_hour"], override["work_end_hour"],
                        ",".join(str(day) for day in override["weekend_days"]), override["note"],
                        audit.now(), actor,
                    ),
                )
        audit.log(
            actor, "afterhours.settings.save", "after-hours access",
            ("on" if values["enabled"] else "off")
            + f", work {values['work_start_hour']:02d}-{values['work_end_hour']:02d} "
            + values["timezone"]
            + f", {values['min_files']} file(s)"
            + f", {values['attendance_grace_minutes']} min grace on clocked hours"
            + (f", {len(values['overrides'])} shift override(s)" if values["overrides"] else ""),
        )
    return current()


def _zone(name):
    try:
        return ZoneInfo(name or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


def local_moment(settings, stamp):
    """A stored UTC timestamp as the hospital's wall clock. None when it cannot be read."""
    try:
        parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(_zone(settings["timezone"]))


def shift_for(settings, account):
    """The hours that apply to one account: its own shift when it has one, else the hospital's."""
    lowered = (account or "").lower()
    for override in settings.get("overrides") or []:
        if override["account"].lower() == lowered:
            return {
                "work_start_hour": override["work_start_hour"],
                "work_end_hour": override["work_end_hour"],
                "weekend_days": override["weekend_days"],
                "weekend_all_day": settings["weekend_all_day"],
                "timezone": settings["timezone"],
            }
    return settings


def attendance_window(account, moment, cache=None):
    """The window the fingerprint system recorded for this person that day, if it recorded one.

    This is the better truth than any shift table: the person clocked in and clocked out. An account
    with no punches that day returns None, and the configured hours decide, exactly as before.
    """
    from . import attendance

    key = (account or "", moment.date().isoformat())
    if cache is not None and key in cache:
        return cache[key]
    found = []
    try:
        state = attendance.current()
        if state["enabled"]:
            # A night shift starts yesterday and ends today, so the day is read with a wide band.
            window = attendance.windows(account, moment.date().isoformat(), band_hours=12)
            if window["in"] and window["out"]:
                found.append(window)
    except Exception:  # an attendance problem must never change the after-hours answer
        found = []
    if cache is not None:
        cache[key] = found
    return found


def outside_working_hours(settings, stamp, account=None, cache=None):
    """(is_outside, reason) for one timestamp, in the configured time zone and that account's shift."""
    if account:
        settings = shift_for(settings, account)
    moment = local_moment(settings, stamp)
    if moment is None:
        return False, ""
    windows = attendance_window(account, moment, cache) if account else []
    grace = timedelta(minutes=int(settings.get("attendance_grace_minutes") or 0))
    for window in windows:
        try:
            start_at = datetime.fromisoformat(window["in"].replace("Z", "+00:00")).astimezone(moment.tzinfo)
            end_at = datetime.fromisoformat(window["out"].replace("Z", "+00:00")).astimezone(moment.tzinfo)
        except (TypeError, ValueError, KeyError):
            continue
        if (start_at - grace) <= moment <= (end_at + grace):
            return False, ""
    if windows:
        return True, "outside their clocked hours"
    if moment.weekday() in settings["weekend_days"]:
        return (settings["weekend_all_day"], "weekend" if settings["weekend_all_day"] else "")
    hour = moment.hour
    start, end = settings["work_start_hour"], settings["work_end_hour"]
    if start < end:
        working = start <= hour < end
    else:  # the working day crosses midnight, so working hours are end..start
        working = hour >= start or hour < end
    return (not working), "" if working else "outside working hours"


def _allowed(settings, account, device):
    lowered = (account or "").lower()
    for entry in settings["allow_accounts"]:
        if lowered == entry.lower():
            return True
    for entry in settings["allow_machines"]:
        if (device or "").lower() == entry.lower():
            return True
    return False


def _state(device, account):
    return db.q(
        "SELECT * FROM afterhours_state WHERE device=? AND account=?", (device, account), one=True
    )


def _remember(device, account, files, detail):
    stamp = audit.now()
    if _state(device, account):
        db.q(
            "UPDATE afterhours_state SET alerted_at=?,files=?,detail=? WHERE device=? AND account=?",
            (stamp, files, detail[:300], device, account),
        )
    else:
        db.q(
            "INSERT INTO afterhours_state (device,account,alerted_at,files,detail) VALUES (?,?,?,?,?)",
            (device, account, stamp, files, detail[:300]),
        )


def check_once(sender=None, transport=None):
    """One pass over the last 15 minutes of events. Called from the management worker loop."""
    settings = current()
    if not settings["enabled"]:
        return {"detected": 0, "mailed": 0, "skipped": "after-hours watching is off"}
    cutoff = audit.since(WINDOW_MINUTES * 60)
    cooldown_cutoff = audit.since(settings["cooldown_minutes"] * 60)
    rows = db.q(
        "SELECT device,win_user,file,ts FROM file_events WHERE ts>=? "
        "AND result IN ('allowed','observed') AND win_user IS NOT NULL AND win_user<>''",
        (cutoff,),
    )
    buckets = {}
    windows_seen = {}
    for row in rows:
        device, account = row["device"], row["win_user"]
        if not device or _allowed(settings, account, device):
            continue
        outside, why = outside_working_hours(settings, row["ts"], account, windows_seen)
        if not outside:
            continue
        bucket = buckets.setdefault(
            (device, account), {"files": set(), "first": row["ts"], "last": row["ts"], "why": why,
                                "folder": _folder(row["file"])}
        )
        bucket["files"].add(row["file"])
        bucket["last"] = max(bucket["last"], row["ts"])
        if why == "weekend":
            bucket["why"] = "weekend"

    mail_settings = alerts.current()
    can_mail = bool(
        mail_settings["enabled"] and mail_settings["smtp_host"] and mail_settings["recipients"]
    )
    send = sender or alerts.deliver
    detected = mailed = 0
    for (device, account), bucket in sorted(buckets.items()):
        files = len(bucket["files"])
        if files < settings["min_files"]:
            continue
        state = _state(device, account)
        if state and state["alerted_at"] >= cooldown_cutoff:
            continue  # this account was already reported and the cooldown has not passed
        reason = "on a weekend" if bucket["why"] == "weekend" else "outside working hours"
        detail = (
            f"{files} file(s) touched {reason} by {account}"
            + (f" under {bucket['folder']}" if bucket["folder"] else "")
        )
        notified = "console only"
        if can_mail:
            try:
                send(
                    mail_settings,
                    f"[FileGuard] {account} worked {reason} on {device}",
                    _body(settings, device, account, files, bucket, reason),
                )
                notified = "console and email"
                mailed += 1
            except Exception as exc:  # a mail problem must not lose the alert
                notified = f"email failed: {str(exc)[:120]}"
                audit.log("alerting", "alert.failed", device, str(exc)[:200])
        wa_settings = whatsapp.current()
        if wa_settings["enabled"] and wa_settings["notify_signals"]:
            notified += whatsapp.note(
                whatsapp.deliver(
                    wa_settings,
                    f"{account} worked {reason} on {device}",
                    detail,
                    device=device,
                    link=current_app.config.get("PUBLIC_CONSOLE_URL", ""),
                )
            )
        with db.transaction():
            db.q(
                "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) "
                "VALUES (?,?,?,?,?,?,?)",
                (audit.now(), "afterhours", device, detail, files, files, notified),
            )
            audit.log("alerting", "afterhours.detected", device, detail + f" ({notified})")
        _remember(device, account, files, detail)
        detected += 1
    return {"detected": detected, "mailed": mailed}


def _folder(path):
    text = str(path or "")
    return text.rsplit("\\", 1)[0] if "\\" in text else text.rsplit("/", 1)[0]


def _body(settings, device, account, files, bucket, reason):
    console = current_app.config.get("PUBLIC_CONSOLE_URL", "")
    shift = shift_for(settings, account)
    first = local_moment(settings, bucket["first"])
    last = local_moment(settings, bucket["last"])
    window = ""
    if first and last:
        window = f"  From: {first:%a %d %b %H:%M} to {last:%H:%M} ({settings['timezone']})"
    return "\n".join(
        [
            f"{account} touched {files} file(s) on {device} {reason}.",
            "",
            f"  Account: {account}",
            f"  Server: {device}",
            f"  Files: {files}",
            window,
            f"  Folder: {bucket['folder'] or '-'}",
            "",
            f"Working hours for this account are "
            f"{shift['work_start_hour']:02d}:00-{shift['work_end_hour']:02d}:00 "
            f"({settings['timezone']}), and the weekend is "
            + ", ".join(DAY_NAMES[day] for day in shift["weekend_days"]),
            "",
            "Night shifts, month-end close, backups and IT maintenance all look like this, which is",
            "why the message names the account and the folder rather than deciding for you. If the",
            "account had no reason to be there, treat it as a lead and check what else it touched.",
            f"Console: {console}",
        ]
    ) + "\n"


def recent(limit=10):
    return [
        dict(row)
        for row in db.q(
            "SELECT * FROM security_alerts WHERE kind='afterhours' ORDER BY id DESC LIMIT ?", (limit,)
        )
    ]
