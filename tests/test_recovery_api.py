from copy import deepcopy

import pytest
from app import audit, db


def agent(client, host="RECOVERY-LAB01"):
    response = client.post("/api/agent/enroll", json={"hostname": host, "token": "test-enrollment-token"})
    return {"X-Device": host, "X-Api-Key": response.json["key"]}


def event():
    return {"eventId": "event_123456", "ts": "2026-11-15T02:00:00Z", "kind": "version_captured",
            "relativePath": "department/sample.txt", "versionId": "version_12345", "sha256": "a" * 64,
            "bytes": 20, "message": "Disposable lab data."}


def test_recovery_auth_validation_deduplication_and_device_identity(app, client):
    payload = {"events": [event()]}
    assert client.post("/api/agent/recovery-events", json=payload).status_code == 401
    one = agent(client)
    two = agent(client, "RECOVERY-LAB02")
    for headers in (one, one, two):
        assert client.post("/api/agent/recovery-events", headers=headers, json=payload).json == {"stored": 1}
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM recovery_events", one=True)["c"] == 2
    assert client.get("/api/console/recovery").status_code == 401
    token = client.get("/api/console/session").json["csrf"]
    assert client.post("/api/console/login", json={"username": "admin", "password": "TestPassword123!"}, headers={"X-CSRF-Token": token}).status_code == 200
    response = client.get("/api/console/recovery").json
    assert response["stats"] == {"versions": 2, "restored": 0, "issues": 0}
    assert {row["device"] for row in response["items"]} == {"RECOVERY-LAB01", "RECOVERY-LAB02"}
    assert len(client.get("/api/console/recovery?q=LAB02").json["items"]) == 1


def test_recovery_health_states_map_to_console_and_restore_audit_deduplicates(app, client):
    headers = agent(client)
    for reported, expected in (("starting", "waiting"), ("degraded", "partial"), ("healthy", "healthy")):
        assert client.post("/api/agent/heartbeat", headers=headers, json={"monitoring_status": reported}).status_code == 200
        with app.app_context():
            assert db.q("SELECT monitoring_status FROM devices WHERE hostname=?", ("RECOVERY-LAB01",), one=True)["monitoring_status"] == expected
    restored = event()
    restored["kind"] = "restored"
    for _ in range(2):
        assert client.post("/api/agent/recovery-events", headers=headers, json={"events": [restored]}).status_code == 200
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action=?", ("recovery.restored",), one=True)["c"] == 1


def test_a_long_path_is_recorded_and_the_console_limit_still_applies(app, client):
    headers = agent(client)
    long_path = "/".join(["department"] * 40) + "/sample.txt"
    assert 400 < len(long_path) <= 4000
    good = deepcopy(event())
    good.update({"relativePath": long_path, "eventId": "event_long_1"})
    assert client.post("/api/agent/recovery-events", headers=headers, json={"events": [good]}).status_code == 200
    token = client.get("/api/console/session").json["csrf"]
    assert client.post("/api/console/login", json={"username": "admin", "password": "TestPassword123!"}, headers={"X-CSRF-Token": token}).status_code == 200
    assert any(row["relative_path"] == long_path for row in client.get("/api/console/recovery").json["items"])
    too_long = deepcopy(event())
    too_long.update({"relativePath": "a/" * 2001 + "x.txt", "eventId": "event_long_2"})
    assert len(too_long["relativePath"]) > 4000
    assert client.post("/api/agent/recovery-events", headers=headers, json={"events": [too_long]}).status_code == 400


@pytest.mark.parametrize("change", [
    {"relativePath": "../outside"}, {"relativePath": "C:/outside"}, {"relativePath": "/absolute"},
    {"kind": "unknown"}, {"kind": {}}, {"sha256": "invalid"}, {"bytes": True}, {"sha256": None},
    {"ts": "2026-11-15T02:00:00"}, {"relativePath": ""}, {"message": "x" * 1001},
])
def test_invalid_recovery_batch_is_rejected_before_writes(app, client, change):
    headers = agent(client)
    bad = deepcopy(event())
    bad.update(change)
    assert client.post("/api/agent/recovery-events", headers=headers, json={"events": [event(), bad]}).status_code == 400
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM recovery_events", one=True)["c"] == 0


def test_recovery_worker_enrolls_only_for_a_folder_added_to_the_monitor(app, client):
    monitor = agent(client, "DESKTOP-CA2O9IS")
    folder = r"C:\Users\windows\Desktop\PrimeCareStg"
    payload = {"protectedRoot": folder}
    assert client.post("/api/agent/recovery-enroll", json=payload).status_code == 401
    assert client.post("/api/agent/recovery-enroll", headers=monitor, json=payload).status_code == 403
    with app.app_context():
        db.q(
            "INSERT INTO folders (path,target_os,target_host) VALUES (?,?,?)",
            (folder, "windows", "DESKTOP-CA2O9IS"),
        )
    created = client.post("/api/agent/recovery-enroll", headers=monitor, json=payload)
    assert created.status_code == 201, created.json
    recovery_name = created.json["hostname"]
    assert recovery_name.startswith("DESKTOP-CA2O9IS-R-")
    assert created.json["key"]
    # The new identity is separate from the monitor and can report as the recovery worker.
    recovery = {"X-Device": recovery_name, "X-Api-Key": created.json["key"]}
    status = client.post("/api/agent/recovery-status", headers=recovery, json={
        "hostName": "DESKTOP-CA2O9IS", "mode": "recovery", "protectedRoot": folder,
        "monitoringStatus": "healthy", "message": "Protected copies and auto-restore are on.",
    })
    assert status.status_code == 200, status.json
    assert client.post("/api/agent/recovery-enroll", headers=monitor, json=payload).status_code == 409
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM devices", one=True)["c"] == 2
        assert db.q("SELECT hostname FROM devices WHERE hostname != ?", ("DESKTOP-CA2O9IS",), one=True)["hostname"] == recovery_name


def test_recovery_worker_name_is_stable_and_short_for_a_long_monitor_name(app):
    from app import services

    parent = "A" * 63
    root = r"C:\Users\windows\Desktop\PrimeCareStg"
    name = services.recovery_device_name(parent, root)
    assert len(name) <= 63
    assert name == services.recovery_device_name(parent, root.lower())
    assert name != services.recovery_device_name(parent, root + "2")


def test_recovery_pilot_reports_mode_without_replacing_monitor_identity(app, client):
    monitor = agent(client, "FILE01")
    recovery = agent(client, "FILE01-RECOVERY")
    payload = {"hostName": "FILE01", "mode": "monitoring", "protectedRoot": "D:\\Pilot\\protected",
               "monitoringStatus": "healthy", "message": "Monitoring; no restoration."}
    assert client.post("/api/agent/recovery-status", json=payload).status_code == 401
    assert client.post("/api/agent/recovery-status", headers=recovery, json=payload).status_code == 200
    payload["mode"] = "recovery"
    for _ in range(2):
        assert client.post("/api/agent/recovery-status", headers=recovery, json=payload).status_code == 200
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM devices", one=True)["c"] == 2
        assert db.q("SELECT COUNT(*) AS c FROM recovery_agents", one=True)["c"] == 1
        assert db.q("SELECT mode FROM recovery_agents", one=True)["mode"] == "recovery"
        assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='recovery.mode_reported'", one=True)["c"] == 2
    assert client.post("/api/agent/heartbeat", headers=monitor, json={"agent_version": "monitor"}).status_code == 200
    token = client.get("/api/console/session").json["csrf"]
    client.post("/api/console/login", json={"username": "admin", "password": "TestPassword123!"}, headers={"X-CSRF-Token": token})
    row = client.get("/api/console/recovery").json["agents"][0]
    assert row["host_name"] == "FILE01" and row["device"] == "FILE01-RECOVERY" and row["online"]


@pytest.mark.parametrize("field,value", [("mode", {}), ("mode", "remote"), ("protectedRoot", "bad\npath"),
    ("hostName", "../host"), ("monitoringStatus", []), ("message", "x" * 1001)])
def test_invalid_pilot_status_is_rejected(app, client, field, value):
    headers = agent(client)
    payload = {"hostName": "FILE01", "mode": "monitoring", "protectedRoot": "D:\\Pilot",
               "monitoringStatus": "healthy", "message": "ok"}
    payload[field] = value
    assert client.post("/api/agent/recovery-status", headers=headers, json=payload).status_code == 400
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM recovery_agents", one=True)["c"] == 0



def console(client):
    token = client.get("/api/console/session").json["csrf"]
    assert client.post("/api/console/login", json={"username": "admin", "password": "TestPassword123!"}, headers={"X-CSRF-Token": token}).status_code == 200
    return client.get("/api/console/session").json["csrf"]


def purge_request(**change):
    payload = {"device": "RECOVERY-LAB01", "path": "department/wrong.docx", "reason": "wrong upload", "minutes": 30}
    payload.update(change)
    return payload


def test_approved_delete_needs_the_flag_a_session_and_csrf(app, client):
    agent(client)
    csrf = console(client)
    assert client.post("/api/console/recovery/purges", json=purge_request(), headers={"X-CSRF-Token": csrf}).status_code == 403
    app.config["ENABLE_APPROVED_DELETE"] = True
    assert client.post("/api/console/recovery/purges", json=purge_request()).status_code == 400  # no CSRF token
    client.post("/api/console/logout", headers={"X-CSRF-Token": csrf})
    anonymous = client.get("/api/console/session").json["csrf"]  # logging out rotates the token
    assert client.post("/api/console/recovery/purges", json=purge_request(), headers={"X-CSRF-Token": anonymous}).status_code == 401
    assert client.get("/api/console/recovery/purges").status_code == 401
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM recovery_purges", one=True)["c"] == 0


def test_approved_delete_reaches_only_its_device_and_records_who_did_it(app, client):
    app.config["ENABLE_APPROVED_DELETE"] = True
    one, two = agent(client), agent(client, "RECOVERY-LAB02")
    csrf = console(client)
    created = client.post("/api/console/recovery/purges", json=purge_request(), headers={"X-CSRF-Token": csrf})
    assert created.status_code == 201
    key = created.json["grant_key"]
    beat = client.post("/api/agent/heartbeat", headers=one, json={"monitoring_status": "healthy"})
    assert [p["id"] for p in beat.json["approved_purges"]] == [key]
    assert beat.json["approved_purges"][0]["path"] == "department/wrong.docx"
    assert client.post("/api/agent/heartbeat", headers=two, json={"monitoring_status": "healthy"}).json["approved_purges"] == []
    with app.app_context():
        row = db.q("SELECT actor,action FROM audit WHERE action='recovery.purge.approve'", one=True)
        assert row["actor"] == "admin" and audit.verify()[0]
        assert db.q("SELECT state FROM recovery_purges WHERE grant_key=?", (key,), one=True)["state"] == "approved"
    applied = {"eventId": "purgeevent01", "ts": "2026-11-30T00:00:00Z", "kind": "delete_approved",
               "relativePath": "department/wrong.docx", "message": "Approved delete applied.", "grantId": key}
    for _ in range(2):  # the same report twice must be harmless
        assert client.post("/api/agent/recovery-events", headers=one, json={"events": [applied]}).status_code == 200
    with app.app_context():
        assert db.q("SELECT state FROM recovery_purges WHERE grant_key=?", (key,), one=True)["state"] == "applied"
        assert db.q("SELECT COUNT(*) AS c FROM recovery_events WHERE kind='delete_approved'", one=True)["c"] == 1
    assert client.post("/api/agent/heartbeat", headers=one, json={}).json["approved_purges"] == []


def test_approved_delete_can_be_revoked_before_it_is_applied(app, client):
    app.config["ENABLE_APPROVED_DELETE"] = True
    one = agent(client)
    csrf = console(client)
    key = client.post("/api/console/recovery/purges", json=purge_request(), headers={"X-CSRF-Token": csrf}).json["grant_key"]
    assert client.post(f"/api/console/recovery/purges/{key}/revoke", headers={"X-CSRF-Token": csrf}).status_code == 200
    assert client.post(f"/api/console/recovery/purges/{key}/revoke", headers={"X-CSRF-Token": csrf}).status_code == 404
    assert client.post("/api/agent/heartbeat", headers=one, json={}).json["approved_purges"] == []
    with app.app_context():
        assert db.q("SELECT state FROM recovery_purges WHERE grant_key=?", (key,), one=True)["state"] == "revoked"
        assert audit.verify()[0]


@pytest.mark.parametrize("change,status", [
    ({"path": "../outside.docx"}, 400), ({"path": "C:/outside.docx"}, 400), ({"path": ""}, 400),
    ({"path": "a/" * 2001 + "x.docx"}, 400), ({"reason": "x"}, 400), ({"minutes": 0}, 400),
    ({"minutes": 5000}, 400), ({"device": "NOT-ENROLLED"}, 404),
])
def test_approved_delete_validates_its_request(app, client, change, status):
    app.config["ENABLE_APPROVED_DELETE"] = True
    agent(client)
    csrf = console(client)
    assert client.post("/api/console/recovery/purges", json=purge_request(**change), headers={"X-CSRF-Token": csrf}).status_code == status
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM recovery_purges", one=True)["c"] == 0


def test_approved_delete_event_requires_its_grant(app, client):
    headers = agent(client)
    for grant in (None, "short", "x" * 65):
        event = {"eventId": "purgeevent02", "ts": "2026-11-30T00:00:00Z", "kind": "delete_approved",
                 "relativePath": "a.txt", "message": "no grant"}
        if grant is not None:
            event["grantId"] = grant
        assert client.post("/api/agent/recovery-events", headers=headers, json={"events": [event]}).status_code == 400


def test_a_repeating_copy_failure_is_recorded_once_per_window(app, client):
    """F-14: the same file failing every scan wrote one event and one audit line per scan."""
    headers = agent(client)
    failure = {"eventId": "scanfail0001", "ts": "2026-11-15T02:00:00Z", "kind": "scan_failed",
               "relativePath": "department/locked.docx",
               "message": "File skipped, protection of other files continues: IOException: in use"}
    assert client.post("/api/agent/recovery-events", headers=headers,
                       json={"events": [failure]}).json == {"stored": 1}
    with app.app_context():
        for index in range(20):
            repeated = {**failure, "eventId": f"scanfail{index + 2:04d}"}
            client.post("/api/agent/recovery-events", headers=headers, json={"events": [repeated]})
        assert db.q("SELECT COUNT(*) AS c FROM recovery_events WHERE kind='scan_failed'", one=True)["c"] == 1
        assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='recovery.scan_failed'", one=True)["c"] == 1
        # A different reason on the same file is a different problem and is recorded.
        other = {**failure, "eventId": "scanfail0099", "message": "File skipped, protection of other files continues: UnauthorizedAccessException: denied"}
        client.post("/api/agent/recovery-events", headers=headers, json={"events": [other]})
        assert db.q("SELECT COUNT(*) AS c FROM recovery_events WHERE kind='scan_failed'", one=True)["c"] == 2
