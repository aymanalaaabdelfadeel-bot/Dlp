"""Per-account behavioural baseline: the fixed threshold's sharper companion."""

from datetime import datetime, timedelta, timezone

import pytest
from app import baseline, db


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def day(offset):
    return (datetime.now(timezone.utc) - timedelta(days=offset)).strftime("%Y-%m-%d")


def seed_day(account, files, offset):
    stamp = day(offset) + "T09:00:00Z"
    for index in range(files):
        db.q(
            "INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)",
            (stamp, account, "HOSP-FILESRV01", "ReadData",
             f"D:\\Shares\\Patients\\{account[-6:]}-{offset}-{index}.pdf", "allowed"),
        )


def quiet():
    """The alerting settings say nothing is mailed unless a host is set: keep it that way."""
    return True


def test_it_ships_on_with_a_conservative_sensitivity(app):
    settings = baseline.current()
    assert settings["enabled"] is True
    assert settings["learning_days"] == 14
    assert settings["multiplier"] == 8.0
    assert settings["min_files"] == 200


@pytest.mark.parametrize(
    "payload,fragment",
    [
        ({"learning_days": 1}, "3-90"),
        ({"learning_days": 200}, "3-90"),
        ({"multiplier": 1}, "between 2 and 50"),
        ({"multiplier": 99}, "between 2 and 50"),
        ({"min_files": 5}, "20-200000"),
        ({"learning_days": "soon"}, "whole number"),
    ],
)
def test_it_refuses_settings_it_cannot_apply(app, payload, fragment):
    with pytest.raises(ValueError, match=fragment):
        baseline.save({**baseline.current(), **payload}, "admin")


def test_a_finished_day_is_learned_and_today_is_not(app):
    seed_day("NILEHOPE\\mona", 12, 1)
    seed_day("NILEHOPE\\mona", 9, 0)
    result = baseline.rollup()
    assert result["day"] == day(1)
    stored = db.q("SELECT files FROM baseline_days WHERE account=? AND day=?",
                  ("NILEHOPE\\mona", day(1)), one=True)
    assert stored["files"] == 12
    assert db.q("SELECT 1 AS x FROM baseline_days WHERE day=?", (day(0),), one=True) is None
    with pytest.raises(ValueError, match="finished days"):
        baseline.rollup(day(0))


def test_an_account_without_history_stays_quiet(app):
    seed_day("NILEHOPE\\new-hire", 5000, 0)
    assert baseline.check_once()["alerts"] == 0


def test_a_day_far_above_the_accounts_own_normal_alerts(app):
    for offset in range(1, 8):
        seed_day("NILEHOPE\\ahmed", 10, offset)
    seed_day("NILEHOPE\\ahmed", 4000, 0)
    result = baseline.check_once()
    assert result["alerts"] == 1
    alert = db.q("SELECT * FROM security_alerts WHERE kind='baseline_deviation'", one=True)
    assert "usual day is 10" in alert["detail"]
    assert "400" in alert["detail"].replace(",", "")
    assert alert["drill"] == 0
    # One alert per account per day, however often the worker runs.
    assert baseline.check_once()["alerts"] == 0


def test_an_ordinary_busy_day_does_not_alert(app):
    for offset in range(1, 8):
        seed_day("NILEHOPE\\radiology", 100, offset)
    seed_day("NILEHOPE\\radiology", 180, 0)
    assert baseline.check_once()["alerts"] == 0


def test_the_floor_stops_a_quiet_account_from_alerting(app):
    for offset in range(1, 8):
        seed_day("NILEHOPE\\reception", 2, offset)
    seed_day("NILEHOPE\\reception", 60, 0)  # 30x the median, but under the 200-file floor
    assert baseline.check_once()["alerts"] == 0


def test_the_baseline_is_off_when_switched_off(app):
    for offset in range(1, 8):
        seed_day("NILEHOPE\\ahmed", 10, offset)
    seed_day("NILEHOPE\\ahmed", 4000, 0)
    baseline.save({**baseline.current(), "enabled": False}, "admin")
    assert baseline.check_once()["alerts"] == 0
    assert "off" in baseline.check_once()["skipped"]


def test_the_console_shows_the_profiles_and_saves_the_settings(app, client):
    for offset in range(1, 8):
        seed_day("NILEHOPE\\ahmed", 10, offset)
    seed_day("NILEHOPE\\ahmed", 900, 0)
    session = client.get('/api/console/session').json
    login = client.post(
        '/api/console/login', json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert login.status_code == 200, login.json
    token = login.json['csrf']
    page = client.get('/api/console/baseline').json
    assert page['settings']['learning_days'] == 14
    profile = page['profiles'][0]
    assert profile['account'] == 'NILEHOPE\\ahmed' and profile['today'] == 900
    saved = client.post(
        '/api/console/baseline',
        json={**page['settings'], 'multiplier': 4, 'min_files': 100},
        headers={'X-CSRF-Token': token},
    )
    assert saved.status_code == 200, saved.json
    assert saved.json['settings']['multiplier'] == 4.0
    bad = client.post(
        '/api/console/baseline', json={'multiplier': 1}, headers={'X-CSRF-Token': token}
    )
    assert bad.status_code == 400


def test_the_last_second_of_the_day_is_learned_too(app):
    """Same bound as the audit export: a day ends at the next midnight, not at T23:59:59."""
    yesterday = day(1)
    for stamp in (yesterday + "T00:00:00Z", yesterday + "T23:59:59.999Z"):
        db.q(
            "INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)",
            (stamp, "NILEHOPE\\ahmed", "HOSP-FILESRV01", "ReadData",
             f"D:\\Shares\\Patients\\late-{stamp[-9:-1]}.pdf", "allowed"),
        )
    baseline.rollup()
    learned = db.q(
        "SELECT files,events FROM baseline_days WHERE account=? AND day=?",
        ("NILEHOPE\\ahmed", yesterday), one=True,
    )
    assert learned is not None
    assert learned["events"] == 2, 'both the first and the last instant of the day belong to the day'
