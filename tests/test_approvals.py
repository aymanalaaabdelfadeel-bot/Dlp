"""One-use approvals: idempotent creation, a deadline, and exactly one winner per consume."""

import threading

from app import audit, db


def sign_in(client):
    token = client.get("/api/console/session").json["csrf"]
    response = client.post(
        "/api/console/login",
        json={"username": "admin", "password": "TestPassword123!"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    return client.get("/api/console/session").json["csrf"]


def create(client, csrf, **change):
    payload = {
        "kind": "purge",
        "payload": {"device": "LAB01", "path": "department/report.docx"},
        "minutes": 15,
    }
    payload.update(change)
    return client.post("/api/console/approvals", json=payload, headers={"X-CSRF-Token": csrf})


def test_an_approval_is_created_used_once_and_cannot_be_used_again(app, client):
    csrf = sign_in(client)
    created = create(client, csrf)
    assert created.status_code == 201
    record = created.json
    assert record["state"] == "approved"
    assert record["kind"] == "purge"
    assert record["request_id"]

    consumed = client.post(
        f"/api/console/approvals/{record['request_id']}/consume", headers={"X-CSRF-Token": csrf}
    )
    assert consumed.status_code == 200
    assert consumed.json["state"] == "used"
    assert consumed.json["consumed_by"] == "admin"
    assert consumed.json["consumed_at"]

    again = client.post(
        f"/api/console/approvals/{record['request_id']}/consume", headers={"X-CSRF-Token": csrf}
    )
    assert again.status_code == 409
    assert again.json["code"] == "already_used"
    with app.app_context():
        row = db.q("SELECT state,consumed_at FROM approval_requests WHERE request_id=?",
                   (record["request_id"],), one=True)
        assert row["state"] == "used"
        assert row["consumed_at"]


def test_the_same_request_id_returns_the_same_approval_and_a_different_payload_conflicts(app, client):
    csrf = sign_in(client)
    first = create(client, csrf, request_id="request_0001")
    assert first.status_code == 201

    repeat = create(client, csrf, request_id="request_0001")
    assert repeat.status_code == 201
    assert repeat.json["request_id"] == first.json["request_id"]
    assert repeat.json["created_at"] == first.json["created_at"]

    changed = create(client, csrf, request_id="request_0001",
                     payload={"device": "LAB01", "path": "department/other.docx"})
    assert changed.status_code == 409
    assert changed.json["code"] == "request_id_reused"
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM approval_requests", one=True)["c"] == 1


def test_an_expired_approval_is_refused_and_marked_expired(app, client):
    csrf = sign_in(client)
    created = create(client, csrf, request_id="request_0002").json
    past = "2000-01-01T00:00:00Z"
    with app.app_context():
        db.q("UPDATE approval_requests SET expires_at=? WHERE request_id=?", (past, created["request_id"]))
    response = client.post(
        f"/api/console/approvals/{created['request_id']}/consume", headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 410
    assert response.json["code"] == "expired"
    with app.app_context():
        assert db.q("SELECT state FROM approval_requests WHERE request_id=?",
                    (created["request_id"],), one=True)["state"] == "expired"


def test_a_revoked_approval_cannot_be_consumed_and_unknown_ids_are_404(app, client):
    csrf = sign_in(client)
    created = create(client, csrf, request_id="request_0003").json
    revoked = client.post(
        f"/api/console/approvals/{created['request_id']}/revoke", headers={"X-CSRF-Token": csrf}
    )
    assert revoked.status_code == 200
    assert revoked.json["state"] == "revoked"
    assert client.post(
        f"/api/console/approvals/{created['request_id']}/consume", headers={"X-CSRF-Token": csrf}
    ).status_code == 409
    assert client.post(
        "/api/console/approvals/request_9999/consume", headers={"X-CSRF-Token": csrf}
    ).status_code == 404
    assert client.post(
        "/api/console/approvals/request_0003/revoke", headers={"X-CSRF-Token": csrf}
    ).status_code == 409


def test_two_simultaneous_consumes_have_exactly_one_winner(app, client):
    csrf = sign_in(client)
    created = create(client, csrf, request_id="request_race1").json
    statuses = []
    barrier = threading.Barrier(2)
    lock = threading.Lock()

    def consume_once():
        other = app.test_client()
        other.post(
            "/api/console/login",
            json={"username": "admin", "password": "TestPassword123!"},
            headers={"X-CSRF-Token": other.get("/api/console/session").json["csrf"]},
        )
        token = other.get("/api/console/session").json["csrf"]
        barrier.wait(timeout=10)
        result = other.post(
            f"/api/console/approvals/{created['request_id']}/consume",
            headers={"X-CSRF-Token": token},
        )
        with lock:
            statuses.append(result.status_code)

    threads = [threading.Thread(target=consume_once) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(statuses) == [200, 409], statuses
    with app.app_context():
        row = db.q("SELECT state,consumed_at FROM approval_requests WHERE request_id=?",
                   (created["request_id"],), one=True)
        assert row["state"] == "used"
        consumed = db.q("SELECT COUNT(*) AS c FROM audit WHERE action='approval.consume'", one=True)["c"]
        assert consumed == 1
        assert row["consumed_at"] == audit.now() or row["consumed_at"]


def test_a_purge_grant_is_a_one_use_approval_under_its_own_grant_key(app, client):
    app.config["ENABLE_APPROVED_DELETE"] = True
    headers = {"X-Device": "RECOVERY-LAB01", "X-Api-Key": client.post(
        "/api/agent/enroll", json={"hostname": "RECOVERY-LAB01", "token": "test-enrollment-token"}
    ).json["key"]}
    csrf = sign_in(client)
    created = client.post(
        "/api/console/recovery/purges",
        json={"device": "RECOVERY-LAB01", "path": "department/wrong.docx",
              "reason": "wrong upload", "minutes": 30},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    key = created.json["grant_key"]

    with app.app_context():
        row = db.q("SELECT request_id,kind,state FROM approval_requests WHERE request_id=?", (key,), one=True)
        assert row["kind"] == "purge"
        assert row["state"] == "approved"

    def report(event_id):
        return client.post(
            "/api/agent/recovery-events",
            headers=headers,
            json={"events": [{"eventId": event_id, "ts": "2026-11-30T00:00:00Z", "kind": "delete_approved",
                              "relativePath": "department/wrong.docx", "message": "Applied.", "grantId": key}]},
        )

    assert report("purgeevent01").status_code == 200
    assert report("purgeevent02").status_code == 200
    with app.app_context():
        approval = db.q("SELECT state,consumed_at FROM approval_requests WHERE request_id=?", (key,), one=True)
        assert approval["state"] == "used"
        assert approval["consumed_at"]
        assert db.q("SELECT state FROM recovery_purges WHERE grant_key=?", (key,), one=True)["state"] == "applied"
        assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='approval.consume'", one=True)["c"] == 1
