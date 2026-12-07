"""Worker policy the console owns and hands to agents.

A worker keeps its local profile for paths and limits; the file-type allowlist is the one
setting the console can change without touching a config file on the server. The value
travels on the heartbeat the agent already sends, so no inbound connection is needed.

The console value is authoritative once it exists, which it does from the first start: a new
install ships the document-and-media set below rather than capturing everything.
"""

import re

from . import audit, db, refusals

MAX_EXTENSIONS = 50
_EXTENSION = re.compile(r"\.[a-z0-9]{1,10}")

# The default is an exclusion, not a long allowlist: everything is protected except video, which
# is most of the bytes on a mixed share and rarely needs per-file restore. One entry to add per
# machine if a site wants video covered.
DEFAULT_INCLUDE = []
DEFAULT_EXCLUDE = [
    ".mp4", ".mkv", ".mov", ".avi", ".wmv", ".flv", ".webm", ".m4v", ".mpg", ".mpeg", ".3gp",
]


def _row():
    row = db.q("SELECT * FROM worker_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO worker_settings (id,configured,version,include_extensions,exclude_extensions,updated_at,updated_by) "
            "VALUES (1,1,1,?,?,?,?)",
            (",".join(DEFAULT_INCLUDE), ",".join(DEFAULT_EXCLUDE), audit.now(), "default"),
        )
    except db.IntegrityError:
        pass  # another request created it first; the read below returns that row
    return db.q("SELECT * FROM worker_settings WHERE id=1", one=True)


def _threshold():
    from .alerts import offline_seconds

    return offline_seconds()


def _split(value):
    return [item for item in (value or "").split(",") if item]


def current():
    row = _row()
    return {
        "configured": bool(row["configured"]),
        "version": int(row["version"]),
        "include_extensions": _split(row["include_extensions"]),
        "exclude_extensions": _split(row["exclude_extensions"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "default_include": list(DEFAULT_INCLUDE),
        "default_exclude": list(DEFAULT_EXCLUDE),
    }


def normalize(values):
    """Validate what the console sends. The agent refuses anything else, so check it here first."""
    if not isinstance(values, list):
        raise ValueError("Send include_extensions as a list of file extensions.")
    if len(values) > MAX_EXTENSIONS:
        raise refusals.Refusal("worker_settings.too_many_types", f"List at most {MAX_EXTENSIONS} file types.", limit=MAX_EXTENSIONS)
    cleaned = set()
    for raw in values:
        if not isinstance(raw, str):
            raise ValueError("Each entry must be text, for example .docx.")
        value = raw.strip().lower()
        if not value:
            continue
        if value in ("*", ".*"):
            raise ValueError("Leave the list empty to capture every type instead of using a wildcard.")
        if not value.startswith("."):
            value = "." + value
        if not _EXTENSION.fullmatch(value):
            raise refusals.Refusal(
                "worker_settings.type_invalid",
                f"'{raw}' is not a file extension. Use the form .docx, .xlsx, .pdf.",
                value=raw,
            )
        cleaned.add(value)
    return sorted(cleaned)


def save(include, exclude, actor):
    included = normalize(include)
    excluded = normalize(exclude)
    both = set(included) & set(excluded)
    if both:
        raise ValueError(
            "These types are both included and excluded: " + ", ".join(sorted(both)) + "."
        )
    row = _row()
    version = int(row["version"]) + 1
    with db.transaction():
        db.q(
            "UPDATE worker_settings SET configured=1,version=?,include_extensions=?,exclude_extensions=?,"
            "updated_at=?,updated_by=? WHERE id=1",
            (version, ",".join(included), ",".join(excluded), audit.now(), actor),
        )
        audit.log(
            actor,
            "worker.settings.save",
            "includeExtensions",
            ("include " + (",".join(included) or "every type")) + "; exclude " + (",".join(excluded) or "none"),
        )
    return current()


def for_agent():
    """What a heartbeat hands a worker, or None when the console has never held a value.

    None matters for an install that predates this table: the agent keeps the allowlist in its
    own profile instead of being silently reset.
    """
    row = _row()
    if not row["configured"]:
        return None
    return {
        "version": int(row["version"]),
        "include_extensions": _split(row["include_extensions"]),
        "exclude_extensions": _split(row["exclude_extensions"]),
    }


def record_applied(device_id, version):
    """An agent reports the version it is running, so the page can show what has landed."""
    now = audit.now()
    if db.q("SELECT device_id FROM worker_config_state WHERE device_id=?", (device_id,), one=True):
        db.q(
            "UPDATE worker_config_state SET version=?,reported_at=? WHERE device_id=?",
            (version, now, device_id),
        )
    else:
        db.q(
            "INSERT INTO worker_config_state (device_id,version,reported_at) VALUES (?,?,?)",
            (device_id, version, now),
        )


def agent_state(version):
    """Per-device delivery state for the settings page."""
    rows = db.q(
        "SELECT d.hostname AS device, d.last_seen, s.version AS config_version, s.reported_at "
        "FROM devices d LEFT JOIN worker_config_state s ON s.device_id=d.id ORDER BY d.hostname"
    )
    cutoff = audit.since(_threshold())
    return [
        {
            "device": row["device"],
            "online": bool(row["last_seen"] and row["last_seen"] >= cutoff),
            "config_version": row["config_version"],
            "reported_at": row["reported_at"],
            "applied": row["config_version"] is not None and int(row["config_version"]) >= int(version),
        }
        for row in rows
    ]
