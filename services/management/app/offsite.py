"""Where the encrypted off-site copy goes, set from the console instead of the installer.

The worker needs three things to keep a copy: a destination, a key file, and a schedule. Setting
them at install time is fine for the first machine and wrong for the second, and wrong again the
first time the destination changes - a new NAS, an external drive that replaces the old one. This
module holds those settings in the console and hands them to the recovery worker on the heartbeat
it already sends.

The key itself is never sent to the console and never stored here: the worker reads it from a file
on the file server. The console only names the path.
"""

from . import audit, db

MIN_INTERVAL, MAX_INTERVAL = 1, 1440
MAX_FILES_CEILING = 100000


def _row():
    row = db.q("SELECT * FROM offsite_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO offsite_settings (id,enabled,destination_root,key_file,interval_minutes,"
            "max_files_per_run,verify_everything,updated_at,updated_by) "
            "VALUES (1,0,'','',60,2000,0,'','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM offsite_settings WHERE id=1", one=True)


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "destination_root": row["destination_root"],
        "key_file": row["key_file"],
        "interval_minutes": int(row["interval_minutes"]),
        "max_files_per_run": int(row["max_files_per_run"]),
        "verify_everything": bool(row["verify_everything"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "min_interval": MIN_INTERVAL,
        "max_interval": MAX_INTERVAL,
    }


def _absolute(path):
    return (len(path) > 2 and path[1] == ":") or path.startswith("\\\\")


def save(values, actor):
    _row()
    enabled = bool(values.get("enabled"))
    destination = str(values.get("destination_root") or "").strip().rstrip("\\/")
    key_file = str(values.get("key_file") or "").strip()
    interval = int(60 if values.get("interval_minutes") in (None, "") else values["interval_minutes"])
    ceiling = int(2000 if values.get("max_files_per_run") in (None, "") else values["max_files_per_run"])
    verify = bool(values.get("verify_everything"))
    if enabled and not destination:
        raise ValueError("Set the destination the copy goes to before switching it on.")
    if enabled and not key_file:
        raise ValueError("Set the key file on the file server before switching the copy on.")
    if destination and not _absolute(destination):
        raise ValueError("The destination must be an absolute path or a UNC share, for example E:\\FileGuardOffsite or \\\\nas01\\fileguard.")
    if not MIN_INTERVAL <= interval <= MAX_INTERVAL:
        raise ValueError(f"The interval must be between {MIN_INTERVAL} and {MAX_INTERVAL} minutes.")
    if not 1 <= ceiling <= MAX_FILES_CEILING:
        raise ValueError(f"At most {MAX_FILES_CEILING} objects per run.")
    db.q(
        "UPDATE offsite_settings SET enabled=?,destination_root=?,key_file=?,interval_minutes=?,"
        "max_files_per_run=?,verify_everything=?,updated_at=?,updated_by=? WHERE id=1",
        (1 if enabled else 0, destination, key_file, interval, ceiling, 1 if verify else 0,
         audit.now(), actor),
    )
    audit.log(actor, "offsite.settings", destination or "off-site copy",
              f"enabled={enabled}, interval={interval}m, ceiling={ceiling}, key={'set' if key_file else 'unset'}")
    return current()


def for_agent():
    """What the recovery worker receives on its heartbeat. The key path travels, the key does not."""
    row = _row()
    if not row["enabled"]:
        return None
    return {
        "enabled": True,
        "destinationRoot": row["destination_root"],
        "keyFile": row["key_file"],
        "intervalMinutes": int(row["interval_minutes"]),
        "maxFilesPerRun": int(row["max_files_per_run"]),
        "verifyEverything": bool(row["verify_everything"]),
    }
