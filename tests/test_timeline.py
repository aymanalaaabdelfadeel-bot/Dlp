"""The forensic timeline: one account or machine, everything, in order."""

import pytest
from app import audit, db, timeline


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        for table in ("file_events", "recovery_events", "security_alerts", "security_responses",
                      "restore_requests", "ad_events", "devices", "audit"):
            db.q(f"DELETE FROM {table}")
        yield


def device(hostname="HOSP-FS01"):
    db.q(
        "INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
        (hostname, "x" * 64, audit.now(), audit.now()),
    )
    return db.q("SELECT id FROM devices WHERE hostname=?", (hostname,), one=True)["id"]


def file_event(account, path, result="observed", hours_ago=2):
    db.q(
        "INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)",
        (audit.since(hours_ago * 3600), account, "HOSP-FS01", "File read", path, result),
    )


def test_it_puts_six_sources_on_one_line_each(app):
    device_id = device()
    file_event("NILEHOPE\\ahmed", "\\\\HOSP-FS01\\Finance\\a.xlsx", hours_ago=5)
    db.q(
        "INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,version_id,sha256,bytes,message) "
        "VALUES ('k1',?,?,'version_captured','Finance/a.xlsx','v1',?,10,'kept')",
        (audit.since(4 * 3600), device_id, "a" * 64),
    )
    db.q(
        "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) "
        "VALUES (?,?,?,?,0,0,'console')",
        (audit.since(3 * 3600), "snooping", "HOSP-FS01", "NILEHOPE\\ahmed touched 34 files in HR"),
    )
    db.q(
        "INSERT INTO ad_events (event_key,ts,event_id,host,actor,target,detail,received_at,alerted) "
        "VALUES ('e1',?,4728,'HOSP-DC01','NILEHOPE\\helpdesk','ahmed','member added',?,1)",
        (audit.since(2 * 3600), audit.now()),
    )

    rows = timeline.events("NILEHOPE\\ahmed", hours=24)
    sources = {row["source"] for row in rows}
    assert {"files", "alerts", "directory"} <= sources
    assert rows == sorted(rows, key=lambda row: row["ts"])  # oldest first
    assert all(row["source"] for row in rows)


def test_a_machine_timeline_carries_its_recovery_copies(app):
    device_id = device()
    db.q(
        "INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,version_id,sha256,bytes,message) "
        "VALUES ('k2',?,?,'restored','HR/x.docx','v1',?,10,'ok')",
        (audit.since(3600), device_id, "b" * 64),
    )
    rows = timeline.events("HOSP-FS01", hours=24)
    assert any(row["source"] == "recovery" and "restored" in row["summary"] for row in rows)


def test_the_bare_account_name_finds_the_domain_prefixed_one(app):
    file_event("NILEHOPE\\ahmed", "\\\\HOSP-FS01\\Finance\\a.xlsx")
    rows = timeline.events("ahmed", hours=24)
    assert rows and rows[0]["source"] == "files"


def test_the_window_is_respected(app):
    file_event("NILEHOPE\\ahmed", "\\\\HOSP-FS01\\Finance\\old.xlsx", hours_ago=48)
    assert timeline.events("NILEHOPE\\ahmed", hours=24) == []
    assert timeline.events("NILEHOPE\\ahmed", hours=72)


def test_an_empty_name_is_refused_and_an_empty_timeline_says_so(app):
    with pytest.raises(ValueError):
        timeline.events("  ")
    rows = timeline.events("NILEHOPE\\nobody", hours=24)
    head = timeline.summary(rows, "NILEHOPE\\nobody")
    assert head["empty"] is True
    assert "Nothing recorded for this name" in timeline.text(rows, "NILEHOPE\\nobody")


def test_the_text_version_names_its_sources(app):
    file_event("NILEHOPE\\ahmed", "\\\\HOSP-FS01\\Finance\\a.xlsx")
    text = timeline.text(timeline.events("NILEHOPE\\ahmed", hours=24), "NILEHOPE\\ahmed")
    assert "[files]" in text
    assert "permissions evaluated, not content read" in text


def test_the_console_route_answers_and_a_missing_subject_is_a_400(app, client):
    from werkzeug.security import generate_password_hash

    session = client.get("/api/console/session").json
    db.q(
        "INSERT INTO admins (username,password_hash,created_at,role,active) VALUES (?,?,?,?,1)",
        ("viewer4", generate_password_hash("TestPassword123!"), audit.now(), "viewer"),
    )
    login = client.post(
        "/api/console/login",
        json={"username": "viewer4", "password": "TestPassword123!"},
        headers={"X-CSRF-Token": session["csrf"]},
    )
    headers = {"X-CSRF-Token": login.json["csrf"]}
    file_event("NILEHOPE\\ahmed", "\\\\HOSP-FS01\\Finance\\a.xlsx")

    assert client.get("/api/console/timeline", headers=headers).status_code == 400
    answer = client.get("/api/console/timeline?subject=NILEHOPE%5Cahmed&hours=24", headers=headers)
    assert answer.status_code == 200, answer.json
    assert answer.json["summary"]["total"] >= 1
    assert "[files]" in answer.json["text"]
