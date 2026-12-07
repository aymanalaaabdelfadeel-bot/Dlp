"""Where the encrypted off-site copy goes, set from the console instead of the installer.

The worker needs three things to keep a copy: a destination, a key file, and a schedule. Setting
them at install time is fine for the first machine and wrong for the second, and wrong again the
first time the destination changes - a new NAS, an external drive that replaces the old one. This
module holds those settings in the console and hands them to the recovery worker on the heartbeat
it already sends.

The key itself is never sent to the console and never stored here: the worker reads it from a file
on the file server. The console only names the path.
"""

import os

from . import audit, db, refusals

MIN_INTERVAL, MAX_INTERVAL = 1, 1440


class UnknownProbe(ValueError):
    """The connectivity test the agent answered does not exist."""


class ForeignProbe(ValueError):
    """The connectivity test belongs to a different enrolled machine."""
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


def _forbidden_roots():
    """Paths the off-site copy may never be placed inside, as this console knows them."""
    roots = []
    share = os.environ.get("HOSPITAL_SHARE_PATH", "").strip()
    if share:
        roots.append(share)
    state = os.environ.get("FILEGUARD_STATE_ROOT", "").strip()
    if state:
        roots.append(state)
    return roots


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
    if destination:
        # The copy must not land inside the protected data or the agent's own state. Both would be
        # captured back into the repository it copies from, doubling the data and, in the state case,
        # copying the agent's own lock and manifest.
        lowered = destination.replace("/", "\\").rstrip("\\").lower()
        for forbidden in _forbidden_roots():
            root = forbidden.replace("/", "\\").rstrip("\\").lower()
            if root and (lowered == root or lowered.startswith(root + "\\")):
                raise refusals.Refusal(
                    "offsite.inside_protected",
                    "The off-site destination cannot be inside " + forbidden + ".",
                    path=forbidden,
                )
    if not MIN_INTERVAL <= interval <= MAX_INTERVAL:
        raise refusals.Refusal(
            "offsite.interval_out_of_range",
            f"The interval must be between {MIN_INTERVAL} and {MAX_INTERVAL} minutes.",
            low=MIN_INTERVAL, high=MAX_INTERVAL,
        )
    if not 1 <= ceiling <= MAX_FILES_CEILING:
        raise refusals.Refusal(
            "offsite.too_many_objects", f"At most {MAX_FILES_CEILING} objects per run.", limit=MAX_FILES_CEILING
        )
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

# ---------- connectivity tests ----------
#
# Ping and traceroute answer one question before the copy is switched on: can this file server
# reach the destination at all? They run on the file server, not here, because that is the machine
# that will do the copying: a console that can reach the NAS says nothing about the worker.
# The console queues the test on the heartbeat it already receives, and shows what came back.

PROBE_KINDS = ("ping", "traceroute")
PROBE_RECENT = 10


def probe_target(destination):
    """The host part of a destination, or None when it is a local path with no host to test."""
    text = str(destination or "").strip()
    if text.startswith("\\\\"):
        host = text.lstrip("\\").split("\\")[0].split("/")[0]
        return host or None
    return None


def _recovery_device():
    """The file server that holds the off-site copy: the one that reported most recently."""
    row = db.q(
        "SELECT device_id, host_name FROM recovery_agents ORDER BY reported_at DESC LIMIT 1", one=True
    )
    if not row:
        raise ValueError("No recovery agent has reported yet, so there is no file server to test from.")
    return row


def request_probe(kind, destination, actor):
    if kind not in PROBE_KINDS:
        raise ValueError("A connectivity test is either ping or traceroute.")
    host = probe_target(destination)
    if not host:
        raise ValueError(
            "That destination is a local path on the file server, so there is no host to test. "
            "Use a UNC share such as \\\\nas01\\fileguard to test a network destination."
        )
    if len(host) > 200 or not all(c.isalnum() or c in ".-_" for c in host):
        raise ValueError("That share name does not contain a usable host name.")
    device = _recovery_device()
    identifier = db.q(
        "INSERT INTO offsite_probes (kind,destination,target,device_id,status,output,requested_at,"
        "requested_by) VALUES (?,?,?,?,'pending','',?,?) RETURNING id",
        (kind, str(destination)[:400], host, device["device_id"], audit.now(), actor),
        one=True,
    )["id"]
    audit.log(actor, "offsite.probe", f"{kind} {host}", f"queued for {device['host_name']}")
    return {"id": identifier, "kind": kind, "target": host, "device": device["host_name"],
            "status": "pending"}


def pending_probes(device_id):
    rows = db.q(
        "SELECT id,kind,target FROM offsite_probes WHERE device_id=? AND status='pending' "
        "ORDER BY id LIMIT 4",
        (device_id,),
    )
    return [{"id": int(r["id"]), "kind": r["kind"], "target": r["target"]} for r in rows]


def record_probe(probe_id, status, output, device_id=None):
    if status not in ("ok", "failed"):
        raise ValueError("A connectivity test is either ok or failed.")
    row = db.q("SELECT * FROM offsite_probes WHERE id=?", (probe_id,), one=True)
    if not row:
        raise UnknownProbe("Unknown connectivity test.")
    if device_id is not None and int(row["device_id"]) != int(device_id):
        raise ForeignProbe("That test belongs to another device.")
    if row["status"] != "pending":
        return {"ok": True, "ignored": True}
    db.q(
        "UPDATE offsite_probes SET status=?,output=?,finished_at=? WHERE id=?",
        (status, str(output or "")[:4000], audit.now(), probe_id),
    )
    audit.log(row["requested_by"], "offsite.probe.result", f"{row['kind']} {row['target']}", status)
    return {"ok": True}


def probes():
    rows = db.q("SELECT * FROM offsite_probes ORDER BY id DESC LIMIT ?", (PROBE_RECENT,))
    return [dict(row) for row in rows]

