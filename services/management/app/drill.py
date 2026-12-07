"""Fire-drill mode: prove the alarm chain works, without touching a real file or a real account.

A hospital that has never seen its own alarm go off cannot tell a working system from a quiet one.
This module runs a simulated ransomware burst: synthetic delete events for decoy file names on a
drill machine, through the real detection, the real alert, the real email renderer and the real
response decision, with the response recording what it *would* have done instead of cutting a
session or disabling an account. Every record it writes is marked DRILL, and the synthetic events
are removed before the run returns.

What it proves: detection fires at the configured threshold, the alert reaches the console and the
inbox, the response chain reaches its decision, and the audit trail records all of it.
What it cannot prove: that a real machine's agent reports events, and that a real restore brings real
bytes back. Those are the isolated-machine attack simulation and the recovery lab, in that order.
"""

from . import audit, burst, db, refusals

DEFAULT_FILES = 500
MIN_FILES, MAX_FILES = 10, 5000
DEFAULT_ACCOUNT = "NILEHOPE\\fire-drill"
DEFAULT_DEVICE = "DRILL-DECOY-01"
DECOY_FOLDER = "D:\\Shares\\FireDrill"


def _row():
    row = db.q("SELECT * FROM drill_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO drill_settings (id,enabled,file_count,account,device,send_email,updated_at,"
            "updated_by) VALUES (1,0,?,?,?,1,'','')",
            (DEFAULT_FILES, DEFAULT_ACCOUNT, DEFAULT_DEVICE),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM drill_settings WHERE id=1", one=True)


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "file_count": int(row["file_count"]),
        "account": row["account"],
        "device": row["device"],
        "send_email": bool(row["send_email"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "min_files": MIN_FILES,
        "max_files": MAX_FILES,
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the fire-drill settings as a JSON object.")
    try:
        files = int(payload.get("file_count", DEFAULT_FILES))
    except (TypeError, ValueError):
        raise ValueError("The number of decoy files must be a whole number.") from None
    if not MIN_FILES <= files <= MAX_FILES:
        raise refusals.Refusal(
            "drill.file_count_out_of_range",
            f"The drill must delete between {MIN_FILES} and {MAX_FILES} decoy files.",
            low=MIN_FILES, high=MAX_FILES,
        )
    account = str(payload.get("account", DEFAULT_ACCOUNT)).strip()[:160] or DEFAULT_ACCOUNT
    device = str(payload.get("device", DEFAULT_DEVICE)).strip()[:63] or DEFAULT_DEVICE
    if not device.upper().startswith("DRILL"):
        # The drill machine name is how a person tells a drill record from a real one at a glance.
        raise ValueError("The drill machine name must start with DRILL, so no real server is implied.")
    return {
        "enabled": 1 if payload.get("enabled") else 0,
        "file_count": files,
        "account": account,
        "device": device,
        "send_email": 1 if payload.get("send_email", True) else 0,
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE drill_settings SET enabled=?,file_count=?,account=?,device=?,send_email=?,"
            "updated_at=?,updated_by=? WHERE id=1",
            (values["enabled"], values["file_count"], values["account"], values["device"],
             values["send_email"], audit.now(), actor),
        )
        audit.log(
            actor,
            "drill.settings.save",
            f"{'on' if values['enabled'] else 'off'}, {values['file_count']} files, "
            f"{values['device']}",
        )
    return current()


def _step(run_id, position, name, state, detail=""):
    db.q(
        "INSERT INTO drill_steps (run_id,position,name,state,detail) VALUES (?,?,?,?,?)",
        (run_id, position, name, state, detail[:400]),
    )


def _clear_events():
    """Remove any synthetic drill events, including ones a crashed run left behind."""
    rows = db.q("SELECT COUNT(*) AS c FROM file_events WHERE event_key LIKE 'drill:%'", one=True)
    db.q("DELETE FROM file_events WHERE event_key LIKE 'drill:%'")
    return int(rows["c"] or 0)


def run(actor, files=None):
    """Run one drill. Returns the run row with its steps."""
    settings = current()
    if not settings["enabled"]:
        raise ValueError("Fire-drill mode is off. Switch it on before running a drill.")
    count = int(files or settings["file_count"])
    if not MIN_FILES <= count <= MAX_FILES:
        raise refusals.Refusal(
            "drill.file_count_out_of_range",
            f"The drill must delete between {MIN_FILES} and {MAX_FILES} decoy files.",
            low=MIN_FILES, high=MAX_FILES,
        )

    device = settings["device"]
    account = settings["account"]
    started = audit.now()
    run_id = db.q(
        "INSERT INTO drill_runs (ts,actor,file_count,result) VALUES (?,?,?,'running') RETURNING id",
        (started, actor, count),
        one=True,
    )["id"]

    left_behind = _clear_events()
    _step(run_id, 1, "setup", "pass",
          f"{count} decoy files on {device}; {left_behind} leftover drill event(s) cleared")

    # The simulated burst: decoy names only, on the drill machine only.
    for index in range(count):
        db.q(
            "INSERT INTO file_events (ts,win_user,device,action,file,result,event_key) "
            "VALUES (?,?,?,?,?,?,?)",
            (audit.now(), account, device, "Delete",
             f"{DECOY_FOLDER}\\decoy-{index:04d}.docx", "observed", f"drill:{run_id}:{index}"),
        )

    detected = alerted = responded = 0
    mailed = ""
    try:
        burst.check_once(drill=True, drill_device=device)
        alert = db.q(
            "SELECT id,notified FROM security_alerts WHERE drill=1 AND device=? "
            "ORDER BY id DESC LIMIT 1",
            (device,),
            one=True,
        )
        detected = 1 if alert else 0
        _step(
            run_id,
            2,
            "detect",
            "pass" if detected else "fail",
            f"burst detection {'fired' if detected else 'did not fire'} on {device} "
            f"at the configured threshold",
        )
        if alert:
            alerted = 1
            mailed = str(alert["notified"])
            _step(run_id, 3, "alert", "pass", f"alert #{alert['id']} recorded; {mailed}")
            response = db.q(
                "SELECT id,smb_state,ad_state FROM security_responses WHERE drill=1 AND device=? "
                "ORDER BY id DESC LIMIT 1",
                (device,),
                one=True,
            )
            responded = 1 if response else 0
            _step(
                run_id,
                4,
                "respond",
                "pass" if responded else "fail",
                (
                    f"response #{response['id']}: {response['smb_state']}; {response['ad_state']}"
                    if response
                    else "no response was recorded"
                ),
            )
        else:
            _step(run_id, 3, "alert", "fail", "no alert was recorded")
            _step(run_id, 4, "respond", "fail", "the response chain never started")
    finally:
        cleaned = _clear_events()

    real = db.q(
        "SELECT COUNT(*) AS c FROM security_alerts WHERE drill=0 AND ts>=?", (started,), one=True
    )
    commands = db.q(
        "SELECT COUNT(*) AS c FROM device_commands WHERE created_at>=?", (started,), one=True
    )
    safe = int(real["c"] or 0) == 0 and int(commands["c"] or 0) == 0
    _step(
        run_id,
        5,
        "cleanup",
        "pass" if safe and cleaned == count else "fail",
        f"{cleaned} synthetic event(s) removed; {int(real['c'] or 0)} real alert(s) and "
        f"{int(commands['c'] or 0)} command(s) created during the drill",
    )

    steps = [dict(row) for row in db.q("SELECT * FROM drill_steps WHERE run_id=? ORDER BY position", (run_id,))]
    result = "pass" if all(step["state"] == "pass" for step in steps) else "failed"
    detail = (
        f"{count} decoy files, {detected} alert(s), {responded} response(s), {mailed or 'no email'}"
    )
    with db.transaction():
        db.q(
            "UPDATE drill_runs SET detected=?,alerted=?,mailed=?,responded=?,cleaned=?,result=?,"
            "detail=? WHERE id=?",
            (detected, alerted, mailed[:120], responded, cleaned, result, detail[:400], run_id),
        )
        audit.log(
            actor,
            "drill.run",
            f"{result.upper()}: {detail}",
            f"run #{run_id} on {device} as {account}",
        )
    return last_run(run_id)


def _with_steps(run_row):
    run = dict(run_row)
    run["steps"] = [
        dict(row)
        for row in db.q("SELECT * FROM drill_steps WHERE run_id=? ORDER BY position", (run["id"],))
    ]
    return run


def last_run(run_id=None):
    if run_id:
        row = db.q("SELECT * FROM drill_runs WHERE id=?", (run_id,), one=True)
    else:
        row = db.q("SELECT * FROM drill_runs ORDER BY id DESC LIMIT 1", one=True)
    return _with_steps(row) if row else None


def runs(limit=10):
    return [
        _with_steps(row)
        for row in db.q("SELECT * FROM drill_runs ORDER BY id DESC LIMIT ?", (limit,))
    ]


def summary(days):
    """How many drills ran and how many passed, for the evidence pack."""
    since = audit.since(days * 86400)
    row = db.q(
        "SELECT COUNT(*) AS total, SUM(CASE WHEN result='pass' THEN 1 ELSE 0 END) AS passed "
        "FROM drill_runs WHERE ts>=?",
        (since,),
        one=True,
    )
    last = db.q("SELECT ts,result FROM drill_runs ORDER BY id DESC LIMIT 1", one=True)
    return {
        "total": int(row["total"] or 0),
        "passed": int(row["passed"] or 0),
        "last_ts": last["ts"] if last else "",
        "last_result": last["result"] if last else "",
    }
