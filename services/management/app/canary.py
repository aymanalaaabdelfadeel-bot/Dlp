"""Decoy files: a file nobody has any business opening.

A canary is a small file planted in a monitored share under a name that looks worth stealing -
payroll, salaries, patient list. Nothing legitimate ever reads it, so one touch is a decision, not a
statistic. The console queues the planting as a worker command, because only the agent can write to
the share; the touch is matched here, from the paths the agent already reports.

The console keeps the list of canaries per server so a name that was deleted is visible as missing
rather than silently absent: a canary an attacker deleted is itself a signal.
"""

from . import audit, db

MAX_NAME = 120
DEFAULT_NAMES = [
    "Payroll-2026.xlsx",
    "Salaries-Q4.xlsx",
    "Patient-list-2026.xlsx",
    "Passwords.xlsx",
]


def _row():
    row = db.q("SELECT * FROM canary_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO canary_settings (id,enabled,names,version,updated_at,updated_by) "
            "VALUES (1,1,?,1,?,?)",
            (",".join(DEFAULT_NAMES), audit.now(), "default"),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM canary_settings WHERE id=1", one=True)


def _split(value):
    return [item for item in (value or "").split(",") if item]


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "names": _split(row["names"]),
        "version": int(row["version"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "default_names": list(DEFAULT_NAMES),
    }


def enabled():
    return current()["enabled"]


def _names(values):
    if values is None:
        return None
    if not isinstance(values, list):
        raise ValueError("Send canary names as a list.")
    if len(values) > 20:
        raise ValueError("Keep at most 20 canary names.")
    cleaned = []
    for raw in values:
        if not isinstance(raw, str):
            raise ValueError("Each canary name must be text.")
        name = raw.strip()
        if not name:
            continue
        if len(name) > MAX_NAME or any(char in name for char in "\\/:"):
            raise ValueError("Give a file name, not a path, and keep it under 120 characters.")
        if name not in cleaned:
            cleaned.append(name)
    return cleaned


def save(payload, actor):
    if not isinstance(payload, dict):
        raise ValueError("Send the canary settings as an object.")
    names = _names(payload.get("names"))
    row = _row()
    final = names if names is not None else _split(row["names"])
    with db.transaction():
        db.q(
            "UPDATE canary_settings SET enabled=?,names=?,version=?,updated_at=?,updated_by=? WHERE id=1",
            (1 if payload.get("enabled") else 0, ",".join(final), int(row["version"]) + 1,
             audit.now(), actor),
        )
        audit.log(
            actor,
            "canary.settings.save",
            "decoy files",
            ("on" if payload.get("enabled") else "off") + f"; {len(final)} name(s)",
        )
    return current()


def plant(device, actor, folders):
    """Queue one planting command per share root for this device. Returns the queued count."""
    from . import services

    settings = current()
    if not settings["enabled"]:
        raise ValueError("Turn decoy files on first.")
    if not settings["names"]:
        raise ValueError("Add at least one decoy file name.")
    if not folders:
        raise ValueError("This server has no monitored share to plant in.")
    queued = 0
    for folder in folders:
        for name in settings["names"]:
            target = folder.rstrip("\\/") + "\\" + name
            existing = db.q(
                "SELECT id,state FROM canaries WHERE device=? AND path=?", (device, target), one=True
            )
            if existing and existing["state"] in ("planted", "pending"):
                continue
            command_id = services.queue_device_command(
                _device_id(device), "plant_canary", actor=actor, argument=target
            )
            if existing:
                db.q(
                    "UPDATE canaries SET state='pending',command_id=?,planted_at=NULL WHERE id=?",
                    (command_id, existing["id"]),
                )
            else:
                db.q(
                    "INSERT INTO canaries (device,path,state,command_id,created_at) VALUES (?,?,?,?,?)",
                    (device, target, "pending", command_id, audit.now()),
                )
            queued += 1
    audit.log(actor, "canary.plant", device, f"{queued} decoy file(s) queued")
    return queued


def _device_id(hostname):
    row = db.q("SELECT id FROM devices WHERE hostname=?", (hostname,), one=True)
    if not row:
        raise ValueError("Unknown device.")
    return row["id"]


def planted(device, command_id, ok, output):
    """The agent reports what happened to one planting command."""
    row = db.q("SELECT * FROM canaries WHERE command_id=?", (command_id,), one=True)
    if not row:
        return
    db.q(
        "UPDATE canaries SET state=?,planted_at=?,note=? WHERE id=?",
        ("planted" if ok else "failed", audit.now() if ok else None, str(output)[:200], row["id"]),
    )


def listing(device=None):
    where, params = ("WHERE device=?", (device,)) if device else ("", ())
    rows = db.q(f"SELECT * FROM canaries {where} ORDER BY device,path", params)
    return [dict(row) for row in rows]


def touched(device, path, account):
    """A reported event touched a canary. Called from the event path, so it costs one indexed read."""
    if not enabled():
        return None
    row = db.q(
        "SELECT * FROM canaries WHERE device=? AND path=? AND state IN ('planted','pending')",
        (device, path),
        one=True,
    )
    if not row:
        return None
    db.q("UPDATE canaries SET last_touched_at=? WHERE id=?", (audit.now(), row["id"]))
    return row
