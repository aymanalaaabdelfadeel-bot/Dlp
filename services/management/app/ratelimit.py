"""A fixed-window limiter for the three endpoints that face the network.

This is not the per-account lockout on the login form: it is per source address, so a password spray
across many user names, a flood of enrollment attempts with a wrong token, and the Sophos ingest used
as a free write are all cut off before they reach the database. State lives in the application, so a
restart clears it; that is enough for a console that sits behind one front door.

Behind the bundled reverse proxy every request arrives from the proxy, so TRUST_PROXY_HEADERS=1 makes
the limiter use the first X-Forwarded-For address instead. Only turn that on when the proxy is the one
writing the header.
"""

import time

from flask import current_app, request


def _state():
    return current_app.extensions.setdefault("ratelimit", {})


def client_key():
    if current_app.config.get("TRUST_PROXY_HEADERS"):
        forwarded = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return request.remote_addr or "-"


def allow(bucket):
    """True when this source may make one more request in the bucket's window."""
    limit = int(current_app.config.get(f"RATE_LIMIT_{bucket.upper()}", 0) or 0)
    window = int(current_app.config.get(f"RATE_LIMIT_{bucket.upper()}_WINDOW", 300) or 300)
    if limit <= 0:
        return True
    now = time.monotonic()
    key = (bucket, client_key())
    state = _state()
    hits = [stamp for stamp in state.get(key, []) if now - stamp < window]
    allowed = len(hits) < limit
    if allowed:
        hits.append(now)
    state[key] = hits
    return allowed
