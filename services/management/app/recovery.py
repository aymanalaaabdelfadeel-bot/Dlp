"""Metadata from locally configured recovery agents. No content or remote restore commands."""

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta

from flask import current_app, g, jsonify, request

from . import approvals, audit, db, payloads, signals


def _threshold():
    """The silence threshold the console and the alert mail share."""
    from .alerts import offline_seconds

    return offline_seconds()


KINDS = {
    "version_captured", "restored", "restore_failed", "restore_conflict",
    "loop_suppressed", "delete_observed", "scan_failed", "delete_approved",
}


def validate_event(value):
    if not isinstance(value, dict):
        raise ValueError("Each recovery event must be an object.")
    # An allow-list, not a filter: a field nobody defined is refused so it cannot travel unnoticed.
    payloads.strict(value, payloads.RECOVERY_EVENT, "recovery event")
    event_id = value.get("eventId", "")
    if not isinstance(event_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", event_id):
        raise ValueError("Invalid recovery event ID.")
    kind = value.get("kind")
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError("Unknown recovery event kind.")
    path = value.get("relativePath", "")
    if not isinstance(path, str) or len(path) > 4000 or "\x00" in path or ":" in path:
        raise ValueError("Invalid relative recovery path.")
    path = path.replace("\\", "/")
    if (not path and kind != "scan_failed") or (path and any(p in ("", ".", "..") for p in path.split("/"))):
        raise ValueError("Recovery paths must stay below the configured folder.")
    digest = value.get("sha256")
    version = value.get("versionId")
    if digest is not None and (not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)):
        raise ValueError("Invalid SHA-256 digest.")
    if version is not None and (not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", version)):
        raise ValueError("Invalid version ID.")
    grant = value.get("grantId")
    if grant is not None and (not isinstance(grant, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", grant)):
        raise ValueError("Invalid purge grant ID.")
    if kind == "delete_approved" and not grant:
        raise ValueError("An approved-delete event needs its grant ID.")
    size = value.get("bytes")
    if size is not None and (type(size) is not int or not 0 <= size <= 1024**4):
        raise ValueError("Invalid version size.")
    if kind in {"version_captured", "restored"} and (not digest or not version or size is None):
        raise ValueError("Verified capture and restore events require a version, hash, and size.")
    try:
        timestamp = datetime.fromisoformat(str(value.get("ts", "")).replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            raise ValueError
        timestamp = timestamp.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (TypeError, ValueError):
        raise ValueError("Use a timezone-aware recovery timestamp.") from None
    message = value.get("message", "")
    if not isinstance(message, str) or len(message) > 1000:
        raise ValueError("Recovery messages must be at most 1000 characters.")
    entropy = value.get("entropy")
    if entropy is not None and (type(entropy) not in (int, float) or not 0 <= float(entropy) <= 8):
        raise ValueError("An entropy sample must be a number between 0 and 8.")
    return event_id, timestamp, kind, path, version, digest, size, message, grant, entropy


def ingest(device, payload):
    items = payload.get("events")
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        return jsonify(error="Send between 1 and 100 recovery events."), 400
    try:
        validated = [validate_event(item) for item in items]
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    window = int(current_app.config.get("SCAN_FAILED_DEDUPE_MINUTES", 15) or 0)
    cutoff = (datetime.now(UTC) - timedelta(minutes=window)).isoformat(timespec="seconds").replace("+00:00", "Z")
    for event_id, timestamp, kind, path, version, digest, size, message, grant, entropy in validated:
        key = hashlib.sha256(f"recovery:{device['id']}:{event_id}".encode()).hexdigest()
        try:
            with db.transaction():
                if db.q("SELECT id FROM recovery_events WHERE event_key=?", (key,), one=True):
                    continue
                # The same file failing to be copied for the same reason, every scan, is one problem
                # that persists, not a new one every fifteen minutes. The first is recorded and the
                # repeats inside the window are dropped, so the issue count stays readable.
                if window > 0 and kind == "scan_failed" and db.q(
                    "SELECT id FROM recovery_events WHERE device_id=? AND kind='scan_failed' "
                    "AND relative_path=? AND message=? AND received_at>=?",
                    (device["id"], path, message, cutoff), one=True,
                ):
                    continue
                db.q(
                    "INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,version_id,sha256,bytes,grant_id,message,received_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (key, timestamp, device["id"], kind, path, version, digest, size, grant, message,
                     audit.now()),
                )
                if kind == "delete_approved" and grant:
                    _mark_applied(grant, device["id"])
                if kind != "version_captured":
                    audit.log(device["hostname"], "recovery." + kind, path or "scan", kind)
                elif entropy is not None:
                    # The worker measured the captured bytes, so the console gets a second, independent
                    # signal on the same event. It only adds confidence: one high-entropy file is a
                    # backup archive as easily as it is a crime.
                    signals.record(
                        device["hostname"],
                        {
                            "kind": "entropy",
                            "file": path,
                            "confidence": float(entropy),
                            "detail": f"captured content measured {float(entropy):.2f} bits per byte",
                        },
                        source="recovery-worker",
                    )
        except db.IntegrityError:
            if not db.q("SELECT id FROM recovery_events WHERE event_key=?", (key,), one=True):
                raise
    return jsonify(stored=len(validated))


def overview():
    search = request.args.get("q", "")[:100]
    where, params = "", ()
    if search:
        where, params = "WHERE (r.relative_path LIKE ? OR d.hostname LIKE ?)", (f"%{search}%", f"%{search}%")
    items = db.q(
        "SELECT r.id,r.ts,d.hostname AS device,r.kind,r.relative_path,r.version_id,r.sha256,r.bytes,r.message "
        "FROM recovery_events r JOIN devices d ON d.id=r.device_id " + where + " ORDER BY r.id DESC LIMIT 200", params,
    )
    counts = {r["kind"]: r["c"] for r in db.q("SELECT kind,COUNT(*) AS c FROM recovery_events GROUP BY kind")}
    return jsonify(
        items=[dict(row) for row in items],
        agents=[
            {**dict(row), "online": row["reported_at"] >= audit.since(_threshold())}
            for row in db.q(
                "SELECT r.*,d.hostname AS device FROM recovery_agents r "
                "JOIN devices d ON d.id=r.device_id ORDER BY r.host_name"
            )
        ],
        stats={"versions": counts.get("version_captured", 0), "restored": counts.get("restored", 0),
               "issues": sum(counts.get(k, 0) for k in ("restore_failed", "restore_conflict", "loop_suppressed", "scan_failed"))},
        updated_at=audit.now(),
    )


def ingest_status(device, payload):
    """Self-reported local policy; this endpoint never issues a restore command."""
    mode = payload.get("mode")
    host = payload.get("hostName")
    root = payload.get("protectedRoot")
    status = payload.get("monitoringStatus")
    message = payload.get("message", "")
    if not isinstance(mode, str) or mode not in {"monitoring", "recovery"}:
        return jsonify(error="Invalid recovery mode."), 400
    if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,63}", host):
        return jsonify(error="Invalid recovery host."), 400
    if (not isinstance(root, str) or not 1 < len(root) <= 400
            or any(ord(char) < 32 for char in root)):
        return jsonify(error="Invalid protected root."), 400
    if not isinstance(status, str) or status not in {"starting", "healthy", "degraded"}:
        return jsonify(error="Invalid recovery status."), 400
    if not isinstance(message, str) or len(message) > 1000:
        return jsonify(error="Invalid recovery status message."), 400
    with db.transaction():
        # Lock the existing parent row so concurrent reports cannot race the first insert.
        lock = " FOR UPDATE" if g.db_driver != "sqlite" else ""
        db.q("SELECT id FROM devices WHERE id=?" + lock, (device["id"],), one=True)
        previous = db.q("SELECT mode FROM recovery_agents WHERE device_id=?", (device["id"],), one=True)
        if previous:
            db.q(
                "UPDATE recovery_agents SET host_name=?,mode=?,protected_root=?,monitoring_status=?,message=?,reported_at=? WHERE device_id=?",
                (host, mode, root, status, message, audit.now(), device["id"]),
            )
        else:
            db.q(
                "INSERT INTO recovery_agents (device_id,host_name,mode,protected_root,monitoring_status,message,reported_at) VALUES (?,?,?,?,?,?,?)",
                (device["id"], host, mode, root, status, message, audit.now()),
            )
        if not previous or previous["mode"] != mode:
            audit.log(device["hostname"], "recovery.mode_reported", mode)
    return jsonify(ok=True)



def _valid_purge_path(path):
    """A relative path inside the protected folder; the same shape the agent accepts."""
    if not isinstance(path, str) or not 0 < len(path) <= 4000 or "\x00" in path or ":" in path:
        return False
    return all(part not in ("", ".", "..") for part in path.replace("\\", "/").split("/"))


def _expiry(minutes):
    return (datetime.now(UTC) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def active_purges(device_id):
    """Grants this device may still apply. Delivery is not consumption: the agent reports back when it purges."""
    rows = db.q(
        "SELECT grant_key,relative_path,expires_at FROM recovery_purges "
        "WHERE device_id=? AND state='approved' AND expires_at>? ORDER BY id",
        (device_id, audit.now()),
    )
    return [{"id": r["grant_key"], "path": r["relative_path"], "expires_at": r["expires_at"]} for r in rows]


def purge_listing():
    rows = db.q(
        "SELECT p.grant_key,p.ts,d.hostname AS device,p.relative_path,p.reason,p.actor,p.expires_at,p.state,p.applied_at "
        "FROM recovery_purges p JOIN devices d ON d.id=p.device_id ORDER BY p.id DESC LIMIT 100"
    )
    return jsonify(
        items=[dict(row) for row in rows],
        enabled=current_app.config["ENABLE_APPROVED_DELETE"],
        now=audit.now(),
    )


def approve_purge(payload, actor):
    """Authorise one file for deletion without recovery. The console never deletes anything itself."""
    if not current_app.config["ENABLE_APPROVED_DELETE"]:
        return jsonify(error="Approved delete is switched off on this console."), 403
    device, path = payload.get("device"), payload.get("path")
    reason = str(payload.get("reason", "")).strip()
    try:
        minutes = int(payload.get("minutes", 60))
    except (TypeError, ValueError):
        return jsonify(error="Use whole minutes between 1 and 1440."), 400
    if not isinstance(device, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,63}", device):
        return jsonify(error="Choose a registered device."), 400
    if not _valid_purge_path(path):
        return jsonify(error="Use a relative file path inside the protected folder."), 400
    if not 3 <= len(reason) <= 200:
        return jsonify(error="Give a short reason (3-200 characters)."), 400
    if not 1 <= minutes <= 1440:
        return jsonify(error="Use whole minutes between 1 and 1440."), 400
    target = db.q("SELECT id FROM devices WHERE hostname=?", (device,), one=True)
    if not target:
        return jsonify(error="That device is not registered."), 404
    key, expires = secrets.token_hex(16), _expiry(minutes)
    with db.transaction():
        db.q(
            "INSERT INTO recovery_purges (grant_key,ts,device_id,relative_path,reason,actor,expires_at,state) "
            "VALUES (?,?,?,?,?,?,?,'approved')",
            (key, audit.now(), target["id"], path, reason, actor, expires),
        )
        # The same grant is a one-use approval: the request ID is the grant key, so consumption is
        # decided by one state machine and a second apply of the same grant cannot win a race.
        approvals.request_approval(
            "purge",
            {"device": device, "path": path, "minutes": minutes},
            actor,
            request_id=key,
            minutes=minutes,
        )
        audit.log(actor, "recovery.purge.approve", f"{device}:{path}", f"{minutes}m")
    return jsonify(grant_key=key, expires_at=expires), 201


def revoke_purge(grant_key, actor):
    if not isinstance(grant_key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", grant_key):
        return jsonify(error="Unknown grant."), 404
    with db.transaction():
        if not db.q("UPDATE recovery_purges SET state='revoked' WHERE grant_key=? AND state='approved'", (grant_key,)):
            return jsonify(error="No active grant with that key."), 404
        try:
            approvals.revoke(grant_key, actor)
        except approvals.ApprovalError:
            # The grant row is the authority for what the device may apply; the approval is the
            # record that it was revoked. A grant without one (an older row) still revokes.
            pass
        audit.log(actor, "recovery.purge.revoke", grant_key)
    return jsonify(ok=True)


def _mark_applied(grant_key, device_id):
    """The agent reported the delete. Consume the approval, then record it on the grant.

    The conditional UPDATE on the approval is what makes two simultaneous reports of the same
    grant produce one application: the second consume finds the approval already used.
    """
    try:
        approvals.consume(grant_key, f"agent:{device_id}")
    except approvals.ApprovalError:
        return False
    db.q(
        "UPDATE recovery_purges SET state='applied',applied_at=? WHERE grant_key=? AND device_id=? AND state='approved'",
        (audit.now(), grant_key, device_id),
    )
    return True
