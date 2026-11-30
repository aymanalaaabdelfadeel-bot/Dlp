"""A target with no ACL review must say why, not just "Awaiting agent"."""

import pytest
from app import audit, db

PASSWORD = 'TestPassword123!'


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def sign_in(client):
    session = client.get('/api/console/session').json
    result = client.post(
        '/api/console/login',
        json={'username': 'admin', 'password': PASSWORD},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert result.status_code == 200, result.json
    return {'X-CSRF-Token': result.json['csrf']}


def add_target(client, headers, path, host):
    response = client.post(
        '/api/console/shares',
        headers=headers,
        json={'path': path, 'target_os': 'windows', 'target_host': host},
    )
    assert response.status_code == 201, response.json


def add_device(hostname, minutes_ago=0, message='Windows inventory and configured SMB audit scope.'):
    seen = audit.since(minutes_ago * 60) if minutes_ago else audit.now()
    db.q(
        'INSERT INTO devices (hostname,api_key_hash,created_at,last_seen,monitoring_message) VALUES (?,?,?,?,?)',
        (hostname, 'x' * 64, audit.now(), seen, message),
    )


def reason_for(client, headers, path):
    rows = client.get('/api/console/shares', headers=headers).json['items']
    return next(row for row in rows if row['path'] == path)['awaiting_reason']


def test_no_agent_with_that_hostname_says_so(app, client):
    headers = sign_in(client)
    add_target(client, headers, r'\\NOSUCHHOST\e$', 'NOSUCHHOST')
    assert 'No agent is enrolled' in reason_for(client, headers, r'\\NOSUCHHOST\e$')


def test_a_silent_agent_says_it_is_not_reporting(app, client):
    headers = sign_in(client)
    add_target(client, headers, r'\\FILE01\e$', 'FILE01')
    add_device('FILE01', minutes_ago=30)
    assert 'not reporting' in reason_for(client, headers, r'\\FILE01\e$')


def test_a_workstation_agent_names_the_role(app, client):
    headers = sign_in(client)
    add_target(client, headers, r'\\FILE02\e$', 'FILE02')
    add_device('FILE02', message='Windows inventory and system health; no file restrictions are applied by monitoring.')
    assert 'workstation agent' in reason_for(client, headers, r'\\FILE02\e$')


def test_a_reporting_file_server_says_the_review_is_due_within_the_hour(app, client):
    headers = sign_in(client)
    add_target(client, headers, r'\\FILE03\e$', 'FILE03')
    add_device('FILE03')
    assert 'first ACL review' in reason_for(client, headers, r'\\FILE03\e$')


def test_a_target_with_a_probe_has_no_reason(app, client):
    headers = sign_in(client)
    add_target(client, headers, r'\\FILE04\e$', 'FILE04')
    add_device('FILE04')
    db.q('INSERT INTO probes (ts,folder,result) VALUES (?,?,?)', (audit.now(), r'\\FILE04\e$', 'review_required'))
    assert reason_for(client, headers, r'\\FILE04\e$') == ''
