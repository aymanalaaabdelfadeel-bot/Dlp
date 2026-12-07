"""Panic button: one action that stops the bleeding while people are still awake to press it.

A ransomware run on a file server is measured in minutes. Waiting for an automatic threshold to
cross, or for someone to find the right settings page, is time the encryption spends working. This
is the deliberate version of that: one button, one reason, every enrolled file server told to close
its SMB sessions, and the accounts the operator names disabled in the directory.

It is deliberately narrow. It does not delete anything, does not touch the repository, and does not
reach a machine the console cannot command: those steps are recorded as skipped with the reason.
The allowlists are respected, so a backup service account or a known-good machine is never cut. And
lifting the lockdown re-enables only the accounts this run disabled, not every account that happens
to be disabled in the directory.
"""

from . import ad_auth, audit, db, refusals, services

MAX_TARGETS = 200
MIN_REASON = 8


def _split(value):
    import re

    return [item.strip() for item in re.split(r"[,;\n]+", value or "") if item.strip()]


def _row():
    row = db.q("SELECT * FROM lockdown_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO lockdown_settings (id,cut_sessions,disable_accounts,allow_accounts,"
            "allow_machines,updated_at,updated_by) VALUES (1,1,1,'','','','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM lockdown_settings WHERE id=1", one=True)


def current():
    row = _row()
    return {
        "cut_sessions": bool(row["cut_sessions"]),
        "disable_accounts": bool(row["disable_accounts"]),
        "allow_accounts": _split(row["allow_accounts"]),
        "allow_machines": _split(row["allow_machines"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "active": active(),
        "runs": runs(5),
    }


def save(values, actor):
    _row()  # the settings row exists before the first update, whatever the driver
    cut = 1 if values.get("cut_sessions", True) else 0
    disable = 1 if values.get("disable_accounts", True) else 0
    accounts = ", ".join(_split(values.get("allow_accounts")))
    machines = ", ".join(_split(values.get("allow_machines")))
    db.q(
        "UPDATE lockdown_settings SET cut_sessions=?,disable_accounts=?,allow_accounts=?,"
        "allow_machines=?,updated_at=?,updated_by=? WHERE id=1",
        (cut, disable, accounts, machines, audit.now(), actor),
    )
    audit.log(actor, "lockdown.settings", "panic button settings",
              f"cut={bool(cut)}, disable={bool(disable)}, "
              f"allowed accounts={len(_split(accounts))}, allowed machines={len(_split(machines))}")
    return current()


def runs(limit=5):
    rows = db.q("SELECT * FROM lockdown_runs ORDER BY id DESC LIMIT ?", (limit,))
    return [dict(row) for row in rows]


def active():
    row = db.q("SELECT * FROM lockdown_runs WHERE state='active' ORDER BY id DESC", one=True)
    return dict(row) if row else None


def steps(run_id):
    rows = db.q("SELECT * FROM lockdown_steps WHERE run_id=? ORDER BY id", (run_id,))
    return [dict(row) for row in rows]


def _step(run_id, kind, target, state, detail=""):
    db.q(
        "INSERT INTO lockdown_steps (run_id,kind,target,state,detail,ts) VALUES (?,?,?,?,?,?)",
        (run_id, kind, target[:160], state, detail[:400], audit.now()),
    )


def _targets(devices, accounts):
    settings = current()
    allowed_machines = {item.lower() for item in settings["allow_machines"]}
    allowed_accounts = {item.lower() for item in settings["allow_accounts"]}
    if devices is None:
        rows = db.q("SELECT id, hostname FROM devices ORDER BY hostname")
        devices = [row["hostname"] for row in rows]
    devices = [item.strip() for item in devices if item and item.strip()]
    accounts = [item.strip() for item in (accounts or []) if item and item.strip()]
    if len(devices) > MAX_TARGETS or len(accounts) > MAX_TARGETS:
        raise refusals.Refusal(
            "lockdown.too_many_targets", f"At most {MAX_TARGETS} machines and accounts per lockdown.",
            limit=MAX_TARGETS,
        )
    return (
        [item for item in devices if item.lower() not in allowed_machines],
        [item for item in accounts if item.lower() not in allowed_accounts],
        [item for item in devices if item.lower() in allowed_machines],
        [item for item in accounts if item.lower() in allowed_accounts],
    )


def engage(actor, reason, accounts=None, devices=None):
    """Cut the sessions and disable the named accounts. Records every step, including the skips."""
    reason = (reason or "").strip()
    if len(reason) < MIN_REASON:
        raise ValueError("Write the reason for the lockdown: it goes in the audit trail.")
    if active():
        raise ValueError("A lockdown is already active. Lift it before starting another.")
    settings = current()
    devices, accounts, kept_machines, kept_accounts = _targets(devices, accounts)
    if not devices and not accounts:
        raise ValueError("Nothing to lock down: no machine and no account is in scope.")

    run_id = db.q(
        "INSERT INTO lockdown_runs (started_at,started_by,reason,state) VALUES (?,?,?,'active') RETURNING id",
        (audit.now(), actor, reason), one=True,
    )["id"]
    cut = disabled = 0
    for hostname in kept_machines:
        _step(run_id, "device", hostname, "skipped", "on the allowlist: never cut")
    for account in kept_accounts:
        _step(run_id, "account", account, "skipped", "on the allowlist: never disabled")

    for hostname in devices:
        if not settings["cut_sessions"]:
            _step(run_id, "device", hostname, "skipped", "cutting sessions is switched off in the settings")
            continue
        row = db.q("SELECT id FROM devices WHERE hostname=?", (hostname,), one=True)
        if row is None:
            _step(run_id, "device", hostname, "skipped", "the device is not enrolled, so no command was queued")
            continue
        try:
            services.queue_device_command(row["id"], "isolate_smb", actor=actor, argument="lockdown")
            _step(run_id, "device", hostname, "queued", "the file server closes its SMB sessions on its next heartbeat")
            cut += 1
        except ValueError as exc:
            _step(run_id, "device", hostname, "failed", str(exc))

    for account in accounts:
        if not settings["disable_accounts"]:
            _step(run_id, "account", account, "skipped", "disabling accounts is switched off in the settings")
            continue
        try:
            dn = ad_auth.set_account_enabled(account, False)
            _step(run_id, "account", account, "disabled", f"directory account {dn} disabled")
            disabled += 1
        except Exception as exc:  # directory down, no rights, account missing
            _step(run_id, "account", account, "failed", str(exc)[:400])

    db.q(
        "UPDATE lockdown_runs SET devices_cut=?,accounts_disabled=?,accounts_text=? WHERE id=?",
        (cut, disabled, ", ".join(accounts)[:2000], run_id),
    )
    audit.log(actor, "lockdown.engaged", f"run {run_id}",
              f"{cut} machine(s) cut, {disabled} account(s) disabled. Reason: {reason}")
    return run(run_id)


def run(run_id):
    row = db.q("SELECT * FROM lockdown_runs WHERE id=?", (run_id,), one=True)
    if row is None:
        raise ValueError("Unknown lockdown.")
    return {**dict(row), "steps": steps(run_id)}


def lift(actor, note=""):
    """End the lockdown and re-enable only the accounts this run disabled."""
    record = active()
    if record is None:
        raise ValueError("No lockdown is active.")
    reenabled, failed = [], []
    for account in _split(record["accounts_text"]):
        step = db.q(
            "SELECT * FROM lockdown_steps WHERE run_id=? AND kind='account' AND target=? AND state='disabled'",
            (record["id"], account), one=True,
        )
        if step is None:
            continue
        try:
            ad_auth.set_account_enabled(account, True)
            _step(record["id"], "account", account, "re-enabled", f"re-enabled by {actor}")
            reenabled.append(account)
        except Exception as exc:
            _step(record["id"], "account", account, "re-enable failed", str(exc)[:400])
            failed.append(account)
    db.q(
        "UPDATE lockdown_runs SET state='lifted',lifted_at=?,lifted_by=? WHERE id=?",
        (audit.now(), actor, record["id"]),
    )
    audit.log(actor, "lockdown.lifted", f"run {record['id']}",
              f"{len(reenabled)} account(s) re-enabled, {len(failed)} failed. {note}".strip())
    return run(record["id"])
