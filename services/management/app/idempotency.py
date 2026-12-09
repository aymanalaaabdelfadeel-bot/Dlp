"""Request-id idempotency for the device API.

An agent that posts an event over a hospital network may not know whether the console received it:
the reply can be lost after the write. Retrying is the only safe move, so the retry must not create a
second record. With an ``X-Request-Id`` header the console claims the ID before doing any work and
replays the stored answer for a repeat of the same request. The same ID with a different body is a
conflict, and an ID that is still being worked on is answered as such rather than run twice.

Without the header every request behaves exactly as before, so an older agent keeps working.
"""

import hashlib
import re
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Response, current_app, jsonify, request

from . import audit, db

ID_HEADER = "X-Request-Id"
_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
KEEP_HOURS = 24


def _key(device_id, request_id):
    return f"{device_id}:{request_id}"


def _prune():
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=KEEP_HOURS)).strftime(audit.FMT)
    db.q("DELETE FROM agent_requests WHERE created_at < ?", (cutoff,))


def _lookup(key):
    return db.q(
        "SELECT body_hash,status,response FROM agent_requests WHERE request_key=?", (key,), one=True
    )


def _claim(key, device_id, digest):
    try:
        db.q(
            "INSERT INTO agent_requests (request_key,device_id,body_hash,status,response,created_at) "
            "VALUES (?,?,?,0,'',?)",
            (key, device_id, digest, audit.now()),
        )
    except db.IntegrityError:
        return False
    return True


def _finish(key, status, body):
    db.q("UPDATE agent_requests SET status=?,response=? WHERE request_key=?", (status, body, key))


def _release(key):
    db.q("DELETE FROM agent_requests WHERE request_key=?", (key,))


def idempotent(view):
    """Wrap an ``agent_required`` view so a repeated request ID replays instead of repeating."""

    @wraps(view)
    def wrapped(dev, *args, **kwargs):
        request_id = (request.headers.get(ID_HEADER) or "").strip()
        if not request_id:
            return view(dev, *args, **kwargs)
        if not _ID.fullmatch(request_id):
            return jsonify(error=f"{ID_HEADER} must be 8-64 letters, digits, - or _."), 400
        digest = hashlib.sha256(request.get_data(cache=True) or b"").hexdigest()
        key = _key(dev["id"], request_id)
        existing = _lookup(key)
        if existing is not None:
            if existing["body_hash"] != digest:
                return jsonify(
                    error="That request ID was already used for a different request.",
                    code="request_id_reused",
                ), 409
            if existing["status"] == 0:
                # The first attempt is still running; do not run it twice.
                return jsonify(
                    error="That request is still being processed.", code="request_in_progress"
                ), 409
            return Response(existing["response"], status=existing["status"], mimetype="application/json")
        _prune()
        if not _claim(key, dev["id"], digest):
            return jsonify(
                error="That request is still being processed.", code="request_in_progress"
            ), 409
        try:
            response = current_app.make_response(view(dev, *args, **kwargs))
        except BaseException:
            # Nothing was stored, so a retry must be allowed to run the request again.
            _release(key)
            raise
        if 200 <= response.status_code < 300:
            _finish(key, response.status_code, response.get_data(as_text=True))
        else:
            # A refusal is deterministic for the same body, and keeping it would make a corrected
            # retry under the same ID impossible. Let the ID go.
            _release(key)
        return response

    return wrapped
