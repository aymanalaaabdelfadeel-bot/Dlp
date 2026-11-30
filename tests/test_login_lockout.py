"""A wrong second-factor code counts toward the same five-strike lockout as a wrong password."""

import pytest
from app import db, totp

PASSWORD = "TestPassword123!"


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def enrol():
    admin = db.q("SELECT id FROM admins WHERE username='admin'", one=True)["id"]
    started = totp.start(admin, "admin")
    totp.confirm(admin, "admin", totp.code_at(started["secret"]))
    totp.save_rollout({"enabled": True, "enforce_after_days": 0}, "admin")
    return started["secret"]


def fresh(secret):
    # The next clock step, so it is not the code that confirmed enrolment.
    return totp._code(secret, (totp._now() // 30) + 1)


def login(client, **extra):
    session = client.get("/api/console/session").json
    return client.post(
        "/api/console/login",
        json={"username": "admin", "password": PASSWORD, **extra},
        headers={"X-CSRF-Token": session["csrf"]},
    )


def test_wrong_codes_with_the_right_password_lock_the_account(app, client):
    secret = enrol()
    for _ in range(5):
        assert login(client, code="000000").status_code == 401
    locked = login(client, code=fresh(secret))
    assert locked.status_code == 429


def test_a_few_wrong_codes_do_not_lock_out_a_person_who_then_gets_it_right(app, client):
    secret = enrol()
    for _ in range(4):
        assert login(client, code="000000").status_code == 401
    assert login(client, code=fresh(secret)).status_code == 200
