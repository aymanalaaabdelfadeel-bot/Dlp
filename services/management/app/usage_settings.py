"""When the worker walks the shares, and what it skips.

A scan of a 25 TB share is expensive, so it never runs on the watcher's clock: the agent decides on
its heartbeat whether a scan is due, launches it as its own process, and that process posts one
summary of per-owner totals. This module owns the schedule and the skip list the console edits.

Scope follows the shares already registered for monitoring on the Shares page. The console does not
keep a second copy of that list, so a share cannot be monitored and un-scanned at the same time
without someone noticing.
"""

from . import audit, db, refusals

MAX_INTERVAL_HOURS = 168
MAX_EXCLUDE = 40
MAX_EXCLUDE_LEN = 64

# Folders every Windows share has and nobody wants counted. Skipped by name at any depth.
DEFAULT_EXCLUDE = [
    "$RECYCLE.BIN",
    "System Volume Information",
    "~snapshots",
    ".snapshot",
]


def _row():
    row = db.q("SELECT * FROM usage_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO usage_settings (id,enabled,interval_hours,start_hour,exclude_names,version,"
            "updated_at,updated_by) VALUES (1,1,24,2,?,1,?,?)",
            (",".join(DEFAULT_EXCLUDE), audit.now(), "default"),
        )
    except db.IntegrityError:
        pass  # another request created it first; the read below returns that row
    return db.q("SELECT * FROM usage_settings WHERE id=1", one=True)


def _split(value):
    return [item for item in (value or "").split(",") if item]


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "interval_hours": int(row["interval_hours"]),
        "start_hour": int(row["start_hour"]),
        "exclude_names": _split(row["exclude_names"]),
        "version": int(row["version"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "default_exclude": list(DEFAULT_EXCLUDE),
        "max_interval_hours": MAX_INTERVAL_HOURS,
    }


def _whole(value, name, low, high, whole_code, range_code):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise refusals.Refusal(whole_code, f"{name} must be a whole number.") from None
    if not low <= number <= high:
        raise refusals.Refusal(range_code, f"{name} must be between {low} and {high}.", low=low, high=high)
    return number


def _exclude(values):
    if values is None:
        return list(DEFAULT_EXCLUDE)
    if not isinstance(values, list):
        raise ValueError("Send excluded folder names as a list.")
    if len(values) > MAX_EXCLUDE:
        raise refusals.Refusal(
            "usage_settings.too_many_excludes", f"List at most {MAX_EXCLUDE} folder names.", limit=MAX_EXCLUDE
        )
    cleaned = []
    for raw in values:
        if not isinstance(raw, str):
            raise ValueError("Each excluded folder name must be text.")
        name = raw.strip()
        if not name:
            continue
        if len(name) > MAX_EXCLUDE_LEN:
            raise refusals.Refusal(
                "usage_settings.exclude_name_too_long",
                f"Keep each folder name under {MAX_EXCLUDE_LEN} characters.",
                limit=MAX_EXCLUDE_LEN,
            )
        if any(char in name for char in "\\/:"):
            raise ValueError("Give a folder name, not a path: the name is skipped at any depth.")
        if name.lower() in (item.lower() for item in cleaned):
            continue
        cleaned.append(name)
    return cleaned


def save(values, actor):
    if not isinstance(values, dict):
        raise ValueError("Send the scan settings as an object.")
    enabled = bool(values.get("enabled"))
    interval = _whole(
        values.get("interval_hours", 24),
        "The interval in hours",
        1,
        MAX_INTERVAL_HOURS,
        "usage_settings.interval_not_whole",
        "usage_settings.interval_out_of_range",
    )
    start = _whole(
        values.get("start_hour", 2),
        "The start hour",
        0,
        23,
        "usage_settings.start_hour_not_whole",
        "usage_settings.start_hour_out_of_range",
    )
    excluded = _exclude(values.get("exclude_names"))
    row = _row()
    version = int(row["version"]) + 1
    with db.transaction():
        db.q(
            "UPDATE usage_settings SET enabled=?,interval_hours=?,start_hour=?,exclude_names=?,"
            "version=?,updated_at=?,updated_by=? WHERE id=1",
            (1 if enabled else 0, interval, start, ",".join(excluded), version, audit.now(), actor),
        )
        audit.log(
            actor,
            "usage.settings.save",
            "share scan",
            ("on, " + (f"every {interval} h from {start:02d}:00" if enabled else "off"))
            + "; skip " + (", ".join(excluded) or "nothing"),
        )
    return current()


def for_agent(device):
    """What a heartbeat hands an agent: the schedule, the skip list and when it last reported.

    The last scan travels with the settings so cadence survives an agent restart, a reinstalled
    worker, or a console that was offline while the scan was due.
    """
    row = _row()
    last = db.q(
        "SELECT finished_at FROM usage_scans WHERE device_id=? ORDER BY id DESC LIMIT 1",
        (device["id"],),
        one=True,
    )
    return {
        "version": int(row["version"]),
        "enabled": bool(row["enabled"]),
        "interval_hours": int(row["interval_hours"]),
        "start_hour": int(row["start_hour"]),
        "exclude_names": _split(row["exclude_names"]),
        "last_scan_finished": last["finished_at"] if last else "",
    }
