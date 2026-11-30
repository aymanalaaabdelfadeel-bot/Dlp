"""The directory connection: one alert when it drops, one when it comes back, silence in between."""

import pytest
from app import ad_auth, ad_watch, audit, db


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        db.q("DELETE FROM ad_watch_settings")
        db.q("DELETE FROM ad_watch_state")
        db.q("DELETE FROM security_alerts")
        yield


@pytest.fixture
def directory(monkeypatch):
    """A directory that is configured and reachable unless a test says otherwise."""
    monkeypatch.setattr(ad_auth, "current", lambda: {"enabled": True, "server": "ldap://dc01.nilehope.local"})
    monkeypatch.setattr(
        ad_auth, "snapshot", lambda: {"users": [{"sam": "ahmed"}], "groups": ["FileGuard-IT"]}
    )
    return monkeypatch


def smtp():
    from app import alerts

    alerts.save({
        "enabled": True,
        "smtp_host": "mail.hospital.local",
        "smtp_port": 587,
        "smtp_security": "starttls",
        "smtp_username": "fileguard",
        "mail_from": "fileguard@hospital.local",
        "recipients": "it@hospital.local",
        "offline_seconds": 30,
        "cooldown_minutes": 60,
    }, "admin")


def broken(monkeypatch, message="The directory did not answer in time."):
    def fail():
        raise ValueError(message)

    monkeypatch.setattr(ad_auth, "snapshot", fail)


class Mailbox:
    def __init__(self):
        self.messages = []

    def __call__(self, settings, subject, body, attachments=()):
        self.messages.append({"subject": subject, "body": body})


def ago(minutes):
    return audit.since(minutes * 60)


def test_it_starts_on_and_asks_the_directory_cheaply(app, directory):
    settings = ad_watch.current()
    assert settings["enabled"] is True
    assert settings["check_seconds"] == 120 and settings["repeat_minutes"] == 60
    assert ad_watch.state()["state"] == "unknown"


def test_a_drop_raises_one_alert_with_the_error(app, directory, monkeypatch):
    smtp()
    mailbox = Mailbox()
    assert ad_watch.check_once(sender=mailbox) == {"checked": True, "ok": True, "alerted": False}
    assert mailbox.messages == []

    broken(monkeypatch, "LDAP bind failed: invalid credentials")
    result = ad_watch.check_once(sender=mailbox, force=True)
    assert result["alerted"] is True and result["kind"] == "directory_down"
    assert len(mailbox.messages) == 1
    assert "cannot reach the directory" in mailbox.messages[0]["body"]
    assert "invalid credentials" in mailbox.messages[0]["body"]
    row = db.q("SELECT * FROM security_alerts", one=True)
    assert row["kind"] == "directory_down" and row["device"] == "directory"
    assert "invalid credentials" in row["detail"]
    assert ad_watch.state()["state"] == "down"


def test_it_does_not_repeat_before_the_repeat_window(app, directory, monkeypatch):
    smtp()
    mailbox = Mailbox()
    broken(monkeypatch)
    ad_watch.check_once(sender=mailbox, force=True)
    assert len(mailbox.messages) == 1

    again = ad_watch.check_once(sender=mailbox, force=True)
    assert again["alerted"] is False
    assert len(mailbox.messages) == 1

    db.q("UPDATE ad_watch_state SET last_alert_at=? WHERE id=1", (ago(61),))
    repeated = ad_watch.check_once(sender=mailbox, force=True)
    assert repeated["alerted"] is True
    assert len(mailbox.messages) == 2


def test_recovery_says_how_long_it_was_gone(app, directory, monkeypatch):
    smtp()
    mailbox = Mailbox()
    broken(monkeypatch)
    ad_watch.check_once(sender=mailbox, force=True)
    db.q("UPDATE ad_watch_state SET since=? WHERE id=1", (ago(35),))

    monkeypatch.setattr(  # the directory answers again
        ad_auth, "snapshot", lambda: {"users": [{"sam": "ahmed"}], "groups": ["FileGuard-IT"]}
    )
    result = ad_watch.check_once(sender=mailbox, force=True)
    assert result["kind"] == "directory_up"
    assert "The directory connection is back" in mailbox.messages[-1]["subject"]
    assert "about 35 minute(s)" in mailbox.messages[-1]["body"]
    assert ad_watch.state()["state"] == "up"
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts WHERE kind='directory_up'", one=True)["c"] == 1


def test_a_site_without_directory_sign_in_is_never_alerted(app, monkeypatch):
    monkeypatch.setattr(ad_auth, "current", lambda: {"enabled": False, "server": ""})
    smtp()
    mailbox = Mailbox()
    result = ad_watch.check_once(sender=mailbox, force=True)
    assert result == {"checked": True, "configured": False, "alerted": False}
    assert mailbox.messages == []
    assert ad_watch.state()["state"] == "unknown"


def test_it_waits_its_cadence_between_checks(app, directory):
    ad_watch.save({"check_seconds": 300, "repeat_minutes": 60}, "admin")
    ad_watch.check_once(force=True)
    assert ad_watch.check_once() == {"checked": False, "reason": "not due yet"}
    db.q("UPDATE ad_watch_state SET last_check_at=? WHERE id=1", (ago(6),))
    assert ad_watch.check_once()["checked"] is True


def test_switching_it_off_stops_the_checks(app, directory):
    ad_watch.save({"enabled": False}, "admin")
    assert ad_watch.check_once(force=True)["checked"] is False
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)["c"] == 0


def test_the_intervals_are_validated(app):
    with pytest.raises(ValueError):
        ad_watch.save({"check_seconds": 10}, "admin")
    with pytest.raises(ValueError):
        ad_watch.save({"repeat_minutes": 1}, "admin")
    saved = ad_watch.save({"check_seconds": 600, "repeat_minutes": 120}, "admin")
    assert saved["check_seconds"] == 600 and saved["repeat_minutes"] == 120


def test_the_console_shows_the_state_and_only_an_approver_changes_it(app, client, directory):
    from werkzeug.security import generate_password_hash

    session = client.get("/api/console/session").json
    db.q(
        "INSERT INTO admins (username,password_hash,created_at,role,active) VALUES (?,?,?,?,1)",
        ("viewer2", generate_password_hash("TestPassword123!"), audit.now(), "viewer"),
    )
    login = client.post(
        "/api/console/login",
        json={"username": "viewer2", "password": "TestPassword123!"},
        headers={"X-CSRF-Token": session["csrf"]},
    )
    headers = {"X-CSRF-Token": login.json["csrf"]}

    read = client.get("/api/console/ad/connection", headers=headers)
    assert read.status_code == 200, read.json
    assert read.json["settings"]["enabled"] is True
    assert read.json["state"]["state"] == "unknown"
    assert read.json["probe"]["ok"] is True and read.json["probe"]["users"] == 1
    assert read.json["can_edit"] is False
    assert client.post("/api/console/ad/connection", json={"check_seconds": 600}, headers=headers).status_code == 403
