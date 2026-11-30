"""His P0 item "RBAC + CSRF + authentication", as a matrix that walks the live route table.

The old coverage was a hand-written list of endpoints, so an endpoint added later was simply not
tested. This enumerates every mutating /api/console route from the app's own url_map and proves three
things about each one: an anonymous caller is refused, a viewer is refused before the body is even
looked at, and a signed-in admin without the CSRF token is refused. A route that is allowed to be
different is listed in EXEMPT with the reason, so the exception is a decision, not an oversight.
"""

import pytest
from app import audit, db
from werkzeug.security import generate_password_hash

PASSWORD = 'TestPassword123!'

# Routes a viewer may call about their own account, and the two that are how you sign in at all.
EXEMPT = {
    '/api/console/login': 'signing in cannot require being signed in',
    '/api/console/logout': 'signing out cannot require a role',
    '/api/console/password': 'every account may change its own password',
    '/api/console/2fa/start': 'a viewer may enrol their own second factor',
    '/api/console/2fa/confirm': 'a viewer may finish enrolling their own second factor',
    '/api/console/2fa/disable': 'a viewer may turn off their own second factor',
    '/api/console/restore': (
        'self-service restore is open to every signed-in account by design; the switch, the scope '
        'list and the approval threshold are what limit it, and those are tested in test_selfrestore'
    ),
}

PARAMS = {
    'device_id': '1',
    'folder_id': '1',
    'alert_id': '1',
    'response_id': '1',
    'request_id': '1',
    'identifier': '1',
    'username': 'admin',
    'grant_key': 'grant_missing001',
    'action': 'approve',
    'decision': 'approve',
}


@pytest.fixture(autouse=True)
def application_context(app):
    with app.app_context():
        yield


def sign_in(client, username='admin'):
    session = client.get('/api/console/session').json
    result = client.post(
        '/api/console/login',
        json={'username': username, 'password': PASSWORD},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert result.status_code == 200, result.json
    return {'X-CSRF-Token': result.json['csrf']}


def add_account(username, role):
    db.q(
        'INSERT INTO admins (username,password_hash,created_at,role,active) VALUES (?,?,?,?,1)',
        (username, generate_password_hash(PASSWORD), audit.now(), role),
    )


def writes(app):
    """Every mutating console route, with its parameters filled in so the call reaches the guard."""
    found = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith('/api/console'):
            continue
        method = sorted(set(rule.methods) & {'POST', 'PUT', 'PATCH', 'DELETE'})
        if not method:
            continue
        path = rule.rule
        for name, value in PARAMS.items():
            path = path.replace(f'<int:{name}>', value).replace(f'<{name}>', value)
        found.append((method[0].lower(), path))
    return sorted(set(found))


def test_the_matrix_covers_the_whole_console_surface(app):
    routes = writes(app)
    # A guard against the walk silently finding nothing, and a nudge when the surface grows a lot.
    assert len(routes) >= 70, len(routes)
    assert all(path.startswith('/api/console/') for _, path in routes)


def test_every_console_write_refuses_a_caller_who_is_not_signed_in(app, client):
    failures = []
    for method, path in writes(app):
        response = getattr(client, method)(path, json={})
        # The CSRF guard runs before authentication and answers 400 with no JSON body. That refuses
        # the call without disclosing anything, so it counts; anything that gets past it does not.
        refused = response.status_code in (401, 403) or (
            response.status_code == 400 and response.json is None
        )
        if not refused:
            failures.append((method, path, response.status_code))
    assert not failures, f'Reached without signing in: {failures}'


def test_every_console_write_refuses_a_viewer_before_it_reads_the_body(app, client):
    with app.app_context():
        add_account('matrix.viewer', 'viewer')
    headers = sign_in(client, 'matrix.viewer')
    failures = []
    for method, path in writes(app):
        if path in EXEMPT:
            continue
        response = getattr(client, method)(path, json={}, headers=headers)
        # 403 is the only acceptable answer: a 400 would mean the body was validated first, and a
        # 200 would mean a viewer just changed something.
        if response.status_code != 403:
            failures.append((method, path, response.status_code, response.json))
    assert not failures, f'A viewer was not refused cleanly: {failures}'


def test_every_console_write_refuses_a_missing_csrf_token(app, client):
    headers = sign_in(client)
    without = {key: value for key, value in headers.items() if key != 'X-CSRF-Token'}
    failures = []
    for method, path in writes(app):
        if path in ('/api/console/login', '/api/console/logout'):
            continue
        response = getattr(client, method)(path, json={}, headers=without)
        if response.status_code not in (400, 403):
            failures.append((method, path, response.status_code))
        elif response.status_code == 403 and 'csrf' not in str(response.json).lower():
            # A 403 here must be the CSRF refusal, not an unrelated permission error.
            failures.append((method, path, 'csrf message missing'))
    assert not failures, f'Accepted without the CSRF token: {failures}'


def test_a_refusal_is_recorded_with_the_actor(app, client):
    with app.app_context():
        add_account('matrix.viewer', 'viewer')
    headers = sign_in(client, 'matrix.viewer')
    response = client.post('/api/console/users', json={}, headers=headers)
    assert response.status_code == 403
    with app.app_context():
        rows = db.q("SELECT actor,outcome FROM audit WHERE action='console.denied'")
    assert any(row['actor'] == 'matrix.viewer' for row in rows), rows
