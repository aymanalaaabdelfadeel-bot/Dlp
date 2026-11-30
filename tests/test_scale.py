"""Volume checks for the hospital console: 600 agents and a year of events.

Correctness lives in the other suites. These tests only guard cost, so each one measures an
operation and fails if it grows past a ceiling that a slow CI runner still clears easily.
"""

import time

import pytest
from app import audit, db

pytestmark = pytest.mark.scale

DEVICES = 600
RECOVERY_EVENTS = 200_000
AUDIT_ROWS = 100_000


@pytest.fixture(autouse=True)
def application_context(app):
    """Direct database reads in this module run inside the app context, like the console does."""
    # This module measures cost with hundreds of agents enrolling from one address; the per-address
    # limiter is proved in test_bypass and would stop the volume here.
    app.config['RATE_LIMIT_ENROLL'] = 0
    app.config['RATE_LIMIT_LOGIN'] = 0
    with app.app_context():
        yield


def timed(operation):
    start = time.perf_counter()
    result = operation()
    return result, time.perf_counter() - start


def test_six_hundred_agents_enroll_and_heartbeat_without_slowdown(app, client):
    """A heartbeat must stay cheap: it is the only channel an agent has to the console."""
    keys = []
    for index in range(DEVICES):
        response = client.post(
            '/api/agent/enroll',
            json={'hostname': f'HOSP-PC{index:03d}', 'token': 'test-enrollment-token', 'ring': 'pilot'},
        )
        assert response.status_code == 200, response.get_json()
        keys.append(response.get_json()['key'])

    def heartbeat_all():
        for index, key in enumerate(keys):
            response = client.post(
                '/api/agent/heartbeat',
                json={'os_family': 'windows', 'agent_version': '0.1.0'},
                headers={'X-Device': f'HOSP-PC{index:03d}', 'X-Api-Key': key},
            )
            assert response.status_code == 200, response.get_json()

    _, seconds = timed(heartbeat_all)
    per_agent = seconds / DEVICES
    print(f'\n600 heartbeats: {seconds:.2f} s ({per_agent * 1000:.2f} ms each)')
    assert per_agent < 0.05, f'a heartbeat must stay under 50 ms at this size; measured {per_agent * 1000:.2f} ms'

    # Approved deletes are read on every heartbeat, so their lookup must not depend on how many exist.
    app.config['ENABLE_APPROVED_DELETE'] = True
    device_ids = [row['id'] for row in db.q('SELECT id FROM devices ORDER BY id LIMIT 20')]
    for index, device_id in enumerate(device_ids):
        db.q(
            "INSERT INTO recovery_purges (grant_key,ts,device_id,relative_path,reason,actor,expires_at,state) "
            "VALUES (?,?,?,?,?,?,?,'approved')",
            (f'grant{index:016d}', audit.now(), device_id, f'dept/file{index}.doc', 'incident', 'admin', '2030-01-01T00:00:00Z'),
        )
    _, seconds = timed(heartbeat_all)
    print(f'600 heartbeats with 20 active grants: {seconds:.2f} s')
    assert seconds / DEVICES < 0.05, 'active grants must not make a heartbeat expensive'


def test_console_reads_stay_bounded_with_two_hundred_thousand_recovery_events(app, client):
    """The recovery page, the purge list and the audit page each run a whole-table read."""
    db.q(
        "INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
        ('HOSP-FILE01', 'x' * 64, audit.now(), audit.now()),
    )
    device_id = db.q('SELECT id FROM devices WHERE hostname=?', ('HOSP-FILE01',), one=True)['id']

    def bulk_events():
        with db.transaction():
            for index in range(RECOVERY_EVENTS):
                db.q(
                    "INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,version_id,sha256,bytes,message) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (f'key{index}', audit.now(), device_id, 'version_captured',
                     f'dept{index % 50}/file{index}.doc', 'v' * 16, 'a' * 64, 2048, 'stored'),
                )

    _, insert_seconds = timed(bulk_events)
    print(f'\n200,000 recovery events inserted in {insert_seconds:.1f} s')

    from app.recovery import overview, purge_listing

    def recovery_page():
        with app.test_request_context('/api/console/recovery'):
            overview()

    _, seconds = timed(recovery_page)
    print(f'recovery page with 200,000 events: {seconds * 1000:.0f} ms')
    assert seconds < 5, f'the recovery page must answer inside 5 s; took {seconds:.2f} s'

    def purge_page():
        with app.test_request_context('/api/console/recovery/purges'):
            purge_listing()

    _, seconds = timed(purge_page)
    assert seconds < 2, f'the purge list must answer inside 2 s; took {seconds:.2f} s'


def test_audit_verification_stays_usable_at_a_hundred_thousand_entries(app):
    """Every audit page load re-hashes the whole chain, so its cost has to stay visible."""
    previous = audit.GENESIS
    with db.transaction():
        for index in range(AUDIT_ROWS):
            entry = {'ts': audit.now(), 'actor': 'admin', 'action': 'scale', 'target': f't{index}', 'outcome': 'success'}
            digest = audit._digest(previous, entry)
            db.q(
                'INSERT INTO audit (ts,actor,action,target,outcome,prev_hash,hash) VALUES (?,?,?,?,?,?,?)',
                (entry['ts'], entry['actor'], entry['action'], entry['target'], entry['outcome'], previous, digest),
            )
            previous = digest

    (ok, broken), seconds = timed(audit.verify)
    print(f'\naudit.verify() over 100,000 entries: {seconds * 1000:.0f} ms')
    assert ok and broken is None, 'the chain written by this test must verify'
    assert seconds < 10, f'verification must finish inside 10 s at 100k entries; took {seconds:.2f} s'
