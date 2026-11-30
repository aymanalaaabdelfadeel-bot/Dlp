"""Retention: forever by default, a long period only where no record is held."""

import pytest
from app import db, gahar, gahar_pdf, retention


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def protect(path='D:\\Shares\\Medical Records'):
    db.q(
        'INSERT INTO folders (path,state,target_os,target_host) VALUES (?,?,?,?)',
        (path, 'Monitored', 'windows', 'HOSP-FILESRV01'),
    )


def test_it_ships_keeping_copies_forever(app):
    settings = retention.current()
    assert settings['mode'] == 'forever'
    assert settings['days'] == 0
    assert retention.for_agent() == {'mode': 'forever', 'days': 0}


def test_a_period_is_opt_in_and_has_a_floor(app):
    saved = retention.save(
        {'mode': 'days', 'days': 400, 'record_paths': []}, 'admin'
    )
    assert saved['mode'] == 'days' and saved['days'] == 400
    entry = db.q("SELECT * FROM audit WHERE action='retention.settings.save' ORDER BY id DESC", one=True)
    assert entry is not None and entry['target'] == 'days'


def test_a_record_folder_cannot_be_given_a_short_period(app):
    protect()
    with pytest.raises(ValueError, match='hold medical records'):
        retention.save(
            {'mode': 'days', 'days': 730, 'record_paths': ['D:\\Shares\\Medical Records']}, 'admin'
        )
    # Ten years is allowed: it is the floor, not a ban.
    saved = retention.save(
        {'mode': 'days', 'days': retention.RECORD_FLOOR_DAYS,
         'record_paths': ['D:\\Shares\\Medical Records']}, 'admin'
    )
    assert saved['record_folders_protected'] == ['D:\\Shares\\Medical Records']


def test_a_short_period_is_allowed_where_no_record_is_held(app):
    protect('D:\\Shares\\Medical Records')
    saved = retention.save(
        {'mode': 'days', 'days': 400, 'record_paths': ['D:\\Shares\\Scans']}, 'admin'
    )
    assert saved['days'] == 400
    assert saved['record_folders_protected'] == []


@pytest.mark.parametrize(
    'payload,fragment',
    [
        ({'mode': 'sometimes'}, 'keep forever or a number of days'),
        ({'mode': 'days', 'days': 0}, '365-36500'),
        ({'mode': 'days', 'days': 99999}, '365-36500'),
        ({'mode': 'days', 'days': 'soon'}, 'whole number'),
        ({'mode': 'forever', 'record_paths': ['relative\\folder']}, 'not an absolute folder'),
        ({'mode': 'forever', 'record_paths': [f'D:\\P{i}' for i in range(21)]}, '20 folders'),
    ],
)
def test_it_refuses_what_would_lose_a_record(app, payload, fragment):
    with pytest.raises(ValueError, match=fragment):
        retention.save(payload, 'admin')


def test_the_pack_states_the_policy_and_where_copies_live(app):
    retention.save({'mode': 'forever', 'record_paths': []}, 'admin')
    data = gahar.evidence()
    section = {item['standard']: item for item in data['sections']}['IMT.07']
    assert dict(section['metrics'])['Retention'] == 'forever'
    assert 'keeps every recovery copy without a disposal date' in section['source']
    assert 'console keeps only their metadata' in section['source']
    assert 'No off-site copy is switched on' in section['source']
    body = gahar_pdf.build(data)
    assert b'RETENTION' in body


def test_the_console_saves_the_policy_and_refuses_a_short_period(app, client):
    session = client.get('/api/console/session').json
    login = client.post(
        '/api/console/login', json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    token = login.json['csrf']
    page = client.get('/api/console/retention').json
    assert page['settings']['mode'] == 'forever'
    assert page['settings']['record_floor_days'] == retention.RECORD_FLOOR_DAYS
    saved = client.post(
        '/api/console/retention', json={'mode': 'days', 'days': 500, 'record_paths': []},
        headers={'X-CSRF-Token': token},
    )
    assert saved.status_code == 200, saved.json
    assert saved.json['settings']['days'] == 500
    protect()
    refused = client.post(
        '/api/console/retention',
        json={'mode': 'days', 'days': 500, 'record_paths': ['D:\\Shares\\Medical Records']},
        headers={'X-CSRF-Token': token},
    )
    assert refused.status_code == 400
    assert 'hold medical records' in refused.json['error']


def test_the_policy_travels_to_the_worker_on_the_heartbeat(app, client):
    enrolled = client.post(
        '/api/agent/enroll', json={'hostname': 'RECOVERY-LAB01', 'token': 'test-enrollment-token'}
    )
    assert enrolled.status_code == 200, enrolled.json
    headers = {'X-Device': 'RECOVERY-LAB01', 'X-Api-Key': enrolled.json['key']}
    retention.save({'mode': 'days', 'days': 400, 'record_paths': []}, 'admin')
    reply = client.post('/api/agent/heartbeat', headers=headers, json={'monitoring_status': 'healthy'})
    assert reply.status_code == 200, reply.json
    assert reply.json['settings']['retention'] == {'mode': 'days', 'days': 400}
    retention.save({'mode': 'forever', 'record_paths': []}, 'admin')
    again = client.post('/api/agent/heartbeat', headers=headers, json={'monitoring_status': 'healthy'})
    assert again.json['settings']['retention'] == {'mode': 'forever', 'days': 0}
