"""Staff get their own deleted files back, without an administrator doing it for them.

The recovery repository already holds every version. Until now the only way to get one back was
an administrator reading the console and issuing a restore. That makes the IT office the queue for
a job a person can do in ten seconds: find the file they deleted, click restore, and get it in a
folder beside the original.

Two limits keep that safe. A person sees only the folder scopes an administrator mapped to their
account, so a restore page is never a window into the hospital's file system. And a person can
restore a bounded number of files a day; past that the request goes to an approver instead, which
is what a mass delete looks like from the console's side.

The console never touches the file: it queues the request for the file server's recovery worker,
which performs the restore on its next heartbeat and reports the result back here.
"""

import posixpath
from datetime import UTC, datetime, timedelta

from . import audit, db, refusals

MIN_WINDOW, MAX_WINDOW = 1, 365
MAX_DAILY_FILES = 500
MAX_PREFIX = 400
DEFAULT_FOLDER = "Restored"

# Events that leave a stored copy behind. A path with one of these can be brought back.
RECOVERABLE = ("version_captured", "delete_observed", "restored", "restore_failed", "restore_conflict")

OPEN_STATES = ("pending", "awaiting_approval")


def _row():
    row = db.q("SELECT * FROM restore_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO restore_settings (id,enabled,window_days,daily_files,approval_over,folder,"
            "updated_at,updated_by) VALUES (1,0,30,20,20,'Restored','','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM restore_settings WHERE id=1", one=True)


def settings():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "window_days": int(row["window_days"]),
        "daily_files": int(row["daily_files"]),
        "approval_over": int(row["approval_over"]),
        "folder": row["folder"],
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "max_window": MAX_WINDOW,
        "max_daily_files": MAX_DAILY_FILES,
    }


def _clean_prefix(value):
    """A scope is a folder path below the protected root, in the same shape the worker reports."""
    text = str(value or "").strip().replace("\\", "/").strip("/")
    if not text:
        raise ValueError("A scope needs a folder path.")
    if len(text) > MAX_PREFIX:
        raise ValueError("That folder path is too long.")
    if text.startswith(":") or any(part in ("", ".", "..") for part in text.split("/")):
        raise ValueError("A scope must be a plain folder path, with no '..' in it.")
    return text


def save_settings(values, actor):
    """Store the limits. The switch, the window and the daily allowance are one decision."""
    _row()
    enabled = bool(values.get("enabled"))
    window = int(30 if values.get("window_days") in (None, "") else values["window_days"])
    daily = int(20 if values.get("daily_files") in (None, "") else values["daily_files"])
    over = int(daily if values.get("approval_over") in (None, "") else values["approval_over"])
    folder = _clean_prefix(values.get("folder") or DEFAULT_FOLDER)
    if not MIN_WINDOW <= window <= MAX_WINDOW:
        raise refusals.Refusal(
            "selfrestore.window_out_of_range",
            f"The window must be between {MIN_WINDOW} and {MAX_WINDOW} days.",
            low=MIN_WINDOW, high=MAX_WINDOW,
        )
    if not 1 <= daily <= MAX_DAILY_FILES:
        raise refusals.Refusal(
            "selfrestore.daily_allowance_out_of_range",
            f"A person may restore between 1 and {MAX_DAILY_FILES} files a day.",
            high=MAX_DAILY_FILES,
        )
    if not 1 <= over <= MAX_DAILY_FILES:
        raise refusals.Refusal(
            "selfrestore.approval_point_out_of_range",
            f"The approval point must be between 1 and {MAX_DAILY_FILES} files.",
            high=MAX_DAILY_FILES,
        )
    db.q(
        "UPDATE restore_settings SET enabled=?,window_days=?,daily_files=?,approval_over=?,folder=?,"
        "updated_at=?,updated_by=? WHERE id=1",
        (1 if enabled else 0, window, daily, over, folder, audit.now(), actor),
    )
    audit.log(actor, "restore.settings", folder,
              f"enabled={enabled}, window={window}d, daily={daily}, approval_over={over}")
    return settings()


def scope_list(account=None):
    if account:
        rows = db.q("SELECT * FROM restore_scopes WHERE account=? ORDER BY prefix", (account,))
    else:
        rows = db.q("SELECT * FROM restore_scopes ORDER BY account, prefix")
    return [dict(row) for row in rows]


def set_scopes(account, prefixes, actor):
    """Replace one account's scopes with the list given. An empty list removes the person's access."""
    name = str(account or "").strip()[:64]
    if not name:
        raise ValueError("Name the account these folders belong to.")
    cleaned = []
    for value in prefixes or []:
        prefix = _clean_prefix(value)
        if prefix not in cleaned:
            cleaned.append(prefix)
    db.q("DELETE FROM restore_scopes WHERE account=?", (name,))
    now = audit.now()
    for prefix in cleaned:
        db.q(
            "INSERT INTO restore_scopes (account,prefix,added_at,added_by) VALUES (?,?,?,?)",
            (name, prefix, now, actor),
        )
    audit.log(actor, "restore.scopes", name, f"{len(cleaned)} folder scope(s): {', '.join(cleaned) or 'none'}")
    return scope_list(name)


def _scopes_for(account):
    return [row["prefix"] for row in db.q("SELECT prefix FROM restore_scopes WHERE account=?", (account,))]


def _under(relative, prefixes):
    path = relative.strip("/")
    for prefix in prefixes:
        if path == prefix or path.startswith(prefix + "/"):
            return True
    return False


def _window_start(days):
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


def _today_start():
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()


def recoverable(account, limit=200):
    """What this person may bring back: paths in their own scopes, newest first."""
    prefixes = _scopes_for(account)
    if not prefixes:
        return []
    window = settings()["window_days"]
    rows = db.q(
        "SELECT r.relative_path, r.kind, r.ts, r.sha256, r.bytes, d.hostname "
        "FROM recovery_events r JOIN devices d ON d.id=r.device_id "
        "WHERE r.ts >= ? AND r.kind IN (" + ",".join("?" * len(RECOVERABLE)) + ") "
        "ORDER BY r.ts DESC LIMIT 5000",
        (_window_start(window), *RECOVERABLE),
    )
    seen, items = set(), []
    for row in rows:
        path = row["relative_path"]
        if not path or path in seen or not _under(path, prefixes):
            continue
        seen.add(path)
        items.append({
            "path": path,
            "host": row["hostname"],
            "last_event": row["kind"],
            "when": row["ts"],
            "bytes": row["bytes"],
            "deleted": row["kind"] in ("delete_observed", "restore_failed"),
        })
        if len(items) >= limit:
            break
    return items


def _destination(relative, folder, taken):
    """A new path beside the original, never the original itself: nothing is overwritten."""
    name = posixpath.basename(relative)
    stem, dot, extension = name.rpartition(".")
    if not dot:
        stem, extension = name, ""
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    candidate = f"{folder}/{stamp}/{name}"
    counter = 2
    while candidate.lower() in taken:
        suffix = f" ({counter})"
        candidate = f"{folder}/{stamp}/{(stem + suffix + ('.' + extension if extension else ''))}"
        counter += 1
    return candidate


def _open_destinations():
    rows = db.q(
        "SELECT destination FROM restore_requests WHERE status IN (?,?)",
        OPEN_STATES,
    )
    return {row["destination"].lower() for row in rows}


def _used_today(account):
    row = db.q(
        "SELECT COUNT(*) AS c FROM restore_requests WHERE requested_by=? AND created_at >= ?",
        (account, _today_start()),
        one=True,
    )
    return int(row["c"])


def _device_for(path):
    """The device that holds this path, from the last event that mentioned it."""
    row = db.q(
        "SELECT device_id FROM recovery_events WHERE relative_path=? ORDER BY ts DESC LIMIT 1",
        (path,), one=True,
    )
    return int(row["device_id"]) if row else None


def mine(account):
    """Everything the restore page needs for one signed-in person."""
    state = settings()
    prefixes = _scopes_for(account)
    used = _used_today(account)
    requests = [
        dict(row)
        for row in db.q(
            "SELECT id,relative_path,destination,status,created_at,completed_at,message "
            "FROM restore_requests WHERE requested_by=? ORDER BY id DESC LIMIT 50",
            (account,),
        )
    ]
    return {
        "enabled": state["enabled"],
        "account": account,
        "window_days": state["window_days"],
        "daily_files": state["daily_files"],
        "approval_over": state["approval_over"],
        "folder": state["folder"],
        "scopes": prefixes,
        "used_today": used,
        "remaining_today": max(0, state["daily_files"] - used),
        "items": recoverable(account) if state["enabled"] else [],
        "requests": requests,
    }


def request_restore(account, paths, actor=None):
    """Queue a restore for this person. Above the daily allowance it waits for an approver."""
    state = settings()
    if not state["enabled"]:
        raise ValueError("Self-service restore is switched off.")
    prefixes = _scopes_for(account)
    if not prefixes:
        raise ValueError("No folders are mapped to your account. Ask IT to map the folders you own.")
    if not isinstance(paths, (list, tuple)) or not paths:
        raise ValueError("Choose at least one file to bring back.")
    if len(paths) > 50:
        raise ValueError("Choose at most 50 files at a time.")
    wanted, refused = [], []
    for value in paths:
        path = str(value or "").strip().replace("\\", "/").strip("/")
        if ".." in path.split("/") or not _under(path, prefixes):  # no climbing out of a scope
            refused.append(path)
            continue
        if path not in wanted:
            wanted.append(path)
    if refused:
        audit.log(account, "restore.refused", refused[0][:200],
                  f"{len(refused)} path(s) outside this account's scopes")
        raise ValueError("One of those files is outside the folders mapped to your account.")
    if not wanted:
        raise ValueError("Choose at least one file to bring back.")
    used = _used_today(account)
    status = "awaiting_approval" if used + len(wanted) > state["approval_over"] else "pending"
    taken = _open_destinations()
    created = []
    for path in wanted:
        device_id = _device_for(path)
        if device_id is None:
            raise ValueError("That file has no stored copy on any file server yet.")
        destination = _destination(path, state["folder"], taken)
        taken.add(destination.lower())
        identifier = db.q(
            "INSERT INTO restore_requests (requested_by,device_id,relative_path,destination,status,"
            "created_at,message) VALUES (?,?,?,?,?,?,?) RETURNING id",
            (account, device_id, path, destination, status, audit.now(), ""),
            one=True,
        )["id"]
        created.append(identifier)
    audit.log(account, "restore.request", f"{len(created)} file(s)",
              f"status={status}, first={wanted[0][:200]}")
    return {
        "created": created,
        "status": status,
        "awaiting_approval": status == "awaiting_approval",
        "daily_files": state["daily_files"],
        "approval_over": state["approval_over"],
        "message": (
            f"{len(created)} file(s) queued for the file server."
            if status == "pending"
            else f"{len(created)} file(s) need an approver: you have used {used} of {state['daily_files']} today."
        ),
    }


def pending_for_device(device_id):
    """Requests the file server should perform now. The worker de-duplicates by request id.

    A scheduled restore verification rides this same list, so it reaches the worker even when
    staff self-service is switched off: it is the hospital's own evidence, not a person's request.
    """
    row = _row()
    if not row["enabled"]:
        rows = db.q(
            "SELECT id,relative_path,destination FROM restore_requests "
            "WHERE device_id=? AND status='pending' AND kind='verification' ORDER BY id LIMIT 20",
            (device_id,),
        )
    else:
        rows = db.q(
            "SELECT id,relative_path,destination FROM restore_requests "
            "WHERE device_id=? AND status='pending' ORDER BY id LIMIT 20",
            (device_id,),
        )
    return [
        {"id": int(r["id"]), "relativePath": r["relative_path"], "destination": r["destination"]}
        for r in rows
    ]


def record_result(request_id, status, message, device_id=None):
    """The worker's word on one request. Only a finished state is accepted."""
    if status not in ("done", "failed"):
        raise ValueError("A restore result is either done or failed.")
    row = db.q("SELECT * FROM restore_requests WHERE id=?", (request_id,), one=True)
    if not row:
        raise ValueError("Unknown restore request.")
    if device_id is not None and int(row["device_id"]) != int(device_id):
        raise ValueError("That restore request belongs to another device.")
    if row["status"] in ("done", "failed", "rejected"):
        return {"ok": True, "ignored": True}
    db.q(
        "UPDATE restore_requests SET status=?,message=?,completed_at=? WHERE id=?",
        (status, str(message or "")[:2000], audit.now(), request_id),
    )
    audit.log(row["requested_by"], "restore.result", row["relative_path"][:200],
              f"{status}: {str(message or '')[:300]}")
    return {"ok": True}


def decide(request_id, approve, actor):
    row = db.q("SELECT * FROM restore_requests WHERE id=?", (request_id,), one=True)
    if not row:
        raise ValueError("Unknown restore request.")
    if row["status"] != "awaiting_approval":
        raise ValueError("That request is not waiting for a decision.")
    status = "pending" if approve else "rejected"
    db.q(
        "UPDATE restore_requests SET status=?,decided_by=?,decided_at=? WHERE id=?",
        (status, actor, audit.now(), request_id),
    )
    audit.log(actor, "restore.decision", row["relative_path"][:200],
              f"{'approved' if approve else 'rejected'} for {row['requested_by']}")
    return {"id": request_id, "status": status}


def listing(status=None, limit=100):
    """What an approver needs: everything waiting, everything recent."""
    if status:
        rows = db.q(
            "SELECT * FROM restore_requests WHERE status=? ORDER BY id DESC LIMIT ?",
            (status, limit),
        )
    else:
        rows = db.q("SELECT * FROM restore_requests ORDER BY id DESC LIMIT ?", (limit,))
    return [dict(row) for row in rows]
