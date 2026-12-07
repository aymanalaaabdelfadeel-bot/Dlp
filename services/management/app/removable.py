"""Removable drives: the shortest way out of a hospital with a patient list.

A file server does not grow a USB port by accident. When a stick is plugged in, the agent says so;
when files land on it, the console counts them and reports the copy. Both are alerts, never blocks:
a technician imaging a machine and a nurse carrying a scan to another department look the same from
here, which is why the message names the volume, the label, the account and the folder.

The write half needs the drive in the agent's watched paths. Connect alerts need nothing extra, and
they are the half that works on a machine nobody configured: a workstation with a stick in it says so
within ten seconds.
"""

import re

from flask import current_app

from . import alerts, audit, db, refusals, whatsapp

MIN_FILES, MAX_FILES = 1, 10000
MIN_COOLDOWN, MAX_COOLDOWN = 15, 10080
MIN_WINDOW, MAX_WINDOW = 1, 1440
MAX_ALLOW = 200
_VOLUME = re.compile(r"[A-Za-z]:")


def _row():
    row = db.q("SELECT * FROM removable_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO removable_settings (id,enabled,alert_on_connect,min_files,window_minutes,"
            "cooldown_minutes,allow_devices,allow_accounts,updated_at,updated_by) "
            "VALUES (1,1,1,5,10,60,'','','','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM removable_settings WHERE id=1", one=True)


def _split(value):
    return [item.strip() for item in re.split(r"[,;\n]+", value or "") if item.strip()]


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "alert_on_connect": bool(row["alert_on_connect"]),
        "min_files": int(row["min_files"]),
        "window_minutes": int(row["window_minutes"]),
        "cooldown_minutes": int(row["cooldown_minutes"]),
        "allow_devices": _split(row["allow_devices"]),
        "allow_accounts": _split(row["allow_accounts"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def enabled():
    return current()["enabled"]


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the removable-media settings as a JSON object.")
    for key in ("enabled", "alert_on_connect"):
        if key in payload and not isinstance(payload[key], bool):
            raise refusals.Refusal("removable.flag_not_boolean", f"{key} must be true or false.", field=key)
    try:
        minimum = int(payload.get("min_files", 5))
        window = int(payload.get("window_minutes", 10))
        cooldown = int(payload.get("cooldown_minutes", 60))
    except (TypeError, ValueError):
        raise ValueError("The file count, window and cooldown must be whole numbers.") from None
    if not MIN_FILES <= minimum <= MAX_FILES:
        raise refusals.Refusal(
            "removable.threshold_out_of_range", f"Report after {MIN_FILES}-{MAX_FILES} files.",
            low=MIN_FILES, high=MAX_FILES,
        )
    if not MIN_WINDOW <= window <= MAX_WINDOW:
        raise refusals.Refusal(
            "removable.window_out_of_range",
            f"The counting window is {MIN_WINDOW}-{MAX_WINDOW} minutes.",
            low=MIN_WINDOW, high=MAX_WINDOW,
        )
    if not MIN_COOLDOWN <= cooldown <= MAX_COOLDOWN:
        raise refusals.Refusal(
            "removable.cooldown_out_of_range",
            f"Repeat at most every {MIN_COOLDOWN}-{MAX_COOLDOWN} minutes.",
            low=MIN_COOLDOWN, high=MAX_COOLDOWN,
        )
    devices = [str(item).strip()[:64] for item in payload.get("allow_devices") or []][:MAX_ALLOW]
    accounts = [str(item).strip()[:160] for item in payload.get("allow_accounts") or []][:MAX_ALLOW]
    return {
        "enabled": 1 if payload.get("enabled") else 0,
        "alert_on_connect": 1 if payload.get("alert_on_connect", True) else 0,
        "min_files": minimum,
        "window_minutes": window,
        "cooldown_minutes": cooldown,
        "allow_devices": ",".join(item for item in devices if item),
        "allow_accounts": ",".join(item for item in accounts if item),
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE removable_settings SET enabled=?,alert_on_connect=?,min_files=?,window_minutes=?,"
            "cooldown_minutes=?,allow_devices=?,allow_accounts=?,updated_at=?,updated_by=? WHERE id=1",
            (
                values["enabled"], values["alert_on_connect"], values["min_files"],
                values["window_minutes"], values["cooldown_minutes"], values["allow_devices"],
                values["allow_accounts"], audit.now(), actor,
            ),
        )
        audit.log(
            actor, "removable.settings.save", "removable media",
            ("on" if values["enabled"] else "off")
            + f", connect {'on' if values['alert_on_connect'] else 'off'}"
            + f", {values['min_files']} file(s) in {values['window_minutes']} min",
        )
    return current()


def _allowed_device(settings, volume, label, serial):
    """A volume is expected when its label, its serial or its drive letter is on the list."""
    candidates = {str(volume or "").upper(), str(label or "").lower(), str(serial or "").lower()}
    for entry in settings["allow_devices"]:
        if entry.lower() in candidates:
            return True
    return False


def _allowed_account(settings, account):
    lowered = (account or "").lower()
    return any(entry.lower() == lowered for entry in settings["allow_accounts"])


def _device_row(device, volume):
    return db.q(
        "SELECT * FROM removable_devices WHERE device=? AND volume=? ORDER BY id DESC LIMIT 1",
        (device, volume),
        one=True,
    )


def connect(device, payload):
    """The agent reports an attached removable volume. New volume means somebody plugged it in."""
    settings = current()
    if not settings["enabled"]:
        return {"recorded": False, "reason": "removable media watching is off"}
    volume = str(payload.get("volume", "")).strip().upper()[:8]
    if not _VOLUME.fullmatch(volume):
        raise ValueError("Send the volume as a drive letter, for example E:.")
    label = str(payload.get("label", "") or "")[:64]
    serial = str(payload.get("serial", "") or "")[:64]
    stamp = audit.now()
    row = _device_row(device, volume)
    first_seen = not row or (row["serial"] and serial and row["serial"] != serial)
    with db.transaction():
        if row:
            db.q(
                "UPDATE removable_devices SET label=?,serial=?,last_seen=?,present=1 WHERE id=?",
                (label or row["label"], serial or row["serial"], stamp, row["id"]),
            )
        else:
            db.q(
                "INSERT INTO removable_devices (device,volume,label,serial,first_seen,last_seen,present) "
                "VALUES (?,?,?,?,?,?,1)",
                (device, volume, label, serial, stamp, stamp),
            )
    if not first_seen:
        return {"recorded": True, "new": False}
    if not settings["alert_on_connect"] or _allowed_device(settings, volume, label, serial):
        return {"recorded": True, "new": True, "alerted": False}
    detail = f"removable drive {volume}" + (f" ({label})" if label else "") + " was plugged in"
    _alert(settings, device, "removable_connect", detail, volume, 0)
    return {"recorded": True, "new": True, "alerted": True}


def inspect_events(device, events):
    """Count file writes that landed on a volume the agent told us is removable."""
    settings = current()
    if not settings["enabled"]:
        return
    volumes = {
        row["volume"].upper()
        for row in db.q(
            "SELECT volume FROM removable_devices WHERE device=? AND present=1", (device,)
        )
    }
    if not volumes:
        return
    touched = set()
    for event in events:
        path = str(event.get("path") or "")
        if len(path) < 3 or path[1] != ":":
            continue
        volume = path[:2].upper()
        if volume not in volumes or _allowed_account(settings, event.get("user")):
            continue
        db.q(
            "INSERT INTO removable_writes (ts,device,volume,account,file,action) VALUES (?,?,?,?,?,?)",
            (event["ts"], device, volume, event.get("user", ""), path[:400], event.get("action", "")),
        )
        touched.add(volume)
    for volume in touched:
        _maybe_report_writes(settings, device, volume)


def _maybe_report_writes(settings, device, volume):
    cutoff = audit.since(settings["window_minutes"] * 60)
    # Distinct files, not event rows: copying one file to the stick fifty times is one file copied.
    rows = db.q(
        "SELECT account,COUNT(DISTINCT file) AS files FROM removable_writes WHERE device=? AND volume=? AND ts>=? "
        "GROUP BY account ORDER BY files DESC",
        (device, volume, cutoff),
    )
    if not rows:
        return
    total = int(db.q(
        "SELECT COUNT(DISTINCT file) AS files FROM removable_writes WHERE device=? AND volume=? AND ts>=?",
        (device, volume, cutoff), one=True)["files"])
    if total < settings["min_files"]:
        return
    cooldown_cutoff = audit.since(settings["cooldown_minutes"] * 60)
    state = db.q(
        "SELECT * FROM removable_state WHERE device=? AND volume=?", (device, volume), one=True
    )
    if state and state["alerted_at"] >= cooldown_cutoff:
        return
    accounts = ", ".join(row["account"] for row in rows[:3] if row["account"]) or "an unknown account"
    row = _device_row(device, volume)
    label = f" ({row['label']})" if row and row["label"] else ""
    detail = f"{total} file(s) written to removable drive {volume}{label} by {accounts}"
    _alert(settings, device, "removable_write", detail, volume, total)
    with db.transaction():
        if state:
            db.q(
                "UPDATE removable_state SET alerted_at=?,detail=? WHERE id=?",
                (audit.now(), detail[:300], state["id"]),
            )
        else:
            db.q(
                "INSERT INTO removable_state (device,volume,alerted_at,detail) VALUES (?,?,?,?)",
                (device, volume, audit.now(), detail[:300]),
            )


def _alert(settings, device, kind, detail, volume, files):
    mail_settings = alerts.current()
    can_mail = bool(
        mail_settings["enabled"] and mail_settings["smtp_host"] and mail_settings["recipients"]
    )
    notified = "console only"
    if can_mail:
        try:
            alerts.deliver(
                mail_settings,
                f"[FileGuard] {detail.split(' by ')[0]} on {device}",
                _body(device, detail, volume),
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
                detail.split(" by ")[0],
                detail,
                device=device,
                link=current_app.config.get("PUBLIC_CONSOLE_URL", ""),
            )
        )
    with db.transaction():
        db.q(
            "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) "
            "VALUES (?,?,?,?,?,?,?)",
            (audit.now(), kind, device, detail, files, files, notified),
        )
        audit.log("alerting", kind, device, detail + f" ({notified})")


def _body(device, detail, volume):
    console = current_app.config.get("PUBLIC_CONSOLE_URL", "")
    return "\n".join(
        [
            f"{detail} on {device}.",
            "",
            f"  Server: {device}",
            f"  Drive: {volume}",
            "",
            "A removable drive on a file server is either a maintenance job or files leaving the",
            "hospital. If nobody expected this drive, check what was copied and by whom before the",
            "stick leaves the building; the event list on the console shows the account and folders.",
            f"Console: {console}",
        ]
    ) + "\n"


def devices(limit=20):
    return [
        dict(row)
        for row in db.q(
            "SELECT * FROM removable_devices ORDER BY last_seen DESC LIMIT ?", (limit,)
        )
    ]


def recent(limit=10):
    return [
        dict(row)
        for row in db.q(
            "SELECT * FROM security_alerts WHERE kind IN ('removable_connect','removable_write') "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        )
    ]
