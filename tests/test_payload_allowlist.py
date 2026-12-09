"""A field the console does not define is refused, not silently dropped."""

from copy import deepcopy

FOLDER = r"\\LAB01\Pharmacy"


def agent(client, host="LAB01"):
    response = client.post("/api/agent/enroll", json={"hostname": host, "token": "test-enrollment-token"})
    return {"X-Device": host, "X-Api-Key": response.json["key"]}


def recovery_event():
    return {
        "eventId": "event_123456",
        "ts": "2026-11-15T02:00:00Z",
        "kind": "version_captured",
        "relativePath": "department/sample.txt",
        "versionId": "version_12345",
        "sha256": "a" * 64,
        "bytes": 20,
        "message": "Disposable lab data.",
    }


def test_a_recovery_event_with_an_unknown_field_is_refused(app, client):
    headers = agent(client)
    good = {"events": [recovery_event()]}
    assert client.post("/api/agent/recovery-events", headers=headers, json=good).status_code == 200

    leaking = recovery_event()
    leaking["patientName"] = "someone"
    refused = client.post("/api/agent/recovery-events", headers=headers, json={"events": [leaking]})
    assert refused.status_code == 400
    assert "patientName" in refused.json["error"]
    with app.app_context():
        from app import db

        assert db.q("SELECT COUNT(*) AS c FROM recovery_events", one=True)["c"] == 1


def test_a_file_event_with_an_unknown_field_is_refused(app, client):
    headers = agent(client)
    good = {"events": [{"event_id": "fileevent0001", "file": FOLDER + r"\a.txt", "result": "observed"}]}
    assert client.post("/api/agent/events", headers=headers, json=good).status_code == 200

    bad = deepcopy(good)
    bad["events"][0]["diagnosis"] = "leukaemia"
    refused = client.post("/api/agent/events", headers=headers, json=bad)
    assert refused.status_code == 400
    assert "diagnosis" in refused.json["error"]


def test_signal_and_probe_payloads_are_allow_listed(app, client):
    headers = agent(client)
    signal = {"kind": "entropy", "file": "x.bin", "confidence": 7.9}
    assert client.post("/api/agent/signal", headers=headers, json=signal).status_code == 200
    assert client.post(
        "/api/agent/signal", headers=headers, json={**signal, "note": "extra"}
    ).status_code == 400

    with app.app_context():
        from app import db

        db.q("INSERT INTO folders (path, target_os, target_host) VALUES (?,?,?)", (FOLDER, "windows", "LAB01"))
    probe = {"folder": FOLDER, "result": "review_required"}
    assert client.post("/api/agent/probe", headers=headers, json=probe).status_code == 200
    assert client.post(
        "/api/agent/probe", headers=headers, json={**probe, "comment": "extra"}
    ).status_code == 400


def test_the_allow_list_names_every_field_the_shipped_agents_send(app, client):
    """The recovery agent serialises RecoveryEvent; these are its ten properties."""
    from app import payloads

    assert payloads.RECOVERY_EVENT == {
        "eventId", "ts", "kind", "relativePath", "versionId", "sha256", "bytes", "message",
        "grantId", "entropy",
    }
    assert payloads.FILE_EVENT >= {"event_id", "source_event_id", "record_id", "logon_id",
                                   "handle_id", "access_mask", "share_name", "ts", "win_user",
                                   "ip", "action", "file", "process", "result"}
