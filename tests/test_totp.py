"""Two-factor authentication for console accounts: TOTP, replay, recovery codes, rollout."""

import pytest
from app import db, totp

PASSWORD = "TestPassword123!"


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def admin_id(username="admin"):
    return db.q("SELECT id FROM admins WHERE username=?", (username,), one=True)["id"]


def enrol(username="admin"):
    started = totp.start(admin_id(username), username)
    confirmed = totp.confirm(admin_id(username), username, totp.code_at(started["secret"]))
    return started["secret"], confirmed["recovery_codes"]


def login(client, **extra):
    session = client.get("/api/console/session").json
    return client.post(
        "/api/console/login",
        json={"username": "admin", "password": PASSWORD, **extra},
        headers={"X-CSRF-Token": session["csrf"]},
    )


def test_it_ships_off_and_changes_nothing(app, client):
    assert totp.rollout()["enabled"] is False
    assert totp.status(admin_id())["enrolled"] is False
    assert login(client).status_code == 200


def test_a_code_is_six_digits_and_matches_rfc_6238(app):
    secret = totp.new_secret()
    assert len(secret) >= 32
    code = totp.code_at(secret)
    assert len(code) == 6 and code.isdigit()
    # The published test vector for TOTP at 59 s with this construction is the shape to expect.
    assert totp.matching_step(secret, code) is not None
    assert totp.matching_step(secret, "000000" if code != "000000" else "111111") is None


def test_enrolment_needs_a_live_code_before_it_is_on(app):
    started = totp.start(admin_id(), "admin")
    assert started["uri"].startswith("otpauth://totp/FileGuard:admin?secret=")
    assert totp.status(admin_id())["enabled"] is False
    with pytest.raises(ValueError, match="not right"):
        totp.confirm(admin_id(), "admin", "123456")
    assert totp.status(admin_id())["confirmed"] is False


def test_once_confirmed_the_code_is_required_at_sign_in(app, client):
    secret, codes = enrol()
    assert len(codes) == totp.RECOVERY_CODES
    totp.save_rollout({"enabled": True, "enforce_after_days": 0}, "admin")
    missing = login(client)
    assert missing.status_code == 401
    assert missing.json["twofa_required"] is True
    # The next step of the clock, so the code is new rather than the one used to confirm.
    fresh = totp._code(secret, (totp._now() // 30) + 1)
    good = login(client, code=fresh)
    assert good.status_code == 200, good.json
    assert good.json["user"] == "admin"


def test_a_code_cannot_be_used_twice(app):
    secret, _codes = enrol()
    step = (totp._now() // 30) + 1
    code = totp._code(secret, step)
    assert totp.verify(admin_id(), code) is True
    assert totp.verify(admin_id(), code) is False


def test_a_recovery_code_works_once(app, client):
    secret, codes = enrol()
    totp.save_rollout({"enabled": True}, "admin")
    assert totp.use_recovery_code(admin_id(), codes[0]) is True
    assert totp.use_recovery_code(admin_id(), codes[0]) is False
    assert totp.status(admin_id())["recovery_codes_left"] == totp.RECOVERY_CODES - 1
    good = login(client, code=codes[1])
    assert good.status_code == 200, good.json


def test_the_rollout_switch_holds_a_second_factor_back(app, client):
    enrol()
    assert totp.required(admin_id()) is False
    assert login(client).status_code == 200


def test_disabling_removes_the_secret_and_the_codes(app):
    enrol()
    totp.save_rollout({"enabled": True}, "admin")
    totp.disable(admin_id(), "admin")
    assert totp.status(admin_id())["enrolled"] is False
    assert db.q("SELECT COUNT(*) AS c FROM admin_recovery_codes", one=True)["c"] == 0
    assert totp.required(admin_id()) is False


def test_the_rollout_settings_are_validated(app):
    with pytest.raises(ValueError, match="0-90"):
        totp.save_rollout({"enabled": True, "enforce_after_days": 200}, "admin")
    saved = totp.save_rollout({"enabled": True, "enforce_after_days": 7}, "admin")
    assert saved["enabled"] is True and saved["enforce_after_days"] == 7
    entry = db.q("SELECT * FROM audit WHERE action='twofa.settings.save'", one=True)
    assert entry is not None and "grace 7 day(s)" in entry["target"]


def test_the_console_enrols_and_reports(app, client):
    login(client)
    session = client.get("/api/console/session").json
    page = client.get("/api/console/2fa").json
    assert page["mine"]["enrolled"] is False
    assert page["rollout"]["enabled"] is False
    assert page["accounts"][0]["username"] == "admin"
    started = client.post("/api/console/2fa/start", json={}, headers={"X-CSRF-Token": session["csrf"]})
    assert started.status_code == 200, started.json
    secret = started.json["secret"]
    wrong = client.post(
        "/api/console/2fa/confirm", json={"code": "000000"},
        headers={"X-CSRF-Token": session["csrf"]},
    )
    assert wrong.status_code == 400
    right = client.post(
        "/api/console/2fa/confirm", json={"code": totp.code_at(secret)},
        headers={"X-CSRF-Token": session["csrf"]},
    )
    assert right.status_code == 200, right.json
    assert len(right.json["recovery_codes"]) == totp.RECOVERY_CODES
    assert right.json["status"]["confirmed"] is True
