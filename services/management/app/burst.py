"""Ransomware-pattern burst detection over the event stream the console already receives.

An encryption run has a shape: one machine touches hundreds of files in a minute, rewriting each
one and removing the original. FileGuard does not read file contents, so it cannot recognise an
encrypted byte pattern - but it does not need to. The rate of destructive activity on one machine
is the signal, and it is already in the database.

When a machine crosses the threshold inside the window, the console records an alert, mails the
same recipients the offline alerts go to, and writes `burst.detected` to the audit trail. One
message per machine per cooldown, so a machine that keeps churning does not flood a mailbox.

The scan rides the management worker loop. It reads two aggregate queries per pass and never
touches the watcher's hot path.
"""

from flask import current_app

from . import alerts, audit, db, refusals, response, signals, whatsapp

DEFAULT_WINDOW_SECONDS = 60
DEFAULT_THRESHOLD_FILES = 300
DEFAULT_COOLDOWN_MINUTES = 30
MIN_WINDOW_SECONDS, MAX_WINDOW_SECONDS = 10, 3600
MIN_THRESHOLD_FILES, MAX_THRESHOLD_FILES = 20, 100000
MIN_COOLDOWN_MINUTES, MAX_COOLDOWN_MINUTES = 5, 10080
OPEN_ALERTS = 20

# 'blocked' events are refusals: nothing was destroyed, so they never count toward a burst.
COUNTED_RESULTS = ("allowed", "observed")


def _row():
    row = db.q("SELECT * FROM burst_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO burst_settings (id,enabled,window_seconds,threshold_files,cooldown_minutes,"
            "updated_at,updated_by) VALUES (1,1,?,?,?,'','')",
            (DEFAULT_WINDOW_SECONDS, DEFAULT_THRESHOLD_FILES, DEFAULT_COOLDOWN_MINUTES),
        )
    except db.IntegrityError:
        pass  # another request created it first
    return db.q("SELECT * FROM burst_settings WHERE id=1", one=True)


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "window_seconds": int(row["window_seconds"]),
        "threshold_files": int(row["threshold_files"]),
        "cooldown_minutes": int(row["cooldown_minutes"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def normalize(payload):
    """Validate a save. Everything here ends up in a SQL parameter and a mail body."""
    if not isinstance(payload, dict):
        raise ValueError("Send the burst settings as a JSON object.")
    enabled = payload.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false.")
    try:
        window = int(payload.get("window_seconds", DEFAULT_WINDOW_SECONDS))
        threshold = int(payload.get("threshold_files", DEFAULT_THRESHOLD_FILES))
        cooldown = int(payload.get("cooldown_minutes", DEFAULT_COOLDOWN_MINUTES))
    except (TypeError, ValueError):
        raise ValueError("The window, threshold and cooldown must be whole numbers.") from None
    if not MIN_WINDOW_SECONDS <= window <= MAX_WINDOW_SECONDS:
        raise refusals.Refusal(
            "burst.window_out_of_range",
            f"The window must be {MIN_WINDOW_SECONDS}-{MAX_WINDOW_SECONDS} seconds.",
            low=MIN_WINDOW_SECONDS, high=MAX_WINDOW_SECONDS,
        )
    if not MIN_THRESHOLD_FILES <= threshold <= MAX_THRESHOLD_FILES:
        raise ValueError(
            f"The threshold must be {MIN_THRESHOLD_FILES}-{MAX_THRESHOLD_FILES} files."
        )
    if not MIN_COOLDOWN_MINUTES <= cooldown <= MAX_COOLDOWN_MINUTES:
        raise refusals.Refusal(
            "burst.cooldown_out_of_range",
            f"Repeat at most every {MIN_COOLDOWN_MINUTES}-{MAX_COOLDOWN_MINUTES} minutes.",
            low=MIN_COOLDOWN_MINUTES, high=MAX_COOLDOWN_MINUTES,
        )
    return {
        "enabled": 1 if enabled else 0,
        "window_seconds": window,
        "threshold_files": threshold,
        "cooldown_minutes": cooldown,
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE burst_settings SET enabled=?,window_seconds=?,threshold_files=?,cooldown_minutes=?,"
            "updated_at=?,updated_by=? WHERE id=1",
            (
                values["enabled"], values["window_seconds"], values["threshold_files"],
                values["cooldown_minutes"], audit.now(), actor,
            ),
        )
        audit.log(
            actor, "burst.settings.save", "ransomware burst detection",
            ("on" if values["enabled"] else "off")
            + f", {values['threshold_files']} files in {values['window_seconds']} s, "
            + f"repeat every {values['cooldown_minutes']} min",
        )
    return current()


def _last_alert(device):
    return db.q(
        "SELECT id,ts FROM security_alerts WHERE kind='burst' AND device=? ORDER BY id DESC LIMIT 1",
        (device,), one=True,
    )


def _top_user(device, cutoff):
    row = db.q(
        "SELECT win_user, COUNT(DISTINCT file) AS files FROM file_events "
        "WHERE device=? AND ts>=? AND result IN ('allowed','observed') "
        "GROUP BY win_user ORDER BY files DESC LIMIT 1",
        (device, cutoff), one=True,
    )
    return (row["win_user"] or "unknown") if row else "unknown"


def _top_folder(device, cutoff):
    """The busiest folder, so the message names a place to look instead of a bare count."""
    row = db.q(
        "SELECT file FROM file_events WHERE device=? AND ts>=? AND result IN ('allowed','observed') "
        "ORDER BY id DESC LIMIT 1",
        (device, cutoff), one=True,
    )
    if not row or not row["file"]:
        return ""
    parts = str(row["file"]).replace("/", "\\").split("\\")
    return "\\".join(parts[:-1])


def _last_file(device, cutoff):
    """The file that was touched last: the trigger the response email names."""
    row = db.q(
        "SELECT file FROM file_events WHERE device=? AND ts>=? AND result IN ('allowed','observed') "
        "ORDER BY id DESC LIMIT 1",
        (device, cutoff), one=True,
    )
    return str(row["file"]) if row and row["file"] else ""


def _body(settings, alert):
    console = current_app.config.get("PUBLIC_CONSOLE_URL", "")
    folder = alert.get("folder") or ""
    lines = [
        f"{alert['device']} touched {alert['files']} files in {settings['window_seconds']} seconds.",
        "",
        "That is the shape of an encryption run: an encryptor rewrites every file and removes the "
        "original. It can also be a bulk move, a migration script or a backup job, so check before acting.",
        "",
        f"Machine: {alert['device']}",
        f"Busiest account: {alert['user']}",
        f"Files touched: {alert['files']} ({alert['events']} events)",
    ]
    if folder:
        lines.append(f"Latest folder: {folder}")
    lines += [
        "",
        "What to do:",
        f"1. Find out who or what is signed in as {alert['user']} on {alert['device']}.",
        "2. If it is not expected, stop the machine or the account, then open the console.",
        "3. Recovery copies of the deleted files are in the console under Recovery.",
        "",
        f"Console: {console}",
    ]
    return "\n".join(lines) + "\n"


def check_once(sender=None, drill=False, drill_device=None):
    """One pass. Called from the management worker loop; tests call it directly.

    `drill=True` runs the same detection, alert, mail and response code against the drill's own
    machine only, so a fire drill exercises the real chain and nothing else. Every record it makes
    carries drill=1, and the response stage records what it *would* have done instead of doing it.
    """
    settings = current()
    if not settings["enabled"]:
        return {"detected": 0, "mailed": 0, "skipped": "burst detection is off"}
    cutoff = audit.since(settings["window_seconds"])
    cooldown_cutoff = audit.since(settings["cooldown_minutes"] * 60)
    mail_settings = alerts.current()
    can_mail = bool(
        mail_settings["enabled"] and mail_settings["smtp_host"] and mail_settings["recipients"]
    )
    send = sender or alerts.deliver
    detected = mailed = 0

    device_clause = " AND device=?" if drill and drill_device else ""
    params = (cutoff,) + ((drill_device,) if device_clause else ()) + (settings["threshold_files"],)
    rows = db.q(
        "SELECT device, COUNT(DISTINCT file) AS files, COUNT(*) AS events FROM file_events "
        "WHERE ts>=? AND result IN ('allowed','observed')" + device_clause + " GROUP BY device "
        "HAVING COUNT(DISTINCT file)>=? ORDER BY files DESC",
        params,
    )
    for row in rows:
        device = row["device"]
        last = _last_alert(device)
        if not drill and last and last["ts"] >= cooldown_cutoff:
            continue  # already told someone about this machine, and the cooldown has not passed
        alert = {
            "device": device,
            "files": int(row["files"]),
            "events": int(row["events"]),
            "user": _top_user(device, cutoff),
            "folder": _top_folder(device, cutoff),
            "trigger_file": _last_file(device, cutoff),
        }
        # An allowlisted account or machine, or the nightly backup window, never alerts and is
        # never cut. The reason is written down so the silence is explainable later.
        # A drill is not suppressed by an allowlist or the backup window: those exist to keep a real
        # backup or a known account quiet, and a drill has to prove the chain end to end.
        skip = None if drill else response.allowlisted(response.current(), alert["user"], device)
        if skip:
            audit.log("alerting", "burst.suppressed", device, f"{alert['user']}: {skip}")
            continue
        detail = (
            f"{alert['files']} files in {settings['window_seconds']} s by {alert['user']}"
            + (f" under {alert['folder']}" if alert["folder"] else "")
        )
        extra = signals.confidence(device, settings["window_seconds"] * 4)
        if extra:
            detail += f"; also {extra}"
        notified = "console only"
        if can_mail:
            try:
                send(
                    mail_settings,
                    ("[DRILL] " if drill else "")
                    + f"[FileGuard] Burst of file activity on {device} - possible ransomware",
                    ("THIS IS A FIRE DRILL. No real file and no real account was touched.\n\n"
                     if drill else "")
                    + _body(settings, alert),
                )
                notified = "console and email"
                mailed += 1
            except Exception as exc:  # SMTP, DNS, TLS, auth: keep the alert, record the failure
                notified = f"email failed: {str(exc)[:120]}"
                audit.log("alerting", "alert.failed", device, str(exc)[:200])
        # The phone leg: a burst at night reaches a phone, not an inbox.
        wa_settings = whatsapp.current()
        if wa_settings["enabled"] and wa_settings["notify_burst"]:
            notified += whatsapp.note(
                whatsapp.deliver(
                    wa_settings,
                    f"Burst of file activity on {device} - possible ransomware",
                    detail,
                    device=device,
                    link=current_app.config.get("PUBLIC_CONSOLE_URL", ""),
                )
            )
        if drill:
            detail = "DRILL: " + detail
        with db.transaction():
            db.q(
                "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified,drill) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (audit.now(), "burst", device, detail, alert["files"], alert["events"], notified,
                 1 if drill else 0),
            )
            audit.log(
                "drill" if drill else "alerting",
                "drill.burst.detected" if drill else "burst.detected",
                device,
                detail + f" ({notified})",
            )
        detected += 1
        alert_row = db.q(
            "SELECT id FROM security_alerts WHERE kind='burst' AND device=? ORDER BY id DESC LIMIT 1",
            (device,), one=True,
        )
        response.respond(
            alert_row["id"] if alert_row else None,
            device,
            alert["user"],
            alert["trigger_file"],
            alert["files"],
            alert["events"],
            drill=drill,
        )
    return {"detected": detected, "mailed": mailed}


def list_alerts(limit=OPEN_ALERTS, include_acknowledged=False):
    where = "" if include_acknowledged else "WHERE acknowledged_at IS NULL"
    return [
        dict(row)
        for row in db.q(
            f"SELECT * FROM security_alerts {where} ORDER BY id DESC LIMIT ?", (limit,)
        )
    ]


def acknowledge(alert_id, actor):
    row = db.q("SELECT * FROM security_alerts WHERE id=?", (alert_id,), one=True)
    if not row:
        raise ValueError("That alert is not here anymore.")
    if row["acknowledged_at"]:
        return dict(row)
    with db.transaction():
        db.q(
            "UPDATE security_alerts SET acknowledged_by=?,acknowledged_at=? WHERE id=?",
            (actor, audit.now(), alert_id),
        )
        audit.log(actor, "burst.acknowledge", row["device"], f"alert #{alert_id}")
    return dict(db.q("SELECT * FROM security_alerts WHERE id=?", (alert_id,), one=True))
