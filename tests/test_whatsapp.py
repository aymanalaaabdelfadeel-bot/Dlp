"""WhatsApp alerts: two providers behind one switch, both off until someone chooses one."""

import pytest
from app import audit, burst, db, signals, whatsapp

PASSWORD = 'TestPassword123!'


class Wire:
    """A stand-in for the HTTP POST. Records what would have gone out."""

    def __init__(self, fail_for=()):
        self.calls = []
        self.fail_for = set(fail_for)

    def __call__(self, settings, to, text, params):
        if to in self.fail_for:
            raise whatsapp.WhatsAppError('HTTP 401: invalid token')
        self.calls.append(
            {'to': to, 'text': text, 'params': params, 'provider': settings['provider']}
        )
        return {'messages': [{'id': 'wamid.test'}]}


def cloud(**overrides):
    payload = {
        'enabled': True,
        'provider': 'cloud_api',
        'recipients': ['201234567890'],
        'phone_number_id': '123456789012345',
        'template_name': 'fileguard_alert',
        'template_language': 'ar',
        'api_version': 'v21.0',
        'gateway_url': '',
        'notify_burst': True,
        'notify_signals': True,
    }
    payload.update(overrides)
    return payload


def gateway(**overrides):
    payload = cloud(**overrides)
    payload.update(provider='gateway')
    if 'gateway_url' not in overrides:
        payload['gateway_url'] = 'http://10.0.0.20:3000/send'
    return payload


def add_device(hostname='HOSP-FILESRV01'):
    db.q(
        'INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)',
        (hostname, 'w' * 64, audit.now(), audit.now()),
    )


def add_events(device, count, user='NILEHOPE\\ahmed'):
    for index in range(count):
        db.q(
            'INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)',
            (audit.now(), user, device, 'Delete right used',
             f'D:\\Shares\\Finance\\invoice-{index}.pdf', 'allowed'),
        )


@pytest.fixture(autouse=True)
def quiet_response(app):
    from app import response

    with app.app_context():
        response.current()
        db.q('UPDATE response_settings SET auto_respond=0, backup_window_enabled=0 WHERE id=1')
        yield


def test_it_ships_off_and_says_so(app):
    settings = whatsapp.current()
    assert settings['enabled'] is False
    assert settings['provider'] == 'cloud_api'
    result = whatsapp.deliver(settings, 'Burst', 'detail', device='HOSP-FILESRV01')
    assert result['sent'] == 0 and 'off' in result['skipped']
    assert whatsapp.recent() == [], 'nothing is logged while the channel is off'


def test_numbers_are_stored_as_digits_with_the_country_code(app):
    saved = whatsapp.save(cloud(recipients=['+20 123 456 7890', '201000000000']), 'admin')
    assert saved['recipients'] == ['201234567890', '201000000000']
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='whatsapp.settings.save'", one=True)['c'] == 1


def test_save_rejects_what_cannot_work(app):
    with pytest.raises(ValueError, match='not a phone number'):
        whatsapp.save(cloud(recipients=['12345']), 'admin')
    with pytest.raises(ValueError, match='at most 10'):
        whatsapp.save(cloud(recipients=[f'2012345678{i:02d}' for i in range(11)]), 'admin')
    with pytest.raises(ValueError, match='phone number id'):
        whatsapp.save(cloud(phone_number_id=''), 'admin')
    with pytest.raises(ValueError, match='template name'):
        whatsapp.save(cloud(template_name='FileGuard Alert!'), 'admin')
    with pytest.raises(ValueError, match='gateway address'):
        whatsapp.save(gateway(gateway_url=''), 'admin')
    with pytest.raises(ValueError, match='Cloud API or the gateway'):
        whatsapp.save(cloud(provider='telegram'), 'admin')


def test_the_cloud_api_sends_a_template_with_three_parameters(app, monkeypatch):
    monkeypatch.setenv('FC_WHATSAPP_TOKEN', 'test-token')
    settings = whatsapp.save(cloud(), 'admin')
    wire = Wire()
    result = whatsapp.deliver(settings, 'Burst of file activity', '412 files in 60 s',
                              device='HOSP-FILESRV01', link='http://console', transport=wire)
    assert result['sent'] == 1 and result['failed'] == 0
    call = wire.calls[0]
    assert call['to'] == '201234567890'
    assert call['params'][0].startswith('Burst of file activity')
    payload = whatsapp._cloud_payload(settings, '201234567890', call['params'])
    assert payload['type'] == 'template'
    assert payload['template']['name'] == 'fileguard_alert'
    assert payload['template']['language'] == {'code': 'ar'}
    body = payload['template']['components'][0]
    assert body['type'] == 'body' and len(body['parameters']) == 3


def test_the_gateway_gets_plain_text(app):
    settings = whatsapp.save(gateway(), 'admin')
    wire = Wire()
    whatsapp.deliver(settings, 'Burst of file activity', '412 files in 60 s',
                     device='HOSP-FILESRV01', link='http://console', transport=wire)
    text = wire.calls[0]['text']
    assert 'FileGuard: Burst of file activity' in text
    assert 'Server: HOSP-FILESRV01' in text and '412 files' in text
    payload = whatsapp._gateway_payload(settings, '201234567890', text)
    assert payload['to'] == '201234567890' and payload['message'] == text


def test_a_refused_number_is_logged_and_the_others_still_go(app, monkeypatch):
    monkeypatch.setenv('FC_WHATSAPP_TOKEN', 'test-token')
    settings = whatsapp.save(cloud(recipients=['201234567890', '201000000000']), 'admin')
    wire = Wire(fail_for={'201000000000'})
    result = whatsapp.deliver(settings, 'Decoy file opened', 'detail', device='HOSP-FILESRV01',
                              transport=wire)
    assert result['sent'] == 1 and result['failed'] == 1
    assert 'WhatsApp sent to 1, failed for 1' in whatsapp.note(result)
    states = {row['recipient']: row['state'] for row in whatsapp.recent()}
    assert states == {'201234567890': 'sent', '201000000000': 'failed'}


def test_a_missing_token_is_named_not_guessed(app, monkeypatch):
    monkeypatch.delenv('FC_WHATSAPP_TOKEN', raising=False)
    settings = whatsapp.save(cloud(), 'admin')
    ok, reason = whatsapp.configured(settings)
    assert ok is False and 'FC_WHATSAPP_TOKEN' in reason
    monkeypatch.setenv('FC_WHATSAPP_TOKEN', 'test-token')
    assert whatsapp.configured(whatsapp.current()) == (True, '')


def test_a_test_message_goes_through_the_chosen_provider(app, monkeypatch):
    monkeypatch.setenv('FC_WHATSAPP_TOKEN', 'test-token')
    wire = Wire()
    monkeypatch.setattr(whatsapp, '_send_one', wire)
    with pytest.raises(ValueError, match='off'):
        whatsapp.send_test('admin')
    whatsapp.save(cloud(), 'admin')
    result = whatsapp.send_test('admin')
    assert result['ok'] is True and result['sent'] == 1
    assert wire.calls[0]['text'].startswith('FileGuard: Test message')
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='whatsapp.test'", one=True)['c'] == 1


def test_a_burst_reaches_the_phone_as_well_as_the_console(app, monkeypatch):
    wire = Wire()
    monkeypatch.setattr(whatsapp, '_send_one', wire)
    whatsapp.save(gateway(), 'admin')
    add_device()
    add_events('HOSP-FILESRV01', 320)
    assert burst.check_once(sender=lambda *a: None) == {'detected': 1, 'mailed': 0}
    assert len(wire.calls) == 1
    assert 'Burst of file activity on HOSP-FILESRV01' in wire.calls[0]['params'][0]
    alert = db.q("SELECT * FROM security_alerts ORDER BY id DESC", one=True)
    assert 'WhatsApp sent to 1' in alert['notified']


def test_a_standalone_signal_reaches_the_phone_too(app, monkeypatch):
    wire = Wire()
    monkeypatch.setattr(whatsapp, '_send_one', wire)
    whatsapp.save(gateway(), 'admin')
    result = signals.record(
        'HOSP-FILESRV01',
        {'kind': 'ransomware_extension', 'file': r'D:\Shares\Finance\a.pdf.lockbit',
         'account': '', 'detail': 'file ends in .lockbit'},
    )
    assert result['alerted'] is True
    assert len(wire.calls) == 1
    assert 'ransomware extension' in wire.calls[0]['params'][0]


def test_the_two_switches_decide_which_alerts_travel(app, monkeypatch):
    wire = Wire()
    monkeypatch.setattr(whatsapp, '_send_one', wire)
    whatsapp.save(gateway(notify_burst=False, notify_signals=False), 'admin')
    add_device()
    add_events('HOSP-FILESRV01', 320)
    burst.check_once(sender=lambda *a: None)
    signals.record('HOSP-FILESRV01', {'kind': 'ransomware_extension', 'file': 'a.lockbit',
                                      'detail': 'file ends in .lockbit'})
    assert wire.calls == []
    assert whatsapp.recent() == []


def test_the_console_saves_and_reports_readiness(app, client):
    assert client.get('/api/console/whatsapp').status_code == 401
    session = client.get('/api/console/session').json
    login = client.post('/api/console/login', json={'username': 'admin', 'password': PASSWORD},
                        headers={'X-CSRF-Token': session['csrf']})
    assert login.status_code == 200, login.json
    token = login.json['csrf']
    saved = client.post('/api/console/whatsapp', json=cloud(), headers={'X-CSRF-Token': token})
    assert saved.status_code == 200, saved.json
    assert saved.json['settings']['enabled'] is True
    page = client.get('/api/console/whatsapp').json
    assert page['settings']['provider'] == 'cloud_api'
    assert page['ready']['ok'] in (True, False)
    bad = client.post('/api/console/whatsapp', json=cloud(recipients=['1']),
                      headers={'X-CSRF-Token': token})
    assert bad.status_code == 400
