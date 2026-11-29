from functools import wraps

from flask import abort, redirect, request, session, url_for

from . import audit
from .db import q

# Ordered capability levels. A higher role may do everything a lower one may do.
ROLES = {"viewer": 0, "approver": 1, "admin": 2}


def account(username):
    """The live account row, or None when it is missing or disabled."""
    if not username:
        return None
    row = q(
        "SELECT username, role, active, created_at FROM admins WHERE username=?",
        (username,),
        one=True,
    )
    if not row or not row["active"]:
        return None
    return row


def permitted(role, need):
    """True when a role may perform an action that needs 'need'."""
    return ROLES.get(role, -1) >= ROLES[need]


def locked(username):
    """True after 5 failed logins for this username in the last 15 minutes."""
    r = q("SELECT COUNT(*) AS c FROM audit WHERE action='login' AND outcome='failed' "
          "AND target=? AND ts >= ?", (username, audit.since(900)), one=True)
    return r["c"] >= 5


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("admin") and not account(session["admin"]):
            session.clear()  # the account was disabled or removed while signed in
        if not session.get("admin"):
            if request.path.startswith("/partials/"):
                abort(401)  # background refresh: no log entry, the page will redirect to /login
            audit.log(None, "access", request.path, "denied_unauthenticated", dedupe=60)
            return redirect(url_for("main.login"))
        return view(*args, **kwargs)
    return wrapped
