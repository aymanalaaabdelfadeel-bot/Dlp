"""Console-owned worker settings: a default allowlist, editable from the UI, delivered by heartbeat."""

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


def add_account(username, role):
    db.q(
        'INSERT INTO admins (username,password_hash,created_at,role,active) VALUES (?,?,?,?,1)',
        (username, generate_password_hash(PASSWORD), audit.now(), role),
    )


def enroll(client, host='RECOVERY-LAB01'):
    response = client.post(
        '/api/agent/enroll', json={'hostname': host, 'token': 'test-enrollment-token'}
    )
    assert response.status_code == 200, response.json
    return {'X-Device': host, 'X-Api-Key': response.json['key']}


@pytest.fixture(autouse=True)
def application_context(app):
    with app.app_context():
        yield


def test_the_console_ships_an_exclude_list_that_covers_everything_but_video(app, client):
    headers = sign_in(client)
    page = client.get('/api/console/worker-settings').json
    settings = page['settings']
    assert settings['configured'] is True
    # Everything is protected by default; video is the only type skipped, for storage.
    assert settings['include_extensions'] == []
    for video in ('.mp4', '.mkv', '.mov', '.avi', '.wmv', '.webm'):
        assert video in settings['exclude_extensions'], video
    assert page['can_edit'] is True
    assert settings['default_include'] == settings['include_extensions']
    assert settings['default_exclude'] == settings['exclude_extensions']
    assert page['agents'] == []
    assert headers  # the session is a real one


def test_saving_the_allowlist_bumps_the_version_and_reaches_the_agent(app, client):
    headers = sign_in(client)
    before = client.get('/api/console/worker-settings').json['settings']['version']
    saved = client.post(
        '/api/console/worker-settings',
        json={'include_extensions': ['DOCX', '.pdf', 'xlsx'], 'exclude_extensions': ['.MP4', '.iso']},
        headers=headers,
    )
    assert saved.status_code == 200, saved.json
    assert saved.json['settings']['include_extensions'] == ['.docx', '.pdf', '.xlsx']
    assert saved.json['settings']['exclude_extensions'] == ['.iso', '.mp4']
    assert saved.json['settings']['version'] == before + 1

    agent_headers = enroll(client)
    heartbeat = client.post(
        '/api/agent/heartbeat',
        headers=agent_headers,
        json={'monitoring_status': 'healthy', 'config_version': saved.json['settings']['version']},
    )
    assert heartbeat.status_code == 200, heartbeat.json
    # The retention policy rides beside the allowlist, in the same settings object.
    delivered = heartbeat.json['settings']
    assert delivered.pop('retention') == {'mode': 'forever', 'days': 0}
    assert delivered == {
        'version': saved.json['settings']['version'],
        'include_extensions': ['.docx', '.pdf', '.xlsx'],
        'exclude_extensions': ['.iso', '.mp4'],
    }

    page = client.get('/api/console/worker-settings').json
    assert page['agents'][0]['device'] == 'RECOVERY-LAB01'
    assert page['agents'][0]['applied'] is True
    assert page['agents'][0]['config_version'] == saved.json['settings']['version']

    with app.app_context():
        row = db.q(
            "SELECT actor,target,outcome FROM audit WHERE action='worker.settings.save'", one=True
        )
    assert row['actor'] == 'admin' and row['target'] == 'includeExtensions'
    assert '.docx' in row['outcome'] and '.mp4' in row['outcome']


def test_an_agent_on_the_previous_version_is_not_marked_applied(app, client):
    headers = sign_in(client)
    client.post(
        '/api/console/worker-settings',
        json={'include_extensions': ['.pdf'], 'exclude_extensions': ['.mp4']},
        headers=headers,
    )
    agent_headers = enroll(client)
    client.post(
        '/api/agent/heartbeat', headers=agent_headers,
        json={'monitoring_status': 'healthy', 'config_version': 1},
    )
    saved = client.post(
        '/api/console/worker-settings',
        json={'include_extensions': ['.pdf', '.docx'], 'exclude_extensions': ['.mp4']},
        headers=headers,
    )
    assert saved.json['settings']['version'] == 3
    page = client.get('/api/console/worker-settings').json
    assert page['agents'][0]['applied'] is False
    assert page['agents'][0]['config_version'] == 1


def test_invalid_entries_are_refused_before_anything_is_stored(app, client):
    headers = sign_in(client)
    before = client.get('/api/console/worker-settings').json['settings']
    for bad in (['*'], ['../etc'], ['.docx/../x'], 'docx', ['x' * 40], ['.a/b']):
        response = client.post(
            '/api/console/worker-settings',
            json={'include_extensions': bad, 'exclude_extensions': []},
            headers=headers,
        )
        assert response.status_code == 400, bad
    after = client.get('/api/console/worker-settings').json['settings']
    assert after['include_extensions'] == before['include_extensions']
    assert after['version'] == before['version']


def test_a_viewer_reads_the_page_and_cannot_save(app, client):
    with app.app_context():
        add_account('it.viewer', 'viewer')
    headers = sign_in(client, 'it.viewer')
    page = client.get('/api/console/worker-settings')
    assert page.status_code == 200 and page.json['can_edit'] is False
    assert client.post(
        '/api/console/worker-settings',
        json={'include_extensions': ['.pdf'], 'exclude_extensions': []}, headers=headers
    ).status_code == 403


def test_a_malformed_agent_version_is_rejected(app, client):
    agent_headers = enroll(client)
    for bad in ('two', -1, 1.5, True):
        response = client.post(
            '/api/agent/heartbeat', headers=agent_headers,
            json={'monitoring_status': 'healthy', 'config_version': bad},
        )
        assert response.status_code == 400, bad


def test_a_type_cannot_be_both_protected_and_skipped(app, client):
    headers = sign_in(client)
    response = client.post(
        '/api/console/worker-settings',
        json={'include_extensions': ['.pdf'], 'exclude_extensions': ['.pdf']},
        headers=headers,
    )
    assert response.status_code == 400
    assert 'both' in response.json['error']
