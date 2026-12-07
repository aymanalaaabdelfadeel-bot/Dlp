"""Scheduled restore verification: prove a stored copy still comes back, on a calendar.

A recovery copy nobody has ever restored is a promise, not evidence. EHA-IMT-12 asks for a restore
verification plan, and IMT.12's third evidence item is the log of it. So the console picks one
stored version on a cadence, asks the file server's recovery worker to restore it to a verification
folder, and records what came back.

It rides the restore path that already exists: the request goes to the worker on the heartbeat in the
same list as a staff restore, marked as a verification, and the worker reports the outcome back the
same way. No new worker code, and nothing about the file itself reaches the console.
"""

from datetime import datetime, timedelta

from . import audit, db, refusals

DEFAULT_DAYS = 90  # quarterly
MIN_DAYS, MAX_DAYS = 7, 365
DEFAULT_FOLDER = "FileGuard-Verification"
ACTOR = "FileGuard verification"
PENDING = ("pending", "sent")


def _row():
    row = db.q("SELECT * FROM verify_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO verify_settings (id,enabled,cadence_days,folder,updated_at,updated_by) "
            "VALUES (1,0,?,?,'','')",
            (DEFAULT_DAYS, DEFAULT_FOLDER),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM verify_settings WHERE id=1", one=True)


def current():
    row = _row()
    last = db.q(
        "SELECT * FROM restore_requests WHERE kind='verification' AND completed_at IS NOT NULL "
        "ORDER BY id DESC LIMIT 1",
        one=True,
    )
    waiting = db.q(
        "SELECT COUNT(*) AS c FROM restore_requests WHERE kind='verification' AND status IN (?,?)",
        PENDING,
        one=True,
    )
    last_at = str(last["completed_at"]) if last else ""
    return {
        "enabled": bool(row["enabled"]),
        "cadence_days": int(row["cadence_days"]),
        "folder": row["folder"],
        "last_run": last_at,
        "last_result": (last["status"] if last else ""),
        "last_path": (last["relative_path"] if last else ""),
        "last_message": (str(last["message"] or "")[:300] if last else ""),
        "waiting": int(waiting["c"] or 0),
        "next_due": _next_due(row, last_at),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "min_days": MIN_DAYS,
        "max_days": MAX_DAYS,
    }


def _next_due(row, last_at):
    if not row["enabled"]:
        return ""
    if not last_at:
        return "now"
    try:
        start = datetime.fromisoformat(str(last_at).replace("Z", "+00:00"))
    except ValueError:
        return "now"
    return (start + timedelta(days=int(row["cadence_days"]))).strftime("%Y-%m-%d %H:%M UTC")


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the verification settings as a JSON object.")
    try:
        days = int(payload.get("cadence_days", DEFAULT_DAYS))
    except (TypeError, ValueError):
        raise ValueError("The cadence must be a whole number of days.") from None
    if not MIN_DAYS <= days <= MAX_DAYS:
        raise refusals.Refusal(
            "verify.cadence_out_of_range", f"The cadence must be {MIN_DAYS}-{MAX_DAYS} days.",
            low=MIN_DAYS, high=MAX_DAYS,
        )
    folder = str(payload.get("folder", DEFAULT_FOLDER)).strip()[:200] or DEFAULT_FOLDER
    if "\\" in folder or ":" in folder or folder.startswith("/") or ".." in folder:
        raise ValueError("The verification folder is a name beside the original file, not a path.")
    return {"enabled": 1 if payload.get("enabled") else 0, "cadence_days": days, "folder": folder}


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE verify_settings SET enabled=?,cadence_days=?,folder=?,updated_at=?,updated_by=? "
            "WHERE id=1",
            (values["enabled"], values["cadence_days"], values["folder"], audit.now(), actor),
        )
        audit.log(
            actor,
            "verify.settings.save",
            "on" if values["enabled"] else "off",
            f"every {values['cadence_days']} days into {values['folder']}",
        )
    return current()


def _candidate():
    """One stored copy to bring back: the newest one on a machine that is still reporting."""
    row = db.q(
        "SELECT r.relative_path, r.device_id, d.hostname FROM recovery_events r "
        "JOIN devices d ON d.id=r.device_id WHERE r.kind='version_captured' "
        "AND d.last_seen >= ? ORDER BY r.id DESC LIMIT 1",
        (audit.since(86400),),
        one=True,
    )
    if not row:
        row = db.q(
            "SELECT r.relative_path, r.device_id, d.hostname FROM recovery_events r "
            "JOIN devices d ON d.id=r.device_id WHERE r.kind='version_captured' "
            "ORDER BY r.id DESC LIMIT 1",
            one=True,
        )
    return dict(row) if row else None


def queue(actor=ACTOR):
    """Ask the worker to restore one stored copy to the verification folder."""
    settings = current()
    if settings["waiting"]:
        raise ValueError("A verification is already waiting for the file server.")
    candidate = _candidate()
    if not candidate:
        raise ValueError("There is no stored copy to verify yet: no file has been captured.")
    request_id = db.q(
        "INSERT INTO restore_requests (requested_by,device_id,relative_path,destination,status,"
        "created_at,message,kind) VALUES (?,?,?,?,'pending',?,'', 'verification') RETURNING id",
        (actor, candidate["device_id"], candidate["relative_path"], settings["folder"], audit.now()),
        one=True,
    )["id"]
    audit.log(
        actor,
        "verify.queued",
        str(candidate["relative_path"])[:200],
        f"request {request_id} on {candidate['hostname']} into {settings['folder']}",
    )
    return int(request_id)


def record_result(request_id, status, message):
    """The worker's word on a verification. The request row itself is the log entry."""
    row = db.q(
        "SELECT * FROM restore_requests WHERE id=? AND kind='verification'", (request_id,), one=True
    )
    if not row:
        return None
    audit.log(
        ACTOR,
        "verify.result",
        str(row["relative_path"])[:200],
        f"{status}: {str(message or '')[:300]}",
    )
    return status


def check_once():
    """Called from the background worker: queue a verification when the calendar says so."""
    settings = current()
    if not settings["enabled"] or settings["waiting"]:
        return None
    if settings["last_run"]:
        try:
            last = datetime.fromisoformat(str(settings["last_run"]).replace("Z", "+00:00"))
        except ValueError:
            last = None
        if last is not None:
            now = datetime.now(last.tzinfo) if last.tzinfo else datetime.utcnow()
            if now - last < timedelta(days=int(settings["cadence_days"])):
                return None
    try:
        return queue()
    except ValueError:
        return None


def log(limit=20):
    """The log a surveyor reads: every verification, when it ran, and what came back."""
    rows = db.q(
        "SELECT r.id, r.created_at, r.completed_at, r.status, r.relative_path, r.message, d.hostname "
        "FROM restore_requests r LEFT JOIN devices d ON d.id=r.device_id "
        "WHERE r.kind='verification' ORDER BY r.id DESC LIMIT ?",
        (limit,),
    )
    return [
        {
            "id": int(row["id"]),
            "queued_at": str(row["created_at"])[:16].replace("T", " "),
            "finished_at": str(row["completed_at"] or "")[:16].replace("T", " "),
            "status": row["status"],
            "path": str(row["relative_path"])[-60:],
            "server": row["hostname"] or "-",
            "message": str(row["message"] or "")[:200],
        }
        for row in rows
    ]


def summary(days):
    """The counts the pack and the weekly report print."""
    since = audit.since(days * 86400)
    rows = db.q(
        "SELECT status, COUNT(*) AS c FROM restore_requests WHERE kind='verification' "
        "AND created_at>=? GROUP BY status",
        (since,),
    )
    counts = {row["status"]: int(row["c"]) for row in rows}
    done = counts.get("done", 0)
    failed = counts.get("failed", 0)
    last = db.q(
        "SELECT completed_at,relative_path,message,status FROM restore_requests "
        "WHERE kind='verification' AND completed_at IS NOT NULL ORDER BY id DESC LIMIT 1",
        one=True,
    )
    return {
        "runs": done + failed,
        "passed": done,
        "failed": failed,
        "waiting": sum(counts.get(state, 0) for state in PENDING),
        "last_when": str(last["completed_at"])[:16].replace("T", " ") if last else "",
        "last_result": (last["status"] if last else ""),
        "last_path": (str(last["relative_path"])[-60:] if last else ""),
    }
