"""Self-service restore: a person brings back their own deleted file, inside their own folders."""

from datetime import UTC, datetime, timedelta

import pytest
from app import audit, db, selfrestore


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        db.q("DELETE FROM restore_requests")
        db.q("DELETE FROM restore_scopes")
        db.q("DELETE FROM restore_settings")
        db.q("INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
             ("fileserver01", "x", audit.now(), audit.now()))
        yield


def device_id():
    return db.q("SELECT id FROM devices WHERE hostname='fileserver01'", one=True)["id"]


def event(path, kind="version_captured", days_ago=0):
    ts = (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()
    db.q(
        "INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,message) VALUES (?,?,?,?,?,?)",
        (f"k-{path}-{kind}-{days_ago}", ts, device_id(), kind, path, ""),
    )


def switched_on(**over):
    values = {"enabled": True, "window_days": 30, "daily_files": 20, "approval_over": 20, "folder": "Restored"}
    values.update(over)
    selfrestore.save_settings(values, "admin")


def test_it_is_off_until_someone_turns_it_on(app):
    state = selfrestore.settings()
    assert state["enabled"] is False and state["window_days"] == 30
    event("Finance/report.docx")
    selfrestore.set_scopes("ahmed", ["Finance"], "admin")
    assert selfrestore.mine("ahmed")["items"] == []


def test_a_person_with_no_scope_sees_nothing(app):
    switched_on()
    event("Finance/report.docx")
    assert selfrestore.mine("ahmed")["items"] == []
    assert selfrestore.mine("ahmed")["scopes"] == []


def test_a_scope_shows_only_that_folder(app):
    switched_on()
    event("Finance/report.docx")
    event("Finance/2026/budget.xlsx")
    event("HR/salaries.xlsx")
    event("FinanceOld/report.docx")
    selfrestore.set_scopes("ahmed", ["Finance"], "admin")
    paths = {item["path"] for item in selfrestore.mine("ahmed")["items"]}
    assert paths == {"Finance/report.docx", "Finance/2026/budget.xlsx"}


def test_an_old_file_falls_outside_the_window(app):
    switched_on(window_days=7)
    event("Finance/old.docx", days_ago=30)
    event("Finance/new.docx", days_ago=1)
    selfrestore.set_scopes("ahmed", ["Finance"], "admin")
    paths = [item["path"] for item in selfrestore.mine("ahmed")["items"]]
    assert paths == ["Finance/new.docx"]


def test_a_restore_lands_beside_the_original_and_never_on_it(app):
    switched_on()
    event("Finance/report.docx", kind="delete_observed")
    selfrestore.set_scopes("ahmed", ["Finance"], "admin")
    result = selfrestore.request_restore("ahmed", ["Finance/report.docx"], "ahmed")
    assert result["status"] == "pending" and result["awaiting_approval"] is False
    row = db.q("SELECT * FROM restore_requests", one=True)
    assert row["destination"].startswith("Restored/") and row["destination"].endswith("/report.docx")
    assert row["destination"] != "Finance/report.docx"
    assert row["device_id"] == device_id()


def test_a_path_outside_the_scope_is_refused_and_recorded(app):
    switched_on()
    event("HR/salaries.xlsx")
    selfrestore.set_scopes("ahmed", ["Finance"], "admin")
    with pytest.raises(ValueError):
        selfrestore.request_restore("ahmed", ["HR/salaries.xlsx"], "ahmed")
    assert db.q("SELECT COUNT(*) AS c FROM restore_requests", one=True)["c"] == 0
    entry = db.q("SELECT * FROM audit WHERE action='restore.refused'", one=True)
    assert entry and entry["actor"] == "ahmed"


def test_past_the_daily_allowance_it_waits_for_an_approver(app):
    switched_on(daily_files=5, approval_over=2)
    event("Finance/a.docx")
    event("Finance/b.docx")
    event("Finance/c.docx")
    selfrestore.set_scopes("ahmed", ["Finance"], "admin")
    result = selfrestore.request_restore("ahmed", ["Finance/a.docx", "Finance/b.docx", "Finance/c.docx"], "ahmed")
    assert result["awaiting_approval"] is True
    assert {row["status"] for row in selfrestore.listing()} == {"awaiting_approval"}
    identifier = result["created"][0]
    assert selfrestore.decide(identifier, True, "admin")["status"] == "pending"
    assert selfrestore.pending_for_device(device_id())


def test_a_rejected_request_is_never_sent_to_the_file_server(app):
    switched_on(approval_over=1)
    event("Finance/a.docx")
    event("Finance/b.docx")
    selfrestore.set_scopes("ahmed", ["Finance"], "admin")
    result = selfrestore.request_restore("ahmed", ["Finance/a.docx", "Finance/b.docx"], "ahmed")
    selfrestore.decide(result["created"][0], False, "admin")
    assert [row["id"] for row in selfrestore.listing() if row["status"] == "pending"] == []


def test_the_worker_result_closes_the_request_once(app):
    switched_on()
    event("Finance/report.docx")
    selfrestore.set_scopes("ahmed", ["Finance"], "admin")
    identifier = selfrestore.request_restore("ahmed", ["Finance/report.docx"], "ahmed")["created"][0]
    queued = selfrestore.pending_for_device(device_id())
    assert queued == [{"id": identifier, "relativePath": "Finance/report.docx",
                       "destination": queued[0]["destination"]}]
    assert selfrestore.record_result(identifier, "done", "Restored and verified.", device_id())["ok"] is True
    assert selfrestore.pending_for_device(device_id()) == []
    assert selfrestore.record_result(identifier, "failed", "late", device_id())["ignored"] is True
    assert db.q("SELECT status FROM restore_requests WHERE id=?", (identifier,), one=True)["status"] == "done"


def test_a_result_for_another_device_is_refused(app):
    switched_on()
    event("Finance/report.docx")
    selfrestore.set_scopes("ahmed", ["Finance"], "admin")
    identifier = selfrestore.request_restore("ahmed", ["Finance/report.docx"], "ahmed")["created"][0]
    with pytest.raises(ValueError):
        selfrestore.record_result(identifier, "done", "ok", device_id() + 99)


def test_settings_bounds_are_checked(app):
    with pytest.raises(ValueError):
        selfrestore.save_settings({"enabled": True, "window_days": 0}, "admin")
    with pytest.raises(ValueError):
        selfrestore.save_settings({"enabled": True, "daily_files": 0}, "admin")
    with pytest.raises(ValueError):
        selfrestore.save_settings({"enabled": True, "folder": "../elsewhere"}, "admin")
    saved = selfrestore.save_settings({"enabled": True, "folder": "\\Restored\\2026\\"}, "admin")
    assert saved["folder"] == "Restored/2026"
    entry = db.q("SELECT * FROM audit WHERE action='restore.settings'", one=True)
    assert entry and "enabled=True" in entry["outcome"]


def test_the_scope_list_is_replaced_not_appended(app):
    selfrestore.set_scopes("ahmed", ["Finance"], "admin")
    selfrestore.set_scopes("ahmed", ["Finance/2026", "Finance/2026", "Projects"], "admin")
    assert [row["prefix"] for row in selfrestore.scope_list("ahmed")] == ["Finance/2026", "Projects"]
    selfrestore.set_scopes("ahmed", [], "admin")
    assert selfrestore.scope_list("ahmed") == []


def test_a_dot_dot_path_cannot_climb_out_of_the_scope(app):
    switched_on()
    event("Finance/../HR/salaries.xlsx")  # recorded under that exact spelling, so only the check stops it
    selfrestore.set_scopes("ahmed", ["Finance"], "admin")
    for sneaky in ("Finance/../HR/salaries.xlsx", "Finance\\..\\HR\\salaries.xlsx", "Finance/./../HR/salaries.xlsx"):
        with pytest.raises(ValueError):
            selfrestore.request_restore("ahmed", [sneaky], "ahmed")
    assert db.q("SELECT COUNT(*) AS c FROM restore_requests", one=True)["c"] == 0
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='restore.refused'", one=True)["c"] == 3
