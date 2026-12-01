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


def test_a_reporting_file_server_says_the_first_review_has_not_arrived(app, client):
    headers = sign_in(client)
    add_target(client, headers, r'\\FILE03\e$', 'FILE03')
    add_device('FILE03')
    # A folder the console assigned to an enrolled device is not waiting for the agent to agree:
    # it is waiting for the first review to come back, and the wording has to say only that.
    assert 'first review of this folder has not arrived' in reason_for(client, headers, r'\\FILE03\e$')


def test_a_target_with_a_probe_has_no_reason(app, client):
    headers = sign_in(client)
    add_target(client, headers, r'\\FILE04\e$', 'FILE04')
    add_device('FILE04')
    db.q('INSERT INTO probes (ts,folder,result) VALUES (?,?,?)', (audit.now(), r'\\FILE04\e$', 'review_required'))
    assert reason_for(client, headers, r'\\FILE04\e$') == ''


def test_a_local_folder_on_an_enrolled_device_is_a_target_of_its_own(app, client):
    headers = sign_in(client)
    add_device('WORKSTN07')
    response = client.post(
        '/api/console/shares',
        headers=headers,
        json={'path': r'C:\Records', 'target_os': 'windows', 'target_host': 'WORKSTN07'},
    )
    assert response.status_code == 201, response.json
    row = next(
        item
        for item in client.get('/api/console/shares', headers=headers).json['items']
        if item['path'] == r'C:\Records'
    )
    assert row['target_host'] == 'WORKSTN07', 'A local folder has to name the device that holds it.'
    # Its status must use that device too; `C:` is a drive letter, never a hostname.
    assert row['awaiting_code'] == 'first_review_pending'
    assert 'No agent is enrolled' not in row['awaiting_reason']
    # And that device is told to scan it.
    from app.shares import configured_paths
    assert r'C:\Records' in configured_paths('WORKSTN07')


def test_a_local_folder_without_its_device_is_refused_in_plain_arabic(app, client):
    headers = sign_in(client)
    response = client.post(
        '/api/console/shares',
        headers=headers,
        json={'path': r'D:\Shares', 'target_os': 'windows'},
    )
    assert response.status_code == 400
    assert 'اختر الجهاز' in response.json['error']


def test_a_local_folder_on_an_unenrolled_device_is_refused_and_names_it(app, client):
    headers = sign_in(client)
    response = client.post(
        '/api/console/shares',
        headers=headers,
        json={'path': r'D:\Shares', 'target_os': 'windows', 'target_host': 'GHOST01'},
    )
    assert response.status_code == 400
    assert 'GHOST01' in response.json['error'] and 'غير مسجل' in response.json['error']


def test_a_path_that_is_neither_a_share_nor_a_folder_says_what_to_type(app, client):
    headers = sign_in(client)
    response = client.post(
        '/api/console/shares',
        headers=headers,
        json={'path': 'c:', 'target_os': 'windows', 'target_host': 'WORKSTN07'},
    )
    assert response.status_code == 400
    assert 'C:\\Records' in response.json['error']
