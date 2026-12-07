"""Sensitive file names: what a hospital cannot afford to lose quietly.

FileGuard does not read file contents, and this does not change that. It reads names. A folder of
files called patient-, salary-, passport- or diagnosis- is the part of a hospital that matters, and
the pattern is already in the event stream the agents send.

The alert is about volume and shape, not one file: ten sensitive files read by one account on one
server inside ten minutes is a person doing their job or a person taking the lot, and only the
account and the folder tell you which. Names can be a custom list, and a name that starts with
`re:` is treated as a regular expression for the hospitals that number their records.
"""

import re

from flask import current_app

from . import alerts, audit, db, refusals, whatsapp

DEFAULT_PATTERNS = [
    "patient", "patients", "salary", "salaries", "payroll", "passport",
    "national-id", "nationalid", "insurance", "diagnosis", "discharge",
    "lab-result", "labresult", "medical-report", "hr-", "confidential",
]
MIN_FILES, MAX_FILES = 1, 10000
MIN_WINDOW, MAX_WINDOW = 1, 1440
MIN_COOLDOWN, MAX_COOLDOWN = 15, 10080
MAX_PATTERNS = 60
MAX_ALLOW = 200


def _row():
    row = db.q("SELECT * FROM sensitive_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO sensitive_settings (id,enabled,patterns,min_files,window_minutes,"
            "cooldown_minutes,allow_accounts,updated_at,updated_by) VALUES (1,1,?,10,10,60,'','','')",
            (",".join(DEFAULT_PATTERNS),),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM sensitive_settings WHERE id=1", one=True)


def _split(value):
    return [item.strip() for item in re.split(r"[,;\n]+", value or "") if item.strip()]


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "patterns": _split(row["patterns"]),
        "min_files": int(row["min_files"]),
        "window_minutes": int(row["window_minutes"]),
        "cooldown_minutes": int(row["cooldown_minutes"]),
        "allow_accounts": _split(row["allow_accounts"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "default_patterns": list(DEFAULT_PATTERNS),
    }


def enabled():
    return current()["enabled"]


def _clean_patterns(values):
    if values is None:
        return None
    if not isinstance(values, list):
        raise ValueError("Send the patterns as a list.")
    if len(values) > MAX_PATTERNS:
        raise refusals.Refusal("sensitive.too_many_patterns", f"Keep at most {MAX_PATTERNS} patterns.", limit=MAX_PATTERNS)
    cleaned = []
    for raw in values:
        if not isinstance(raw, str):
            raise ValueError("Each pattern must be text.")
        value = raw.strip()
        if not value:
            continue
        if len(value) > 80:
            raise ValueError("Keep each pattern under 80 characters.")
        if value.lower().startswith("re:"):
            expression = value[3:]
            try:
                re.compile(expression)
            except re.error as exc:
                raise refusals.Refusal(
                    "sensitive.pattern_invalid",
                    f"'{value}' is not a valid regular expression: {exc}",
                    pattern=value, detail=str(exc),
                ) from None
        elif any(char in value for char in "\\/:"):
            raise ValueError("Match a file name, not a path: drop the slashes and the colon.")
        if value not in cleaned:
            cleaned.append(value)
    return cleaned


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the sensitive-file settings as a JSON object.")
    if "enabled" in payload and not isinstance(payload["enabled"], bool):
        raise ValueError("enabled must be true or false.")
    try:
        minimum = int(payload.get("min_files", 10))
        window = int(payload.get("window_minutes", 10))
        cooldown = int(payload.get("cooldown_minutes", 60))
    except (TypeError, ValueError):
        raise ValueError("The file count, window and cooldown must be whole numbers.") from None
    if not MIN_FILES <= minimum <= MAX_FILES:
        raise refusals.Refusal(
            "sensitive.threshold_out_of_range", f"Report after {MIN_FILES}-{MAX_FILES} files.",
            low=MIN_FILES, high=MAX_FILES,
        )
    if not MIN_WINDOW <= window <= MAX_WINDOW:
        raise refusals.Refusal(
            "sensitive.window_out_of_range",
            f"The counting window is {MIN_WINDOW}-{MAX_WINDOW} minutes.",
            low=MIN_WINDOW, high=MAX_WINDOW,
        )
    if not MIN_COOLDOWN <= cooldown <= MAX_COOLDOWN:
        raise refusals.Refusal(
            "sensitive.cooldown_out_of_range",
            f"Repeat at most every {MIN_COOLDOWN}-{MAX_COOLDOWN} minutes.",
            low=MIN_COOLDOWN, high=MAX_COOLDOWN,
        )
    patterns = _clean_patterns(payload.get("patterns"))
    accounts = [str(item).strip()[:160] for item in payload.get("allow_accounts") or []][:MAX_ALLOW]
    return {
        "enabled": 1 if payload.get("enabled") else 0,
        "patterns": ",".join(patterns if patterns is not None else current()["patterns"]),
        "min_files": minimum,
        "window_minutes": window,
        "cooldown_minutes": cooldown,
        "allow_accounts": ",".join(item for item in accounts if item),
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE sensitive_settings SET enabled=?,patterns=?,min_files=?,window_minutes=?,"
            "cooldown_minutes=?,allow_accounts=?,updated_at=?,updated_by=? WHERE id=1",
            (
                values["enabled"], values["patterns"], values["min_files"],
                values["window_minutes"], values["cooldown_minutes"], values["allow_accounts"],
                audit.now(), actor,
            ),
        )
        audit.log(
            actor, "sensitive.settings.save", "sensitive files",
            ("on" if values["enabled"] else "off")
            + f", {len(values['patterns'].split(',')) if values['patterns'] else 0} pattern(s)"
            + f", {values['min_files']} file(s) in {values['window_minutes']} min",
        )
    return current()


def _compiled(settings):
    plain, expressions = [], []
    for entry in settings["patterns"]:
        if entry.lower().startswith("re:"):
            try:
                expressions.append((entry, re.compile(entry[3:], re.IGNORECASE)))
            except re.error:  # stored before a stricter check; ignore rather than break ingestion
                continue
        else:
            plain.append(entry.lower())
    return plain, expressions


def matches(name, settings, compiled=None):
    """Which pattern a file name matches, or None. Only the file name is read, never the path."""
    lowered = str(name or "").lower()
    if not lowered:
        return None
    plain, expressions = compiled or _compiled(settings)
    for entry in plain:
        if entry in lowered:
            return entry
    for entry, expression in expressions:
        if expression.search(lowered):
            return entry
    return None


def _file_name(path):
    text = str(path or "")
    return text.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]


def _allowed(settings, account):
    lowered = (account or "").lower()
    return any(entry.lower() == lowered for entry in settings["allow_accounts"])


def inspect_events(device, events):
    """Count sensitive names touched by one account, and report the volume once it is a pattern."""
    settings = current()
    if not settings["enabled"] or not settings["patterns"]:
        return
    compiled = _compiled(settings)
    touched = set()
    for event in events:
        account = event.get("user") or ""
        if _allowed(settings, account):
            continue
        hit = matches(_file_name(event.get("path")), settings, compiled)
        if not hit:
            continue
        db.q(
            "INSERT INTO sensitive_hits (ts,device,account,file,action,pattern) VALUES (?,?,?,?,?,?)",
            (event["ts"], device, account, str(event.get("path") or "")[:400],
             str(event.get("action") or "")[:40], hit[:80]),
        )
        touched.add(account)
    for account in touched:
        _maybe_report(settings, device, account)


def _maybe_report(settings, device, account):
    cutoff = audit.since(settings["window_minutes"] * 60)
    # Distinct files, not event rows: one file saved fifty times is one sensitive file, and counting
    # rows let a single document trip the threshold.
    rows = db.q(
        "SELECT pattern,COUNT(DISTINCT file) AS files FROM sensitive_hits WHERE device=? AND account=? AND ts>=? "
        "GROUP BY pattern ORDER BY files DESC",
        (device, account, cutoff),
    )
    total = int(db.q(
        "SELECT COUNT(DISTINCT file) AS files FROM sensitive_hits WHERE device=? AND account=? AND ts>=?",
        (device, account, cutoff), one=True)["files"])
    if total < settings["min_files"]:
        return
    cooldown_cutoff = audit.since(settings["cooldown_minutes"] * 60)
    state = db.q(
        "SELECT * FROM sensitive_state WHERE device=? AND account=?", (device, account), one=True
    )
    if state and state["alerted_at"] >= cooldown_cutoff:
        return
    names = ", ".join(f"{row['pattern']} ({row['files']})" for row in rows[:4])
    detail = (
        f"{total} sensitive file(s) touched by {account} on {device} in "
        f"{settings['window_minutes']} minutes: {names}"
    )
    _alert(settings, device, account, detail, total)
    with db.transaction():
        if state:
            db.q(
                "UPDATE sensitive_state SET alerted_at=?,detail=? WHERE id=?",
                (audit.now(), detail[:300], state["id"]),
            )
        else:
            db.q(
                "INSERT INTO sensitive_state (device,account,alerted_at,detail) VALUES (?,?,?,?)",
                (device, account, audit.now(), detail[:300]),
            )


def _alert(settings, device, account, detail, files):
    mail_settings = alerts.current()
    can_mail = bool(
        mail_settings["enabled"] and mail_settings["smtp_host"] and mail_settings["recipients"]
    )
    notified = "console only"
    if can_mail:
        try:
            alerts.deliver(
                mail_settings,
                f"[FileGuard] {account} touched {files} sensitive files on {device}",
                _body(device, account, detail),
            )
            notified = "console and email"
        except Exception as exc:  # a mail problem must not lose the alert
            notified = f"email failed: {str(exc)[:120]}"
            audit.log("alerting", "alert.failed", device, str(exc)[:200])
    wa_settings = whatsapp.current()
    if wa_settings["enabled"] and wa_settings["notify_signals"]:
        notified += whatsapp.note(
            whatsapp.deliver(
                wa_settings,
                f"{account} touched {files} sensitive files",
                detail,
                device=device,
                link=current_app.config.get("PUBLIC_CONSOLE_URL", ""),
            )
        )
    with db.transaction():
        db.q(
            "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) "
            "VALUES (?,?,?,?,?,?,?)",
            (audit.now(), "sensitive_access", device, detail, files, files, notified),
        )
        audit.log("alerting", "sensitive.detected", device, detail + f" ({notified})")


def _body(device, account, detail):
    console = current_app.config.get("PUBLIC_CONSOLE_URL", "")
    return "\n".join(
        [
            f"{detail}.",
            "",
            f"  Account: {account}",
            f"  Server: {device}",
            "",
            "This is about file names, not contents: FileGuard does not read what is inside a file.",
            "One account reading ten patient files in ten minutes can be a ward round or a copy",
            "being taken. The event list shows the folders and the actions; if the account had no",
            "reason to be in those folders, treat it as a lead.",
            f"Console: {console}",
        ]
    ) + "\n"


def recent(limit=10):
    return [
        dict(row)
        for row in db.q(
            "SELECT * FROM security_alerts WHERE kind='sensitive_access' ORDER BY id DESC LIMIT ?",
            (limit,),
        )
    ]


def top_patterns(limit=10):
    return [
        dict(row)
        for row in db.q(
            "SELECT pattern,COUNT(*) AS files FROM sensitive_hits WHERE ts>=? GROUP BY pattern "
            "ORDER BY files DESC LIMIT ?",
            (audit.since(7 * 86400), limit),
        )
    ]
