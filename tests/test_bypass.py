"""Bypass attempts: what a user without rights can and cannot do, and how a stopped worker is noticed.

These tests prove the console side. Local Windows permissions, service control and file ACLs are
the operating system's job and are listed in the README's limits section instead.
"""

import pytest
from app import audit, db
from werkzeug.security import generate_password_hash

PASSWORD = 'TestPassword123!'
NEW_PASSWORD = 'a different passphrase 7'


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


def add_device(hostname='HOSP-FILE01'):
    db.q(
        'INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)',
        (hostname, 'x' * 64, audit.now(), audit.now()),
    )
    return db.q('SELECT id FROM devices WHERE hostname=?', (hostname,), one=True)['id']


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


def test_a_bad_connectivity_result_is_a_client_error_not_a_500(app, client):
    """F-08: a wrong probe result raised a bare ValueError and the console answered 500."""
    headers = enroll(client)
    def post(payload):
        return client.post('/api/agent/probe-result', headers=headers, json=payload)

    assert post({}).status_code == 400
    assert post({'probe_id': 0}).status_code == 400
    assert post({'probe_id': 9999, 'status': 'ok'}).status_code == 404
    with app.app_context():
        db.q(
            "INSERT INTO offsite_probes (kind,destination,target,device_id,status,output,requested_at) "
            "VALUES (?,?,?,?,?,?,?)",
            ('ping', r'\\nas01\fileguard', 'nas01', 4242, 'pending', '', audit.now()),
        )
        foreign = db.q("SELECT id FROM offsite_probes ORDER BY id DESC", one=True)['id']
    assert post({'probe_id': foreign, 'status': 'ok'}).status_code == 409
    assert post({'probe_id': foreign, 'status': 'maybe'}).status_code == 400


def test_the_network_endpoints_are_rate_limited(app, client):
    """F-12: login, enrollment and the Sophos ingest had no per-address limit."""
    app.config['RATE_LIMIT_LOGIN'] = 3
    app.config['RATE_LIMIT_ENROLL'] = 2
    app.config['RATE_LIMIT_SOPHOS'] = 2
    app.extensions.pop('ratelimit', None)
    # Login: the fourth attempt from the same address is refused before it reaches the database.
    client.get('/login')
    with client.session_transaction() as session:
        csrf = session['csrf']
    for _ in range(3):
        client.post('/login', data={'username': 'admin', 'password': 'wrong', 'csrf': csrf})
    limited = client.post('/login', data={'username': 'admin', 'password': 'wrong', 'csrf': csrf})
    assert limited.status_code == 429
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM audit WHERE outcome='rate_limited'", one=True)['c'] >= 1
    # Enrollment: two attempts, then 429.
    app.extensions.pop('ratelimit', None)
    for _ in range(2):
        client.post('/api/agent/enroll', json={'hostname': 'H1', 'token': 'wrong'})
    assert client.post('/api/agent/enroll', json={'hostname': 'H1', 'token': 'wrong'}).status_code == 429
    # Sophos ingest: two events, then 429.
    app.extensions.pop('ratelimit', None)
    body = {'events': [{'host': 'H', 'threat': 'x', 'when': '2026-11-30T02:00:00Z'}]}
    for _ in range(2):
        client.post('/api/sophos/events', json=body, headers={'X-Sophos-Token': 'nope'})
    assert client.post('/api/sophos/events', json=body,
                       headers={'X-Sophos-Token': 'nope'}).status_code == 429


MUTATIONS = [
    ('post', '/api/console/recovery/purges',
     {'device': 'HOSP-FILE01', 'path': 'shared/report.docx', 'reason': 'duplicate'}),
    ('post', '/api/console/recovery/purges/grant_abcdef123/revoke', None),
    ('post', '/api/console/settings', {'approval_minutes': 30}),
    ('post', '/api/console/shares', {'path': '\\\\srv\\share'}),
    ('delete', '/api/console/shares/1', None),
    ('post', '/api/console/uploads/1/approve', None),
    ('post', '/api/console/devices/1/ring', {'ring': 'pilot'}),
    ('post', '/api/console/devices/1/commands', {'command': 'gpupdate'}),
    ('post', '/api/console/requests', {'requester': 'nurse', 'action': 'copy', 'path': 'x', 'reason': 'y'}),
    ('post', '/api/console/requests/1/approve', None),
    ('post', '/api/console/worker-settings',
     {'include_extensions': [], 'exclude_extensions': ['.mp4']}),
    ('post', '/api/console/users', {'username': 'sneaky.admin', 'role': 'admin'}),
    ('post', '/api/console/users/admin/role', {'role': 'viewer'}),
    ('post', '/api/console/users/admin/active', {'active': False}),
]


def test_a_viewer_is_refused_every_privileged_action_and_each_refusal_is_audited(app, client):
    app.config['ENABLE_APPROVED_DELETE'] = True
    add_device()
    with app.app_context():
        add_account('nurse.viewer', 'viewer')
    headers = sign_in(client, 'nurse.viewer')

    for method, path, payload in MUTATIONS:
        response = getattr(client, method)(path, json=payload, headers=headers)
        assert response.status_code == 403, (method, path, response.status_code)

    with app.app_context():
        denials = db.q("SELECT target,outcome FROM audit WHERE action='console.denied'")
    targets = {row['target'] for row in denials}
    assert 'POST /api/console/worker-settings' in targets
    assert 'POST /api/console/users' in targets
    assert all(row['outcome'].startswith('needs ') for row in denials)
    assert len(denials) >= len(MUTATIONS)
    with app.app_context():
        assert audit.verify()[0] is True  # the chain still verifies after the denials


def test_a_viewer_may_still_change_their_own_password(app, client):
    with app.app_context():
        add_account('nurse.viewer', 'viewer')
    headers = sign_in(client, 'nurse.viewer')
    changed = client.post(
        '/api/console/password',
        json={'current_password': PASSWORD, 'new_password': NEW_PASSWORD},
        headers=headers,
    )
    assert changed.status_code == 200


def test_the_server_rendered_pages_refuse_a_viewer_and_audit_it(app, client):
    add_device()
    with app.app_context():
        add_account('nurse.viewer', 'viewer')
    assert client.get('/login').status_code == 200
    with client.session_transaction() as session:
        token = session['csrf']
    signin = client.post(
        '/login', data={'username': 'nurse.viewer', 'password': PASSWORD, 'csrf': token}
    )
    assert signin.status_code == 302
    with client.session_transaction() as session:
        token = session['csrf']
    assert client.post('/settings/save', data={'csrf': token, 'approval_minutes': '30'}).status_code == 403
    with app.app_context():
        row = db.q("SELECT actor,action,outcome FROM audit WHERE action='console.denied'", one=True)
    assert row['actor'] == 'nurse.viewer' and row['outcome'] == 'needs approver'


def test_an_agent_key_cannot_reach_console_data_or_change_settings(app, client):
    headers = enroll(client)
    for path in ('/api/console/overview', '/api/console/worker-settings', '/api/console/users'):
        assert client.get(path, headers=headers).status_code == 401, path
    # A write is refused earlier still: no session, so no CSRF token to match.
    assert client.post(
        '/api/console/worker-settings',
        headers=headers,
        json={'include_extensions': [], 'exclude_extensions': []},
    ).status_code in (400, 401)
    assert client.get(
        '/api/console/overview', headers={'X-Device': 'GHOST', 'X-Api-Key': 'not-a-real-key'}
    ).status_code == 401


def test_a_removed_device_cannot_report_any_more(app, client):
    headers = enroll(client)
    assert client.post(
        '/api/agent/heartbeat', headers=headers, json={'monitoring_status': 'healthy'}
    ).status_code == 200
    with app.app_context():
        db.q('DELETE FROM devices WHERE hostname=?', ('RECOVERY-LAB01',))
    assert client.post(
        '/api/agent/heartbeat', headers=headers, json={'monitoring_status': 'healthy'}
    ).status_code == 401


def test_a_stopped_worker_is_marked_offline_at_the_configured_threshold(app, client):
    sign_in(client)
    headers = enroll(client)
    assert client.post(
        '/api/agent/heartbeat', headers=headers, json={'monitoring_status': 'healthy'}
    ).status_code == 200
    assert client.get('/api/console/devices').json['items'][0]['online'] is True

    with app.app_context():
        # 10 s of silence is inside the 30-second default threshold: still online.
        db.q('UPDATE devices SET last_seen=? WHERE hostname=?',
             (audit.since(10), 'RECOVERY-LAB01'))
    assert client.get('/api/console/devices').json['items'][0]['online'] is True

    with app.app_context():
        # Past the threshold with no heartbeat: the console shows it offline.
        db.q('UPDATE devices SET last_seen=? WHERE hostname=?',
             (audit.since(120), 'RECOVERY-LAB01'))
    assert client.get('/api/console/devices').json['items'][0]['online'] is False


def test_the_recovery_agent_list_uses_the_same_offline_window(app, client):
    sign_in(client)
    headers = enroll(client)
    client.post('/api/agent/heartbeat', headers=headers, json={'monitoring_status': 'healthy'})
    with app.app_context():
        db.q(
            "INSERT INTO recovery_agents (device_id,host_name,mode,protected_root,monitoring_status,message,reported_at) "
            "SELECT id,hostname,'recovery','C:\\Share','healthy','',? FROM devices WHERE hostname=?",
            (audit.now(), 'RECOVERY-LAB01'),
        )
    assert client.get('/api/console/recovery').json['agents'][0]['online'] is True
    with app.app_context():
        db.q('UPDATE recovery_agents SET reported_at=? WHERE host_name=?',
             (audit.since(300), 'RECOVERY-LAB01'))
    assert client.get('/api/console/recovery').json['agents'][0]['online'] is False
