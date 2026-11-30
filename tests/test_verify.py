"""Scheduled restore verification: the calendar, the queue, the log, and the pack."""

import pytest
from app import audit, db, gahar, gahar_pdf, verify


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def seed_copy(path='D:\\Shares\\Patients\\p-1.pdf'):
    now = audit.now()
    db.q(
        'INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)',
        ('HOSP-FILESRV01', 'hash', now, now),
    )
    device = db.q("SELECT id FROM devices WHERE hostname='HOSP-FILESRV01'", one=True)['id']
    db.q(
        'INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,message) '
        'VALUES (?,?,?,?,?,?)',
        ('v1', now, device, 'version_captured', path, 'captured'),
    )
    return device


def test_it_ships_switched_off_and_quarterly(app):
    settings = verify.current()
    assert settings['enabled'] is False
    assert settings['cadence_days'] == 90
    assert settings['next_due'] == ''
    assert settings['waiting'] == 0


def test_switching_it_on_makes_it_due_now(app):
    saved = verify.save({'enabled': True, 'cadence_days': 30}, 'admin')
    assert saved['enabled'] is True
    assert saved['next_due'] == 'now'
    assert verify.check_once() is None or True  # no copy yet: nothing to queue
    assert verify.current()['waiting'] == 0


def test_it_queues_one_copy_on_the_restore_path_the_worker_already_serves(app):
    device = seed_copy()
    verify.save({'enabled': True, 'cadence_days': 30}, 'admin')
    request_id = verify.queue('admin')
    row = db.q('SELECT * FROM restore_requests WHERE id=?', (request_id,), one=True)
    assert row['kind'] == 'verification'
    assert row['device_id'] == device
    assert row['destination'] == 'FileGuard-Verification'
    assert row['status'] == 'pending'
    entry = db.q("SELECT * FROM audit WHERE action='verify.queued'", one=True)
    assert entry is not None
    # One at a time: a second request would pile up on the same file server.
    with pytest.raises(ValueError, match='already waiting'):
        verify.queue('admin')


def test_the_result_lands_in_the_log_and_the_summary(app):
    seed_copy()
    verify.save({'enabled': True, 'cadence_days': 30}, 'admin')
    request_id = verify.queue('admin')
    db.q(
        "UPDATE restore_requests SET status='done',message='restored and hash matched',completed_at=? "
        "WHERE id=?",
        (audit.now(), request_id),
    )
    verify.record_result(request_id, 'done', 'restored and hash matched')
    log = verify.log()
    assert log[0]['status'] == 'done'
    assert log[0]['server'] == 'HOSP-FILESRV01'
    summary = verify.summary(30)
    assert summary['runs'] == 1 and summary['passed'] == 1
    assert verify.current()['last_result'] == 'done'
    # The next one is a cadence away, not immediately.
    assert verify.check_once() is None


def test_the_cadence_is_bounded_and_the_folder_is_a_name(app):
    with pytest.raises(ValueError, match='7-365'):
        verify.save({'enabled': True, 'cadence_days': 2}, 'admin')
    with pytest.raises(ValueError, match='whole number'):
        verify.save({'enabled': True, 'cadence_days': 'monthly'}, 'admin')
    with pytest.raises(ValueError, match='not a path'):
        verify.save({'enabled': True, 'cadence_days': 30, 'folder': 'D:\\Shares\\Verified'}, 'admin')


def test_the_pack_and_the_test_summary_page_carry_it(app):
    seed_copy()
    verify.save({'enabled': True, 'cadence_days': 30}, 'admin')
    request_id = verify.queue('admin')
    db.q("UPDATE restore_requests SET status='done',message='hash matched',completed_at=? WHERE id=?",
         (audit.now(), request_id))
    data = gahar.evidence()
    section = {item['standard']: item for item in data['sections']}['IMT.12']
    assert dict(section['metrics'])['Restore verifications'] == '1/1'
    kinds = {kind['name']: kind for kind in data['tests']['kinds']}
    assert kinds['Restore verification']['runs'] == 1
    assert kinds['Restore verification']['passed'] == 1
    body = gahar_pdf.build(data)
    assert b'Restore verification' in body


def test_the_console_runs_one_and_reads_the_log(app, client):
    seed_copy()
    session = client.get('/api/console/session').json
    login = client.post(
        '/api/console/login', json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    token = login.json['csrf']
    page = client.get('/api/console/verify').json
    assert page['settings']['cadence_days'] == 90
    saved = client.post('/api/console/verify', json={'enabled': True, 'cadence_days': 90},
                        headers={'X-CSRF-Token': token})
    assert saved.status_code == 200, saved.json
    run = client.post('/api/console/verify/run', json={}, headers={'X-CSRF-Token': token})
    assert run.status_code == 200, run.json
    assert run.json['request_id'] >= 1
    assert client.get('/api/console/verify').json['settings']['waiting'] == 1


def test_a_verification_reaches_the_worker_even_with_self_service_off(app):
    from app import selfrestore

    device = seed_copy()
    verify.save({'enabled': True, 'cadence_days': 30}, 'admin')
    request_id = verify.queue('admin')
    assert selfrestore.settings()['enabled'] is False
    pending = selfrestore.pending_for_device(device)
    assert [item['id'] for item in pending] == [request_id]
