"""Fire-drill mode: the alarm chain fires, and nothing real is touched."""

import pytest
from app import burst, db, drill, response

DRILL_DEVICE = "DRILL-DECOY-01"


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def turn_on(**overrides):
    settings = drill.current()
    return drill.save(
        {
            "enabled": True,
            "file_count": settings["file_count"],
            "account": settings["account"],
            "device": settings["device"],
            "send_email": False,
            **overrides,
        },
        "admin",
    )


def enable_burst(threshold=50):
    settings = burst.current()
    burst.save({**settings, "enabled": True, "threshold_files": threshold}, "admin")


def test_it_ships_off(app):
    settings = drill.current()
    assert settings["enabled"] is False
    assert settings["file_count"] == 500
    assert settings["device"].startswith("DRILL")
    assert drill.last_run() is None


def test_a_drill_cannot_run_while_the_switch_is_off(app):
    with pytest.raises(ValueError, match="Fire-drill mode is off"):
        drill.run("admin")


def test_it_refuses_a_machine_name_that_could_be_a_real_server(app):
    with pytest.raises(ValueError, match="must start with DRILL"):
        drill.save({**drill.current(), "device": "HOSP-FILESRV01"}, "admin")
    with pytest.raises(ValueError, match="between 10 and 5000"):
        drill.save({**drill.current(), "file_count": 5}, "admin")


def test_the_full_chain_fires_and_nothing_real_is_touched(app):
    enable_burst(threshold=50)
    turn_on()
    run = drill.run("admin")
    assert run["result"] == "pass", run
    assert run["file_count"] == 500
    assert run["detected"] == 1 and run["alerted"] == 1 and run["responded"] == 1
    steps = {step["name"]: step["state"] for step in run["steps"]}
    assert steps == {"setup": "pass", "detect": "pass", "alert": "pass",
                     "respond": "pass", "cleanup": "pass"}
    alert = db.q("SELECT * FROM security_alerts WHERE drill=1", one=True)
    assert alert is not None and alert["detail"].startswith("DRILL:")
    assert alert["device"] == DRILL_DEVICE
    response_row = db.q("SELECT * FROM security_responses WHERE drill=1", one=True)
    assert response_row["smb_state"].startswith("drill - would")
    assert response_row["ad_state"].startswith("drill - would")
    assert response_row["command_id"] is None
    assert db.q("SELECT COUNT(*) AS c FROM device_commands", one=True)["c"] == 0
    # The synthetic events are gone, so no usage number or weekly report ever sees them.
    assert db.q("SELECT COUNT(*) AS c FROM file_events", one=True)["c"] == 0
    entry = db.q("SELECT * FROM audit WHERE action='drill.run'", one=True)
    assert entry is not None and entry["target"].startswith("PASS")
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts WHERE drill=0", one=True)["c"] == 0


def test_two_drills_in_a_row_both_pass(app):
    enable_burst(threshold=50)
    turn_on()
    first = drill.run("admin")
    second = drill.run("admin")
    assert first["result"] == "pass" and second["result"] == "pass"
    assert len(drill.runs(5)) == 2


def test_a_drill_reports_failure_when_detection_is_off(app):
    settings = burst.current()
    burst.save({**settings, "enabled": False}, "admin")
    turn_on()
    run = drill.run("admin")
    assert run["result"] == "failed"
    steps = {step["name"]: step["state"] for step in run["steps"]}
    assert steps["detect"] == "fail"
    assert db.q("SELECT COUNT(*) AS c FROM file_events", one=True)["c"] == 0


def test_the_drill_count_reaches_the_evidence_pack(app):
    enable_burst(threshold=50)
    turn_on()
    drill.run("admin")
    summary = drill.summary(30)
    assert summary["total"] == 1 and summary["passed"] == 1
    from app import gahar

    data = gahar.evidence()
    imt11 = next(section for section in data["sections"] if section["standard"] == "IMT.11")
    metrics = {label: value for label, value in imt11["metrics"]}
    assert metrics["Fire drills run"] == "1/1 passed"
    # And the drill's alert is not counted as an incident anywhere.
    imt05 = next(section for section in data["sections"] if section["standard"] == "IMT.05")
    assert {label: value for label, value in imt05["metrics"]}["After-hours alerts"] == "0"


def test_the_console_runs_a_drill(app, client):
    enable_burst(threshold=50)
    session = client.get('/api/console/session').json
    login = client.post(
        '/api/console/login', json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert login.status_code == 200, login.json
    token = login.json['csrf']
    page = client.get('/api/console/drill').json
    assert page['settings']['enabled'] is False
    refused = client.post('/api/console/drill/run', json={}, headers={'X-CSRF-Token': token})
    assert refused.status_code == 400
    saved = client.post(
        '/api/console/drill',
        json={**page['settings'], 'enabled': True, 'file_count': 120, 'send_email': False},
        headers={'X-CSRF-Token': token},
    )
    assert saved.status_code == 200, saved.json
    ran = client.post('/api/console/drill/run', json={}, headers={'X-CSRF-Token': token})
    assert ran.status_code == 200, ran.json
    assert ran.json['run']['result'] == 'pass'
    assert ran.json['run']['file_count'] == 120
    bad = client.post(
        '/api/console/drill', json={'device': 'HOSP-FILESRV01'}, headers={'X-CSRF-Token': token}
    )
    assert bad.status_code == 400


def test_a_drill_response_is_never_reenabled_by_accident(app):
    """The drill response says 'would disable', so re-enable must refuse it rather than call AD."""
    enable_burst(threshold=50)
    turn_on()
    drill.run("admin")
    row = db.q("SELECT id FROM security_responses WHERE drill=1", one=True)
    with pytest.raises(ValueError, match="did not disable a directory account"):
        response.reenable(row["id"], "admin")
