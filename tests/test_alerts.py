"""Offline email alerts: configured in the console, sent by the worker loop, de-duplicated."""

import pytest
from app import alerts, audit, db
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


def add_device(hostname='HOSP-FILE01', last_seen=None):
    db.q(
        'INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)',
        (hostname, 'x' * 64, audit.now(), last_seen or audit.now()),
    )
    return db.q('SELECT id FROM devices WHERE hostname=?', (hostname,), one=True)['id']


SETTINGS = {
    'enabled': True,
    'smtp_host': 'mail.hospital.local',
    'smtp_port': 587,
    'smtp_security': 'starttls',
    'smtp_username': 'fileguard',
    'mail_from': 'fileguard@hospital.local',
    'recipients': 'it@hospital.local, security@hospital.local',
    'offline_seconds': 120,
    'cooldown_minutes': 60,
}


class Mailbox:
    def __init__(self):
        self.messages = []

    def __call__(self, settings, subject, body):
        self.messages.append({'to': settings['recipients'], 'subject': subject, 'body': body})


@pytest.fixture(autouse=True)
def application_context(app):
    with app.app_context():
        yield


def enable(client, headers, **overrides):
    payload = {**SETTINGS, **overrides}
    response = client.post('/api/console/alerts', json=payload, headers=headers)
    assert response.status_code == 200, response.json
    return response.json['settings']


def test_alerts_are_off_until_configured_and_nothing_is_sent(app, client):
    add_device('HOSP-FILE01', audit.since(3600))
    mailbox = Mailbox()
    assert alerts.check_once(mailbox)['sent'] == 0
    assert mailbox.messages == []


def test_a_silent_machine_produces_one_message_and_the_cooldown_holds(app, client):
    headers = sign_in(client)
    enable(client, headers)
    device_id = add_device('HOSP-FILE01', audit.since(3600))
    mailbox = Mailbox()

    first = alerts.check_once(mailbox)
    assert first['sent'] == 1
    assert len(mailbox.messages) == 1
    message = mailbox.messages[0]
    assert message['subject'] == '[FileGuard] HOSP-FILE01 offline for 60 minutes'
    assert 'HOSP-FILE01' in message['body'] and 'heartbeat' in message['body']
    assert message['to'] == ['it@hospital.local', 'security@hospital.local']

    # Still offline, still inside the cooldown: no second message.
    assert alerts.check_once(mailbox)['sent'] == 0
    assert len(mailbox.messages) == 1

    with app.app_context():
        db.q('UPDATE alert_state SET alerted_at=? WHERE device_id=?', (audit.since(7200), device_id))
    assert alerts.check_once(mailbox)['sent'] == 1
    assert len(mailbox.messages) == 2

    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='alert.sent'", one=True)['c'] == 2


def test_a_machine_that_comes_back_is_reported_once(app, client):
    headers = sign_in(client)
    enable(client, headers)
    device_id = add_device('HOSP-FILE01', audit.since(3600))
    mailbox = Mailbox()
    alerts.check_once(mailbox)
    assert len(mailbox.messages) == 1

    with app.app_context():
        db.q('UPDATE devices SET last_seen=? WHERE id=?', (audit.now(), device_id))
    result = alerts.check_once(mailbox)
    assert result['sent'] == 1
    assert mailbox.messages[-1]['subject'] == '[FileGuard] HOSP-FILE01 is back online'
    assert alerts.check_once(mailbox)['sent'] == 0  # one notice, not a stream
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='alert.recovered'", one=True)['c'] == 1


def test_an_smtp_failure_is_recorded_and_does_not_stop_the_next_machine(app, client):
    headers = sign_in(client)
    enable(client, headers)
    add_device('HOSP-FILE01', audit.since(3600))
    add_device('HOSP-FILE02', audit.since(3600))
    calls = []

    def broken(settings, subject, body):
        calls.append(subject)
        if len(calls) == 1:
            raise OSError('connection refused')

    result = alerts.check_once(broken)
    assert result == {'sent': 1, 'failed': 1}
    assert len(calls) == 2  # the second machine was still attempted
    with app.app_context():
        failure = db.q("SELECT target,outcome FROM audit WHERE action='alert.failed'", one=True)
    assert failure['target'] in ('HOSP-FILE01', 'HOSP-FILE02')
    assert 'connection refused' in failure['outcome']


def test_the_settings_page_validates_before_saving(app, client):
    headers = sign_in(client)
    bad_payloads = [
        {'enabled': True, 'smtp_host': 'mail.hospital.local', 'recipients': 'not-an-address',
         'mail_from': 'fileguard@hospital.local'},
        {'enabled': True, 'smtp_host': '', 'recipients': 'it@hospital.local',
         'mail_from': 'fileguard@hospital.local'},
        {'enabled': True, 'smtp_host': 'mail.hospital.local', 'recipients': '',
         'mail_from': 'fileguard@hospital.local'},
        {'smtp_port': 70000},
        {'offline_seconds': 5},
        {'cooldown_minutes': 5},
        {'smtp_security': 'plain'},
        {'enabled': 'yes'},
    ]
    for payload in bad_payloads:
        response = client.post('/api/console/alerts', json={**SETTINGS, **payload}, headers=headers)
        assert response.status_code == 400, payload
    with app.app_context():
        row = db.q('SELECT enabled FROM alert_settings WHERE id=1', one=True)
    assert row is None or row['enabled'] == 0  # a rejected save stores nothing


def test_a_viewer_can_read_the_page_but_not_change_or_test_it(app, client):
    with app.app_context():
        add_account('it.viewer', 'viewer')
    headers = sign_in(client, 'it.viewer')
    page = client.get('/api/console/alerts')
    assert page.status_code == 200 and page.json['can_edit'] is False
    assert page.json['settings']['enabled'] is False
    assert client.post('/api/console/alerts', json=SETTINGS, headers=headers).status_code == 403
    assert client.post('/api/console/alerts/test', json={}, headers=headers).status_code == 403
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='console.denied'", one=True)['c'] >= 2


def test_the_test_button_sends_one_message_and_audits_it(app, client, monkeypatch):
    headers = sign_in(client)
    enable(client, headers)
    mailbox = Mailbox()
    monkeypatch.setattr(alerts, 'deliver', mailbox)
    response = client.post('/api/console/alerts/test', json={}, headers=headers)
    assert response.status_code == 200 and response.json['ok'] is True
    assert len(mailbox.messages) == 1
    assert mailbox.messages[0]['subject'] == '[FileGuard] Test alert'
    with app.app_context():
        row = db.q("SELECT actor,outcome FROM audit WHERE action='alert.test'", one=True)
    assert row['actor'] == 'admin' and row['outcome'] == 'sent'


def test_the_test_button_reports_an_smtp_error_instead_of_claiming_success(app, client, monkeypatch):
    headers = sign_in(client)
    enable(client, headers)

    def broken(settings, subject, body):
        raise OSError('authentication failed')

    monkeypatch.setattr(alerts, 'deliver', broken)
    response = client.post('/api/console/alerts/test', json={}, headers=headers)
    assert response.status_code == 400
    assert 'authentication failed' in response.json['error']
    with app.app_context():
        row = db.q("SELECT outcome FROM audit WHERE action='alert.test'", one=True)
    assert row['outcome'].startswith('failed:')


def test_the_smtp_password_comes_from_the_environment_and_is_never_stored(app, client, monkeypatch):
    headers = sign_in(client)
    settings = enable(client, headers, smtp_username='fileguard')
    assert settings['password_set'] is False
    monkeypatch.setenv('FC_SMTP_PASSWORD', 'a-relay-secret')
    assert client.get('/api/console/alerts').json['settings']['password_set'] is True
    with app.app_context():
        stored = ' '.join(
            str(value)
            for row in db.q('SELECT * FROM alert_settings')
            for value in tuple(row)
        )
    assert 'a-relay-secret' not in stored


def test_the_default_threshold_is_thirty_seconds_and_the_console_uses_the_same_one(app, client):
    headers = sign_in(client)
    assert client.get('/api/console/alerts').json['settings']['offline_seconds'] == 30
    add_device('HOSP-FILE01', audit.since(45))
    # The devices list uses the alert threshold, so the page and the mail agree.
    assert client.get('/api/console/devices').json['items'][0]['online'] is False
    enable(client, headers, offline_seconds=30)
    mailbox = Mailbox()
    assert alerts.check_once(mailbox)['sent'] == 1
    assert mailbox.messages[0]['subject'] == '[FileGuard] HOSP-FILE01 offline for 45 seconds'


def test_a_message_can_carry_an_attachment(app, monkeypatch):
    """The weekly report keeps the email a summary and sends the per-person detail as a CSV."""
    from app import alerts as alerts_module

    sent = {}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def ehlo(self):
            return None

        def starttls(self, context=None):
            return None

        def login(self, user, password):
            return None

        def send_message(self, message):
            sent['message'] = message

        def quit(self):
            return None

    monkeypatch.setattr(alerts_module.smtplib, 'SMTP', FakeClient)
    settings = {**SETTINGS, 'smtp_username': '', 'smtp_security': 'none',
                'recipients': ['it@hospital.local']}
    alerts_module.deliver(
        settings, 'Weekly report', 'summary body',
        attachments=[('detail.csv', b'section,person\nshare usage,ahmed\n')],
    )
    message = sent['message']
    assert message['Subject'] == 'Weekly report'
    parts = [part.get_filename() for part in message.walk() if part.get_filename()]
    assert parts == ['detail.csv']
    assert b'share usage,ahmed' in message.get_payload()[-1].get_payload(decode=True)
