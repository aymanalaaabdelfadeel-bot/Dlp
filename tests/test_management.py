"""The management summary: plain words, counts only, its own recipients, off until it is set up."""

from datetime import datetime, timezone

import pytest
from app import alerts, audit, db, management


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def mail_ready():
    """Point the alerting settings at a server and a recipient, without sending anything."""
    settings = alerts.current()
    alerts.save({**settings, "enabled": True, "smtp_host": "smtp.example", "smtp_port": 25,
                 "mail_from": "fileguard@hospital.local",
                 "recipients": ["it@example.com"]}, "admin")


def seed():
    now = audit.now()
    db.q("INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
         ("HOSP-FILESRV01", "h", now, now))
    device = db.q("SELECT id FROM devices WHERE hostname='HOSP-FILESRV01'", one=True)["id"]
    for index in range(3):
        db.q("INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,message) "
             "VALUES (?,?,?,?,?,?)",
             (f"v{index}", now, device, "version_captured", f"D:\\Shares\\Patients\\p-{index}.pdf",
              "captured"))
    db.q("INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,message) "
         "VALUES (?,?,?,?,?,?)", ("r1", now, device, "restored", "D:\\Shares\\Patients\\p-1.pdf",
                                  "restored"))
    db.q("INSERT INTO security_alerts (ts,kind,device,detail) VALUES (?,?,?,?)",
         (now, "burst", "HOSP-FILESRV01", "210 deletes in 90 seconds"))
    db.q("INSERT INTO security_alerts (ts,kind,device,detail,drill) VALUES (?,?,?,?,1)",
         (now, "burst", "DRILL-DECOY-01", "DRILL: 500 files"))


def test_it_ships_off_with_no_recipients(app):
    settings = management.current()
    assert settings["enabled"] is False
    assert settings["recipients"] == []
    assert settings["weekday_name"] == "Monday"
    assert settings["hour"] == 8


def test_it_refuses_to_switch_on_without_a_recipient(app):
    with pytest.raises(ValueError, match="at least one recipient"):
        management.save({"enabled": True, "recipients": []}, "admin")
    with pytest.raises(ValueError, match="does not look like an email"):
        management.save({"recipients": ["not-an-address"]}, "admin")
    with pytest.raises(ValueError, match="0-90|Monday to Sunday|whole numbers"):
        management.save({"weekday": 9}, "admin")


def test_the_settings_are_saved_and_audited(app):
    saved = management.save(
        {"enabled": True, "weekday": 2, "hour": 7, "recipients": "medical.director@example.com;"
         " quality@example.com"}, "admin",
    )
    assert saved["enabled"] is True
    assert saved["weekday_name"] == "Wednesday"
    assert saved["recipients"] == ["medical.director@example.com", "quality@example.com"]
    entry = db.q("SELECT * FROM audit WHERE action='management.settings.save'", one=True)
    assert entry is not None and "2 recipient(s)" in entry["target"]


def test_the_note_names_no_patient_file_or_account(app):
    seed()
    data = management.summary()
    assert data["protected"] == 3
    assert data["restored"] == 1
    assert data["incidents"] == 1  # the drill alert is not an incident
    text = management.body(data)
    assert "NILEHOPE" not in text
    assert "p-1.pdf" not in text
    assert "Patients" not in text
    assert "HOSP-FILESRV01" not in text
    assert "Records protected: 3" in text
    assert "Files brought back: 1 file was restored" in text
    assert "Incidents: 1 alert was raised" in text
    assert "is a compliance statement" in text


def test_a_quiet_week_says_so_instead_of_filling_space(app):
    text = management.body(management.summary())
    assert "none were needed this week" in text


def test_it_sends_to_the_management_list_only_when_it_is_due(app):
    mail_ready()
    seed()
    management.save({"enabled": True, "weekday": 0, "hour": 8,
                     "recipients": ["medical.director@example.com"]}, "admin")
    sent = {}

    def sender(mail, subject, text):
        sent["mail"] = mail
        sent["subject"] = subject
        sent["text"] = text

    monday = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)  # a Monday, past 08:00
    assert management.send(sender=sender, now=monday)["sent"] is True
    assert sent["mail"]["recipients"] == ["medical.director@example.com"]
    assert sent["subject"].startswith("FileGuard protection summary")
    assert "Records protected" in sent["text"]
    # The same week does not send twice.
    assert management.send(sender=sender, now=monday)["sent"] is False
    entry = db.q("SELECT * FROM audit WHERE action='management.sent'", one=True)
    assert entry is not None and "1 recipient(s)" in entry["target"]


def test_a_tuesday_is_not_due(app):
    mail_ready()
    management.save({"enabled": True, "weekday": 0, "hour": 8, "recipients": ["a@example.com"]},
                    "admin")
    tuesday = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    assert management.send(sender=lambda *args: None, now=tuesday)["sent"] is False


def test_it_needs_the_mail_server_before_sending(app):
    management.save({"enabled": True, "recipients": ["a@example.com"]}, "admin")
    with pytest.raises(ValueError, match="SMTP"):
        management.send(force=True)


def test_the_console_previews_and_sends_it(app, client):
    mail_ready()
    seed()
    session = client.get('/api/console/session').json
    login = client.post(
        '/api/console/login', json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert login.status_code == 200, login.json
    token = login.json['csrf']
    page = client.get('/api/console/management').json
    assert page['settings']['enabled'] is False
    assert 'Records protected' in page['body']
    saved = client.post(
        '/api/console/management',
        json={'enabled': True, 'weekday': 0, 'hour': 8, 'recipients': ['medical.director@example.com']},
        headers={'X-CSRF-Token': token},
    )
    assert saved.status_code == 200, saved.json
    refused = client.post('/api/console/management/send', json={}, headers={'X-CSRF-Token': token})
    assert refused.status_code == 400  # the test SMTP settings do not send
    bad = client.post(
        '/api/console/management', json={'enabled': True, 'recipients': []},
        headers={'X-CSRF-Token': token},
    )
    assert bad.status_code == 400
