"""Per-user usage: ingest, ranking, retention of old scans, and the weekly numbers."""

import pytest
from app import audit, db, usage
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


def add_device(hostname='HOSP-FILE01'):
    db.q(
        'INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)',
        (hostname, 'x' * 64, audit.now(), audit.now()),
    )
    return db.q('SELECT id FROM devices WHERE hostname=?', (hostname,), one=True)['id']


SCAN = {
    'scan': {
        'root': '\\\\HOSP-FILE01\\Shares',
        'startedAt': '2026-11-29T22:00:00Z',
        'finishedAt': '2026-11-29T22:14:00Z',
        'errors': '',
    },
    'owners': [
        {'owner': 'NILEHOPE\\ahmed', 'files': 1200, 'bytes': 5_000_000_000},
        {'owner': 'NILEHOPE\\mona', 'files': 300, 'bytes': 900_000_000},
        {'owner': 'NILEHOPE\\svc-veeam', 'files': 90_000, 'bytes': 400_000_000_000},
    ],
}


@pytest.fixture(autouse=True)
def application_context(app):
    with app.app_context():
        yield


def store(device_id, payload=None):
    device = {'id': device_id, 'hostname': 'HOSP-FILE01'}
    response = usage.ingest(device, payload or SCAN)
    assert response[1] in (200, 201) if isinstance(response, tuple) else True
    return response


def test_a_scan_is_stored_as_totals_and_ranked_by_size(app):
    device = add_device()
    store(device)
    scan = usage.latest()[0]
    assert scan['owner_count'] == 3
    assert scan['file_count'] == 91_500 and scan['byte_count'] == 405_900_000_000
    assert db.q('SELECT COUNT(*) AS c FROM usage_owners', one=True)['c'] == 3
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='usage.scan'", one=True)['c'] == 1

    summary = usage.summary()
    assert [row['owner'] for row in summary['top']] == [
        'NILEHOPE\\svc-veeam', 'NILEHOPE\\ahmed', 'NILEHOPE\\mona',
    ]
    assert summary['owners'] == 3
    assert usage.summary(top=1)['top'][0]['owner'] == 'NILEHOPE\\svc-veeam'


def test_the_newest_scan_per_machine_wins_and_old_ones_are_pruned(app):
    device = add_device()
    for index in range(25):
        store(device, {
            'scan': {**SCAN['scan'], 'finishedAt': f'2026-11-29T23:{index:02d}:00Z'},
            'owners': [{'owner': f'NILEHOPE\\user{index}', 'files': 1, 'bytes': index}],
        })
    assert db.q('SELECT COUNT(*) AS c FROM usage_scans', one=True)['c'] == usage.MAX_SCANS_KEPT
    assert db.q('SELECT COUNT(*) AS c FROM usage_owners', one=True)['c'] == usage.MAX_SCANS_KEPT
    assert usage.summary()['top'][0]['owner'] == 'NILEHOPE\\user24'


def test_bad_payloads_are_refused_and_store_nothing(app):
    device = add_device()
    cases = [
        {'owners': []},
        {'scan': {'root': ''}, 'owners': []},
        {'scan': {'root': 'x', 'startedAt': 'now'}, 'owners': []},
        {'scan': SCAN['scan'], 'owners': [{'owner': 'a', 'files': -1}]},
        {'scan': SCAN['scan'], 'owners': [{'owner': 'a', 'files': 'many'}]},
        {'scan': SCAN['scan'], 'owners': 'not a list'},
    ]
    for payload in cases:
        response = usage.ingest({'id': device, 'hostname': 'HOSP-FILE01'}, payload)
        assert isinstance(response, tuple) and response[1] == 400, payload
    assert db.q('SELECT COUNT(*) AS c FROM usage_scans', one=True)['c'] == 0


def test_a_device_key_can_post_a_scan_and_the_console_ranks_it(app, client):
    import hashlib

    device = add_device()
    key = 'k' * 64
    db.q(
        'UPDATE devices SET api_key_hash=? WHERE id=?',
        (hashlib.sha256(key.encode()).hexdigest(), device),
    )
    response = client.post(
        '/api/agent/usage', json=SCAN, headers={'X-Device': 'HOSP-FILE01', 'X-Api-Key': key}
    )
    assert response.status_code == 200, response.json
    assert response.json['stored'] == 3

    headers = sign_in(client)
    page = client.get('/api/console/usage', headers=headers)
    assert page.status_code == 200
    assert page.json['summary']['top'][0]['owner'] == 'NILEHOPE\\svc-veeam'


def test_a_viewer_cannot_see_the_usage_page(app, client):
    add_account('viewer1', 'viewer')
    headers = sign_in(client, 'viewer1')
    assert client.get('/api/console/usage', headers=headers).status_code == 403
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='console.denied'", one=True)['c'] == 1


def test_delete_attempts_rank_the_busiest_accounts(app):
    device = add_device()
    for index in range(5):
        db.q(
            'INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)',
            (audit.now(), 'NILEHOPE\\ahmed', 'HOSP-FILE01', 'Delete right used',
             f'\\\\HOSP-FILE01\\Shares\\f{index}.pdf', 'allowed'),
        )
    db.q(
        'INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)',
        (audit.now(), 'NILEHOPE\\mona', 'HOSP-FILE01', 'File deleted',
         '\\\\HOSP-FILE01\\Shares\\one.pdf', 'observed'),
    )
    ranked = usage.delete_attempts(audit.since(3600), '9999-12-31T00:00:00Z')
    assert ranked[0]['owner'] == 'NILEHOPE\\ahmed' and ranked[0]['files'] == 5
    assert ranked[1]['owner'] == 'NILEHOPE\\mona' and ranked[1]['files'] == 1
    assert ranked[0]['device'] == 'HOSP-FILE01'
