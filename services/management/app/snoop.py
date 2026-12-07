"""One person, someone else's folder.

A finance account opening patient files is not a burst, and it is not outside working hours. It is
one folder at a time, in the middle of the day, and it looks exactly like work. That is why it is
worth a separate check: who is touching folders that are not their own.

FileGuard already knows where each person works. The folder someone works in most, over the last
month, is treated as theirs; everything else they touch is counted. An account that crosses into
another top-level folder enough times in an hour raises one alert, with both folders named, so the
person reading it can tell a doctor covering another clinic from an account rummaging.

It is an alert, not a block. Covering, handovers, IT work and shared folders all produce crossings,
which is why there is a threshold, a cooldown, and two allowlists - accounts and folders.
"""

import re

from flask import current_app

from . import alerts, audit, db, refusals, whatsapp

DEFAULT_WINDOW_MINUTES = 60
DEFAULT_THRESHOLD = 20
DEFAULT_COOLDOWN_MINUTES = 240
DEFAULT_LOOKBACK_DAYS = 30
MIN_HOME_EVENTS = 5
MIN_WINDOW, MAX_WINDOW = 5, 1440
MIN_THRESHOLD, MAX_THRESHOLD = 1, 5000
MIN_COOLDOWN, MAX_COOLDOWN = 15, 10080
MIN_LOOKBACK, MAX_LOOKBACK = 1, 365
MAX_ALLOW = 200


def _row():
    row = db.q("SELECT * FROM snoop_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO snoop_settings (id,enabled,window_minutes,threshold_files,cooldown_minutes,"
            "lookback_days,allow_accounts,allow_folders,updated_at,updated_by) "
            "VALUES (1,1,?,?,?,?,'','','','')",
            (DEFAULT_WINDOW_MINUTES, DEFAULT_THRESHOLD, DEFAULT_COOLDOWN_MINUTES, DEFAULT_LOOKBACK_DAYS),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM snoop_settings WHERE id=1", one=True)


def _split(value):
    return [item.strip() for item in re.split(r"[,;\n]+", value or "") if item.strip()]


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "window_minutes": int(row["window_minutes"]),
        "threshold_files": int(row["threshold_files"]),
        "cooldown_minutes": int(row["cooldown_minutes"]),
        "lookback_days": int(row["lookback_days"]),
        "allow_accounts": _split(row["allow_accounts"]),
        "allow_folders": _split(row["allow_folders"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the snooping settings as a JSON object.")
    enabled = payload.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false.")
    try:
        window = int(payload.get("window_minutes", DEFAULT_WINDOW_MINUTES))
        threshold = int(payload.get("threshold_files", DEFAULT_THRESHOLD))
        cooldown = int(payload.get("cooldown_minutes", DEFAULT_COOLDOWN_MINUTES))
        lookback = int(payload.get("lookback_days", DEFAULT_LOOKBACK_DAYS))
    except (TypeError, ValueError):
        raise ValueError("The window, the file count, the cooldown and the lookback must be numbers.") from None
    if not MIN_WINDOW <= window <= MAX_WINDOW:
        raise refusals.Refusal(
            "snoop.window_out_of_range",
            f"Pick a window between {MIN_WINDOW} and {MAX_WINDOW} minutes.",
            low=MIN_WINDOW, high=MAX_WINDOW,
        )
    if not MIN_THRESHOLD <= threshold <= MAX_THRESHOLD:
        raise refusals.Refusal(
            "snoop.threshold_out_of_range",
            f"Pick a file count between {MIN_THRESHOLD} and {MAX_THRESHOLD}.",
            low=MIN_THRESHOLD, high=MAX_THRESHOLD,
        )
    if not MIN_COOLDOWN <= cooldown <= MAX_COOLDOWN:
        raise refusals.Refusal(
            "snoop.cooldown_out_of_range",
            f"Pick a cooldown between {MIN_COOLDOWN} and {MAX_COOLDOWN} minutes.",
            low=MIN_COOLDOWN, high=MAX_COOLDOWN,
        )
    if not MIN_LOOKBACK <= lookback <= MAX_LOOKBACK:
        raise refusals.Refusal(
            "snoop.lookback_out_of_range",
            f"Pick a lookback between {MIN_LOOKBACK} and {MAX_LOOKBACK} days.",
            low=MIN_LOOKBACK, high=MAX_LOOKBACK,
        )
    accounts = payload.get("allow_accounts", "")
    folders = payload.get("allow_folders", "")
    if isinstance(accounts, list):
        accounts = "\n".join(str(item) for item in accounts)
    if isinstance(folders, list):
        folders = "\n".join(str(item) for item in folders)
    if len(_split(accounts)) > MAX_ALLOW or len(_split(folders)) > MAX_ALLOW:
        raise refusals.Refusal("snoop.too_many_entries", f"Keep each list to {MAX_ALLOW} entries.", limit=MAX_ALLOW)
    return {
        "enabled": 1 if enabled else 0,
        "window_minutes": window,
        "threshold_files": threshold,
        "cooldown_minutes": cooldown,
        "lookback_days": lookback,
        "allow_accounts": "\n".join(_split(accounts)),
        "allow_folders": "\n".join(_split(folders)),
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE snoop_settings SET enabled=?,window_minutes=?,threshold_files=?,cooldown_minutes=?,"
            "lookback_days=?,allow_accounts=?,allow_folders=?,updated_at=?,updated_by=? WHERE id=1",
            (
                values["enabled"], values["window_minutes"], values["threshold_files"],
                values["cooldown_minutes"], values["lookback_days"], values["allow_accounts"],
                values["allow_folders"], audit.now(), actor,
            ),
        )
        audit.log(
            actor, "snoop.settings.save", "cross-folder access",
            ("on" if values["enabled"] else "off")
            + f", {values['threshold_files']} files in {values['window_minutes']}m",
        )
    return current()


def folder_of(path):
    """The top-level folder a file lives in: \\\\SERVER\\Share\\Finance\\2026\\a.xlsx -> Finance."""
    text = str(path or "").strip()
    if text.startswith("\\\\"):
        text = text[2:]
    parts = [part for part in re.split(r"[\\/]+", text) if part]
    return parts[1] if len(parts) > 2 else ""


def home_folders(lookback_days=DEFAULT_LOOKBACK_DAYS, before=None):
    """Where each account actually works: the top-level folder it touches most in the lookback.

    `before` keeps the current window out of the calculation, so the incident being looked for cannot
    become the place the person works. Their own folder is what they did before it started.
    """
    start = audit.since(lookback_days * 86400)
    cutoff = before or "9999-12-31T00:00:00Z"
    rows = db.q(
        "SELECT win_user,file FROM file_events WHERE ts>=? AND ts<? AND win_user IS NOT NULL "
        "AND win_user<>'' AND result IN ('allowed','observed')",
        (start, cutoff),
    )
    counts = {}
    for row in rows:
        folder = folder_of(row["file"])
        if not folder:
            continue
        key = (row["win_user"], folder)
        counts[key] = counts.get(key, 0) + 1
    home = {}
    for (account, folder), count in counts.items():
        if count < MIN_HOME_EVENTS:
            continue
        best = home.get(account)
        if best is None or count > best[1]:
            home[account] = (folder, count)
    return {account: folder for account, (folder, _) in home.items()}


def _allowed(settings, account, folder):
    lower = {item.strip().lower() for item in settings["allow_accounts"]}
    folders = {item.strip().lower() for item in settings["allow_folders"]}
    return account.strip().lower() in lower or folder.strip().lower() in folders


def _last_alert(account, folder):
    return db.q(
        "SELECT alerted_at FROM snoop_state WHERE account=? AND folder=? ORDER BY alerted_at DESC LIMIT 1",
        (account, folder),
        one=True,
    )


def check_once(sender=None, now=None):
    """One pass over the recent window. Called from the management worker loop."""
    settings = current()
    if not settings["enabled"]:
        return {"detected": 0, "skipped": "cross-folder watching is off"}
    window_cutoff = audit.since(settings["window_minutes"] * 60)
    cooldown_cutoff = audit.since(settings["cooldown_minutes"] * 60)
    home = home_folders(settings["lookback_days"], before=window_cutoff)
    if not home:
        return {"detected": 0, "skipped": "not enough history yet to know where anyone works"}

    rows = db.q(
        "SELECT device,win_user,file,ts FROM file_events WHERE ts>=? AND win_user IS NOT NULL "
        "AND win_user<>'' AND result IN ('allowed','observed')",
        (window_cutoff,),
    )
    buckets = {}
    for row in rows:
        account = row["win_user"]
        own = home.get(account)
        if not own:
            continue  # no home folder yet: nothing to compare against, so no guessing
        folder = folder_of(row["file"])
        if not folder or folder.lower() == own.lower():
            continue
        if _allowed(settings, account, folder):
            continue
        bucket = buckets.setdefault(
            (account, folder),
            {"files": set(), "devices": set(), "first": row["ts"], "last": row["ts"], "own": own},
        )
        bucket["files"].add(row["file"])
        bucket["devices"].add(row["device"] or "")
        bucket["last"] = max(bucket["last"], row["ts"])

    mail_settings = alerts.current()
    can_mail = bool(
        mail_settings["enabled"] and mail_settings["smtp_host"] and mail_settings["recipients"]
    )
    send = sender or alerts.deliver
    detected = mailed = 0
    for (account, folder), bucket in sorted(buckets.items()):
        files = len(bucket["files"])
        if files < settings["threshold_files"]:
            continue
        state = _last_alert(account, folder)
        if state and state["alerted_at"] >= cooldown_cutoff:
            continue
        devices = sorted(name for name in bucket["devices"] if name)
        detail = (
            f"{account} touched {files} file(s) in {folder} while their own folder is {bucket['own']}"
            + (f" (from {', '.join(devices[:3])})" if devices else "")
        )
        notified = "console only"
        if can_mail:
            try:
                send(
                    mail_settings,
                    f"[FileGuard] {account} worked in {folder}, not {bucket['own']}",
                    _body(settings, account, folder, bucket, files, devices),
                )
                notified = "console and email"
                mailed += 1
            except Exception as exc:  # a mail problem must not lose the alert
                notified = f"email failed: {str(exc)[:120]}"
                audit.log("alerting", "alert.failed", account, str(exc)[:200])
        wa_settings = whatsapp.current()
        if wa_settings["enabled"] and wa_settings["notify_signals"]:
            notified += whatsapp.note(
                whatsapp.deliver(
                    wa_settings,
                    f"{account} worked in {folder}, not {bucket['own']}",
                    detail,
                    device=(devices[0] if devices else ""),
                    link=current_app.config.get("PUBLIC_CONSOLE_URL", ""),
                )
            )
        with db.transaction():
            db.q(
                "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) "
                "VALUES (?,?,?,?,?,?,?)",
                (audit.now(), "snooping", devices[0] if devices else "", detail, files, files, notified),
            )
            db.q(
                "INSERT INTO snoop_state (account,folder,alerted_at,files,detail) VALUES (?,?,?,?,?)",
                (account, folder, audit.now(), files, detail[:300]),
            )
            audit.log("alerting", "snoop.detected", account, detail + f" ({notified})")
        detected += 1
    return {"detected": detected, "mailed": mailed}


def _body(settings, account, folder, bucket, files, devices):
    console = current_app.config.get("PUBLIC_CONSOLE_URL", "")
    lines = [
        f"{account} is working in a folder that is not their own.",
        "",
        f"  Their folder: {bucket['own']}",
        f"  This folder: {folder}",
        f"  Files touched: {files} in the last {settings['window_minutes']} minute(s)",
        f"  First seen: {bucket['first']}",
        f"  Last seen: {bucket['last']}",
    ]
    if devices:
        lines.append(f"  Machines: {', '.join(devices)}")
    lines += [
        "",
        "What this is: FileGuard evaluates permissions and sees the access, so this is a count of",
        "folders touched, not proof of what was read or copied. Covering another clinic, a handover,",
        "IT work and shared folders all look like this. The alert names both folders so the answer",
        "takes one look.",
        "",
        f"Console: {console}",
    ]
    return "\n".join(lines) + "\n"


def recent(limit=10):
    rows = db.q(
        "SELECT account,folder,alerted_at,files,detail FROM snoop_state ORDER BY alerted_at DESC LIMIT ?",
        (min(int(limit), 100),),
    )
    return [dict(row) for row in rows]
