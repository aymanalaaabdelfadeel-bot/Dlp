"""The panic button: one reason, every enrolled file server, the named accounts, nothing hidden."""

import pytest
from app import ad_auth, audit, db, lockdown


@pytest.fixture(autouse=True)
def context(app):
    # A real install has remote commands on; the test that checks the off case turns them off.
    app.config["ENABLE_REMOTE_COMMANDS"] = True
    with app.app_context():
        yield


def enrol(*hostnames):
    ids = {}
    for hostname in hostnames:
        db.q(
            "INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
            (hostname, "k" * 64, audit.now(), audit.now()),
        )
        ids[hostname] = db.q("SELECT id FROM devices WHERE hostname=?", (hostname,), one=True)["id"]
    return ids


def commands():
    return db.q("SELECT * FROM device_commands ORDER BY id")


def test_engage_cuts_every_enrolled_server_and_disables_the_named_accounts(app, monkeypatch):
    enrol("HOSP-FILESRV01", "HOSP-ARCHIVE01")
    monkeypatch.setattr(ad_auth, "set_account_enabled", lambda account, enabled: f"CN={account},DC=test")
    record = lockdown.engage("admin", "ransomware notes appearing on the finance share",
                             accounts=["NILEHOPE\\ahmed"], devices=None)
    assert record["state"] == "active"
    assert record["devices_cut"] == 2 and record["accounts_disabled"] == 1
    assert [row["command"] for row in commands()] == ["isolate_smb", "isolate_smb"]
    states = {(step["kind"], step["target"]): step["state"] for step in record["steps"]}
    assert states[("device", "HOSP-FILESRV01")] == "queued"
    assert states[("account", "NILEHOPE\\ahmed")] == "disabled"
    entry = db.q("SELECT * FROM audit WHERE action='lockdown.engaged' ORDER BY id DESC", one=True)
    assert entry and "ransomware" in entry["outcome"]


def test_a_second_lockdown_is_refused_while_one_is_active(app):
    enrol("HOSP-FILESRV01")
    lockdown.engage("admin", "first lockdown, finance share encrypted", accounts=[])
    with pytest.raises(ValueError):
        lockdown.engage("admin", "second attempt while the first is still running", accounts=[])


def test_the_reason_is_required(app):
    enrol("HOSP-FILESRV01")
    with pytest.raises(ValueError):
        lockdown.engage("admin", "  ", accounts=[])
    assert commands() == []


def test_allowlisted_machines_and_accounts_are_never_cut(app, monkeypatch):
    enrol("HOSP-FILESRV01", "HOSP-BACKUP01")
    monkeypatch.setattr(ad_auth, "set_account_enabled", lambda account, enabled: f"CN={account}")
    lockdown.save({"cut_sessions": True, "disable_accounts": True,
                   "allow_machines": "HOSP-BACKUP01", "allow_accounts": "svc-veeam"}, "admin")
    record = lockdown.engage("admin", "encryption detected on the finance share",
                             accounts=["svc-veeam", "NILEHOPE\\ahmed"])
    assert record["devices_cut"] == 1
    assert [row["command"] for row in commands()] == ["isolate_smb"]
    states = {(step["kind"], step["target"]): step["state"] for step in record["steps"]}
    assert states[("device", "HOSP-BACKUP01")] == "skipped"
    assert states[("account", "svc-veeam")] == "skipped"
    assert states[("account", "NILEHOPE\\ahmed")] == "disabled"


def test_a_machine_the_console_cannot_command_is_recorded_not_hidden(app, monkeypatch):
    enrol("HOSP-FILESRV01")
    monkeypatch.setattr(ad_auth, "set_account_enabled", lambda account, enabled: f"CN={account}")
    record = lockdown.engage("admin", "suspicious encryption on a server",
                             accounts=[], devices=["HOSP-FILESRV01", "HOSP-GHOST01"])
    states = {step["target"]: (step["state"], step["detail"]) for step in record["steps"]}
    assert states["HOSP-GHOST01"][0] == "skipped" and "not enrolled" in states["HOSP-GHOST01"][1]
    assert record["devices_cut"] == 1


def test_remote_commands_off_records_the_failure_instead_of_cutting(app):
    enrol("HOSP-FILESRV01")
    app.config["ENABLE_REMOTE_COMMANDS"] = False
    record = lockdown.engage("admin", "encryption on the finance share", accounts=[])
    assert record["devices_cut"] == 0
    step = record["steps"][0]
    assert step["state"] == "failed" and "disabled" in step["detail"]
    assert commands() == []


def test_lift_re_enables_only_the_accounts_this_run_disabled(app, monkeypatch):
    enrol("HOSP-FILESRV01")
    calls = []

    def fake(account, enabled):
        calls.append((account, enabled))
        return f"CN={account}"

    monkeypatch.setattr(ad_auth, "set_account_enabled", fake)
    lockdown.engage("admin", "encryption on the finance share",
                    accounts=["NILEHOPE\\ahmed", "NILEHOPE\\mona"])
    lifted = lockdown.lift("admin", "the machine was cleaned")
    assert lifted["state"] == "lifted" and lifted["lifted_by"] == "admin"
    assert calls[-2:] == [("NILEHOPE\\ahmed", True), ("NILEHOPE\\mona", True)]
    assert len([call for call in calls if call[1] is False]) == 2
    states = [step["state"] for step in lifted["steps"] if step["kind"] == "account"]
    assert states.count("re-enabled") == 2
    assert lockdown.active() is None


def test_lift_without_an_active_lockdown_is_refused(app):
    with pytest.raises(ValueError):
        lockdown.lift("admin")


def test_settings_round_trip_and_audit(app):
    saved = lockdown.save({"cut_sessions": False, "disable_accounts": True,
                           "allow_accounts": "svc-veeam, svc-backup",
                           "allow_machines": "HOSP-BACKUP01"}, "admin")
    assert saved["cut_sessions"] is False
    assert saved["allow_accounts"] == ["svc-veeam", "svc-backup"]
    assert saved["allow_machines"] == ["HOSP-BACKUP01"]
    assert db.q("SELECT * FROM audit WHERE action='lockdown.settings'", one=True)
