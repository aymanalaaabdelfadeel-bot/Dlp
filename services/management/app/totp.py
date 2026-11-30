"""Two-factor authentication for console accounts: TOTP, standard library only.

An administrator account that can approve deletions and cut sessions is worth more than a password.
This module carries the whole mechanism - secret, enrolment, verification, replay protection and
recovery codes - and nothing in it decides *whether* an account must use it. That decision is the
rollout setting, and it ships off, so installing this changes nothing until someone switches it on.

TOTP here is RFC 6238 over RFC 4226: HMAC-SHA1, 30-second steps, 6 digits, one step of tolerance on
either side for a phone whose clock drifts. A code is accepted once: the step it belongs to is stored,
so a code read over a shoulder cannot be replayed.
"""

import base64
import hashlib
import hmac
import secrets
import struct
from datetime import datetime, timezone

from . import audit, db

STEP_SECONDS = 30
DIGITS = 6
WINDOW = 1
ISSUER = "FileGuard"
RECOVERY_CODES = 8


def _now():
    return int(datetime.now(timezone.utc).timestamp())


def new_secret():
    """A 160-bit secret, base32, the shape every authenticator app accepts."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _code(secret, step):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** DIGITS)).zfill(DIGITS)


def code_at(secret, moment=None):
    """The code for a moment. Used by tests and by the enrolment screen's self-check."""
    return _code(secret, (moment or _now()) // STEP_SECONDS)


def matching_step(secret, code, moment=None, window=WINDOW):
    """The step a code belongs to, or None. Tolerance is counted in steps, not seconds."""
    code = str(code or "").strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return None
    current = (moment or _now()) // STEP_SECONDS
    for offset in range(-window, window + 1):
        step = current + offset
        if hmac.compare_digest(_code(secret, step), code):
            return step
    return None


def uri(secret, account):
    label = f"{ISSUER}:{account}"
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={ISSUER}"
        f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}"
    )


def _row(admin_id):
    return db.q("SELECT * FROM admin_2fa WHERE admin_id=?", (admin_id,), one=True)


def status(admin_id):
    row = _row(admin_id)
    if not row:
        return {"enrolled": False, "confirmed": False, "enabled": False, "confirmed_at": "",
                "recovery_codes_left": 0}
    left = db.q(
        "SELECT COUNT(*) AS c FROM admin_recovery_codes WHERE admin_id=? AND used_at=''",
        (admin_id,),
        one=True,
    )
    return {
        "enrolled": True,
        "confirmed": bool(row["confirmed_at"]),
        "enabled": bool(row["enabled"]),
        "confirmed_at": row["confirmed_at"] or "",
        "recovery_codes_left": int(left["c"] or 0),
    }


def start(admin_id, account):
    """Begin enrolment: a fresh secret, unconfirmed, plus the URI the phone scans."""
    secret = new_secret()
    with db.transaction():
        db.q("DELETE FROM admin_2fa WHERE admin_id=?", (admin_id,))
        db.q(
            "INSERT INTO admin_2fa (admin_id,secret,enabled,confirmed_at,last_step,created_at) "
            "VALUES (?,?,0,'',0,?)",
            (admin_id, secret, audit.now()),
        )
        audit.log(account, "twofa.enrol.start", f"admin #{admin_id}", "secret issued, not yet confirmed")
    return {"secret": secret, "uri": uri(secret, account)}


def _recovery_hashes():
    codes = [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(RECOVERY_CODES)]
    return codes, [hashlib.sha256(code.encode()).hexdigest() for code in codes]


def confirm(admin_id, account, code):
    """Finish enrolment. Only a correct code turns it on, and the codes are shown exactly once."""
    row = _row(admin_id)
    if not row:
        raise ValueError("Start the enrolment first: there is no secret for this account yet.")
    if row["confirmed_at"]:
        raise ValueError("Two-factor authentication is already set up for this account.")
    step = matching_step(row["secret"], code)
    if step is None:
        raise ValueError("That code is not right. Check the phone's clock and try the current code.")
    codes, hashes = _recovery_hashes()
    with db.transaction():
        db.q(
            "UPDATE admin_2fa SET enabled=1,confirmed_at=?,last_step=? WHERE admin_id=?",
            (audit.now(), step, admin_id),
        )
        db.q("DELETE FROM admin_recovery_codes WHERE admin_id=?", (admin_id,))
        for digest in hashes:
            db.q(
                "INSERT INTO admin_recovery_codes (admin_id,code_hash,used_at) VALUES (?,?,'')",
                (admin_id, digest),
            )
        audit.log(account, "twofa.enrol.confirm", f"admin #{admin_id}", "confirmed with a live code")
    return {"recovery_codes": codes, "status": status(admin_id)}


def verify(admin_id, code):
    """Check a code for a sign-in. Returns True once per code, never twice."""
    row = _row(admin_id)
    if not row or not row["confirmed_at"]:
        return False
    step = matching_step(row["secret"], code)
    if step is None:
        return False
    if int(row["last_step"] or 0) >= step:
        return False  # this code, or an earlier one, was already used
    db.q("UPDATE admin_2fa SET last_step=? WHERE admin_id=?", (step, admin_id))
    return True


def use_recovery_code(admin_id, code):
    digest = hashlib.sha256(str(code or "").strip().lower().encode()).hexdigest()
    row = db.q(
        "SELECT id FROM admin_recovery_codes WHERE admin_id=? AND code_hash=? AND used_at=''",
        (admin_id, digest),
        one=True,
    )
    if not row:
        return False
    db.q("UPDATE admin_recovery_codes SET used_at=? WHERE id=?", (audit.now(), row["id"]))
    return True


def disable(admin_id, account):
    """Turn it off for one account. Its secret and codes go with it."""
    with db.transaction():
        db.q("DELETE FROM admin_2fa WHERE admin_id=?", (admin_id,))
        db.q("DELETE FROM admin_recovery_codes WHERE admin_id=?", (admin_id,))
        audit.log(account, "twofa.disable", f"admin #{admin_id}", "secret and recovery codes removed")


def required(admin_id):
    """Whether this account must present a code at sign-in: enrolled, confirmed, and rollout allows it."""
    settings = rollout()
    if not settings["enabled"]:
        return False
    row = _row(admin_id)
    if not row or not row["confirmed_at"] or not row["enabled"]:
        return False
    return True


def _rollout_row():
    row = db.q("SELECT * FROM twofa_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO twofa_settings (id,enabled,enforce_after_days,updated_at,updated_by) "
            "VALUES (1,0,0,'','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM twofa_settings WHERE id=1", one=True)


def rollout():
    row = _rollout_row()
    return {
        "enabled": bool(row["enabled"]),
        "enforce_after_days": int(row["enforce_after_days"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def save_rollout(payload, actor):
    if not isinstance(payload, dict):
        raise ValueError("Send the two-factor settings as a JSON object.")
    try:
        days = int(payload.get("enforce_after_days", 0))
    except (TypeError, ValueError):
        raise ValueError("The grace period must be a whole number of days.") from None
    if not 0 <= days <= 90:
        raise ValueError("The grace period must be 0-90 days.")
    enabled = 1 if payload.get("enabled") else 0
    _rollout_row()
    with db.transaction():
        db.q(
            "UPDATE twofa_settings SET enabled=?,enforce_after_days=?,updated_at=?,updated_by=? "
            "WHERE id=1",
            (enabled, days, audit.now(), actor),
        )
        audit.log(
            actor,
            "twofa.settings.save",
            f"{'on' if enabled else 'off'}, grace {days} day(s)",
        )
    return rollout()


def accounts():
    """Every console account and where it stands, for the rollout table."""
    return [
        dict(row)
        for row in db.q(
            "SELECT a.id,a.username,a.role,"
            "CASE WHEN t.confirmed_at IS NULL THEN 0 ELSE 1 END AS enrolled,"
            "COALESCE(t.confirmed_at,'') AS confirmed_at "
            "FROM admins a LEFT JOIN admin_2fa t ON t.admin_id=a.id ORDER BY a.username"
        )
    ]
