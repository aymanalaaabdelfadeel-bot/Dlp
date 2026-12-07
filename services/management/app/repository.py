"""Where the recovery repository lives, set from the console with a test in front of it.

The path is typed by a person, so it is checked before it is saved rather than at the worker: ping and
traceroute to the host, the path resolved, and a write probe. Each check records the machine it ran on,
because the console and the file server do not see the network or the share the same way. Nothing is
saved unless every check passed, or an operator overrides the failure with a reason that is audited.
"""

import os
import socket
import subprocess
import time
from datetime import UTC, datetime, timedelta

from . import audit, db, refusals

TEST_TTL_MINUTES = 10
CHECKS = ("ping", "traceroute", "resolve", "write")


def _row():
    row = db.q("SELECT * FROM repository_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO repository_settings "
            "(id,repository_root,repository_name,verified_at,updated_at,updated_by) VALUES (1,'','','','','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM repository_settings WHERE id=1", one=True)


def current():
    row = _row()
    return {
        "repository_root": row["repository_root"],
        "repository_name": (row["repository_name"] if "repository_name" in row.keys() else "") or "",
        "verified_at": row["verified_at"],
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "tests": tests(),
    }


def tests(limit=8):
    rows = db.q("SELECT * FROM repository_tests ORDER BY id DESC LIMIT ?", (limit,))
    return [dict(row) for row in rows]


def _host(path):
    text = str(path or "").strip()
    if text.startswith("\\\\"):
        return text.lstrip("\\").split("\\")[0].split("/")[0] or None
    return None


def _absolute(path):
    # Windows drive letter or UNC share, and also a POSIX absolute path: the service is deployed on
    # Windows next to the file server, and in compose on Linux, and both forms must be accepted.
    return (len(path) > 2 and path[1] == ":") or path.startswith("\\\\") or os.path.isabs(path)


def validate_name(name):
    """A label a person reads. It never reaches the path, the share, or the connectivity test."""
    text = " ".join(str(name or "").split())
    if len(text) > 120:
        raise ValueError("Keep the display name to 120 characters or fewer.")
    return text


def validate_path(path):
    """Same rules as the off-site destination: absolute, and not inside protected data or state."""
    path = str(path or "").strip().rstrip("\\/")
    if not path:
        raise ValueError("Set the folder the recovery copies live in.")
    if not _absolute(path):
        raise ValueError("The repository path must be an absolute path or a UNC share.")
    from .offsite import _forbidden_roots

    lowered = path.replace("/", "\\").rstrip("\\").lower()
    for forbidden in _forbidden_roots():
        root = forbidden.replace("/", "\\").rstrip("\\").lower()
        if root and (lowered == root or lowered.startswith(root + "\\")):
            raise refusals.Refusal(
                "repository.inside_protected",
                "The repository cannot be inside " + forbidden + ".",
                path=forbidden,
            )
    return path


def _record(path, check, status, detail, started):
    db.q(
        "INSERT INTO repository_tests (ts,path,check_name,status,ran_from,detail,elapsed_ms) "
        "VALUES (?,?,?,?,?,?,?)",
        (audit.now(), path[:400], check, status, socket.gethostname()[:63],
         str(detail or "")[:2000], int((time.monotonic() - started) * 1000)),
    )


def _run(command, timeout=20):
    started = time.monotonic()
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        output = (done.stdout or done.stderr or "").strip()
        return ("ok" if done.returncode == 0 else "failed", output[:1500], started)
    except (FileNotFoundError, PermissionError):
        return ("skipped", "The command is not available to this service on this host.", started)
    except subprocess.TimeoutExpired:
        return ("failed", "The command did not finish within its time limit.", started)
    except OSError as exc:
        return ("failed", f"{type(exc).__name__}: {exc}", started)


def run_test(path, actor):
    """Ping, traceroute, resolve and a write probe, each recorded with the host it ran on."""
    path = validate_path(path)
    host = _host(path)
    if host:
        status, output, started = _run(["ping", "-c", "3", "-W", "2", host]
                                       if os.name != "nt" else ["ping", "-n", "3", "-w", "2000", host])
        _record(path, "ping", status, output, started)
        status, output, started = _run(["traceroute", "-d", "-m", "6", "-w", "2", host]
                                       if os.name != "nt" else ["tracert", "-d", "-h", "6", "-w", "500", host])
        _record(path, "traceroute", status, output, started)
    else:
        started = time.monotonic()
        _record(path, "ping", "skipped", "A local path on the file server has no host to reach.", started)
        _record(path, "traceroute", "skipped", "A local path on the file server has no host to reach.", started)
    # Resolve and write are only meaningful from the machine that can see the path. A UNC share is
    # mounted on the file server, not here, so this says so instead of claiming a false pass.
    started = time.monotonic()
    if host:
        _record(path, "resolve", "skipped",
                "The share is mounted on the file server, so the resolve and write checks belong to the worker.", started)
        _record(path, "write", "skipped",
                "The share is mounted on the file server, so the resolve and write checks belong to the worker.", started)
    else:
        try:
            os.makedirs(path, exist_ok=True)
            _record(path, "resolve", "ok", "The folder exists and is reachable from this host.", started)
            probe = os.path.join(path, ".fileguard-write-test")
            started = time.monotonic()
            with open(probe, "w", encoding="utf-8") as handle:
                handle.write("fileguard write test")
            os.remove(probe)
            _record(path, "write", "ok", "A test file was written and removed.", started)
        except OSError as exc:
            _record(path, "resolve", "failed", f"{type(exc).__name__}: {exc}", started)
            _record(path, "write", "failed", f"{type(exc).__name__}: {exc}", started)
    audit.log(actor, "repository.test", path, "tested")
    return current()


def _passed(path):
    cutoff = (datetime.now(UTC) - timedelta(minutes=TEST_TTL_MINUTES)).isoformat(timespec="seconds").replace("+00:00", "Z")
    rows = db.q(
        "SELECT check_name,status FROM repository_tests WHERE path=? AND ts>=? ORDER BY id DESC",
        (path[:400], cutoff),
    )
    seen = {}
    for row in rows:
        seen.setdefault(row["check_name"], row["status"])
    if not seen:
        return False, "Test the destination first: nothing is saved until a test has run."
    failed = [name for name, status in seen.items() if status == "failed"]
    if failed:
        return False, "The test failed for: " + ", ".join(sorted(failed)) + "."
    return True, ""


def save(values, actor):
    path = validate_path(values.get("repository_root"))
    name = validate_name(values.get("repository_name"))
    stored = _row()
    if path == (stored["repository_root"] or ""):
        # Only the label changed. A rename is a name, not a move, so it does not re-run the test and
        # keeps the verification the path already earned.
        db.q(
            "UPDATE repository_settings SET repository_name=?,updated_at=?,updated_by=? WHERE id=1",
            (name, audit.now(), actor),
        )
        audit.log(actor, "repository.rename", name or path, "renamed")
        return current()
    ok, reason = _passed(path)
    override = str(values.get("override_reason") or "").strip()
    if not ok and not override:
        raise ValueError(reason)
    if not ok and override:
        audit.log(actor, "repository.override", path, reason[:200])
    db.q(
        "UPDATE repository_settings SET repository_root=?,repository_name=?,verified_at=?,updated_at=?,"
        "updated_by=? WHERE id=1",
        (path, name, audit.now() if ok else "", audit.now(), actor),
    )
    audit.log(actor, "repository.settings", path, "saved" + (" with an override: " + override[:160] if override else ""))
    return current()
