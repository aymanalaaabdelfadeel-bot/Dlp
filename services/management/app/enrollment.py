"""When new agents may join, for how long, and with which token.

Enrollment is closed unless an operator opens it here, and it closes itself when the window ends.
The token is generated when the window opens, shown once, and stored only as a digest, so a person
who was not at the console when it was opened cannot read it back later; regenerating replaces it.
"""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from . import audit, db, refusals

DEFAULT_HOURS = 24
MAX_HOURS = 168


def _now():
    return datetime.now(UTC)


def _stamp(moment):
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse(text):
    try:
        return datetime.fromisoformat(str(text or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _row():
    row = db.q("SELECT * FROM enrollment_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO enrollment_settings (id,open,token_hash,expires_at,updated_at,updated_by) "
            "VALUES (1,0,'','','','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM enrollment_settings WHERE id=1", one=True)


def _is_open(row):
    if not int(row["open"]):
        return False
    expires = _parse(row["expires_at"])
    return bool(expires) and expires > _now()


def current():
    row = _row()
    expires = _parse(row["expires_at"])
    open_now = _is_open(row)
    remaining = int((expires - _now()).total_seconds() // 60) if open_now else 0
    return {
        "open": open_now,
        "expires_at": row["expires_at"] if open_now else "",
        "minutes_remaining": remaining,
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "default_hours": DEFAULT_HOURS,
        "max_hours": MAX_HOURS,
    }


def open_window(actor, hours=DEFAULT_HOURS):
    """Open enrollment and return the token once. Nothing can read it again after this call."""
    try:
        hours = int(hours)
    except (TypeError, ValueError):
        raise ValueError("Choose how many hours enrollment stays open.") from None
    if not 1 <= hours <= MAX_HOURS:
        raise refusals.Refusal(
            "enrollment.window_out_of_range",
            f"Enrollment can stay open between 1 and {MAX_HOURS} hours.",
            high=MAX_HOURS,
        )
    token = secrets.token_urlsafe(32)
    expires = _now() + timedelta(hours=hours)
    _row()
    db.q(
        "UPDATE enrollment_settings SET open=1,token_hash=?,expires_at=?,updated_at=?,updated_by=? "
        "WHERE id=1",
        (hashlib.sha256(token.encode()).hexdigest(), _stamp(expires), audit.now(), actor),
    )
    audit.log(actor, "enrollment.open", f"{hours}h", "opened")
    return {"token": token, "expires_at": _stamp(expires), "hours": hours}


def close(actor, reason="closed by an operator"):
    _row()
    db.q(
        "UPDATE enrollment_settings SET open=0,token_hash='',expires_at='',updated_at=?,updated_by=? "
        "WHERE id=1",
        (audit.now(), actor),
    )
    audit.log(actor, "enrollment.close", "-", reason[:200])
    return current()


def accepts(token):
    """True only inside an open window, with the token that window issued."""
    row = _row()
    if not int(row["open"]):
        return False
    if not _is_open(row):
        # The window ran out: close it now rather than leave a stale row that looks open.
        close("enrollment", "the window expired")
        return False
    digest = hashlib.sha256(str(token or "").encode()).hexdigest()
    return hmac.compare_digest(digest, row["token_hash"] or "")
