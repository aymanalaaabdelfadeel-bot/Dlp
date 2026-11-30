"""Cross-folder access: who is working in a folder that is not their own."""

import pytest
from app import audit, db, snoop


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        db.q("DELETE FROM snoop_settings")
        db.q("DELETE FROM snoop_state")
        db.q("DELETE FROM security_alerts")
        db.q("DELETE FROM file_events")
        yield


def touch(account, path, result="observed", ts=None):
    db.q(
        "INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)",
        (ts or audit.now(), account, "HOSP-FS01", "File read", path, result),
    )


def home(account="NILEHOPE\\ahmed", folder="Finance", count=6, days=2):
    for index in range(count):
        touch(account, f"\\\\HOSP-FS01\\{folder}\\2026\\f{index}.docx", ts=audit.since(days * 86400))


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


class Mailbox:
    def __init__(self):
        self.messages = []

    def __call__(self, settings, subject, body, attachments=()):
        self.messages.append({"subject": subject, "body": body})


def test_the_top_folder_is_read_from_the_path(app):
    assert snoop.folder_of("\\\\HOSP-FS01\\Finance\\2026\\a.xlsx") == "Finance"
    assert snoop.folder_of("E:\\Archive\\2018\\scan.pdf") == "Archive"
    assert snoop.folder_of("") == ""


def test_the_home_folder_is_where_the_person_works_most(app):
    home(folder="Finance", count=8)
    home(account="NILEHOPE\\mona", folder="HR", count=7)
    touch("NILEHOPE\\ahmed", "\\\\HOSP-FS01\\HR\\contracts\\x.docx")
    found = snoop.home_folders()
    assert found["NILEHOPE\\ahmed"] == "Finance"
    assert found["NILEHOPE\\mona"] == "HR"


def test_one_visit_to_another_folder_is_not_an_alert(app):
    home()
    smtp()
    mailbox = Mailbox()
    touch("NILEHOPE\\ahmed", "\\\\HOSP-FS01\\HR\\contracts\\x.docx")
    assert snoop.check_once(sender=mailbox) == {"detected": 0, "mailed": 0}
    assert mailbox.messages == []


def test_crossing_the_threshold_raises_one_alert_naming_both_folders(app):
    home()
    smtp()
    mailbox = Mailbox()
    for index in range(22):
        touch("NILEHOPE\\ahmed", f"\\\\HOSP-FS01\\HR\\contracts\\c{index}.docx")
    result = snoop.check_once(sender=mailbox)
    assert result == {"detected": 1, "mailed": 1}
    message = mailbox.messages[0]
    assert "NILEHOPE\\ahmed" in message["subject"]
    assert "HR" in message["subject"] and "Finance" in message["subject"]
    assert "Their folder: Finance" in message["body"]
    assert "Files touched: 22" in message["body"]
    assert "not proof of what was read" in message["body"]
    row = db.q("SELECT * FROM security_alerts", one=True)
    assert row["kind"] == "snooping" and row["file_count"] == 22


def test_the_same_crossing_is_not_reported_again_inside_the_cooldown(app):
    home()
    smtp()
    mailbox = Mailbox()
    for index in range(22):
        touch("NILEHOPE\\ahmed", f"\\\\HOSP-FS01\\HR\\c{index}.docx")
    snoop.check_once(sender=mailbox)
    assert snoop.check_once(sender=mailbox) == {"detected": 0, "mailed": 0}
    assert len(mailbox.messages) == 1


def test_an_allowlisted_account_or_folder_stays_quiet(app):
    home()
    home(account="NILEHOPE\\it.admin", folder="Finance", count=6)
    smtp()
    snoop.save({"allow_accounts": "NILEHOPE\\it.admin", "allow_folders": "Scans"}, "admin")
    mailbox = Mailbox()
    for index in range(30):
        touch("NILEHOPE\\it.admin", f"\\\\HOSP-FS01\\HR\\c{index}.docx")
        touch("NILEHOPE\\ahmed", f"\\\\HOSP-FS01\\Scans\\s{index}.pdf")
    assert snoop.check_once(sender=mailbox) == {"detected": 0, "mailed": 0}


def test_an_account_with_no_home_folder_yet_is_never_guessed(app):
    smtp()
    mailbox = Mailbox()
    for index in range(30):
        touch("NILEHOPE\\new.person", f"\\\\HOSP-FS01\\HR\\c{index}.docx")
    assert snoop.check_once(sender=mailbox)["detected"] == 0


def test_switching_it_off_stops_the_check(app):
    home()
    snoop.save({"enabled": False}, "admin")
    assert snoop.check_once()["detected"] == 0


def test_the_settings_are_validated_and_saved_with_an_audit_entry(app):
    with pytest.raises(ValueError):
        snoop.save({"threshold_files": 0}, "admin")
    with pytest.raises(ValueError):
        snoop.save({"window_minutes": 2}, "admin")
    saved = snoop.save({"threshold_files": 50, "allow_folders": ["Scans", "Archive"]}, "admin")
    assert saved["threshold_files"] == 50
    assert saved["allow_folders"] == ["Scans", "Archive"]
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='snoop.settings.save'", one=True)["c"] == 1


def test_the_console_shows_it_and_a_viewer_cannot_change_it(app, client):
    from werkzeug.security import generate_password_hash

    session = client.get("/api/console/session").json
    db.q(
        "INSERT INTO admins (username,password_hash,created_at,role,active) VALUES (?,?,?,?,1)",
        ("viewer3", generate_password_hash("TestPassword123!"), audit.now(), "viewer"),
    )
    login = client.post(
        "/api/console/login",
        json={"username": "viewer3", "password": "TestPassword123!"},
        headers={"X-CSRF-Token": session["csrf"]},
    )
    headers = {"X-CSRF-Token": login.json["csrf"]}
    read = client.get("/api/console/snooping", headers=headers)
    assert read.status_code == 200, read.json
    assert read.json["settings"]["threshold_files"] == 20
    assert read.json["can_edit"] is False
    assert client.post("/api/console/snooping", json={"threshold_files": 5}, headers=headers).status_code == 403
