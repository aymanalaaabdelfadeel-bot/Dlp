"""Approvals that are used once: a request ID, a deadline, and an explicit consume.

An approval here is a record with a state, not a boolean. It is created as ``approved`` with a
deadline, can be ``revoked`` before it is used, becomes ``used`` exactly once when someone consumes
it, and turns ``expired`` when its deadline passes. The consume is a single conditional UPDATE, so
two consoles pressing the button at the same moment cannot both win: the second one matches no row.

The request ID is also the idempotency key. Creating with an ID that already exists returns the
record that exists (same ID, same metadata, same answer), and creating with an ID that already
exists but different metadata is a conflict rather than a quiet overwrite: a retried request over a
flaky link must not turn into a second approval for a different file.

This is the shape the console-approved purge needs. The purge grant table stays the record the
device reads; :mod:`app.recovery` creates one of these beside it so consumption is decided in one
place.
"""

import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone

from . import audit, db

DEFAULT_MINUTES = 15
MAX_MINUTES = 1440
_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
_KIND = re.compile(r"[a-z][a-z0-9_.-]{1,40}")
STATES = ("approved", "used", "revoked", "expired")


class ApprovalError(Exception):
    """A refusal with the status and code the console should answer with."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _key(request_id):
    if not isinstance(request_id, str) or not _ID.fullmatch(request_id):
        raise ApprovalError(400, "invalid_request_id", "Use a request ID of 8-64 letters, digits, - or _.")
    return request_id


def _canonical(payload):
    """The same text for the same metadata, whatever order the keys arrived in."""
    if not isinstance(payload, dict):
        raise ApprovalError(400, "invalid_payload", "Send the approval metadata as a JSON object.")
    try:
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        raise ApprovalError(400, "invalid_payload", "The approval metadata must be JSON values.") from None


def _minutes(value):
    if value is None:
        return DEFAULT_MINUTES
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        raise ApprovalError(400, "invalid_minutes", "Use whole minutes between 1 and 1440.") from None
    if not 1 <= minutes <= MAX_MINUTES:
        raise ApprovalError(400, "invalid_minutes", "Use whole minutes between 1 and 1440.")
    return minutes


def _row(request_id):
    return db.q(
        "SELECT request_id,kind,payload_hash,actor,state,created_at,expires_at,consumed_at,consumed_by "
        "FROM approval_requests WHERE request_id=?",
        (request_id,),
        one=True,
    )


def _describe(row):
    return {
        "request_id": row["request_id"],
        "kind": row["kind"],
        "state": row["state"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "consumed_at": row["consumed_at"],
        "consumed_by": row["consumed_by"],
        "actor": row["actor"],
    }


def request_approval(kind, payload, actor, request_id=None, minutes=None):
    """Create an approval, or return the one that already exists for this request ID."""
    if not isinstance(kind, str) or not _KIND.fullmatch(kind):
        raise ApprovalError(400, "invalid_kind", "Use a short lowercase kind such as purge.")
    body = _canonical(payload)
    digest = hashlib.sha256(f"{kind}:{body}".encode()).hexdigest()
    key = _key(request_id) if request_id is not None else secrets.token_hex(16)
    lifetime = _minutes(minutes)
    now = audit.now()
    # The deadline is stored in the same text form as every other timestamp here, so a string
    # comparison against audit.now() is the expiry test on every engine.
    expires = (datetime.now(timezone.utc) + timedelta(minutes=lifetime)).strftime(audit.FMT)
    with db.transaction():
        existing = _row(key)
        if existing is not None:
            if existing["payload_hash"] != digest:
                raise ApprovalError(
                    409,
                    "request_id_reused",
                    "That request ID already belongs to a different approval.",
                )
            return _describe(existing)
        db.q(
            "INSERT INTO approval_requests (request_id,kind,payload_hash,payload,actor,state,created_at,expires_at) "
            "VALUES (?,?,?,?,?,'approved',?,?)",
            (key, kind, digest, body, actor, now, expires),
        )
        audit.log(actor, "approval.request", f"{kind}:{key}", f"{lifetime}m")
    return _describe(_row(key))


def consume(request_id, actor):
    """Use the approval once. The conditional UPDATE is the whole race: one caller changes the row."""
    key = _key(request_id)
    now = audit.now()
    refusal = None
    with db.transaction():
        row = db.q(
            "SELECT request_id,kind,state,expires_at FROM approval_requests WHERE request_id=?",
            (key,),
            one=True,
        )
        if row is None:
            refusal = ApprovalError(404, "unknown_approval", "No approval with that ID.")
        elif row["state"] == "used":
            refusal = ApprovalError(409, "already_used", "That approval has already been used.")
        elif row["state"] == "revoked":
            refusal = ApprovalError(409, "revoked", "That approval was revoked.")
        elif row["state"] == "expired" or row["expires_at"] <= now:
            # Mark it, then refuse. Raising from inside the transaction would roll the mark back.
            db.q(
                "UPDATE approval_requests SET state='expired' WHERE request_id=? AND state='approved'",
                (key,),
            )
            refusal = ApprovalError(410, "expired", "That approval has expired.")
        else:
            changed = db.q(
                "UPDATE approval_requests SET state='used',consumed_at=?,consumed_by=? "
                "WHERE request_id=? AND state='approved' AND expires_at>?",
                (now, actor, key, now),
            )
            if not changed:
                # Someone else consumed it between the read and the update.
                refusal = ApprovalError(409, "already_used", "Another request used that approval first.")
            else:
                audit.log(actor, "approval.consume", f"{row['kind']}:{key}")
    if refusal is not None:
        raise refusal
    return _describe(_row(key))


def revoke(request_id, actor):
    key = _key(request_id)
    with db.transaction():
        row = _row(key)
        if row is None:
            raise ApprovalError(404, "unknown_approval", "No approval with that ID.")
        if row["state"] != "approved":
            raise ApprovalError(409, "not_pending", "Only a pending approval can be revoked.")
        db.q("UPDATE approval_requests SET state='revoked' WHERE request_id=? AND state='approved'", (key,))
        audit.log(actor, "approval.revoke", f"{row['kind']}:{key}")
    return _describe(_row(key))


def describe(request_id):
    row = _row(_key(request_id))
    if row is None:
        raise ApprovalError(404, "unknown_approval", "No approval with that ID.")
    return _describe(row)


def listing(limit=50):
    rows = db.q(
        "SELECT request_id,kind,payload_hash,actor,state,created_at,expires_at,consumed_at,consumed_by "
        "FROM approval_requests ORDER BY id DESC LIMIT ?",
        (max(1, min(int(limit), 200)),),
    )
    return [_describe(row) for row in rows]
