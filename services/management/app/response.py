"""Automatic ransomware response: cut the account's SMB sessions, disable the directory account, tell IT.

A confirmed burst is a machine destroying files. Waiting for a person to read an email costs the
hospital files, so the response runs by itself, in two steps that fail independently:

1. the file server closes the offending account's SMB sessions (the worker runs the command),
2. the console disables the account in Active Directory over the same LDAPS connection sign-in uses.

Either step can fail on its own - a worker with remote commands disabled, a domain controller that
cannot be reached - and the email says exactly which step worked. That honesty is the point: a
response that reports "handled" when only half of it ran is worse than no response.

Nothing is cut for an allowlisted account, an allowlisted machine, or inside the nightly backup
window. Those exist so Veeam and the other known-good jobs never get stopped mid-run. Every decision
is audited, and a person can re-enable an account from the console in one action.
"""

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import current_app

from . import ad_auth, alerts, audit, db, refusals, services

DEFAULT_BACKUP_START, DEFAULT_BACKUP_END = 20, 6
DEFAULT_TIMEZONE = "Africa/Cairo"
_ACCOUNT = re.compile(r"[A-Za-z0-9 ._$@\\-]{1,160}")
_MACHINE = re.compile(r"[A-Za-z0-9._-]{1,63}")


def _row():
    row = db.q("SELECT * FROM response_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO response_settings (id,auto_respond,cut_smb,disable_ad,allow_accounts,"
            "allow_machines,backup_window_enabled,backup_start_hour,backup_end_hour,backup_timezone,"
            "armed,kill_switch,updated_at,updated_by) "
            "VALUES (1,1,1,1,'','',1,?,?,?,0,0,'','')",
            (DEFAULT_BACKUP_START, DEFAULT_BACKUP_END, DEFAULT_TIMEZONE),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM response_settings WHERE id=1", one=True)


def _split(value):
    return [item.strip() for item in re.split(r"[,;\n]+", value or "") if item.strip()]


def current():
    row = _row()
    return {
        "auto_respond": bool(row["auto_respond"]),
        "cut_smb": bool(row["cut_smb"]),
        "disable_ad": bool(row["disable_ad"]),
        "allow_accounts": _split(row["allow_accounts"]),
        "allow_machines": _split(row["allow_machines"]),
        "backup_window_enabled": bool(row["backup_window_enabled"]),
        "backup_start_hour": int(row["backup_start_hour"]),
        "backup_end_hour": int(row["backup_end_hour"]),
        "backup_timezone": row["backup_timezone"] or DEFAULT_TIMEZONE,
        "armed": bool(row["armed"]),
        "kill_switch": bool(row["kill_switch"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the response settings as a JSON object.")
    flags = {}
    for key in ("auto_respond", "cut_smb", "disable_ad", "backup_window_enabled", "armed", "kill_switch"):
        default = False if key in ("armed", "kill_switch") else True
        value = payload.get(key, default)
        if not isinstance(value, bool):
            raise refusals.Refusal("response.flag_not_boolean", f"{key} must be true or false.", field=key)
        flags[key] = 1 if value else 0
    accounts = _split(str(payload.get("allow_accounts", "")))[:200] if isinstance(
        payload.get("allow_accounts", ""), str
    ) else [str(item) for item in payload.get("allow_accounts") or []][:200]
    machines = _split(str(payload.get("allow_machines", "")))[:200] if isinstance(
        payload.get("allow_machines", ""), str
    ) else [str(item) for item in payload.get("allow_machines") or []][:200]
    for account in accounts:
        if not _ACCOUNT.fullmatch(account):
            raise refusals.Refusal(
                "response.account_invalid", f"'{account}' is not an account name.", account=account
            )
    for machine in machines:
        if not _MACHINE.fullmatch(machine):
            raise refusals.Refusal(
                "response.machine_invalid", f"'{machine}' is not a machine name.", machine=machine
            )
    try:
        start = int(payload.get("backup_start_hour", DEFAULT_BACKUP_START))
        end = int(payload.get("backup_end_hour", DEFAULT_BACKUP_END))
    except (TypeError, ValueError):
        raise ValueError("The backup window hours must be whole numbers.") from None
    if not 0 <= start <= 23 or not 0 <= end <= 23:
        raise ValueError("The backup window hours must be between 0 and 23.")
    zone = str(payload.get("backup_timezone") or DEFAULT_TIMEZONE).strip()
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("The backup window needs a valid IANA time zone, for example Africa/Cairo.") from None
    return {
        **flags,
        "allow_accounts": ",".join(accounts),
        "allow_machines": ",".join(machines),
        "backup_start_hour": start,
        "backup_end_hour": end,
        "backup_timezone": zone,
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE response_settings SET auto_respond=?,cut_smb=?,disable_ad=?,allow_accounts=?,"
            "allow_machines=?,backup_window_enabled=?,backup_start_hour=?,backup_end_hour=?,"
            "backup_timezone=?,armed=?,kill_switch=?,updated_at=?,updated_by=? WHERE id=1",
            (
                values["auto_respond"], values["cut_smb"], values["disable_ad"],
                values["allow_accounts"], values["allow_machines"], values["backup_window_enabled"],
                values["backup_start_hour"], values["backup_end_hour"], values["backup_timezone"],
                values["armed"], values["kill_switch"], audit.now(), actor,
            ),
        )
        audit.log(
            actor, "response.settings.save", "ransomware response",
            ("auto" if values["auto_respond"] else "off")
            + f", cut={'on' if values['cut_smb'] else 'off'}, ad={'on' if values['disable_ad'] else 'off'}, "
            + f"{len(_split(values['allow_accounts']))} accounts and "
            + f"{len(_split(values['allow_machines']))} machines allowlisted",
        )
        audit.log(
            actor, "response.settings.armed", "ransomware response",
            ("armed" if values["armed"] else "not armed")
            + (" - emergency stop engaged" if values["kill_switch"] else ""),
        )
    return current()


def _in_window(settings, now=None):
    """True inside the nightly backup window, including one that runs past midnight.

    The hours are wall-clock hours in the hospital's own time zone, not UTC: a window entered as
    20:00-06:00 has to cover the Veeam job that runs at 20:00 in Cairo, which is 18:00 UTC in winter.
    """
    if not settings["backup_window_enabled"]:
        return False
    now = now or datetime.now(timezone.utc)
    try:
        zone = ZoneInfo(settings.get("backup_timezone") or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo(DEFAULT_TIMEZONE)
    now = now.astimezone(zone)
    start, end = settings["backup_start_hour"], settings["backup_end_hour"]
    hour = now.hour
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end  # wraps midnight


def allowlisted(settings, account, device):
    lowered_account = account.lower()
    for entry in settings["allow_accounts"]:
        if lowered_account == entry.lower() or lowered_account.endswith("\\" + entry.lower()):
            return f"account {entry} is allowlisted"
    for entry in settings["allow_machines"]:
        if entry.lower() == (device or "").lower():
            return f"machine {entry} is allowlisted"
    if _in_window(settings):
        return (
            f"inside the backup window "
            f"{settings['backup_start_hour']:02d}:00-{settings['backup_end_hour']:02d}:00 "
            f"{settings.get('backup_timezone') or DEFAULT_TIMEZONE}"
        )
    return None


def _record(alert_id, device, account, trigger_file, files, events):
    return db.q(
        "INSERT INTO security_responses (ts,alert_id,device,account,trigger_file,file_count,event_count) "
        "VALUES (?,?,?,?,?,?,?) RETURNING id",
        (audit.now(), alert_id, device, account, (trigger_file or "")[:400], files, events),
        one=True,
    )["id"]


def _update(response_id, **fields):
    if not fields:
        return
    assignments = ",".join(f"{key}=?" for key in fields)
    db.q(
        f"UPDATE security_responses SET {assignments} WHERE id=?",
        tuple(fields.values()) + (response_id,),
    )


def _email(settings, response, reasons, drill=False):
    mail = alerts.current()
    if not (mail["enabled"] and mail["smtp_host"] and mail["recipients"]):
        return "email skipped: alerting is not configured"
    console = current_app.config.get("PUBLIC_CONSOLE_URL", "")
    lines = [
        f"FileGuard cut off {response['account']} on {response['device']}.",
        "",
        "Why:",
        *[f"  - {line}" for line in reasons],
        "",
        "What was done:",
        f"  SMB sessions: {response['smb_state']}"
        + (f" ({response['smb_detail']})" if response["smb_detail"] else ""),
        f"  Directory account: {response['ad_state']}"
        + (f" ({response['ad_detail']})" if response["ad_detail"] else ""),
        "",
    ]
    if response["trigger_file"]:
        lines.append(f"Triggering file: {response['trigger_file']}")
    lines += [
        "",
        "If this was a backup, a migration or a mistake, re-enable the account in the console:",
        f"{console}/settings",
        "",
        "Recovery copies of the deleted files are under Recovery in the same console.",
    ]
    if drill:
        lines = [
            "THIS IS A FIRE DRILL. No account was touched and no session was cut.",
            "What the response would have done is printed below.",
            "",
        ] + lines
    try:
        alerts.deliver(
            mail,
            ("[DRILL] " if drill else "")
            + f"[FileGuard] {response['account']} cut off on {response['device']} - possible ransomware",
            "\n".join(lines) + "\n",
        )
    except Exception as exc:  # a mail problem must not undo a cut that already happened
        audit.log("alerting", "alert.failed", response["device"], str(exc)[:200])
        return f"email failed: {str(exc)[:120]}"
    return "email sent"


def armed_block(settings):
    """Why the automatic response must not run, or None when every gate is open.

    Four independent gates, so no single switch can start cutting sessions or disabling accounts on
    a fresh install: the host has to allow remote commands, an operator has to confirm the response,
    an allowlist has to exist, and the emergency stop has to be released. The emergency stop lives in
    the console database, not in the same setting that turns the response on, so it still works when
    the setting was changed by mistake or by an installer.
    """
    if settings["kill_switch"]:
        return "the emergency stop is engaged"
    if not settings["armed"]:
        return "automatic response has not been confirmed on this installation"
    if not (settings["allow_accounts"] or settings["allow_machines"]):
        return "no allowlist is set, so automatic response stays off"
    if not settings["auto_respond"]:
        return "automatic response is off"
    return None


def respond(alert_id, device, account, trigger_file, files, events, now=None, reason=None,
            drill=False):
    """The automatic response to one confirmed burst, or to one high-confidence signal.

    Returns the recorded response or a skip note. `reason` replaces the burst wording for a signal
    that stands on its own: a deleted shadow copy is not a count of files.
    """
    settings = current()
    if drill:
        # A drill walks the same decision and the same record, and stops before anything real.
        return _drill_respond(alert_id, device, account, trigger_file, files, events, settings)
    blocked = armed_block(settings)
    if blocked:
        audit.log("response", "response.skipped", device, blocked)
        return {"skipped": blocked}
    blocked = allowlisted(settings, account, device)
    if blocked:
        audit.log("response", "response.skipped", device, f"{account}: {blocked}")
        return {"skipped": blocked}

    reasons = (
        [reason]
        if reason
        else [
            f"{files} files touched in the detection window on {device} ({events} events)",
            f"the busiest account on that machine was {account}",
        ]
    )
    if trigger_file:
        reasons.append(f"the latest file it touched was {trigger_file}")

    response_id = _record(alert_id, device, account, trigger_file, files, events)
    smb_state, smb_detail = "not requested", ""
    ad_state, ad_detail = "not requested", ""
    command_id = None

    if settings["cut_smb"]:
        device_row = db.q("SELECT id FROM devices WHERE hostname=?", (device,), one=True)
        if device_row is None:
            # A signal can arrive from a host that has not enrolled yet, or that was removed.
            # The alert still goes out; a command for a device the console cannot reach would
            # only sit in the queue and read as if something had been cut.
            smb_state, smb_detail = "skipped", "the device is not enrolled, so no command was queued"
        else:
            try:
                command_id = services.queue_device_command(
                    device_row["id"], "cut_smb_user", actor="response", argument=account
                )
                smb_state, smb_detail = "queued", "the file server closes the sessions on its next heartbeat"
            except ValueError as exc:
                smb_state, smb_detail = "failed", str(exc)
    else:
        smb_detail = "cutting sessions is switched off in the settings"

    if settings["disable_ad"]:
        try:
            dn = ad_auth.set_account_enabled(account, False)
            ad_state, ad_detail = "disabled", f"directory account {dn} disabled"
        except Exception as exc:  # directory down, no rights, account missing
            ad_state, ad_detail = "failed", str(exc)[:200]
    else:
        ad_detail = "disabling directory accounts is switched off in the settings"

    _update(response_id, smb_state=smb_state, smb_detail=smb_detail, ad_state=ad_state,
            ad_detail=ad_detail, command_id=command_id)
    response = dict(db.q("SELECT * FROM security_responses WHERE id=?", (response_id,), one=True))
    notified = _email(settings, response, reasons)
    audit.log(
        "response", "response.cut", f"{account} on {device}",
        f"smb={smb_state}, ad={ad_state}, {notified}",
    )
    return {**response, "notified": notified}


def _drill_respond(alert_id, device, account, trigger_file, files, events, settings):
    """Record what the response would do, and do none of it."""
    response_id = _record(alert_id, device, account, trigger_file, files, events)
    db.q("UPDATE security_responses SET drill=1 WHERE id=?", (response_id,))
    smb_state = "drill - would cut sessions" if settings["cut_smb"] else "drill - cutting is off"
    ad_state = "drill - would disable account" if settings["disable_ad"] else "drill - disabling is off"
    _update(
        response_id,
        smb_state=smb_state,
        smb_detail="nothing was sent to the file server",
        ad_state=ad_state,
        ad_detail="the directory was not contacted",
    )
    response = dict(db.q("SELECT * FROM security_responses WHERE id=?", (response_id,), one=True))
    reasons = [f"DRILL: {files} simulated decoy files in the detection window on {device}"]
    if trigger_file:
        reasons.append(f"the simulated last file was {trigger_file}")
    notified = _email(settings, response, reasons, drill=True)
    audit.log(
        "drill",
        "drill.response",
        f"{account} on {device}",
        f"smb={smb_state}, ad={ad_state}, {notified}",
    )
    return {**response, "notified": notified}


def reenable(response_id, actor):
    """Put a wrongly cut account back. Audited, and idempotent."""
    row = db.q("SELECT * FROM security_responses WHERE id=?", (response_id,), one=True)
    if not row:
        raise ValueError("That response is not here anymore.")
    if row["reenabled_at"]:
        return dict(row)
    if row["ad_state"] != "disabled":
        raise ValueError("This response did not disable a directory account, so there is nothing to restore.")
    try:
        dn = ad_auth.set_account_enabled(row["account"], True)
    except Exception as exc:
        audit.log(actor, "response.reenable", row["account"], f"failed: {str(exc)[:160]}")
        raise refusals.Refusal(
            "response.reenable_failed", f"The account could not be re-enabled: {exc}", detail=str(exc)
        ) from None
    with db.transaction():
        _update(response_id, reenabled_by=actor, reenabled_at=audit.now())
        audit.log(actor, "response.reenable", row["account"], f"{dn} enabled again")
    return dict(db.q("SELECT * FROM security_responses WHERE id=?", (response_id,), one=True))


def list_responses(limit=20):
    return [
        dict(row)
        for row in db.q(
            "SELECT r.*,d.hostname AS device_name FROM security_responses r "
            "LEFT JOIN devices d ON d.hostname=r.device ORDER BY r.id DESC LIMIT ?",
            (limit,),
        )
    ]
