from functools import wraps

from flask import abort, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import audit
from .db import q

# Ordered capability levels. A higher role may do everything a lower one may do.
ROLES = {"viewer": 0, "approver": 1, "admin": 2}

# A password the person chooses for themselves. The floor is length, not symbol theatre:
# a long phrase beats a short string with a "!" on the end, and it is easier to remember.
MIN_PASSWORD = 12
MAX_PASSWORD = 200


def account(username):
    """The live account row, or None when it is missing or disabled."""
    if not username:
        return None
    row = q(
        "SELECT username, role, active, must_change_password, created_at FROM admins WHERE username=?",
        (username,),
        one=True,
    )
    if not row or not row["active"]:
        return None
    return row


def permitted(role, need):
    """True when a role may perform an action that needs 'need'."""
    return ROLES.get(role, -1) >= ROLES[need]


def password_problem(password, username=""):
    """Why this password cannot be used, or None when it is acceptable."""
    if not isinstance(password, str) or not password:
        return "Enter a new password."
    if len(password) > MAX_PASSWORD:
        return f"Use at most {MAX_PASSWORD} characters."
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if password.strip() != password:
        return "Do not start or end the password with a space."
    if not password.strip():
        return "Use more than spaces."
    if username and password.lower() == username.lower():
        return "The password cannot be the username."
    return None


def check_current(username, password):
    """True when this is the account's current password."""
    row = q("SELECT password_hash FROM admins WHERE username=?", (username,), one=True)
    return bool(row) and check_password_hash(row["password_hash"], password or "")


def set_password(username, password, must_change=0):
    """Store a new hash. The clear text is never logged or returned."""
    q(
        "UPDATE admins SET password_hash=?, must_change_password=? WHERE username=?",
        (generate_password_hash(password), 1 if must_change else 0, username),
    )


def locked(username):
    """True after 5 failed logins for this username in the last 15 minutes.

    A wrong second-factor code counts like a wrong password: otherwise anyone holding a password could
    guess the six-digit code without limit."""
    r = q("SELECT COUNT(*) AS c FROM audit WHERE action='login' AND outcome IN ('failed','twofa_failed') "
          "AND target=? AND ts >= ?", (username, audit.since(900)), one=True)
    return r["c"] >= 5


# Pages a signed-in person may still open while a password change is owed.
PASSWORD_EXEMPT_ENDPOINTS = ("main.change_password", "main.logout")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        row = account(session.get("admin")) if session.get("admin") else None
        if session.get("admin") and not row:
            session.clear()  # the account was disabled or removed while signed in
        if not session.get("admin"):
            if request.path.startswith("/partials/"):
                abort(401)  # background refresh: no log entry, the page will redirect to /login
            audit.log(None, "access", request.path, "denied_unauthenticated", dedupe=60)
            return redirect(url_for("main.login"))
        if row["must_change_password"] and request.endpoint not in PASSWORD_EXEMPT_ENDPOINTS:
            # A generated password is a handover token, not a working credential.
            if request.path.startswith("/partials/"):
                abort(403)
            return redirect(url_for("main.change_password"))
        return view(*args, **kwargs)
    return wrapped
