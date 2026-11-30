"""Sophos detections beside FileGuard's own: one incident, two witnesses."""

import pytest
from app import db, sophos


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        db.q("DELETE FROM sophos_events")
        db.q("DELETE FROM sophos_settings")
        db.q("DELETE FROM security_alerts")
        yield


def switched_on(**over):
    values = {"enabled": True, "window_minutes": 60}
    values.update(over)
    return sophos.save(values, "admin")


def detection(host="HOSP-FS01", when="2026-11-30T02:18:00Z", threat="Troj/Ransom-C", action="cleaned"):
    return {"host": host, "account": "NILEHOPE\\ahmed", "threat": threat, "action": action,
            "path": "D:\\Shares\\Finance\\october-payroll.xlsx", "severity": "high", "when": when}


def alert(host="HOSP-FS01", when="2026-11-30T02:20:00Z", kind="burst"):
    db.q("INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) "
         "VALUES (?,?,?,?,?,?,?)", (when, kind, host, "4120 files touched", 4120, 4120, "console and email"))


def test_it_is_off_until_someone_turns_it_on(app):
    state = sophos.settings()
    assert state["enabled"] is False and state["token_set"] is False
    with pytest.raises(PermissionError):
        sophos.ingest(detection(), "")


def test_turning_it_on_creates_a_token_that_is_shown_once(app):
    saved = switched_on()
    assert saved["enabled"] is True and len(saved["token"]) == 48
    again = sophos.settings()
    assert again["token_set"] is True and "token" not in again
    assert again["token_masked"].endswith(saved["token"][-4:])


def test_a_detection_with_the_wrong_token_is_refused(app):
    switched_on()
    with pytest.raises(PermissionError):
        sophos.ingest(detection(), "not-the-token")
    assert db.q("SELECT COUNT(*) AS c FROM sophos_events", one=True)["c"] == 0


def test_a_detection_is_stored_once_however_often_it_is_delivered(app):
    token = switched_on()["token"]
    first = sophos.ingest(detection(), token)
    second = sophos.ingest(detection(), token)
    assert first["stored"] == 1 and second["stored"] == 0
    assert db.q("SELECT COUNT(*) AS c FROM sophos_events", one=True)["c"] == 1


def test_a_central_style_payload_is_read(app):
    token = switched_on()["token"]
    payload = {"id": "abc", "type": "Event::Endpoint::Threat::Detected", "severity": "high",
               "endpoint": {"type": "computer", "name": "HOSP-FS02"},
               "user": "NILEHOPE\\mona", "threat": {"name": "Mal/EncPk-ABC"},
               "action": "blocked", "when": "2026-11-30T02:18:00Z"}
    assert sophos.ingest(payload, token)["stored"] == 1
    row = db.q("SELECT * FROM sophos_events", one=True)
    assert row["host"] == "HOSP-FS02" and row["threat"] == "Mal/EncPk-ABC"
    assert row["account"] == "NILEHOPE\\mona" and row["action"] == "blocked"


def test_a_detection_is_paired_with_the_fileguard_alert_on_the_same_machine(app):
    token = switched_on()["token"]
    alert()
    sophos.ingest(detection(), token)
    items = sophos.events()
    assert len(items) == 1 and len(items[0]["alerts"]) == 1
    assert items[0]["alerts"][0]["file_count"] == 4120
    assert sophos.summary() == {"recent": 1, "corroborated": 1, "unmatched": 0}


def test_a_detection_on_another_machine_is_not_paired(app):
    token = switched_on()["token"]
    alert(host="HOSP-FS02")
    sophos.ingest(detection(host="HOSP-FS01"), token)
    assert sophos.events()[0]["alerts"] == []
    assert sophos.summary()["unmatched"] == 1


def test_outside_the_window_it_stays_two_separate_records(app):
    token = switched_on(window_minutes=30)["token"]
    alert(when="2026-11-30T06:20:00Z")
    sophos.ingest(detection(when="2026-11-30T02:18:00Z"), token)
    assert sophos.events()[0]["alerts"] == []


def test_the_incident_view_asks_from_the_alert_side_too(app):
    token = switched_on()["token"]
    alert()
    sophos.ingest(detection(), token)
    identifier = db.q("SELECT id FROM security_alerts", one=True)["id"]
    matches = sophos.for_alert(identifier)
    assert len(matches) == 1 and matches[0]["threat"] == "Troj/Ransom-C"


def test_a_bad_event_says_what_is_missing(app):
    token = switched_on()["token"]
    with pytest.raises(ValueError):
        sophos.ingest({"threat": "x"}, token)
    with pytest.raises(ValueError):
        sophos.ingest({"host": "HOSP-FS01"}, token)


def test_the_window_is_bounded(app):
    with pytest.raises(ValueError):
        sophos.save({"enabled": True, "window_minutes": 0}, "admin")
    with pytest.raises(ValueError):
        sophos.save({"enabled": True, "window_minutes": 5000}, "admin")
    sophos.save({"enabled": True, "window_minutes": 45}, "admin")
    entry = db.q("SELECT * FROM audit WHERE action='sophos.settings'", one=True)
    assert entry and "window=45m" in entry["outcome"]


def test_the_feed_endpoint_accepts_a_push_and_a_list(app, client):
    token = switched_on()["token"]
    one = client.post("/api/sophos/events", json=detection(), headers={"X-Sophos-Token": token})
    assert one.status_code == 202 and one.get_json()["stored"] == 1
    many = client.post("/api/sophos/events", headers={"X-Sophos-Token": token},
                       json={"events": [detection(when="2026-11-30T03:00:00Z", threat="Mal/A")]})
    assert many.get_json()["stored"] == 1
    refused = client.post("/api/sophos/events", json=detection(), headers={"X-Sophos-Token": "wrong"})
    assert refused.status_code == 401
    health = client.get("/api/sophos/health")
    assert health.get_json()["enabled"] is True


def test_the_token_is_only_accepted_in_the_header(app, client):
    """F-09: a token in the query string lands in proxy logs and history, so it is refused."""
    saved = switched_on()
    body = {"events": [detection()]}
    assert client.post('/api/sophos/events?token=' + saved['token'], json=body).status_code == 401
    assert client.post('/api/sophos/events', json=body,
                       headers={'X-Sophos-Token': saved['token']}).status_code == 202
