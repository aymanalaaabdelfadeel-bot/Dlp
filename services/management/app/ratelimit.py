"""A fixed-window limiter for the three endpoints that face the network.

This is not the per-account lockout on the login form: it is per source address, so a password spray
across many user names, a flood of enrollment attempts with a wrong token, and the Sophos ingest used
as a free write are all cut off before they reach the database. State lives in the application, so a
restart clears it; that is enough for a console that sits behind one front door.

Behind the bundled reverse proxy every request arrives from the proxy. Set TRUST_PROXY_HEADERS=1 and
TRUSTED_PROXIES to the proxy's address (comma-separated IPs or CIDRs, for example 172.18.0.0/16) and
the limiter reads the real client from X-Forwarded-For. The header is believed only when the request
itself came from a trusted proxy, and the list is read from the right: the first address that is not a
trusted proxy is the client. Anything a visitor writes at the left of the header is ignored. With
TRUST_PROXY_HEADERS=1 but no TRUSTED_PROXIES the header is not believed at all.
"""

import ipaddress
import time

from flask import current_app, request


def _state():
    return current_app.extensions.setdefault("ratelimit", {})


def _networks():
    found = []
    for item in str(current_app.config.get("TRUSTED_PROXIES", "") or "").split(","):
        item = item.strip()
        if item:
            try:
                found.append(ipaddress.ip_network(item, strict=False))
            except ValueError:
                continue
    return found


def _is_trusted(address, networks):
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in network for network in networks)


def client_key():
    """The address to count against: the real client when a trusted proxy vouches for it."""
    peer = request.remote_addr or "-"
    if not current_app.config.get("TRUST_PROXY_HEADERS"):
        return peer
    networks = _networks()
    if not networks or not _is_trusted(peer, networks):
        return peer
    chain = [part.strip() for part in (request.headers.get("X-Forwarded-For") or "").split(",") if part.strip()]
    for address in reversed(chain):
        try:
            ipaddress.ip_address(address)
        except ValueError:
            return peer  # a malformed chain is not evidence of anything
        if not _is_trusted(address, networks):
            return address
    return peer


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
