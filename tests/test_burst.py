"""Ransomware burst detection: the window scan, the cooldown, the mail and the acknowledge."""

import pytest
from app import audit, burst, db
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


def add_events(device, count, user='NILEHOPE\\ahmed', result='allowed', ts=None, folder='D:\\Shares\\Finance'):
    """Insert `count` distinct files touched by one account on one machine."""
    ts = ts or audit.now()
    for index in range(count):
        db.q(
            'INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)',
            (ts, user, device, 'Delete right used', f'{folder}\\invoice-{index}.pdf', result),
        )


SMTP = {
    'enabled': True,
    'smtp_host': 'mail.hospital.local',
    'smtp_port': 587,
    'smtp_security': 'starttls',
    'smtp_username': 'fileguard',
    'mail_from': 'fileguard@hospital.local',
    'recipients': 'it@hospital.local',
    'offline_seconds': 30,
    'cooldown_minutes': 60,
}


class Mailbox:
    def __init__(self, fail=False):
        self.messages = []
        self.fail = fail

    def __call__(self, settings, subject, body):
        if self.fail:
            raise OSError('connection refused')
        self.messages.append({'to': settings['recipients'], 'subject': subject, 'body': body})


@pytest.fixture(autouse=True)
def application_context(app):
    # These tests are about detection. The automatic response is covered in test_response.py, and
    # its nightly backup window would otherwise silence a burst depending on the hour the suite runs.
    from app import response

    with app.app_context():
        response.current()
        db.q('UPDATE response_settings SET auto_respond=0, backup_window_enabled=0 WHERE id=1')
        yield


def test_defaults_are_a_minute_and_three_hundred_files(app):
    settings = burst.current()
    assert settings['enabled'] is True
    assert settings['window_seconds'] == 60
    assert settings['threshold_files'] == 300
    assert settings['cooldown_minutes'] == 30


def test_save_validates_the_numbers(app, client):
    headers = sign_in(client)
    for bad in (
        {'window_seconds': 2},
        {'window_seconds': 7200},
        {'threshold_files': 5},
        {'threshold_files': 500000},
        {'cooldown_minutes': 1},
        {'enabled': 'yes'},
    ):
        payload = {**burst.current(), **bad}
        assert client.post('/api/console/burst', json=payload, headers=headers).status_code == 400, bad
    saved = client.post(
        '/api/console/burst',
        json={**burst.current(), 'threshold_files': 150, 'window_seconds': 120},
        headers=headers,
    ).json['settings']
    assert saved['threshold_files'] == 150 and saved['window_seconds'] == 120
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='burst.settings.save'", one=True)['c'] == 1


def test_quiet_machines_produce_nothing(app, client):
    add_device()
    add_events('HOSP-FILE01', 20)
    mailbox = Mailbox()
    assert burst.check_once(mailbox) == {'detected': 0, 'mailed': 0}
    assert mailbox.messages == []


def test_a_burst_raises_one_console_alert_and_one_mail(app, client):
    headers = sign_in(client)
    client.post('/api/console/alerts', json=SMTP, headers=headers)
    add_device()
    add_events('HOSP-FILE01', 320)
    mailbox = Mailbox()

    result = burst.check_once(mailbox)
    assert result == {'detected': 1, 'mailed': 1}
    assert len(mailbox.messages) == 1
    message = mailbox.messages[0]
    assert message['subject'] == '[FileGuard] Burst of file activity on HOSP-FILE01 - possible ransomware'
    assert '320 files in 60 seconds' in message['body']
    assert 'ahmed' in message['body'] and 'Finance' in message['body']

    alert = burst.list_alerts()[0]
    assert alert['device'] == 'HOSP-FILE01'
    assert alert['file_count'] == 320
    assert alert['notified'] == 'console and email'
    assert alert['acknowledged_at'] is None
    assert '320 files in 60 s by NILEHOPE\\ahmed' in alert['detail']
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='burst.detected'", one=True)['c'] == 1


def test_the_cooldown_holds_and_then_lets_another_alert_through(app, client):
    headers = sign_in(client)
    client.post('/api/console/alerts', json=SMTP, headers=headers)
    add_device()
    add_events('HOSP-FILE01', 320)
    mailbox = Mailbox()
    burst.check_once(mailbox)
    assert burst.check_once(mailbox) == {'detected': 0, 'mailed': 0}
    assert len(mailbox.messages) == 1

    db.q("UPDATE security_alerts SET ts=?", (audit.since(3600),))
    assert burst.check_once(mailbox) == {'detected': 1, 'mailed': 1}
    assert len(mailbox.messages) == 2


def test_old_events_and_refused_events_do_not_count(app, client):
    add_device()
    add_events('HOSP-FILE01', 320, ts=audit.since(600))  # outside the 60 s window
    add_events('HOSP-FILE01', 320, result='blocked')  # refused: nothing was destroyed
    assert burst.check_once(Mailbox()) == {'detected': 0, 'mailed': 0}


def test_detection_works_without_smtp_and_says_so(app, client):
    add_device()
    add_events('HOSP-FILE01', 320)
    mailbox = Mailbox()
    assert burst.check_once(mailbox) == {'detected': 1, 'mailed': 0}
    assert mailbox.messages == []  # alerts are off, so nothing is sent
    assert burst.list_alerts()[0]['notified'] == 'console only'


def test_a_mail_failure_keeps_the_alert_and_records_it(app, client):
    headers = sign_in(client)
    client.post('/api/console/alerts', json=SMTP, headers=headers)
    add_device()
    add_events('HOSP-FILE01', 320)
    result = burst.check_once(Mailbox(fail=True))
    assert result == {'detected': 1, 'mailed': 0}
    alert = burst.list_alerts()[0]
    assert alert['notified'].startswith('email failed:')
    failure = db.q("SELECT * FROM audit WHERE action='alert.failed'", one=True)
    assert failure['target'] == 'HOSP-FILE01' and 'connection refused' in failure['outcome']


def test_two_machines_are_reported_separately(app, client):
    add_device('HOSP-FILE01')
    add_device('HOSP-FILE02')
    add_events('HOSP-FILE01', 320, user='NILEHOPE\\ahmed')
    add_events('HOSP-FILE02', 400, user='NILEHOPE\\mona')
    assert burst.check_once(Mailbox()) == {'detected': 2, 'mailed': 0}
    alerts = {alert['device']: alert for alert in burst.list_alerts()}
    assert alerts['HOSP-FILE01']['file_count'] == 320
    assert alerts['HOSP-FILE02']['file_count'] == 400


def test_switching_detection_off_stops_the_scan(app, client):
    headers = sign_in(client)
    add_device()
    add_events('HOSP-FILE01', 320)
    client.post('/api/console/burst', json={**burst.current(), 'enabled': False}, headers=headers)
    assert burst.check_once(Mailbox())['detected'] == 0


def test_a_viewer_can_read_the_page_but_not_change_or_acknowledge(app, client):
    add_account('viewer1', 'viewer')
    add_device()
    add_events('HOSP-FILE01', 320)
    burst.check_once(Mailbox())
    alert_id = burst.list_alerts()[0]['id']

    headers = sign_in(client, 'viewer1')
    page = client.get('/api/console/burst')
    assert page.status_code == 200
    assert page.json['can_edit'] is False
    assert page.json['alerts'][0]['device'] == 'HOSP-FILE01'

    assert client.post('/api/console/burst', json=burst.current(), headers=headers).status_code == 403
    refused = client.post(f'/api/console/burst/alerts/{alert_id}/acknowledge', headers=headers)
    assert refused.status_code == 403
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='console.denied'", one=True)['c'] == 2
    assert burst.list_alerts()[0]['acknowledged_at'] is None


def test_acknowledging_clears_the_alert_and_is_audited(app, client):
    headers = sign_in(client)
    add_device()
    add_events('HOSP-FILE01', 320)
    burst.check_once(Mailbox())
    alert_id = burst.list_alerts()[0]['id']

    response = client.post(f'/api/console/burst/alerts/{alert_id}/acknowledge', headers=headers)
    assert response.status_code == 200
    assert response.json['alert']['acknowledged_by'] == 'admin'
    assert burst.list_alerts() == []  # open alerts only
    assert len(burst.list_alerts(include_acknowledged=True)) == 1
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='burst.acknowledge'", one=True)['c'] == 1

    again = client.post(f'/api/console/burst/alerts/{alert_id}/acknowledge', headers=headers)
    assert again.status_code == 200  # idempotent, no second audit row
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='burst.acknowledge'", one=True)['c'] == 1


def test_the_overview_carries_the_open_alerts(app, client):
    sign_in(client)
    add_device()
    add_events('HOSP-FILE01', 320)
    burst.check_once(Mailbox())
    page = client.get('/api/console/overview').json
    assert page['security_alerts'][0]['device'] == 'HOSP-FILE01'


def test_acknowledging_an_unknown_alert_is_a_validation_error(app, client):
    headers = sign_in(client)
    response = client.post('/api/console/burst/alerts/9999/acknowledge', headers=headers)
    assert response.status_code == 400
