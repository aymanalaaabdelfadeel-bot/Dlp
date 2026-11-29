"""Console roles: a viewer reads, an approver changes, an admin manages accounts."""

import pytest
from app import audit, db
from werkzeug.security import generate_password_hash

PASSWORD = 'TestPassword123!'


def sign_in(client, username='admin', password=PASSWORD):
    session = client.get('/api/console/session').json
    result = client.post(
        '/api/console/login',
        json={'username': username, 'password': password},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert result.status_code == 200, result.json
    return {'X-CSRF-Token': result.json['csrf']}


def add_account(username, role, active=1):
    db.q(
        'INSERT INTO admins (username,password_hash,created_at,role,active) VALUES (?,?,?,?,?)',
        (username, generate_password_hash(PASSWORD), audit.now(), role, active),
    )


def add_device(hostname='HOSP-FILE01'):
    db.q(
        'INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)',
        (hostname, 'x' * 64, audit.now(), audit.now()),
    )


@pytest.fixture(autouse=True)
def application_context(app):
    with app.app_context():
        yield


def test_a_viewer_reads_everything_and_changes_nothing(app, client):
    app.config['ENABLE_APPROVED_DELETE'] = True
    add_account('nurse.viewer', 'viewer')
    add_device()
    headers = sign_in(client, 'nurse.viewer')

    for page in ('/overview', '/devices', '/recovery', '/recovery/purges', '/shares', '/audit'):
        assert client.get('/api/console' + page).status_code == 200, page

    blocked = [
        ('post', '/api/console/recovery/purges',
         {'device': 'HOSP-FILE01', 'path': 'a/b.doc', 'reason': 'incident'}),
        ('post', '/api/console/settings', {'approval_minutes': 30}),
        ('post', '/api/console/shares', {'path': '\\\\srv\\share'}),
        ('delete', '/api/console/shares/1', None),
        ('post', '/api/console/uploads/1/approve', None),
        ('post', '/api/console/devices/1/ring', {'ring': 'pilot'}),
    ]
    for method, path, payload in blocked:
        call = getattr(client, method)
        result = call(path, json=payload, headers=headers) if payload is not None else call(path, headers=headers)
        assert result.status_code == 403, f'{method} {path} returned {result.status_code}'
    assert db.q('SELECT COUNT(*) AS c FROM recovery_purges', one=True)['c'] == 0


def test_the_server_rendered_pages_are_read_only_for_a_viewer(app, client):
    add_account('nurse.viewer', 'viewer')
    sign_in(client, 'nurse.viewer')
    assert client.get('/settings').status_code == 200
    token = client.get('/api/console/session').json['csrf']
    denied = client.post('/settings/save', data={'approval_minutes': '30', 'csrf': token})
    assert denied.status_code == 403, denied.status_code


def test_an_approver_acts_but_cannot_manage_accounts(app, client):
    app.config['ENABLE_APPROVED_DELETE'] = True
    add_account('it.approver', 'approver')
    add_device()
    headers = sign_in(client, 'it.approver')

    created = client.post(
        '/api/console/recovery/purges',
        json={'device': 'HOSP-FILE01', 'path': 'dept/wrong.doc', 'reason': 'wrong file uploaded'},
        headers=headers,
    )
    assert created.status_code == 201, created.json
    assert client.post('/api/console/settings', json={'approval_minutes': 45}, headers=headers).status_code == 200
    assert client.get('/api/console/users').status_code == 403
    assert client.post('/api/console/users', json={'username': 'x', 'role': 'admin'}, headers=headers).status_code == 403


def test_an_admin_creates_an_account_and_the_generated_password_works(app, client):
    headers = sign_in(client)
    created = client.post(
        '/api/console/users', json={'username': 'it.second', 'role': 'approver'}, headers=headers
    )
    assert created.status_code == 201, created.json
    password = created.json['password']
    assert len(password) >= 12

    listed = client.get('/api/console/users', headers=headers).json
    entry = next(row for row in listed['items'] if row['username'] == 'it.second')
    assert entry['role'] == 'approver' and entry['active'] is True
    assert 'password' not in entry, 'a stored password must never be returned'

    client.post('/api/console/logout', json={}, headers=headers)
    sign_in(client, 'it.second', password)
    assert client.get('/api/console/session').json['role'] == 'approver'


def test_a_role_change_applies_to_the_next_request(app, client):
    add_account('it.promote', 'viewer')
    viewer_headers = sign_in(client, 'it.promote')
    assert client.post('/api/console/settings', json={'approval_minutes': 30}, headers=viewer_headers).status_code == 403

    client.post('/api/console/logout', json={}, headers=viewer_headers)
    admin_headers = sign_in(client)
    promoted = client.post(
        '/api/console/users/it.promote/role', json={'role': 'approver'}, headers=admin_headers
    )
    assert promoted.status_code == 200, promoted.json
    client.post('/api/console/logout', json={}, headers=admin_headers)

    approver_headers = sign_in(client, 'it.promote')
    assert client.post('/api/console/settings', json={'approval_minutes': 30}, headers=approver_headers).status_code == 200


def test_a_disabled_account_cannot_sign_in(app, client):
    add_account('it.leaver', 'approver')
    headers = sign_in(client, 'it.leaver')
    client.post('/api/console/logout', json={}, headers=headers)

    admin_headers = sign_in(client)
    assert client.post(
        '/api/console/users/it.leaver/active', json={'active': False}, headers=admin_headers
    ).status_code == 200
    client.post('/api/console/logout', json={}, headers=admin_headers)

    session = client.get('/api/console/session').json
    denied = client.post(
        '/api/console/login',
        json={'username': 'it.leaver', 'password': PASSWORD},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert denied.status_code == 403


def test_a_live_session_ends_when_the_account_is_disabled(app, client):
    add_account('it.leaver', 'viewer')
    sign_in(client, 'it.leaver')
    assert client.get('/api/console/overview').status_code == 200
    db.q("UPDATE admins SET active=0 WHERE username='it.leaver'")
    assert client.get('/api/console/overview').status_code == 401


def test_the_last_admin_cannot_be_demoted_or_disabled(app, client):
    headers = sign_in(client)
    assert client.post('/api/console/users/admin/role', json={'role': 'viewer'}, headers=headers).status_code == 409
    assert client.post('/api/console/users/admin/active', json={'active': False}, headers=headers).status_code == 409

    created = client.post('/api/console/users', json={'username': 'it.admin2', 'role': 'admin'}, headers=headers)
    assert created.status_code == 201
    promoted = client.post('/api/console/users/admin/role', json={'role': 'approver'}, headers=headers)
    assert promoted.status_code == 200, promoted.json


def test_account_changes_are_audited_with_the_actor(app, client):
    headers = sign_in(client)
    client.post('/api/console/users', json={'username': 'it.audited', 'role': 'viewer'}, headers=headers)
    rows = db.q("SELECT actor,action,target,outcome FROM audit WHERE action LIKE 'user.%' ORDER BY id")
    assert rows, 'creating an account must be audited'
    assert rows[-1]['actor'] == 'admin'
    assert rows[-1]['action'] == 'user.create'
    assert rows[-1]['target'] == 'it.audited'
    assert rows[-1]['outcome'] == 'viewer'
