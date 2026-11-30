"""The off-site copy's destination, set from the console and handed to the worker on its heartbeat."""

import pytest
from app import db, offsite


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def test_the_copy_is_off_until_someone_turns_it_on(app):
    settings = offsite.current()
    assert settings["enabled"] is False
    assert offsite.for_agent() is None


def test_saving_a_destination_hands_it_to_the_worker(app):
    saved = offsite.save({
        "enabled": True,
        "destination_root": "E:\\FileGuardOffsite",
        "key_file": "C:\\ProgramData\\NileHopeFileGuard\\offsite.key",
        "interval_minutes": 30,
        "max_files_per_run": 500,
        "verify_everything": True,
    }, "admin")
    assert saved["enabled"] is True and saved["interval_minutes"] == 30
    payload = offsite.for_agent()
    assert payload == {
        "enabled": True,
        "destinationRoot": "E:\\FileGuardOffsite",
        "keyFile": "C:\\ProgramData\\NileHopeFileGuard\\offsite.key",
        "intervalMinutes": 30,
        "maxFilesPerRun": 500,
        "verifyEverything": True,
    }
    entry = db.q("SELECT * FROM audit WHERE action='offsite.settings'", one=True)
    assert entry and "enabled=True" in entry["outcome"]


def test_a_unc_share_is_accepted(app):
    saved = offsite.save({"enabled": True, "destination_root": "\\\\nas01\\fileguard-offsite",
                          "key_file": "C:\\keys\\offsite.key"}, "admin")
    assert saved["destination_root"] == "\\\\nas01\\fileguard-offsite"


def test_turning_it_on_without_a_destination_or_key_is_refused(app):
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "", "key_file": "C:\\keys\\k"}, "admin")
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "E:\\Off", "key_file": ""}, "admin")
    assert offsite.current()["enabled"] is False


def test_a_relative_destination_is_refused(app):
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "offsite", "key_file": "C:\\keys\\k"}, "admin")


def test_the_interval_and_the_run_ceiling_are_bounded(app):
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "E:\\Off", "key_file": "C:\\k",
                      "interval_minutes": 0}, "admin")
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "E:\\Off", "key_file": "C:\\k",
                      "interval_minutes": 5000}, "admin")
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "E:\\Off", "key_file": "C:\\k",
                      "max_files_per_run": 0}, "admin")


def test_switching_it_off_stops_the_worker_copy_without_losing_the_settings(app):
    offsite.save({"enabled": True, "destination_root": "E:\\Off", "key_file": "C:\\k"}, "admin")
    offsite.save({"enabled": False, "destination_root": "E:\\Off", "key_file": "C:\\k"}, "admin")
    assert offsite.for_agent() is None
    assert offsite.current()["destination_root"] == "E:\\Off"


# ---------- ping and traceroute, run on the file server ----------

def agent(host="fileserver01"):
    db.q("DELETE FROM recovery_agents")
    db.q("DELETE FROM offsite_probes")
    db.q("INSERT INTO recovery_agents (device_id,host_name,mode,protected_root,monitoring_status,message,reported_at) "
         "VALUES (?,?,?,?,?,?,?)", (7, host, "recovery", "D:\\Shares", "healthy", "", "2026-11-30T08:00:00Z"))


def test_the_host_part_of_a_share_is_what_gets_tested(app):
    assert offsite.probe_target("\\\\nas01\\fileguard") == "nas01"
    assert offsite.probe_target("\\\\10.20.30.40\\backup\\offsite") == "10.20.30.40"
    assert offsite.probe_target("E:\\FileGuardOffsite") is None
    assert offsite.probe_target("") is None


def test_a_local_destination_has_nothing_to_ping(app):
    agent()
    with pytest.raises(ValueError):
        offsite.request_probe("ping", "E:\\FileGuardOffsite", "admin")
    assert db.q("SELECT COUNT(*) AS c FROM offsite_probes", one=True)["c"] == 0


def test_a_ping_is_queued_for_the_file_server_that_holds_the_copy(app):
    agent()
    queued = offsite.request_probe("ping", "\\\\nas01\\fileguard", "admin")
    assert queued["target"] == "nas01" and queued["status"] == "pending"
    assert offsite.pending_probes(7) == [{"id": queued["id"], "kind": "ping", "target": "nas01"}]
    entry = db.q("SELECT * FROM audit WHERE action='offsite.probe'", one=True)
    assert entry and "ping nas01" in entry["target"]


def test_a_test_with_no_recovery_agent_says_so(app):
    db.q("DELETE FROM recovery_agents")
    with pytest.raises(ValueError):
        offsite.request_probe("ping", "\\\\nas01\\fileguard", "admin")


def test_only_ping_and_traceroute_are_accepted(app):
    agent()
    with pytest.raises(ValueError):
        offsite.request_probe("rm -rf", "\\\\nas01\\fileguard", "admin")
    with pytest.raises(ValueError):
        offsite.request_probe("ping", "\\\\nas 01; del\\share", "admin")


def test_the_result_closes_the_test_once(app):
    agent()
    queued = offsite.request_probe("traceroute", "\\\\nas01\\fileguard", "admin")
    assert offsite.record_probe(queued["id"], "ok", "Reply from 10.20.30.9: bytes=32 time<1ms")["ok"] is True
    assert offsite.pending_probes(7) == []
    assert offsite.record_probe(queued["id"], "failed", "late")["ignored"] is True
    row = db.q("SELECT status,output FROM offsite_probes WHERE id=?", (queued["id"],), one=True)
    assert row["status"] == "ok" and "Reply from" in row["output"]


def test_a_result_from_another_device_is_refused(app):
    agent()
    queued = offsite.request_probe("ping", "\\\\nas01\\fileguard", "admin")
    with pytest.raises(ValueError):
        offsite.record_probe(queued["id"], "ok", "x", 99)


def test_the_destination_cannot_be_inside_protected_data_or_the_agent_state(app, monkeypatch):
    """F-06: a copy inside the protected share is captured back into the repository it copies."""
    with app.app_context():
        monkeypatch.setenv('HOSPITAL_SHARE_PATH', r'\\HOSP-FILESRV01\Records')
        monkeypatch.setenv('FILEGUARD_STATE_ROOT', r'D:\FileGuard\state')
        for bad in (r'\\HOSP-FILESRV01\Records\offsite',
                    r'\\HOSP-FILESRV01\Records',
                    r'D:\FileGuard\state\copy'):
            with pytest.raises(ValueError, match='cannot be inside'):
                offsite.save({'enabled': True, 'destination_root': bad, 'key_file': r'E:\key.bin',
                              'interval_minutes': 60, 'max_files_per_run': 2000}, 'admin')
        # A sibling path that merely shares a prefix is fine: Records-Archive is not Records.
        saved = offsite.save({'enabled': True, 'destination_root': r'\\HOSP-FILESRV01\Records-Archive',
                              'key_file': r'E:\key.bin', 'interval_minutes': 60,
                              'max_files_per_run': 2000}, 'admin')
        assert saved['destination_root'].endswith('Records-Archive')
