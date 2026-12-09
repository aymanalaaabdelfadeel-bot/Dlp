"""Same-origin JSON API for the standalone console frontend."""

import csv
import io
import re
import secrets
from functools import wraps

from flask import Blueprint, Response, current_app, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from . import ad_auth, alerts, audit, auth, db, health, refusals, services, spreadsheets
from .shares import valid_linux_path, valid_local_path, valid_windows_path

console = Blueprint("console", __name__, url_prefix="/api/console")


# Endpoints a signed-in person may still use while a password change is owed.
PASSWORD_EXEMPT_ENDPOINTS = ("console.session_info", "console.password_change", "console.logout")


def authenticated(view):
    """Any live account may read. A disabled account loses its session immediately."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        account = auth.account(session.get("admin"))
        if account is None:
            if session.get("admin"):
                session.clear()
            return jsonify(error="Sign in to continue."), 401
        g.account = account
        if account["must_change_password"] and request.endpoint not in PASSWORD_EXEMPT_ENDPOINTS:
            # A generated password is a handover token, not a working credential.
            return jsonify(
                error="Set your own password before using the console.",
                code="password_change_required",
            ), 403
        return view(*args, **kwargs)

    return wrapped


def requires(need):
    """Guard a mutating endpoint: viewer reads, approver changes, admin manages accounts."""
    def decorator(view):
        @wraps(view)
        @authenticated
        def wrapped(*args, **kwargs):
            if not auth.permitted(g.account["role"], need):
                # A refused action is worth knowing about: it is how a compromised viewer account looks.
                audit.log(
                    session.get("admin"),
                    "console.denied",
                    f"{request.method} {request.path}",
                    f"needs {need}",
                )
                return jsonify(**refusals.refused("console.role_required",
                                           f"This action needs the {need} role.", role=need)), 403
            return view(*args, **kwargs)

        return wrapped

    return decorator


def _role_of(username):
    account = auth.account(username)
    return account["role"] if account else None


def body():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object.")
    return value


@console.errorhandler(ValueError)
def validation_error(exc):
    return jsonify(**refusals.error_body(exc)), 400


@console.get("/session")
def session_info():
    session.setdefault("csrf", secrets.token_hex(24))
    account_row = auth.account(session.get("admin"))
    return jsonify(
        user=session.get("admin"),
        role=_role_of(session.get("admin")),
        must_change_password=bool(account_row and account_row["must_change_password"]),
        roles=list(auth.ROLES),
        csrf=session["csrf"],
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
        remote_commands=current_app.config["ENABLE_REMOTE_COMMANDS"],
        directory_writes=current_app.config["ENABLE_DIRECTORY_WRITES"],
        upload_approval_enabled=current_app.config["UPLOAD_APPROVAL_ENABLED"],
        approved_delete=current_app.config["ENABLE_APPROVED_DELETE"],
    )


@console.post("/login")
def login():
    from . import ratelimit

    if not ratelimit.allow("console_login"):  # off unless RATE_LIMIT_CONSOLE_LOGIN is set
        audit.log(None, "login", "-", "rate_limited", dedupe=60)
        return jsonify(error="Too many sign-in attempts from this address. Try again in a few minutes."), 429
    data = body()
    username = str(data.get("username", "")).strip()[:64]
    password = str(data.get("password", ""))
    if auth.locked(username):
        return jsonify(error="Too many attempts. Try again in 15 minutes."), 429
    account_row = db.q(
        "SELECT password_hash, role, active, must_change_password FROM admins WHERE username=?",
        (username,),
        one=True,
    )
    if not account_row or not check_password_hash(account_row["password_hash"], password):
        directory = _directory_sign_in(username, password)
        if directory is not None:
            return directory
        return jsonify(error="The username or password is incorrect."), 401
    if not account_row["active"]:
        audit.log(None, "login", username, "disabled")
        return jsonify(error="This account is disabled."), 403
    from . import totp

    admin_id = db.q("SELECT id FROM admins WHERE username=?", (username,), one=True)["id"]
    if totp.required(admin_id):
        code = str(data.get("code", "")).strip()
        if not code:
            return jsonify(twofa_required=True, error="Enter the code from your authenticator app."), 401
        if not (totp.verify(admin_id, code) or totp.use_recovery_code(admin_id, code)):
            audit.log(None, "login", username, "twofa_failed")
            return jsonify(twofa_required=True, error="That code is not valid."), 401
    session.clear()
    session.permanent = True
    session["admin"], session["csrf"] = username, secrets.token_hex(24)
    session["role"] = account_row["role"]
    audit.log(username, "login", "-", "success")
    return jsonify(
        user=username,
        role=account_row["role"],
        csrf=session["csrf"],
        must_change_password=bool(account_row["must_change_password"]),
    )


def _directory_sign_in(username, password):
    """AD sign-in when the local password does not match. None means 'fall through to the error'."""
    from . import ad_auth

    try:
        result = ad_auth.sign_in(username, password)
    except PermissionError as exc:
        audit.log(None, "login", username or "-", f"ad_denied:{exc}")
        return jsonify(error="This directory account may not use the console."), 403
    except Exception as exc:  # directory down, TLS, bad service bind: say so, never guess
        audit.log(None, "login", username or "-", "ad_error:" + str(exc)[:120])
        return jsonify(error="The directory is not reachable right now. Try again or use a local account."), 503
    if result is None:
        audit.log(None, "login", username or "-", "failed")
        return None
    role = result[0]
    session.clear()
    session.permanent = True
    session["admin"], session["csrf"] = username, secrets.token_hex(24)
    session["role"] = role
    audit.log(username, "login", "-", "success_ad")
    return jsonify(user=username, role=role, csrf=session["csrf"], must_change_password=False)


@console.get("/ad")
@authenticated
def ad_get():
    from . import ad_auth

    return jsonify(
        settings=ad_auth.current(),
        can_edit=auth.permitted(g.account["role"], "admin"),
        roles=list(auth.ROLES),
    )


@console.post("/ad")
@requires("admin")
def ad_save():
    from . import ad_auth

    return jsonify(settings=ad_auth.save(body(), session["admin"]))


@console.post("/logout")
@authenticated
def logout():
    audit.log(session["admin"], "logout")
    session.clear()
    return jsonify(ok=True)


@console.post("/password")
@authenticated
def password_change():
    """Anyone signed in sets their own password; the current one is required.

    The new password is never written to the audit log, the response, or the request log:
    only the fact that it changed, and by whom.
    """
    data = body()
    username = session["admin"]
    current = str(data.get("current_password", ""))
    new = str(data.get("new_password", ""))
    confirm = data.get("confirm_password")
    if not auth.check_current(username, current):
        audit.log(username, "user.password", username, "denied")
        return jsonify(error="The current password is not correct."), 400
    problem = auth.password_problem(new, username)
    if problem:
        return jsonify(error=problem), 400
    if confirm is not None and confirm != new:
        return jsonify(error="The two new passwords do not match."), 400
    if auth.check_current(username, new):
        return jsonify(error="Choose a password different from the current one."), 400
    with db.transaction():
        auth.set_password(username, new, must_change=0)
        audit.log(username, "user.password", username, "changed")
    session["csrf"] = secrets.token_hex(24)
    return jsonify(ok=True, must_change_password=False, csrf=session["csrf"])


def device_rows():
    # Never return api_key_hash to the browser or CSV export.
    rows = db.q(
        "SELECT id,hostname,win_user,department,ip,mac,agent_version,ring,last_seen,created_at, "
        "os_family,os_version,architecture,cpu_percent,memory_total_mb,memory_used_mb,disk_total_mb,disk_used_mb,uptime_seconds,telemetry_at,monitoring_status,monitoring_message FROM devices ORDER BY hostname"
    )
    cutoff = audit.since(alerts.offline_seconds())
    return [
        {
            **dict(r),
            "online": bool(r["last_seen"] and r["last_seen"] >= cutoff),
            "simulated": str(r["agent_version"] or "").startswith("SIM-"),
        }
        for r in rows
    ]


def _awaiting_reason(path, target_host, cutoff):
    """Why a target has no ACL review yet, as a code plus the values it needs.

    A local folder does not carry its computer name in `C:\\...`; the console stores that name in
    `target_host`. Using the path alone turns the drive letter into a hostname such as `c:` and
    wrongly says no agent exists. The console writes the sentence, in its own language, so an Arabic
    screen never shows an English one. `reason` keeps the English text for anything that still reads it.
    """
    if target_host:
        server = str(target_host).split(".")[0].casefold()
    elif valid_local_path(path):
        server = ""
    else:
        server = str(path or "").lstrip("\\").split("\\")[0].split(".")[0].casefold()
    device = None
    for row in db.q("SELECT hostname,last_seen,monitoring_message FROM devices ORDER BY id"):
        if str(row["hostname"] or "").split(".")[0].casefold() == server:
            device = row
            break
    if device is None:
        return {
            "code": "no_agent",
            "values": {},
            "reason": "No agent is enrolled with this hostname, so nothing here can be reviewed.",
        }
    if not device["last_seen"] or device["last_seen"] < cutoff:
        seen = device["last_seen"] or "never"
        return {
            "code": "not_reporting",
            "values": {"last_seen": seen},
            "reason": "The agent on this server is not reporting (last seen " + seen + ").",
        }
    if "no file restrictions" in str(device["monitoring_message"] or ""):
        return {
            "code": "workstation_role",
            "values": {},
            "reason": ("The agent is running as a workstation agent; the ACL review needs the "
                       "file-server role. Re-run the setup and choose File server."),
        }
    return {
        "code": "first_review_pending",
        "values": {},
        "reason": "The agent is reporting. Its first review of this folder has not arrived yet.",
    }


def folder_rows():
    rows = []
    cutoff = audit.since(alerts.offline_seconds())
    for row in db.q("SELECT * FROM folders ORDER BY path"):
        probe = db.q(
            "SELECT ts,result FROM probes WHERE folder=? ORDER BY id DESC LIMIT 1",
            (row["path"],),
            one=True,
        )
        reason = {"code": "", "values": {}, "reason": ""}
        if probe is None and str(row["target_os"] or "") != "linux":
            reason = _awaiting_reason(row["path"], row["target_host"], cutoff)
        rows.append({
            **dict(row),
            "probe": dict(probe) if probe else None,
            "awaiting_reason": reason["reason"],
            "awaiting_code": reason["code"],
            "awaiting_values": reason["values"],
        })
    return rows


def _open_burst_alerts():
    from . import burst

    return burst.list_alerts(5)


@console.get("/overview")
@authenticated
def overview():
    stats = services.stats()
    stats.update(
        events=db.q("SELECT COUNT(*) AS c FROM file_events", one=True)["c"],
        shares=db.q("SELECT COUNT(*) AS c FROM folders", one=True)["c"],
    )
    return jsonify(
        stats=stats,
        week=services.week_activity(),
        devices=device_rows()[:6],
        activity=[
            dict(r) for r in db.q("SELECT * FROM file_events ORDER BY id DESC LIMIT 6")
        ],
        rings=services.ring_progress(),
        requests=[dict(r) for r in services.list_requests("all", 5)],
        security_alerts=_open_burst_alerts(),
        folders=folder_rows(),
        health=health.snapshot(),
        updated_at=audit.now(),
    )


@console.get("/devices")
@authenticated
def devices():
    return jsonify(
        items=device_rows(),
        commands=[dict(r) for r in services.list_device_commands(50)],
    )


@console.get("/recovery")
@authenticated
def recovery_overview():
    from .recovery import overview

    return overview()


@console.get("/recovery/purges")
@authenticated
def recovery_purge_list():
    from .recovery import purge_listing

    return purge_listing()


@console.post("/recovery/purges")
@requires("approver")
def recovery_purge_approve():
    from .recovery import approve_purge

    return approve_purge(body(), session["admin"])


@console.post("/recovery/purges/<grant_key>/revoke")
@requires("approver")
def recovery_purge_revoke(grant_key):
    from .recovery import revoke_purge

    return revoke_purge(grant_key, session["admin"])


# One-use approvals. A create with a request ID that already exists returns that record, and the
# same ID with different metadata is a conflict: a retry over a flaky link is not a second approval.
@console.get("/approvals")
@authenticated
def approval_list():
    from . import approvals

    return jsonify(items=approvals.listing(request.args.get("limit", 50)))


@console.post("/approvals")
@requires("approver")
def approval_create():
    from . import approvals

    data = body()
    try:
        record = approvals.request_approval(
            data.get("kind"),
            data.get("payload", {}),
            session["admin"],
            request_id=data.get("request_id"),
            minutes=data.get("minutes"),
        )
    except approvals.ApprovalError as exc:
        return jsonify(error=exc.message, code=exc.code), exc.status
    return jsonify(record), 201


@console.post("/approvals/<request_id>/consume")
@requires("approver")
def approval_consume(request_id):
    from . import approvals

    try:
        record = approvals.consume(request_id, session["admin"])
    except approvals.ApprovalError as exc:
        return jsonify(error=exc.message, code=exc.code), exc.status
    return jsonify(record)


@console.post("/approvals/<request_id>/revoke")
@requires("approver")
def approval_revoke(request_id):
    from . import approvals

    try:
        record = approvals.revoke(request_id, session["admin"])
    except approvals.ApprovalError as exc:
        return jsonify(error=exc.message, code=exc.code), exc.status
    return jsonify(record)


@console.post("/offsite/probe")
@requires("approver")
def offsite_probe():
    from . import offsite

    data = body()
    return jsonify(offsite.request_probe(str(data.get("kind", "")), str(data.get("destination", "")),
                                        session["admin"])), 201


@console.get("/offsite/probes")
@authenticated
def offsite_probe_list():
    from . import offsite

    return jsonify(items=offsite.probes())


@console.get("/ad/alerts")
@requires("approver")
def ad_alerts_get():
    from . import ad_alerts

    return jsonify(settings=ad_alerts.settings(), events=ad_alerts.recent(50))


@console.post("/ad/alerts")
@requires("approver")
def ad_alerts_save():
    from . import ad_alerts

    return jsonify(ad_alerts.save(body(), session["admin"]))


@console.get("/ad/hygiene")
@requires("approver")
def ad_hygiene_report():
    from . import ad_auth
    from . import ad_hygiene as report

    try:
        state = ad_auth.snapshot()
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc, configured=False)), 400
    found = report.findings(state, ad_auth.current()["group_map"],
                            report.console_accounts(), report.seen_accounts())
    return jsonify(configured=True, items=found, summary=report.summary(found),
                   users=len(state["users"]), groups=len(state["groups"]))


@console.get("/sophos/settings")
@requires("approver")
def sophos_settings_get():
    from . import sophos

    return jsonify(sophos.settings())


@console.post("/sophos/settings")
@requires("approver")
def sophos_settings_save():
    from . import sophos

    return jsonify(sophos.save(body(), session["admin"]))


@console.get("/sophos/events")
@authenticated
def sophos_events():
    from . import sophos

    return jsonify(items=sophos.events(), summary=sophos.summary())


@console.get("/restore")
@authenticated
def restore_mine():
    from .selfrestore import mine

    return jsonify(mine(session.get("admin")))


@console.post("/restore")
@authenticated
def restore_request():
    from .selfrestore import request_restore

    data = body()
    return jsonify(request_restore(session.get("admin"), data.get("paths"), session.get("admin"))), 201


@console.get("/restore/settings")
@requires("approver")
def restore_settings_get():
    from .selfrestore import scope_list, settings

    return jsonify(settings=settings(), scopes=scope_list())


@console.post("/restore/settings")
@requires("approver")
def restore_settings_save():
    from .selfrestore import save_settings, scope_list, set_scopes

    data = body()
    saved = save_settings(data, session.get("admin"))
    if isinstance(data.get("scopes"), dict):
        for account, prefixes in data["scopes"].items():
            set_scopes(account, prefixes, session.get("admin"))
    return jsonify(settings=saved, scopes=scope_list())


@console.get("/restore/requests")
@requires("approver")
def restore_request_list():
    from .selfrestore import listing

    status = request.args.get("status") or None
    return jsonify(items=listing(status))


@console.post("/restore/requests/<int:request_id>/<action>")
@requires("approver")
def restore_request_decide(request_id, action):
    from .selfrestore import decide

    if action not in ("approve", "reject"):
        return jsonify(error="Unknown decision."), 404
    return jsonify(decide(request_id, action == "approve", session.get("admin")))


@console.get("/uploads")
@authenticated
def upload_list():
    from .uploads import listing
    return listing()


@console.post("/uploads")
@requires("approver")
def upload_submit():
    from .uploads import submit
    return submit()


@console.post("/uploads/<int:identifier>/<decision>")
@requires("approver")
def upload_decide(identifier, decision):
    from .uploads import decide
    return decide(identifier, decision)


@console.get("/uploads/<int:identifier>/download")
@authenticated
def upload_download(identifier):
    from .uploads import download
    return download(identifier)


@console.post("/devices/<int:device_id>/ring")
@requires("approver")
def change_ring(device_id):
    ring = body().get("ring")
    if ring not in services.RINGS:
        raise ValueError("Choose a valid deployment ring.")
    if not db.q("SELECT id FROM devices WHERE id=?", (device_id,), one=True):
        return jsonify(error="Device not found."), 404
    db.q("UPDATE devices SET ring=? WHERE id=?", (ring, device_id))
    audit.log(session["admin"], "device.ring", f"#{device_id} -> {ring}")
    return jsonify(ok=True)


@console.post("/devices/<int:device_id>/commands")
@requires("approver")
def command(device_id):
    services.queue_device_command(
        device_id, body().get("command", ""), session["admin"]
    )
    return jsonify(ok=True), 201


def event_query():
    query = request.args.get("q", "").strip()[:200]
    result = request.args.get("result", "")
    where, params = "WHERE 1=1", []
    if query:
        # % and _ typed by a person are ordinary characters, not wildcards. "!" is the escape character
        # because a backslash inside a SQL literal means different things on SQLite, Postgres and MySQL.
        columns = ("device", "client_device", "win_user", "ip", "file", "share_name")
        where += " AND (" + " OR ".join(f"{column} LIKE ? ESCAPE '!'" for column in columns) + ")"
        escaped = query.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        params.extend([f"%{escaped}%"] * len(columns))
    if result in ("blocked", "allowed", "observed"):
        where += " AND result=?"
        params.append(result)
    return where, tuple(params)


@console.get("/events")
@authenticated
def events():
    where, params = event_query()
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        raise ValueError("Invalid page number.") from None
    total = db.q(f"SELECT COUNT(*) AS c FROM file_events {where}", params, one=True)[
        "c"
    ]
    rows = db.q(
        f"SELECT * FROM file_events {where} ORDER BY id DESC LIMIT 25 OFFSET ?",
        params + ((page - 1) * 25,),
    )
    return jsonify(items=[dict(r) for r in rows], total=total, page=page, page_size=25)


@console.get("/events/export")
@authenticated
def export_events():
    where, params = event_query()
    rows = db.q(
        f"SELECT ts,device,client_device,client_match,win_user,ip,share_name,source_event_id,record_id,logon_id,handle_id,access_mask,action,file,result,process "
        f"FROM file_events {where} ORDER BY id DESC LIMIT 10000",
        params,
    )
    output = io.StringIO()
    writer = csv.writer(output)
    columns = (
        "ts", "device", "client_device", "client_match", "win_user", "ip", "share_name",
        "source_event_id", "record_id", "logon_id", "handle_id", "access_mask",
        "action", "file", "result", "process",
    )
    writer.writerow(columns)
    for row in rows:
        # Spreadsheet applications must treat untrusted metadata as text, not formulas. The rule
        # lives in one place so every export applies it the same way.
        writer.writerow(spreadsheets.row(row[col] for col in columns))
    audit.log(session["admin"], "events.export", f"{len(rows)} rows")
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": 'attachment; filename="file-activity.csv"'},
    )


@console.get("/shares")
@authenticated
def shares():
    return jsonify(items=folder_rows())


@console.post("/shares")
@requires("approver")
def add_share():
    data = body()
    family = data.get("target_os", "windows")
    path = (
        str(data.get("path", "")).strip().rstrip("\\" if family == "windows" else "/")
    )
    host = str(data.get("target_host", "")).strip()
    if family == "linux":
        if not valid_linux_path(path) or not services.HOST_RE.fullmatch(host):
            raise ValueError(
                "Linux monitoring needs an absolute directory below / and a valid enrolled hostname."
            )
    elif family != "windows" or not valid_windows_path(path):
        raise ValueError(
            r"أدخل مساراً صحيحاً: مشاركة مثل \\EXAMPLE-FILE01\E أو مجلداً على الجهاز مثل C:\Records."
        )
    if family == "windows" and valid_local_path(path):
        # A local folder belongs to one device, so the console must know which one to ask to scan it.
        if not host:
            raise ValueError(
                "اختر الجهاز الذي يحمل هذا المجلد: المسار المحلي لا يحدد جهازه بنفسه."
            )
        enrolled = [
            row["hostname"]
            for row in db.q("SELECT hostname FROM devices ORDER BY hostname")
        ]
        if not any(
            str(name).split(".")[0].casefold() == host.split(".")[0].casefold()
            for name in enrolled
        ):
            raise ValueError(
                "الجهاز " + host + " غير مسجل بعد، فلن يقرأ هذا المجلد. سجّل الجهاز أولاً."
            )
    existing = db.q(
        "SELECT id FROM folders WHERE target_os=? AND LOWER(target_host)=LOWER(?) AND "
        + ("path=?" if family == "linux" else "LOWER(path)=LOWER(?)"),
        (family, host if family == "linux" else "", path),
        one=True,
    )
    if existing:
        return jsonify(error="This share is already registered."), 409
    try:
        db.q(
            "INSERT INTO folders (path,target_os,target_host) VALUES (?,?,?)",
            (path, family, host if (family == "linux" or valid_local_path(path)) else ""),
        )
    except db.IntegrityError:
        return jsonify(error="This share is already registered."), 409
    audit.log(session["admin"], "folder.add", path)
    return jsonify(ok=True), 201


@console.delete("/shares/<int:folder_id>")
@requires("approver")
def remove_share(folder_id):
    row = db.q("SELECT path FROM folders WHERE id=?", (folder_id,), one=True)
    if not row:
        return jsonify(error="Share not found."), 404
    db.q("DELETE FROM folders WHERE id=?", (folder_id,))
    audit.log(session["admin"], "folder.remove", row["path"])
    return jsonify(ok=True)


@console.get("/requests")
@authenticated
def requests():
    return jsonify(
        items=[dict(r) for r in services.list_requests()], counts=services.tab_counts()
    )


@console.post("/requests")
@requires("approver")
def add_request():
    data = body()
    rid = services.create_request(
        *(str(data.get(key, "")) for key in ("requester", "action", "path", "reason"))
    )
    return jsonify(id=rid), 201


@console.post("/requests/<int:request_id>/<action>")
@requires("approver")
def decide_request(request_id, action):
    if action == "revoke":
        services.revoke(request_id, session["admin"])
    elif action in ("approve", "reject"):
        services.decide(request_id, session["admin"], action == "approve")
    else:
        return jsonify(error="Unknown decision."), 404
    return jsonify(ok=True)


@console.get("/audit")
@authenticated
def audit_trail():
    ok, broken = audit.verify()
    return jsonify(
        items=[
            dict(r)
            for r in db.q(
                "SELECT id,ts,actor,action,target,outcome,source_machine,source_ip FROM audit "
                "ORDER BY id DESC LIMIT 200"
            )
        ],
        integrity=ok,
        broken_at=broken,
    )


@console.get("/usage")
@requires("approver")
def usage_page():
    """Per-user share usage. IT only: the numbers name people and what they keep."""
    from . import usage

    return jsonify(
        summary=usage.summary(),
        can_view=True,
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.get("/canaries")
@requires("approver")
def canaries_get():
    from . import canary

    return jsonify(
        settings=canary.current(),
        items=canary.listing(),
        devices=[row["hostname"] for row in db.q("SELECT hostname FROM devices ORDER BY hostname")],
        can_edit=True,
        remote_commands=current_app.config["ENABLE_REMOTE_COMMANDS"],
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/canaries")
@requires("approver")
def canaries_save():
    from . import canary

    try:
        settings = canary.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings)


@console.post("/canaries/plant")
@requires("approver")
def canaries_plant():
    from . import canary

    body = request.get_json(silent=True) or {}
    device = str(body.get("device", "")).strip()
    folders = [
        row["path"]
        for row in db.q("SELECT path FROM folders WHERE target_host=?", (device,))
    ]
    try:
        queued = canary.plant(device, session["admin"], folders)
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(queued=queued, items=canary.listing(device))


@console.get("/signals")
@requires("approver")
def signals_get():
    from . import signals

    return jsonify(
        settings=signals.current(),
        recent=signals.recent(20),
        can_edit=True,
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/signals")
@requires("approver")
def signals_save():
    from . import signals

    try:
        settings = signals.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings)


@console.get("/whatsapp")
@requires("approver")
def whatsapp_get():
    from . import whatsapp

    settings = whatsapp.current()
    ok, reason = whatsapp.configured(settings)
    return jsonify(
        settings=settings,
        recent=whatsapp.recent(20),
        ready={"ok": ok, "reason": reason, "reason_code": whatsapp.reason_code(reason)},
        can_edit=auth.permitted(g.account["role"], "admin"),
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/whatsapp")
@requires("admin")  # the address is where a service password is sent: admin only
def whatsapp_save():
    from . import whatsapp

    try:
        settings = whatsapp.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    ok, reason = whatsapp.configured(settings)
    return jsonify(
        settings=settings,
        ready={"ok": ok, "reason": reason, "reason_code": whatsapp.reason_code(reason)},
    )


@console.post("/whatsapp/test")
@requires("approver")
def whatsapp_test():
    from . import whatsapp

    try:
        result = whatsapp.send_test(session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(result, recent=whatsapp.recent(20))


@console.get("/sensitive")
@requires("approver")
def sensitive_get():
    from . import sensitive

    return jsonify(
        settings=sensitive.current(),
        recent=sensitive.recent(10),
        top_patterns=sensitive.top_patterns(10),
        can_edit=True,
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/sensitive")
@requires("approver")
def sensitive_save():
    from . import sensitive

    try:
        settings = sensitive.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings)


@console.get("/removable")
@requires("approver")
def removable_get():
    from . import removable

    return jsonify(
        settings=removable.current(),
        devices=removable.devices(20),
        recent=removable.recent(10),
        can_edit=True,
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/removable")
@requires("approver")
def removable_save():
    from . import removable

    try:
        settings = removable.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings)


@console.get("/afterhours")
@requires("approver")
def afterhours_get():
    from . import afterhours

    return jsonify(
        settings=afterhours.current(),
        recent=afterhours.recent(10),
        can_edit=True,
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/afterhours")
@requires("approver")
def afterhours_save():
    from . import afterhours

    try:
        settings = afterhours.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings)


@console.get("/management")
@requires("approver")
def management_get():
    from . import management

    return jsonify(
        settings=management.current(),
        preview=management.summary(),
        body=management.body(management.summary()),
        can_edit=True,
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/management")
@requires("approver")
def management_save():
    from . import management

    try:
        settings = management.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings)


@console.post("/management/send")
@requires("approver")
def management_send():
    """Send the management note now. It goes to the management recipients, not the IT list."""
    from . import management

    try:
        return jsonify(management.send(force=True, actor=session["admin"]))
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400


@console.get("/2fa")
@authenticated
def twofa_get():
    """Your own second factor, and - for an administrator - the rollout across accounts."""
    from . import totp

    row = db.q("SELECT id FROM admins WHERE username=?", (session["admin"],), one=True)
    payload = {
        "mine": totp.status(row["id"]),
        "rollout": totp.rollout(),
        "environment": current_app.config["CONSOLE_ENVIRONMENT"],
    }
    if session.get("role") == "admin":
        payload["accounts"] = totp.accounts()
        payload["can_edit"] = True
    return jsonify(payload)


@console.post("/2fa/start")
@authenticated
def twofa_start():
    from . import totp

    row = db.q("SELECT id FROM admins WHERE username=?", (session["admin"],), one=True)
    try:
        return jsonify(totp.start(row["id"], session["admin"]))
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400


@console.post("/2fa/confirm")
@authenticated
def twofa_confirm():
    from . import totp

    row = db.q("SELECT id FROM admins WHERE username=?", (session["admin"],), one=True)
    try:
        return jsonify(totp.confirm(row["id"], session["admin"], body().get("code")))
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400


@console.post("/2fa/disable")
@authenticated
def twofa_disable():
    from . import totp

    row = db.q("SELECT id FROM admins WHERE username=?", (session["admin"],), one=True)
    totp.disable(row["id"], session["admin"])
    return jsonify(mine=totp.status(row["id"]))


@console.post("/2fa/settings")
@requires("admin")
def twofa_settings():
    from . import totp

    try:
        return jsonify(rollout=totp.save_rollout(body(), session["admin"]))
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400


@console.get("/baseline")
@requires("approver")
def baseline_get():
    from . import baseline

    return jsonify(
        settings=baseline.current(),
        profiles=baseline.profiles(10),
        recent=baseline.recent(10),
        can_edit=True,
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/baseline")
@requires("approver")
def baseline_save():
    from . import baseline

    try:
        settings = baseline.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings)


@console.get("/drill")
@requires("approver")
def drill_get():
    from . import drill

    return jsonify(
        settings=drill.current(),
        last_run=drill.last_run(),
        runs=drill.runs(5),
        can_edit=True,
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/drill")
@requires("approver")
def drill_save():
    from . import drill

    try:
        settings = drill.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings)


@console.post("/drill/run")
@requires("approver")
def drill_run():
    """One drill, now. It records what it did and touches no real file or account."""
    from . import drill

    payload = request.get_json(silent=True) or {}
    try:
        run = drill.run(session["admin"], payload.get("file_count"))
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(run=run)


@console.get("/offsite")
@requires("approver")
def offsite_get():
    from . import offsite

    return jsonify(offsite.current(), can_edit=True,
                   environment=current_app.config["CONSOLE_ENVIRONMENT"])


@console.post("/offsite")
@requires("admin")
def offsite_save():
    from . import offsite

    try:
        settings = offsite.save(request.get_json(silent=True) or {}, session["admin"])
    except (ValueError, TypeError) as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings)


@console.get("/enrollment")
@requires("approver")
def enrollment_get():
    from . import enrollment

    return jsonify({**enrollment.current(), "can_edit": True})


@console.post("/enrollment/open")
@requires("admin")
def enrollment_open():
    from . import enrollment

    data = request.get_json(silent=True) or {}
    try:
        window = enrollment.open_window(session["admin"], data.get("hours", enrollment.DEFAULT_HOURS))
    except (ValueError, TypeError) as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify({**enrollment.current(), **window}), 201


@console.post("/enrollment/close")
@requires("admin")
def enrollment_close():
    from . import enrollment

    return jsonify(enrollment.close(session["admin"]))


@console.get("/repository")
@requires("approver")
def repository_get():
    from . import repository

    return jsonify(repository.current(), can_edit=True)


@console.post("/repository/test")
@requires("admin")
def repository_test():
    from . import repository

    try:
        result = repository.run_test((request.get_json(silent=True) or {}).get("repository_root"),
                                     session["admin"])
    except (ValueError, TypeError) as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(result)


@console.post("/repository")
@requires("admin")
def repository_save():
    from . import repository

    try:
        settings = repository.save(request.get_json(silent=True) or {}, session["admin"])
    except (ValueError, TypeError) as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings)


@console.get("/lockdown")
@requires("approver")
def lockdown_get():
    from . import lockdown

    return jsonify(
        lockdown.current(),
        can_edit=True,
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/lockdown")
@requires("admin")
def lockdown_save():
    from . import lockdown

    settings = lockdown.save(request.get_json(silent=True) or {}, session["admin"])
    return jsonify(lockdown.current() | {"settings": settings})


@console.post("/lockdown/engage")
@requires("admin")
def lockdown_engage():
    """The panic button. One reason, every enrolled file server, the named accounts."""
    from . import lockdown

    payload = request.get_json(silent=True) or {}
    accounts = payload.get("accounts")
    if isinstance(accounts, str):
        accounts = accounts.replace(",", "\n").split("\n")
    devices = payload.get("devices")
    if isinstance(devices, str):
        devices = devices.replace(",", "\n").split("\n")
    try:
        record = lockdown.engage(session["admin"], payload.get("reason"), accounts, devices)
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(run=record)


@console.post("/lockdown/lift")
@requires("admin")
def lockdown_lift():
    from . import lockdown

    payload = request.get_json(silent=True) or {}
    try:
        record = lockdown.lift(session["admin"], payload.get("note") or "")
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(run=record)


@console.get("/gahar")
@requires("approver")
def gahar_get():
    from . import gahar

    try:
        data = gahar.evidence(request.args.get("days"))
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(
        settings=gahar.current(),
        preview={
            "hospital": data["hospital"],
            "days": data["days"],
            "since": data["since"],
            "generated": data["generated"],
            "sections": [
                {
                    "standard": section["standard"],
                    "asks": section["asks"],
                    "ref": section["ref"],
                    "metrics": section["metrics"],
                    "table_title": section["table"][0],
                    "row_count": len(section["table"][2]),
                }
                for section in data["sections"]
            ],
        },
        can_edit=True,
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/gahar")
@requires("approver")
def gahar_save():
    from . import gahar

    try:
        settings = gahar.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings)


@console.get("/gahar/pdf")
@requires("approver")
def gahar_pdf():
    """The pack itself. Generating one is recorded in the audit trail, with the period it covers."""
    from . import gahar_pdf as pack

    try:
        body, filename, _data = pack.render(session["admin"], request.args.get("days"))
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return Response(
        body, mimetype="application/pdf", headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@console.get("/usage-settings")
@requires("approver")
def usage_settings_get():
    from . import usage, usage_settings

    settings = usage_settings.current()
    return jsonify(
        settings=settings,
        scope=folder_rows(),
        scans=usage.latest(),
        can_edit=True,
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/usage-settings")
@requires("approver")
def usage_settings_save():
    from . import usage_settings

    try:
        settings = usage_settings.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings)


@console.get("/audit/export")
@requires("approver")
def audit_export():
    """Export the audit trail. Reading it is a viewer's right; taking a copy of it is not."""
    from . import audit_export as exporter

    payload = {
        "from": request.args.get("from", ""),
        "to": request.args.get("to", ""),
        "actor": request.args.get("actor", ""),
        "action": request.args.get("action", ""),
        "limit": request.args.get("limit", 5000),
        "format": request.args.get("format", "csv"),
    }
    body, mimetype, filename, _count = exporter.export(payload, session["admin"])
    return Response(
        body, mimetype=mimetype, headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@console.get("/system")
@authenticated
def system():
    db.get_db()
    from flask import g

    driver = g.db_driver
    if driver == "mysql":
        version = db.q("SELECT VERSION() AS version", one=True)["version"]
    elif driver == "postgres":
        version = db.q("SELECT version() AS version", one=True)["version"]
    else:
        version = db.q("SELECT sqlite_version() AS version", one=True)["version"]
    heartbeat = db.q(
        "SELECT value FROM settings WHERE key_name=?", ("_worker_heartbeat",), one=True
    )
    worker_seen = heartbeat["value"] if heartbeat else None
    table_names = (
        "devices",
        "file_events",
        "device_ip_history",
        "folders",
        "probes",
        "requests",
        "device_commands",
        "audit",
        "admins",
        "settings",
        "recovery_events",
        "recovery_agents",
        "upload_requests",
    )
    tables = [
        {"name": name, "rows": db.q(f"SELECT COUNT(*) AS c FROM {name}", one=True)["c"]}
        for name in table_names
    ]
    agent_connected = current_app.config["SERVICE_ROLE"] == "all"
    url = current_app.config.get("AGENT_HEALTH_URL")
    if url:
        import json
        import urllib.request

        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                agent_connected = json.load(response).get("ok") is True
        except (OSError, ValueError):
            agent_connected = False
    return jsonify(
        agent={"connected": agent_connected},
        database={
            "engine": driver,
            "version": version,
            "connected": True,
            "tables": tables,
        },
        worker={
            "online": bool(worker_seen and worker_seen >= audit.since(90)),
            "last_seen": worker_seen,
        },
        health=health.snapshot(),
        configuration={
            "monitoring_only": not current_app.config["ENABLE_REMOTE_COMMANDS"]
            and not current_app.config["ENABLE_DIRECTORY_WRITES"],
            "remote_commands": current_app.config["ENABLE_REMOTE_COMMANDS"],
            "directory_writes": current_app.config["ENABLE_DIRECTORY_WRITES"],
            "enrollment": current_app.config["ENROLLMENT_ENABLED"],
            "environment": current_app.config["CONSOLE_ENVIRONMENT"],
            "console_url": current_app.config["PUBLIC_CONSOLE_URL"],
        },
        updated_at=audit.now(),
    )


@console.get("/settings")
@authenticated
def settings():
    return jsonify(values={k: services.setting(k) for k in services.DEFAULTS})


@console.post("/settings")
@requires("approver")
def save_settings():
    data = body()
    try:
        minutes = int(data.get("approval_minutes", 30))
    except (TypeError, ValueError):
        raise ValueError("Approval duration must be a number.") from None
    if not 5 <= minutes <= 120:
        raise ValueError("Approval duration must be between 5 and 120 minutes.")
    with db.transaction():
        services.save_setting("approval_minutes", minutes)
        for key in services.DEFAULTS:
            if key != "approval_minutes" and key in data:
                if data[key] not in (True, False, "0", "1"):
                    raise refusals.Refusal("console.invalid_setting", f"Invalid setting: {key}", setting=key)
                services.save_setting(key, "1" if data[key] in (True, "1") else "0")
    audit.log(session["admin"], "settings.save", f"approval {minutes} min")
    return jsonify(ok=True)


@console.get("/system/schema")
@authenticated
def schema_download():
    from pathlib import Path

    source = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    sql = (
        "-- Nile of Hope File Control: MySQL schema\nUSE nilehope_fileguard;\n\n"
        + source.replace("{PK}", "INT AUTO_INCREMENT PRIMARY KEY").replace(
            "{PATH_TYPE}", "VARCHAR(400) COLLATE utf8mb4_bin"
        )
    )
    return Response(
        sql,
        mimetype="application/sql",
        headers={"Content-Disposition": 'attachment; filename="nile-hope-schema.sql"'},
    )



def _active_admins():
    return db.q(
        "SELECT COUNT(*) AS c FROM admins WHERE role='admin' AND active=1", one=True
    )["c"]


@console.get("/users")
@requires("admin")
def user_list():
    rows = db.q(
        "SELECT username, role, active, created_at FROM admins ORDER BY username"
    )
    return jsonify(
        items=[{**dict(row), "active": bool(row["active"])} for row in rows],
        roles=list(auth.ROLES),
        current=session["admin"],
    )


@console.post("/users")
@requires("admin")
def user_create():
    """Create an account. The generated password is returned once and never stored in clear."""
    data = body()
    username = str(data.get("username", "")).strip()
    role = str(data.get("role", "viewer")).strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", username):
        raise ValueError("Use 1-64 characters: letters, digits, dot, dash or underscore.")
    if role not in auth.ROLES:
        raise ValueError("Choose viewer, approver or admin.")
    if db.q("SELECT id FROM admins WHERE username=?", (username,), one=True):
        return jsonify(error="That account already exists."), 409
    password = secrets.token_urlsafe(18)
    with db.transaction():
        db.q(
            "INSERT INTO admins (username, password_hash, created_at, role, active, must_change_password) "
            "VALUES (?,?,?,?,1,1)",
            (username, generate_password_hash(password), audit.now(), role),
        )
        audit.log(session["admin"], "user.create", username, role)
    return jsonify(
        username=username, role=role, password=password, must_change_password=True
    ), 201


@console.post("/users/<username>/role")
@requires("admin")
def user_role(username):
    data = body()
    role = str(data.get("role", "")).strip()
    if role not in auth.ROLES:
        raise ValueError("Choose viewer, approver or admin.")
    row = db.q("SELECT role, active FROM admins WHERE username=?", (username,), one=True)
    if not row:
        return jsonify(error="No such account."), 404
    if row["role"] == "admin" and role != "admin" and _active_admins() <= 1:
        return jsonify(
            error="This is the last active admin. Promote another account first."
        ), 409
    with db.transaction():
        db.q("UPDATE admins SET role=? WHERE username=?", (role, username))
        audit.log(session["admin"], "user.role", username, role)
    return jsonify(ok=True, username=username, role=role)


@console.post("/users/<username>/active")
@requires("admin")
def user_active(username):
    data = body()
    active = data.get("active")
    if not isinstance(active, bool):
        raise ValueError("Send active: true or false.")
    row = db.q("SELECT role FROM admins WHERE username=?", (username,), one=True)
    if not row:
        return jsonify(error="No such account."), 404
    if not active and username == session["admin"]:
        return jsonify(
            error="Sign in as another admin to disable this account."
        ), 409
    if not active and row["role"] == "admin" and _active_admins() <= 1:
        return jsonify(error="This is the last active admin."), 409
    with db.transaction():
        db.q(
            "UPDATE admins SET active=? WHERE username=?",
            (1 if active else 0, username),
        )
        audit.log(
            session["admin"], "user.enable" if active else "user.disable", username
        )
    return jsonify(ok=True, username=username, active=active)


@console.get("/worker-settings")
@authenticated
def worker_settings_get():
    """The worker policy the console owns, plus how far each agent has caught up."""
    from . import worker_settings

    settings = worker_settings.current()
    return jsonify(
        settings=settings,
        agents=worker_settings.agent_state(settings["version"]),
        can_edit=auth.permitted(g.account["role"], "approver"),
        maximum=worker_settings.MAX_EXTENSIONS,
    )


@console.post("/worker-settings")
@requires("approver")
def worker_settings_save():
    """Save the file-type allowlist. Agents pick it up on their next heartbeat, no restart."""
    from . import worker_settings

    data = body()
    settings = worker_settings.save(
        data.get("include_extensions", []), data.get("exclude_extensions", []), session["admin"]
    )
    return jsonify(settings=settings, agents=worker_settings.agent_state(settings["version"]))


@console.get("/veeam")
@authenticated
def veeam_get():
    """Veeam backup jobs: the connection settings, the job list and what the last poll said."""
    from . import veeam

    return jsonify(
        settings=veeam.current(),
        summary=veeam.summary(),
        can_edit=auth.permitted(g.account["role"], "admin"),
        password_env=veeam.PASSWORD_ENV,
    )


@console.post("/veeam")
@requires("admin")  # the address is where a service password is sent: admin only
def veeam_save():
    from . import veeam

    try:
        settings = veeam.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings, summary=veeam.summary())


@console.post("/veeam/poll")
@requires("approver")
def veeam_poll():
    """Ask the Veeam server now instead of waiting for the cadence."""
    from . import veeam

    result = veeam.poll_once(force=True)
    return jsonify(ok=True, result=result, summary=veeam.summary())


@console.post("/veeam/report")
@requires("approver")
def veeam_report():
    """Paste a Veeam job-report email: the read path for a hospital without the REST API."""
    from . import veeam

    data = request.get_json(silent=True) or {}
    try:
        result = veeam.ingest_report(data.get("subject", ""), data.get("body", ""), session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(ok=True, result=result, summary=veeam.summary())


@console.get("/verify")
@authenticated
def verify_get():
    """Scheduled restore verification: the calendar, the last result and the log behind it."""
    from . import verify

    return jsonify(
        settings=verify.current(),
        log=verify.log(20),
        can_edit=auth.permitted(g.account["role"], "approver"),
    )


@console.post("/verify")
@requires("approver")
def verify_save():
    from . import verify

    try:
        settings = verify.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings, log=verify.log(20))


@console.post("/verify/run")
@requires("approver")
def verify_run():
    """Ask for a verification now instead of waiting for the calendar."""
    from . import verify

    try:
        request_id = verify.queue(session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(ok=True, request_id=request_id, settings=verify.current(), log=verify.log(20))


@console.get("/retention")
@authenticated
def retention_get():
    """How long recovery copies are kept, and which protected folders hold medical records."""
    from . import retention

    return jsonify(
        settings=retention.current(),
        can_edit=auth.permitted(g.account["role"], "approver"),
    )


@console.post("/retention")
@requires("approver")
def retention_save():
    """Save the retention policy. A period short enough to lose a record is refused here."""
    from . import retention

    try:
        settings = retention.save(request.get_json(silent=True) or {}, session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(settings=settings)


@console.get("/alerts")
@authenticated
def alerts_get():
    """Offline email alerts: the settings, and whether the SMTP password is in the environment."""
    from . import alerts

    return jsonify(
        settings=alerts.current(),
        can_edit=auth.permitted(g.account["role"], "admin"),
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/alerts")
@requires("admin")  # the address is where a service password is sent: admin only
def alerts_save():
    from . import alerts

    return jsonify(settings=alerts.save(body(), session["admin"]))


@console.post("/alerts/test")
@requires("approver")
def alerts_test():
    from . import alerts

    return jsonify(**alerts.send_test(session["admin"]))


@console.get("/response")
@authenticated
def response_get():
    """Automatic ransomware response: the settings, the allowlist and what it has done."""
    from . import response

    return jsonify(
        settings=response.current(),
        responses=response.list_responses(),
        can_edit=auth.permitted(g.account["role"], "admin"),
        directory_ready=bool(ad_auth.current()["enabled"]),
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/response")
@requires("admin")
def response_save():
    from . import response

    return jsonify(settings=response.save(body(), session["admin"]))


@console.post("/response/<int:response_id>/reenable")
@requires("approver")
def response_reenable(response_id):
    from . import response

    return jsonify(response=response.reenable(response_id, session["admin"]))


@console.get("/report")
@authenticated
def report_get():
    """The weekly report: when it goes out, and a preview of the numbers it will carry."""
    from . import report

    data = report.summary()
    return jsonify(
        settings=report.current(),
        summary=data,
        arabic=report.body_ar(data),
        can_edit=auth.permitted(g.account["role"], "approver"),
        alerts_ready=bool(alerts.current()["enabled"] and alerts.current()["smtp_host"]),
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.get("/report/pdf")
@requires("approver")
def report_pdf():
    """The weekly report as a document, for filing or printing. Taking one is audited."""
    from . import audit, gahar, report, weekly_doc

    data = report.summary()
    data["hospital"] = gahar.current().get("hospital_name") or "Nile of Hope Hospital"
    body = weekly_doc.build(data)
    audit.log(session["admin"], "report.export", f"weekly report {data['start']}..{data['end']}",
              f"{len(body)} bytes")
    filename = f"fileguard-weekly-{data['start']}_{data['end']}.pdf"
    return Response(
        body, mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@console.post("/report")
@requires("approver")
def report_save():
    from . import report

    return jsonify(settings=report.save(body(), session["admin"]))


@console.get("/attendance")
@authenticated
def attendance_get():
    """The attendance feed: the folder, the last import, the IDs still waiting for a name."""
    from . import attendance

    return jsonify(
        settings=attendance.current(),
        mapping=attendance.mapping(),
        unmapped=attendance.unmapped(50),
        can_edit=auth.permitted(g.account["role"], "approver"),
    )


@console.post("/attendance")
@requires("approver")
def attendance_save():
    from . import attendance

    return jsonify(settings=attendance.save(body(), session["admin"]))


@console.post("/attendance/import")
@requires("approver")
def attendance_import_now():
    from . import attendance

    try:
        return jsonify(result=attendance.import_folder())
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400


@console.post("/attendance/map")
@requires("approver")
def attendance_map_clock():
    from . import attendance

    payload = body()
    try:
        return jsonify(mapped=attendance.map_clock(
            payload.get("clock_id"), payload.get("account"), session["admin"]
        ), mapping=attendance.mapping(), unmapped=attendance.unmapped(50))
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400


@console.get("/timeline")
@authenticated
def timeline_get():
    """One account or one machine, everything FileGuard knows, in the order it happened."""
    from . import timeline

    subject = str(request.args.get("subject") or "").strip()
    try:
        hours = int(request.args.get("hours") or timeline.DEFAULT_HOURS)
    except (TypeError, ValueError):
        return jsonify(error="hours must be a whole number."), 400
    if not subject:
        return jsonify(error="Name an account or a machine.", rows=[], summary=None), 400
    try:
        rows = timeline.events(subject, hours=hours)
    except ValueError as exc:
        return jsonify(error=str(exc), rows=[], summary=None), 400
    return jsonify(rows=rows, summary=timeline.summary(rows, subject),
                   text=timeline.text(rows, subject))


@console.get("/snooping")
@authenticated
def snooping_get():
    """Cross-folder access: the settings, and the accounts that crossed recently."""
    from . import snoop

    return jsonify(
        settings=snoop.current(),
        recent=snoop.recent(20),
        can_edit=auth.permitted(g.account["role"], "approver"),
    )


@console.post("/snooping")
@requires("approver")
def snooping_save():
    from . import snoop

    return jsonify(settings=snoop.save(body(), session["admin"]))


@console.get("/ad/connection")
@authenticated
def ad_connection_get():
    """The directory connection: the switch, the cadence, and what the last check found."""
    from . import ad_watch

    return jsonify(
        settings=ad_watch.current(),
        state=ad_watch.state(),
        probe=ad_watch.probe(),
        can_edit=auth.permitted(g.account["role"], "approver"),
    )


@console.post("/ad/connection")
@requires("approver")
def ad_connection_save():
    from . import ad_watch

    return jsonify(settings=ad_watch.save(body(), session["admin"]))


@console.post("/ad/connection/check")
@requires("approver")
def ad_connection_check():
    from . import ad_watch

    return jsonify(result=ad_watch.check_once(force=True), state=ad_watch.state())


@console.get("/digest")
@authenticated
def digest_get():
    """The morning note: when it goes out, and the night it would describe right now."""
    from . import digest

    return jsonify(
        settings=digest.current(),
        summary=digest.summary(),
        preview=digest.body(digest.summary()),
        preview_ar=digest.body_ar(digest.summary()),
        can_edit=auth.permitted(g.account["role"], "approver"),
    )


@console.post("/digest")
@requires("approver")
def digest_save():
    from . import digest

    return jsonify(settings=digest.save(body(), session["admin"]))


@console.post("/digest/send")
@requires("approver")
def digest_send_now():
    from . import digest

    result = digest.send(force=True, actor=session["admin"])
    return jsonify(sent=result["sent"], summary=result["summary"])


@console.post("/report/send")
@requires("approver")
def report_send():
    from . import report

    result = report.send(force=True, actor=session["admin"])
    return jsonify(sent=result["sent"], summary=result["summary"])


@console.get("/burst")
@authenticated
def burst_get():
    """Ransomware burst detection: the settings, and the alerts nobody has acknowledged yet."""
    from . import burst

    return jsonify(
        settings=burst.current(),
        can_edit=auth.permitted(g.account["role"], "approver"),
        alerts=burst.list_alerts(),
        recent=burst.list_alerts(limit=12, include_acknowledged=True),
        environment=current_app.config["CONSOLE_ENVIRONMENT"],
    )


@console.post("/burst")
@requires("approver")
def burst_save():
    from . import burst

    return jsonify(settings=burst.save(body(), session["admin"]))


@console.post("/alerts/<int:alert_id>/ovr")
@requires("approver")
def alert_ovr(alert_id):
    """The OVR number the quality department gave this incident, or an empty string to clear it."""
    from . import ovr

    try:
        alert = ovr.set_reference(alert_id, (request.get_json(silent=True) or {}).get("reference", ""), session["admin"])
    except ValueError as exc:
        return jsonify(**refusals.error_body(exc)), 400
    return jsonify(alert=alert)


@console.get("/alerts/<int:alert_id>/ovr.pdf")
@authenticated
def alert_ovr_pdf(alert_id):
    """The printable one-page incident sheet for one alert."""
    from . import ovr

    try:
        payload, filename, _ = ovr.sheet(alert_id)
    except ValueError:
        return jsonify(error="That alert is not here anymore."), 404
    return Response(
        payload,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@console.post("/burst/alerts/<int:alert_id>/acknowledge")
@requires("approver")
def burst_acknowledge(alert_id):
    from . import burst

    return jsonify(alert=burst.acknowledge(alert_id, session["admin"]))
