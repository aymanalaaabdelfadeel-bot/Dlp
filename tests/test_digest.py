"""The morning note: one email a day, the night it describes, and never twice."""

from datetime import datetime, timedelta, timezone

import pytest
from app import audit, db, digest


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        db.q("DELETE FROM digest_settings")
        db.q("DELETE FROM security_alerts")
        yield


def smtp(**over):
    from app import alerts

    values = {
        "enabled": True,
        "smtp_host": "mail.hospital.local",
        "smtp_port": 587,
        "smtp_security": "starttls",
        "smtp_username": "fileguard",
        "smtp_password": "secret",
        "recipients": "it@hospital.local",
        "mail_from": "fileguard@hospital.local",
        "offline_seconds": 30,
    }
    values.update(over)
    alerts.save(values, "admin")


def night_ts(hour=22, days=1):
    """A moment last night in the hospital's own time zone, as the agent would have stamped it."""
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(digest.current()["timezone"])
    moment = (datetime.now(zone) - timedelta(days=days)).replace(
        hour=hour, minute=0, second=0, microsecond=0
    )
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def alert(kind="afterhours", device="HOSP-FILE01", detail="400 files at 03:00", ts=None, ack=""):
    db.q(
        "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified,acknowledged_by) "
        "VALUES (?,?,?,?,0,0,'console',?)",
        (ts or audit.now(), kind, device, detail, ack or None),
    )


def local_now(hour=7, minute=5):
    """A moment in the hospital's own time zone, as the worker would see it."""
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(digest.current()["timezone"])
    base = datetime.now(zone)
    return base.replace(hour=hour, minute=minute, second=0, microsecond=0).astimezone(timezone.utc)


class Mailbox:
    def __init__(self):
        self.messages = []

    def __call__(self, settings, subject, body, attachments=()):
        self.messages.append({"subject": subject, "body": body, "attachments": list(attachments)})


def test_the_default_is_a_quiet_note_at_seven(app):
    settings = digest.current()
    assert settings["enabled"] is True and settings["hour"] == 7
    assert settings["timezone"] == "Africa/Cairo"
    assert settings["last_sent_date"] == ""


def test_a_quiet_night_says_so_instead_of_a_wall_of_zeros(app):
    data = digest.summary(now=local_now())
    text = digest.body(data)
    assert "Nothing needs you this morning." in text
    assert "Alerts raised" not in text


def test_the_night_carries_alerts_restores_and_machines(app):
    from app import ad_alerts

    alert(ack="admin", ts=night_ts(21))
    alert(kind="burst", device="HOSP-FS02", detail="620 files deleted in a minute", ts=night_ts(3, days=0))
    db.q(
        "INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,version_id,sha256,bytes,message) "
        "VALUES ('rf-1',?,1,'restore_failed','a/b.docx','v1',?,10,'failed')",
        (night_ts(2, days=0), "a" * 64),
    )
    ad_alerts.save({"enabled": True, "watch": [4728]}, "admin")
    ad_alerts.ingest({"event_id": 4728, "host": "HOSP-DC01", "actor": "NILEHOPE\\helpdesk",
                      "target": "FileGuard Admins", "ts": night_ts(4, days=0)})

    data = digest.summary(now=local_now())
    # Two of our own, plus the directory alert the agent forwarded.
    assert data["alert_total"] == 3 and data["unacknowledged"] == 2
    assert data["restore_failed"] == 1
    assert data["directory"] == [{"event_id": 4728, "count": 1}]
    text = digest.body(data)
    assert "Alerts raised: 3, 2 still unacknowledged" in text
    assert "(open)" in text and "burst: 1" in text
    assert "event 4728: 1" in text
    assert "Restores that did not finish cleanly: 1" in text


def test_the_window_ignores_what_happened_before_the_night(app):
    old = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    alert(ts=old)
    data = digest.summary(now=local_now())
    assert data["alert_total"] == 0


def test_it_sends_once_a_day_and_not_before_the_hour(app):
    smtp()
    mailbox = Mailbox()
    early = local_now(hour=5)
    assert digest.check_once(sender=mailbox, now=early) == {"sent": False}
    assert mailbox.messages == []

    result = digest.check_once(sender=mailbox, now=local_now(hour=7))
    assert result["sent"] is True
    assert mailbox.messages[0]["subject"].startswith("[FileGuard] Morning note")
    assert digest.current()["last_sent_date"]

    later = local_now(hour=11)
    assert digest.check_once(sender=mailbox, now=later) == {"sent": False}
    assert len(mailbox.messages) == 1


def test_the_note_needs_the_mail_settings_and_says_why(app):
    mailbox = Mailbox()
    result = digest.check_once(sender=mailbox, now=local_now(hour=8))
    assert result["sent"] is False
    assert "SMTP" in result["reason"]
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='digest.skipped'", one=True)["c"] == 1


def test_switching_it_off_stops_the_worker(app):
    smtp()
    digest.save({**digest.current(), "enabled": False}, "admin")
    mailbox = Mailbox()
    assert digest.check_once(sender=mailbox, now=local_now(hour=9)) == {"sent": False}
    assert mailbox.messages == []


def test_a_send_now_ignores_the_schedule_but_not_the_smtp_settings(app, client):
    mailbox = Mailbox()
    with pytest.raises(ValueError):
        digest.send(mailbox, force=True)
    smtp()
    result = digest.send(mailbox, force=True)
    assert result["sent"] is True
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='digest.sent'", one=True)["c"] == 1


def test_the_hour_and_zone_are_validated(app):
    with pytest.raises(ValueError):
        digest.save({"hour": 24}, "admin")
    with pytest.raises(ValueError):
        digest.save({"hour": 7, "timezone": "Cairo"}, "admin")
    saved = digest.save({"hour": 6, "timezone": "Africa/Cairo"}, "admin")
    assert saved["hour"] == 6


def test_the_console_reads_it_and_a_viewer_cannot_change_it(app, client):
    from werkzeug.security import generate_password_hash

    session = client.get("/api/console/session").json
    db.q(
        "INSERT INTO admins (username,password_hash,created_at,role,active) VALUES (?,?,?,?,1)",
        ("viewer1", generate_password_hash("TestPassword123!"), audit.now(), "viewer"),
    )
    login = client.post(
        "/api/console/login",
        json={"username": "viewer1", "password": "TestPassword123!"},
        headers={"X-CSRF-Token": session["csrf"]},
    )
    assert login.status_code == 200, login.json
    headers = {"X-CSRF-Token": login.json["csrf"]}

    read = client.get("/api/console/digest", headers=headers)
    assert read.status_code == 200, read.json
    assert read.json["settings"]["hour"] == 7
    assert "morning note" in read.json["preview"]
    assert read.json["can_edit"] is False
    assert client.post("/api/console/digest", json={"hour": 6}, headers=headers).status_code == 403


# --- the note in Arabic -------------------------------------------------------------


def test_the_language_defaults_to_english_and_is_validated(app):
    assert digest.current()["language"] == "en"
    with pytest.raises(ValueError):
        digest.save({**digest.current(), "language": "fr"}, "admin")
    saved = digest.save({**digest.current(), "language": "ar"}, "admin")
    assert saved["language"] == "ar"


def test_the_arabic_note_carries_the_same_numbers(app):
    night_ts()
    db.q(
        "INSERT INTO security_alerts (ts,kind,device,detail,acknowledged_by,acknowledged_at,drill) "
        "VALUES (?,?,?,?,?,?,0)",
        (night_ts(), "burst", "HOSP-FILESRV01", "412 files in 60 s by NILEHOPE\\ahmed", "", ""),
    )
    data = digest.summary()
    text = digest.body_ar(data)
    assert "ملاحظة FileGuard الصباحية" in text
    assert f"تنبيهات: {data['alert_total']}" in text
    assert "هذه الملاحظة ملخص" in text


def test_both_sends_english_first_then_arabic(app):
    text = digest.body_for(digest.summary(), "both")
    assert text.index("FileGuard morning note") < text.index("ملاحظة FileGuard الصباحية")


def test_an_arabic_note_is_mailed_with_an_arabic_subject(app):
    smtp()
    digest.save({**digest.current(), "language": "ar"}, "admin")
    mailbox = Mailbox()
    assert digest.send(mailbox, force=True)["sent"] is True
    message = mailbox.messages[0]
    assert message["subject"].startswith("ملاحظة FileGuard الصباحية")
    assert "لا شيء يحتاج إليك هذا الصباح" in message["body"] or "خلال الليل" in message["body"]
