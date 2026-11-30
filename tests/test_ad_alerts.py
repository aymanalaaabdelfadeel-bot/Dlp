"""Four directory changes worth waking someone for."""

import pytest
from app import ad_alerts, db


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        db.q("DELETE FROM ad_events")
        db.q("DELETE FROM ad_alert_settings")
        db.q("DELETE FROM security_alerts")
        yield


def switched_on(**over):
    values = {"enabled": True}
    values.update(over)
    return ad_alerts.save(values, "admin")


def event(event_id=4728, actor="NILEHOPE\\helpdesk", target="FileGuard Admins", host="HOSP-DC01"):
    return {"event_id": event_id, "ts": "2026-11-30T02:14:00Z", "host": host,
            "actor": actor, "target": target, "detail": "member added"}


def test_the_four_alerts_are_off_until_someone_turns_them_on(app):
    state = ad_alerts.settings()
    assert state["enabled"] is False
    assert len(state["watch"]) == 9  # every event ID the four alerts watch
    assert ad_alerts.ingest(event())["stored"] == 0
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)["c"] == 0


def test_an_account_added_to_a_group_raises_an_alert(app):
    switched_on()
    result = ad_alerts.ingest(event())
    assert result == {"stored": 1, "alerted": 1, "enabled": True}
    row = db.q("SELECT * FROM security_alerts", one=True)
    assert row["kind"] == "ad_privileged_group_change"
    assert row["device"] == "HOSP-DC01"
    assert "FileGuard Admins" in row["detail"] and "helpdesk" in row["detail"]


def test_the_same_event_delivered_twice_alerts_once(app):
    switched_on()
    ad_alerts.ingest(event())
    second = ad_alerts.ingest(event())
    assert second["stored"] == 0 and second["alerted"] == 0
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)["c"] == 1


def test_an_event_outside_the_watch_list_is_kept_but_not_alerted(app):
    switched_on(watch=[4720])
    result = ad_alerts.ingest(event(event_id=4728))
    assert result == {"stored": 1, "alerted": 0, "enabled": True}
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)["c"] == 0
    assert db.q("SELECT alerted FROM ad_events", one=True)["alerted"] == 0


def test_a_new_account_alerts_when_it_is_watched(app):
    switched_on(watch=[4720])
    assert ad_alerts.ingest(event(event_id=4720, target="new.nurse"))["alerted"] == 1
    assert db.q("SELECT kind FROM security_alerts", one=True)["kind"] == "ad_account_created"


def test_a_lockout_is_reported_as_a_disable_or_delete(app):
    switched_on()
    ad_alerts.ingest(event(event_id=4740, target="ahmed"))
    assert db.q("SELECT kind FROM security_alerts", one=True)["kind"] == "ad_account_disabled_or_deleted"


def test_a_batch_is_accepted_and_counted(app):
    switched_on()
    batch = {"events": [event(event_id=4720, target="a"), event(event_id=4725, target="b"),
                        event(event_id=4724, target="c")]}
    assert ad_alerts.ingest(batch)["alerted"] == 3
    assert db.q("SELECT COUNT(*) AS c FROM ad_events", one=True)["c"] == 3


def test_an_event_without_an_id_or_a_machine_is_refused(app):
    switched_on()
    with pytest.raises(ValueError):
        ad_alerts.ingest({"host": "HOSP-DC01"})
    with pytest.raises(ValueError):
        ad_alerts.ingest({"event_id": 4728})


def test_only_the_four_alerts_can_be_watched(app):
    with pytest.raises(ValueError):
        ad_alerts.save({"enabled": True, "watch": [1, 2, 3]}, "admin")
    with pytest.raises(ValueError):
        ad_alerts.save({"enabled": True, "watch": "4728"}, "admin")
    saved = ad_alerts.save({"enabled": True, "watch": [4728, 4720, 4728]}, "admin")
    assert saved["watch"] == [4720, 4728]
    entry = db.q("SELECT * FROM audit WHERE action='ad.alerts.settings'", one=True)
    assert entry and "enabled=True" in entry["outcome"]


def test_the_recent_list_shows_what_was_stored(app):
    switched_on()
    ad_alerts.ingest(event())
    rows = ad_alerts.recent()
    assert len(rows) == 1 and rows[0]["event_id"] == 4728 and rows[0]["alerted"] == 1


def test_the_agent_endpoint_needs_the_device_key(app, client):
    switched_on()
    response = client.post("/api/agent/ad-events", json=event())
    assert response.status_code in (401, 403)
    assert db.q("SELECT COUNT(*) AS c FROM ad_events", one=True)["c"] == 0
