"""A mutation has to come from the console's own pages, not from another site's page."""

EVIL = "https://evil.example"
LOGIN = {"username": "admin", "password": "TestPassword123!"}


def csrf(client):
    return client.get("/api/console/session").json["csrf"]


def test_a_cross_origin_mutation_is_refused(app, client):
    token = csrf(client)
    refused = client.post(
        "/api/console/login",
        json=LOGIN,
        headers={"X-CSRF-Token": token, "Origin": EVIL},
    )
    assert refused.status_code == 403
    assert client.get("/api/console/session").json.get("admin") is None


def test_a_cross_site_fetch_metadata_is_refused_even_without_an_origin(app, client):
    token = csrf(client)
    refused = client.post(
        "/api/console/login",
        json=LOGIN,
        headers={"X-CSRF-Token": token, "Sec-Fetch-Site": "cross-site"},
    )
    assert refused.status_code == 403


def test_the_console_itself_can_still_sign_in(app, client):
    token = csrf(client)
    allowed = client.post(
        "/api/console/login",
        json=LOGIN,
        headers={"X-CSRF-Token": token, "Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"},
    )
    assert allowed.status_code == 200


def test_reads_are_not_restricted_by_origin(app, client):
    assert client.get("/api/console/session", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


def test_the_device_api_is_refused_from_a_cross_site_page(app, client):
    headers = {"X-Device": "LAB01", "X-Api-Key": "x" * 20, "Sec-Fetch-Site": "cross-site"}
    assert client.post("/api/agent/heartbeat", headers=headers, json={}).status_code == 403
    # Without the browser headers the same unauthenticated call is simply unauthorised.
    assert client.post("/api/agent/heartbeat", headers={"X-Device": "LAB01"}, json={}).status_code == 401


def test_a_null_origin_is_refused(app, client):
    token = csrf(client)
    assert client.post(
        "/api/console/login", json=LOGIN, headers={"X-CSRF-Token": token, "Origin": "null"}
    ).status_code == 403
