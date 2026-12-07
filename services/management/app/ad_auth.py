"""Active Directory sign-in for the console: LDAPS, StartTLS, or plain LDAP when someone insists.

LDAPS on 636 is the default and the transport the page recommends. StartTLS upgrades a 389 connection
before the bind. Plain LDAP is available because a site may have an appliance that only speaks it, but
it sends the bind password across the network in clear: the save needs an explicit acknowledged-risk
tick from an administrator and the choice is written to the audit trail.

Local accounts stay the break-glass path. An AD account is created on first successful sign-in and
mirrors the role its group maps to; its stored local hash is random, so it can never be used to sign
in locally. Bind credentials are never logged, and the user's password only ever reaches the
connection that verifies it.
"""

import json
import os
import re
import secrets

from werkzeug.security import generate_password_hash

from . import audit, db, refusals

TRANSPORTS = ("ldaps", "starttls", "ldap")
ROLES = ("viewer", "approver", "admin")
MAX_GROUPS = 50
_DN = re.compile(r"[A-Za-z0-9 _.,=+@-]{3,400}")


def service_password():
    """The directory service account password, from the one name every AD path reads.

    FC_LDAP_PASSWORD is canonical. Older installs and the Windows installer wrote LDAP_PASSWORD, so
    it is still honoured; create_app maps it once at startup, and this keeps a direct import working
    in a script or a test that never went through create_app.
    """
    return os.environ.get("FC_LDAP_PASSWORD") or os.environ.get("LDAP_PASSWORD", "")


def _row():
    row = db.q("SELECT * FROM ad_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO ad_settings (id,enabled,server,port,transport,base_dn,bind_dn,group_map,ca_cert_file,"
            "updated_at,updated_by) VALUES (1,0,'',636,'ldaps','','','{}','','','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM ad_settings WHERE id=1", one=True)


def current():
    row = _row()
    try:
        groups = json.loads(row["group_map"] or "{}")
    except ValueError:
        groups = {}
    return {
        "enabled": bool(row["enabled"]),
        "server": row["server"],
        "port": int(row["port"]),
        "transport": row["transport"],
        "base_dn": row["base_dn"],
        "bind_dn": row["bind_dn"],
        "ca_cert_file": row["ca_cert_file"],
        "group_map": groups,
        "plaintext_acknowledged": bool(row["plaintext_acknowledged"]),
        "bind_password_set": bool(service_password()),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the directory settings as a JSON object.")
    enabled = payload.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false.")
    server = str(payload.get("server", "")).strip()
    if enabled and not re.fullmatch(r"[A-Za-z0-9.-]{1,255}", server):
        raise ValueError("Enter the directory server name, for example dc01.hospital.local.")
    try:
        port = int(payload.get("port", 636))
    except (TypeError, ValueError):
        raise ValueError("The port must be a number.") from None
    if not 1 <= port <= 65535:
        raise ValueError("The port must be between 1 and 65535.")
    transport = str(payload.get("transport", "ldaps")).strip().lower()
    if transport not in TRANSPORTS:
        raise ValueError("Use ldaps (636), starttls (389) or ldap (389, unencrypted).")
    acknowledged = payload.get("plaintext_acknowledged", False)
    if not isinstance(acknowledged, bool):
        raise ValueError("plaintext_acknowledged must be true or false.")
    if enabled and transport == "ldap" and not acknowledged:
        # Allowed, but never silently: the bind password would cross the network in clear.
        raise ValueError(
            "Plain LDAP sends the bind password unencrypted. Tick the acknowledged-risk box to use it."
        )
    base_dn = str(payload.get("base_dn", "")).strip()
    bind_dn = str(payload.get("bind_dn", "")).strip()
    ca_cert_file = str(payload.get("ca_cert_file", "")).strip()
    if enabled:
        if not _DN.fullmatch(base_dn):
            raise refusals.Refusal(
                "ad_auth.base_dn_invalid", "Enter the base DN, for example DC=hospital,DC=local."
            )
        if not _DN.fullmatch(bind_dn):
            raise refusals.Refusal(
                "ad_auth.bind_dn_invalid", "Enter the bind DN, for example DC=hospital,DC=local."
            )
    group_map = payload.get("group_map", {})
    if not isinstance(group_map, dict):
        raise ValueError("Send group_map as an object of group DN to role.")
    if len(group_map) > MAX_GROUPS:
        raise refusals.Refusal("ad_auth.too_many_groups", f"Map at most {MAX_GROUPS} groups.", limit=MAX_GROUPS)
    cleaned = {}
    for group, role in group_map.items():
        group = str(group).strip()
        role = str(role).strip().lower()
        if role not in ROLES:
            raise refusals.Refusal(
                "ad_auth.role_invalid",
                f"'{role}' is not a role. Use viewer, approver or admin.",
                role=role,
            )
        if not group:
            continue
        if "=" not in group or not _DN.fullmatch(group):
            raise refusals.Refusal(
                "ad_auth.group_invalid", f"'{group}' is not a group distinguished name.", group=group
            )
        cleaned[group.lower()] = role
    return {
        "enabled": 1 if enabled else 0,
        "server": server,
        "port": port,
        "transport": transport,
        "base_dn": base_dn,
        "bind_dn": bind_dn,
        "ca_cert_file": ca_cert_file,
        "group_map": json.dumps(cleaned, sort_keys=True),
        "plaintext_acknowledged": 1 if (transport == "ldap" and acknowledged) else 0,
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE ad_settings SET enabled=?,server=?,port=?,transport=?,base_dn=?,bind_dn=?,group_map=?,"
            "ca_cert_file=?,plaintext_acknowledged=?,updated_at=?,updated_by=? WHERE id=1",
            (
                values["enabled"], values["server"], values["port"], values["transport"], values["base_dn"],
                values["bind_dn"], values["group_map"], values["ca_cert_file"],
                values["plaintext_acknowledged"], audit.now(), actor,
            ),
        )
        audit.log(
            actor, "ad.settings.save", "directory sign-in",
            ("on" if values["enabled"] else "off") + f", {values['transport']} {values['port']}, "
            + f"{len(json.loads(values['group_map']))} groups"
            + (", plain LDAP acknowledged: bind password unencrypted" if values["plaintext_acknowledged"] else ""),
        )
    return current()


def role_for(groups, group_map):
    """The highest role any of the user's groups maps to, or None when nothing matches."""
    order = {"viewer": 0, "approver": 1, "admin": 2}
    found = None
    for group in groups:
        role = group_map.get(str(group).strip().lower())
        if role and (found is None or order[role] > order[found]):
            found = role
    return found


def verify(username, password):
    """Bind as the user over TLS and return {dn, display, groups} or None for a bad password.

    Everything that touches ldap3 lives in _lookup, so tests replace one function and never need a
    directory. The user's password is passed straight to the TLS bind and is not stored or logged.
    """
    settings = current()
    if not settings["enabled"] or not settings["server"]:
        return None
    return _lookup(settings, username, password)


def _connection_mode(settings):
    """(use_ssl, tls, auto_bind) for the configured transport.

    ldaps: TLS from the first byte. starttls: a 389 connection upgraded before any bind, which is why
    the bind has to wait for AUTO_BIND_TLS_BEFORE_BIND. ldap: no TLS at all - the password is in clear
    and the page says so before anyone can save it.
    """
    import ssl

    from ldap3 import AUTO_BIND_TLS_BEFORE_BIND, Tls

    transport = settings["transport"]
    if transport == "ldap":
        return False, None, True
    tls = Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=settings["ca_cert_file"] or None)
    if transport == "starttls":
        return False, tls, AUTO_BIND_TLS_BEFORE_BIND
    return True, tls, True


def _lookup(settings, username, password):
    from ldap3 import ALL, Connection, Server
    from ldap3.utils.conv import escape_filter_chars

    use_ssl, tls, auto_bind = _connection_mode(settings)
    server = Server(
        settings["server"], port=settings["port"], use_ssl=use_ssl,
        tls=tls, get_info=ALL, connect_timeout=8,
    )
    service = Connection(
        server, user=settings["bind_dn"], password=service_password(),
        auto_bind=auto_bind, read_only=True, receive_timeout=8,
    )
    try:
        escaped = escape_filter_chars(username)
        if not service.search(
            settings["base_dn"], f"(sAMAccountName={escaped})",
            attributes=["distinguishedName", "displayName", "memberOf", "sAMAccountName"],
            size_limit=2,
        ) or not service.entries:
            return None
        entry = service.entries[0]
        dn = str(entry.entry_dn)
        groups = [str(group) for group in (entry.memberOf or [])]
        display = str(entry.displayName) if entry.displayName else username
    finally:
        service.unbind()
    user = Connection(server, user=dn, password=password, auto_bind=auto_bind, read_only=True, receive_timeout=8)
    try:
        if not user.bound:
            return None
    finally:
        user.unbind()
    return {"dn": dn, "display": display, "groups": groups}


def snapshot():
    """One read-only read of the users and groups the console depends on. Never writes.

    Returns {"users": [{"sam", "display", "disabled", "groups"}], "groups": [cn, ...]}.
    Raises ValueError when the directory is not configured, so the page can say why it is empty.
    """
    settings = current()
    if not settings["enabled"] or not settings["server"]:
        raise ValueError("Directory sign-in is not configured, so there is nothing to check.")
    return _snapshot(settings)


def _snapshot(settings):
    from ldap3 import ALL, Connection, Server

    use_ssl, tls, auto_bind = _connection_mode(settings)
    server = Server(
        settings["server"], port=settings["port"], use_ssl=use_ssl,
        tls=tls, get_info=ALL, connect_timeout=8,
    )
    service = Connection(
        server, user=settings["bind_dn"], password=service_password(),
        auto_bind=auto_bind, read_only=True, receive_timeout=15,
    )
    users, groups = [], []
    try:
        service.search(
            settings["base_dn"], "(objectClass=user)",
            attributes=["sAMAccountName", "displayName", "userAccountControl", "memberOf"],
            size_limit=20000,
        )
        for entry in service.entries:
            sam = str(entry.sAMAccountName) if entry.sAMAccountName else ""
            if not sam:
                continue
            control = int(entry.userAccountControl.value or 0)
            users.append({
                "sam": sam,
                "display": str(entry.displayName) if entry.displayName else sam,
                "disabled": bool(control & ACCOUNTDISABLE),
                "groups": [str(group) for group in (entry.memberOf or [])],
            })
        service.search(
            settings["base_dn"], "(objectClass=group)", attributes=["cn"], size_limit=20000,
        )
        groups = [str(entry.cn) for entry in service.entries if entry.cn]
    finally:
        service.unbind()
    return {"users": users, "groups": groups}


ACCOUNTDISABLE = 2  # the userAccountControl bit that disables an account


def set_account_enabled(username, enabled):
    """Disable or re-enable one directory account over the configured transport.

    Used by the automatic ransomware response and by the console's re-enable button. The service
    account needs the right to write userAccountControl on accounts in the target OU; it does not
    need Domain Admin. Returns the distinguished name it changed, or raises.
    """
    settings = current()
    if not settings["enabled"] or not settings["server"]:
        raise ValueError("Directory sign-in is not configured, so the account cannot be changed.")
    return _set_enabled(settings, username, enabled)


def _set_enabled(settings, username, enabled):
    from ldap3 import ALL, MODIFY_REPLACE, Connection, Server
    from ldap3.utils.conv import escape_filter_chars

    use_ssl, tls, auto_bind = _connection_mode(settings)
    server = Server(
        settings["server"], port=settings["port"], use_ssl=use_ssl,
        tls=tls, get_info=ALL, connect_timeout=8,
    )
    service = Connection(
        server, user=settings["bind_dn"], password=service_password(),
        auto_bind=auto_bind, read_only=False, receive_timeout=8,
    )
    try:
        escaped = escape_filter_chars(username)
        if not service.search(
            settings["base_dn"], f"(sAMAccountName={escaped})",
            attributes=["distinguishedName", "userAccountControl"], size_limit=2,
        ) or not service.entries:
            raise refusals.Refusal("ad_auth.account_missing", f"No directory account named {username}.", username=username)
        entry = service.entries[0]
        dn = str(entry.entry_dn)
        current_value = int(entry.userAccountControl.value or 0)
        wanted = (current_value & ~ACCOUNTDISABLE) if enabled else (current_value | ACCOUNTDISABLE)
        if wanted == current_value:
            return dn  # already in the wanted state: no write, no noise in the directory
        if not service.modify(dn, {"userAccountControl": [(MODIFY_REPLACE, [wanted])]}):
            raise refusals.Refusal(
                "ad_auth.directory_refused",
                f"The directory refused the change: {service.result.get('message', 'no reason given')}",
                detail=str(service.result.get("message", "no reason given")),
            )
    finally:
        service.unbind()
    return dn


def sign_in(username, password):
    """Authenticate through AD and mirror the account locally. Returns (role, created) or raises ValueError.

    The caller audits the outcome; this function never logs the password.
    """
    settings = current()
    if not settings["enabled"] or not settings["server"]:
        return None
    result = verify(username, password)
    if not result:
        return None
    role = role_for(result["groups"], settings["group_map"])
    if not role:
        raise PermissionError("no-mapped-group")
    existing = db.q("SELECT role, active, source FROM admins WHERE username=?", (username,), one=True)
    if existing and not existing["active"]:
        raise PermissionError("disabled")
    if existing and existing["source"] == "local":
        # A local account of the same name wins: AD must not take over the break-glass account.
        return None
    created = False
    with db.transaction():
        if existing:
            if existing["role"] != role:
                db.q("UPDATE admins SET role=? WHERE username=?", (role, username))
                audit.log(username, "user.role", username, role + " (directory group)")
        else:
            # A random local hash: this account cannot be used for a local password sign-in.
            db.q(
                "INSERT INTO admins (username,password_hash,created_at,role,active,must_change_password,source) "
                "VALUES (?,?,?,?,1,0,'ad')",
                (username, generate_password_hash(secrets.token_urlsafe(32)), audit.now(), role),
            )
            created = True
            audit.log(username, "user.create", username, role + " (directory)")
    return role, created
