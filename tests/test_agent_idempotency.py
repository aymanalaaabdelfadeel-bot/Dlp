"""A device retry with the same X-Request-Id replays the answer instead of doing the work twice."""

import threading

from app import db

FOLDER = r"\\LAB01\Pharmacy"


def agent(client, host="LAB01"):
    response = client.post("/api/agent/enroll", json={"hostname": host, "token": "test-enrollment-token"})
    return {"X-Device": host, "X-Api-Key": response.json["key"]}


def configure_folder(app):
    with app.app_context():
        db.q("INSERT INTO folders (path, target_os, target_host) VALUES (?,?,?)", (FOLDER, "windows", "LAB01"))


def probes(app):
    with app.app_context():
        return db.q("SELECT COUNT(*) AS c FROM probes", one=True)["c"]


def test_the_same_request_id_replays_the_stored_answer_and_writes_once(app, client):
    configure_folder(app)
    headers = {**agent(client), "X-Request-Id": "request_0001"}
    payload = {"folder": FOLDER, "result": "review_required"}
    first = client.post("/api/agent/probe", headers=headers, json=payload)
    assert first.status_code == 200
    assert probes(app) == 1

    second = client.post("/api/agent/probe", headers=headers, json=payload)
    assert second.status_code == 200
    assert second.json == first.json
    assert probes(app) == 1


def test_a_reused_request_id_with_a_different_body_is_a_conflict(app, client):
    configure_folder(app)
    headers = {**agent(client), "X-Request-Id": "request_0002"}
    assert client.post(
        "/api/agent/probe", headers=headers, json={"folder": FOLDER, "result": "review_required"}
    ).status_code == 200
    changed = client.post(
        "/api/agent/probe", headers=headers, json={"folder": FOLDER, "result": "unreadable"}
    )
    assert changed.status_code == 409
    assert changed.json["code"] == "request_id_reused"
    assert probes(app) == 1


def test_different_request_ids_each_run_and_a_missing_header_still_works(app, client):
    configure_folder(app)
    base = agent(client)
    for request_id in ("request_0003", "request_0004"):
        assert client.post(
            "/api/agent/probe",
            headers={**base, "X-Request-Id": request_id},
            json={"folder": FOLDER, "result": "review_required"},
        ).status_code == 200
    assert client.post(
        "/api/agent/probe", headers=base, json={"folder": FOLDER, "result": "review_required"}
    ).status_code == 200
    assert probes(app) == 3


def test_a_malformed_request_id_is_refused_before_anything_is_written(app, client):
    configure_folder(app)
    headers = {**agent(client), "X-Request-Id": "bad id!"}
    response = client.post("/api/agent/probe", headers=headers, json={"folder": FOLDER, "result": "unreadable"})
    assert response.status_code == 400
    assert probes(app) == 0


def test_two_simultaneous_requests_with_one_id_write_once(app, client):
    configure_folder(app)
    headers = {**agent(client), "X-Request-Id": "request_0005"}
    payload = {"folder": FOLDER, "result": "review_required"}
    statuses = []
    barrier = threading.Barrier(2)
    lock = threading.Lock()

    def post():
        other = app.test_client()
        barrier.wait(timeout=10)
        result = other.post("/api/agent/probe", headers=headers, json=payload)
        with lock:
            statuses.append(result.status_code)

    threads = [threading.Thread(target=post) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    # One runs, the other is told the first is still in flight (or replays it if it already finished).
    assert sorted(statuses) in ([200, 200], [200, 409]), statuses
    assert probes(app) == 1
