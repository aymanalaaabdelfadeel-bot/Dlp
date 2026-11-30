"""The directory side of FileGuard: what rots quietly, and what the report says about it."""

import pytest
from app import ad_hygiene, db


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        db.q("DELETE FROM usage_owners")
        db.q("DELETE FROM devices")
        yield


def snapshot(users=None, groups=None):
    return {"users": users or [], "groups": groups or []}


def user(sam, disabled=False, groups=()):
    return {"sam": sam, "display": sam, "disabled": disabled, "groups": list(groups)}


def codes(found):
    return [item["code"] for item in found]


def test_a_healthy_directory_reports_nothing(app):
    found = ad_hygiene.findings(
        snapshot([user("ahmed", groups=["CN=FileGuard Admins,OU=Groups,DC=h,DC=local"])],
                 ["FileGuard Admins"]),
        {"FileGuard Admins": "admin"},
        [{"username": "ahmed", "role": "admin", "source": "ad", "active": 1}],
        ["NILEHOPE\\ahmed"],
    )
    assert found == []
    assert ad_hygiene.summary(found)["clean"] is True


def test_a_mapped_group_that_vanished_is_the_first_thing_said(app):
    found = ad_hygiene.findings(snapshot([], ["Other Group"]), {"FileGuard Admins": "admin"})
    assert codes(found)[0] == "missing_group"
    assert found[0]["severity"] == "high"
    assert "FileGuard Admins" in found[0]["items"]


def test_a_console_account_the_directory_no_longer_backs(app):
    found = ad_hygiene.findings(
        snapshot([user("mona", groups=["CN=FileGuard Admins,OU=Groups,DC=h,DC=local"])], ["FileGuard Admins"]),
        {"FileGuard Admins": "admin"},
        [{"username": "ahmed", "role": "admin", "source": "ad", "active": 1},
         {"username": "mona", "role": "viewer", "source": "ad", "active": 1}],
    )
    assert codes(found) == ["orphaned_console_account"]
    assert found[0]["items"] == ["ahmed (admin)"]


def test_an_account_disabled_in_the_directory_but_active_in_the_console(app):
    found = ad_hygiene.findings(
        snapshot([user("ahmed", disabled=True, groups=["CN=FileGuard Admins,OU=Groups,DC=h,DC=local"])], ["FileGuard Admins"]),
        {"FileGuard Admins": "admin"},
        [{"username": "ahmed", "role": "admin", "source": "ad", "active": 1}],
    )
    assert codes(found) == ["orphaned_console_account"]
    assert "disabled in the directory" in found[0]["items"][0]


def test_a_local_account_is_not_the_directory_s_problem(app):
    found = ad_hygiene.findings(
        snapshot([user("ahmed", groups=["CN=FileGuard Admins,OU=Groups,DC=h,DC=local"])], ["FileGuard Admins"]),
        {"FileGuard Admins": "admin"},
        [{"username": "breakglass", "role": "admin", "source": "local", "active": 1}],
    )
    assert found == []


def test_names_the_directory_never_heard_of_are_flagged(app):
    found = ad_hygiene.findings(
        snapshot([user("ahmed", groups=["CN=FileGuard Admins,OU=Groups,DC=h,DC=local"])], ["FileGuard Admins"]), {"FileGuard Admins": "admin"},
        [], ["NILEHOPE\\ahmed", "NILEHOPE\\former.employee"],
    )
    assert codes(found) == ["unknown_account"]
    assert found[0]["items"] == ["NILEHOPE\\former.employee"]


def test_the_domain_prefix_does_not_create_a_false_finding(app):
    found = ad_hygiene.findings(
        snapshot([user("Ahmed", groups=["CN=FileGuard Admins,OU=Groups,DC=h,DC=local"])], ["FileGuard Admins"]), {"FileGuard Admins": "admin"},
        [], ["NILEHOPE\\ahmed", "ahmed@nilehope.local"],
    )
    assert found == []


def test_a_disabled_account_that_still_owns_files(app):
    found = ad_hygiene.findings(
        snapshot([user("former.employee", disabled=True, groups=["CN=FileGuard Admins,OU=Groups,DC=h,DC=local"])], ["FileGuard Admins"]),
        {"FileGuard Admins": "admin"}, [], ["NILEHOPE\\former.employee"],
    )
    assert "disabled_account_with_files" in codes(found)


def test_a_mapped_group_with_no_members_is_worth_a_line(app):
    found = ad_hygiene.findings(
        snapshot([user("ahmed", groups=["CN=FileGuard Admins,OU=Groups,DC=h,DC=local"])],
                 ["FileGuard Admins", "FileGuard Approvers"]),
        {"FileGuard Admins": "admin", "FileGuard Approvers": "approver"},
        [], [],
    )
    assert codes(found) == ["empty_group"]
    assert found[0]["severity"] == "low"
    assert found[0]["items"] == ["FileGuard Approvers (approver)"]


def test_the_report_reads_fileguard_s_own_data(app):
    db.q("INSERT INTO usage_owners (scan_id,owner,files,bytes) VALUES (1,'NILEHOPE\\ghost',12,4096)")
    db.q("INSERT INTO devices (hostname,win_user,api_key_hash,created_at,last_seen) VALUES (?,?,?,?,?)",
         ("HOSP-FS01", "NILEHOPE\\ahmed", "x", "2026-11-30T00:00:00Z", "2026-11-30T00:00:00Z"))
    assert set(ad_hygiene.seen_accounts()) == {"NILEHOPE\\ahmed", "NILEHOPE\\ghost"}
    found = ad_hygiene.findings(snapshot([user("ahmed")], []), {}, [], ad_hygiene.seen_accounts())
    assert codes(found) == ["unknown_account"]
    assert found[0]["items"] == ["NILEHOPE\\ghost"]


def test_the_summary_counts_by_severity(app):
    found = ad_hygiene.findings(
        snapshot([user("mona", disabled=True)], ["Other"]),
        {"FileGuard Admins": "admin"},
        [{"username": "ahmed", "role": "admin", "source": "ad", "active": 1}],
        ["NILEHOPE\\ghost"],
    )
    summary = ad_hygiene.summary(found)
    assert summary["findings"] == 3
    assert summary["high"] == 2 and summary["medium"] == 1
    assert summary["clean"] is False
    assert summary["checked_at"]


def test_the_page_says_why_it_is_empty_when_the_directory_is_not_configured(app, client):
    client.get("/login")
    with client.session_transaction() as session:
        csrf = session["csrf"]
    sign_in = client.post(
        "/api/console/login",
        json={"username": "admin", "password": "TestPassword123!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert sign_in.status_code == 200
    response = client.get("/api/console/ad/hygiene")
    assert response.status_code == 400
    assert response.get_json()["configured"] is False
    assert "not configured" in response.get_json()["error"]
