"""Automatic ransomware response: the allowlist, the two steps, the email and the re-enable."""

import pytest
from app import audit, burst, db, response
from werkzeug.security import generate_password_hash

PASSWORD = 'TestPassword123!'
IT_GROUP = 'CN=FileGuard-IT,OU=Groups,DC=hospital,DC=local'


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


def add_events(device, count, user='NILEHOPE\\ahmed', result='allowed', ts=None):
    ts = ts or audit.now()
    for index in range(count):
        db.q(
            'INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)',
            (ts, user, device, 'Delete right used', f'\\\\{device}\\Shares\\file-{index}.docx', result),
        )


SMTP = {
    'enabled': True,
    'smtp_host': 'mail.hospital.local',
    'smtp_port': 587,
    'smtp_security': 'starttls',
    'smtp_username': '',
    'mail_from': 'fileguard@hospital.local',
    'recipients': 'it@hospital.local',
    'offline_seconds': 30,
    'cooldown_minutes': 60,
}

AD_SETTINGS = {
    'enabled': True,
    'server': 'dc01.hospital.local',
    'port': 636,
    'transport': 'ldaps',
    'base_dn': 'DC=hospital,DC=local',
    'bind_dn': 'CN=svc-fileguard,OU=Service,DC=hospital,DC=local',
    'ca_cert_file': '',
    'group_map': {IT_GROUP: 'admin'},
}


class Mailbox:
    def __init__(self):
        self.messages = []

    def __call__(self, settings, subject, body):
        self.messages.append({'subject': subject, 'body': body})


@pytest.fixture(autouse=True)
def application_context(app, monkeypatch):
    monkeypatch.setenv('FC_LDAP_PASSWORD', 'service-secret')
    with app.app_context():
        yield


def settings(client, headers, **overrides):
    # A test that saves the response settings and then expects a cut has to open every gate the way an
    # operator would: confirm the response and name at least one allowlisted account. The gate tests
    # below turn each of those off on purpose.
    base = {'armed': True, 'allow_accounts': 'svc-veeam', 'kill_switch': False}
    payload = {**response.current(), **base, **overrides}
    result = client.post('/api/console/response', json=payload, headers=headers)
    assert result.status_code == 200, result.json
    return result.json['settings']


def fake_directory(monkeypatch, state=None):
    """A directory that remembers whether the account is disabled, without needing a DC."""
    state = state if state is not None else {'disabled': False, 'calls': []}

    def set_enabled(username, enabled):
        state['calls'].append((username, enabled))
        state['disabled'] = not enabled
        return f'CN={username},OU=Staff,DC=hospital,DC=local'

    monkeypatch.setattr('app.ad_auth.set_account_enabled', set_enabled)
    return state


def test_the_defaults_monitor_only_until_someone_confirms(app):
    settings_ = response.current()
    assert settings_['auto_respond'] is True
    assert settings_['cut_smb'] is True
    assert settings_['disable_ad'] is True
    assert settings_['backup_window_enabled'] is True
    assert (settings_['backup_start_hour'], settings_['backup_end_hour']) == (20, 6)
    # A fresh installation holds the response back: nothing is cut or disabled until an operator
    # confirms it, and the emergency stop is released separately.
    assert settings_['armed'] is False
    assert settings_['kill_switch'] is False
    assert response.armed_block(settings_) == 'automatic response has not been confirmed on this installation'


def test_a_fresh_install_cuts_nothing_until_it_is_confirmed(app, client, monkeypatch):
    sign_in(client)
    state = fake_directory(monkeypatch)
    app.config['ENABLE_REMOTE_COMMANDS'] = True
    result = response.respond(None, 'HOSP-FILE01', 'NILEHOPE\\ahmed', 'a.docx', 300, 40)
    assert result == {'skipped': 'automatic response has not been confirmed on this installation'}
    assert state['calls'] == []
    assert db.q('SELECT COUNT(*) AS c FROM security_responses', one=True)['c'] == 0


def test_the_response_needs_an_allowlist_before_it_will_cut(app, client, monkeypatch):
    headers = sign_in(client)
    state = fake_directory(monkeypatch)
    settings(client, headers, armed=True, allow_accounts='', allow_machines='')
    app.config['ENABLE_REMOTE_COMMANDS'] = True
    result = response.respond(None, 'HOSP-FILE01', 'NILEHOPE\\ahmed', 'a.docx', 300, 40)
    assert result == {'skipped': 'no allowlist is set, so automatic response stays off'}
    assert state['calls'] == []


def test_the_emergency_stop_stops_the_response_even_with_everything_else_on(app, client, monkeypatch):
    headers = sign_in(client)
    state = fake_directory(monkeypatch)
    settings(client, headers, armed=True, allow_accounts='svc-veeam', kill_switch=False)
    app.config['ENABLE_REMOTE_COMMANDS'] = True
    settings(client, headers, armed=True, allow_accounts='svc-veeam', kill_switch=True)
    result = response.respond(None, 'HOSP-FILE01', 'NILEHOPE\\ahmed', 'a.docx', 300, 40)
    assert result == {'skipped': 'the emergency stop is engaged'}
    assert state['calls'] == []
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='response.skipped'", one=True)['c'] >= 1


def test_a_burst_cuts_the_account_cuts_the_sessions_and_mails_it(app, client, monkeypatch):
    headers = sign_in(client)
    client.post('/api/console/alerts', json=SMTP, headers=headers)
    directory = fake_directory(monkeypatch)
    settings(client, headers, backup_window_enabled=False)
    add_device()
    add_events('HOSP-FILE01', 320)
    mailbox = Mailbox()
    monkeypatch.setattr('app.alerts.deliver', mailbox)

    assert burst.check_once(mailbox)['detected'] == 1
    rows = response.list_responses()
    assert len(rows) == 1
    record = rows[0]
    assert record['account'] == 'NILEHOPE\\ahmed'
    assert record['device'] == 'HOSP-FILE01'
    assert record['ad_state'] == 'disabled'
    assert directory['disabled'] is True
    assert record['smb_state'] in ('queued', 'failed')
    assert record['trigger_file'].endswith('.docx')

    cut_mail = [m for m in mailbox.messages if 'cut off' in m['subject']]
    assert len(cut_mail) == 1
    assert 'NILEHOPE\\ahmed' in cut_mail[0]['body']
    assert 'What was done' in cut_mail[0]['body'] and 'Directory account: disabled' in cut_mail[0]['body']
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='response.cut'", one=True)['c'] == 1


def test_an_allowlisted_account_is_never_cut_or_alerted(app, client, monkeypatch):
    headers = sign_in(client)
    directory = fake_directory(monkeypatch)
    settings(client, headers, allow_accounts='svc-veeam')
    add_device()
    add_events('HOSP-FILE01', 320, user='NILEHOPE\\svc-veeam')
    mailbox = Mailbox()
    assert burst.check_once(mailbox)['detected'] == 0
    assert mailbox.messages == []
    assert response.list_responses() == []
    assert directory['calls'] == []
    assert burst.list_alerts() == []
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='burst.suppressed'", one=True)['c'] == 1


def test_an_allowlisted_machine_is_never_cut(app, client, monkeypatch):
    headers = sign_in(client)
    directory = fake_directory(monkeypatch)
    settings(client, headers, allow_machines='HOSP-BACKUP01', backup_window_enabled=False)
    add_device('HOSP-BACKUP01')
    add_events('HOSP-BACKUP01', 320)
    assert burst.check_once(Mailbox())['detected'] == 0
    assert response.list_responses() == []
    assert directory['calls'] == []


def test_the_backup_window_suppresses_both_steps(app, client, monkeypatch):
    headers = sign_in(client)
    fake_directory(monkeypatch)
    # A window that certainly contains the current hour, whatever time the suite runs at. The hours
    # are wall-clock hours in the configured zone (Africa/Cairo by default), not UTC.
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    hour = datetime.now(timezone.utc).astimezone(ZoneInfo('Africa/Cairo')).hour
    settings(
        client, headers,
        backup_window_enabled=True, backup_start_hour=hour, backup_end_hour=(hour + 1) % 24,
    )
    add_device()
    add_events('HOSP-FILE01', 320)
    assert burst.check_once(Mailbox())['detected'] == 0
    assert response.list_responses() == []


def test_the_backup_window_uses_the_hospitals_time_zone(app, client, monkeypatch):
    """F-11: the window was read as raw UTC hours, so 20:00-06:00 started at 22:00 in Cairo."""
    headers = sign_in(client)
    fake_directory(monkeypatch)
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    # Suppression reads the real clock, so prove it with a window that certainly contains the
    # current Cairo hour: a fixed window would fail the suite whenever it ran inside 20:00-06:00.
    cairo_hour = datetime.now(timezone.utc).astimezone(ZoneInfo('Africa/Cairo')).hour
    settings(client, headers, backup_window_enabled=True, backup_start_hour=cairo_hour,
             backup_end_hour=(cairo_hour + 1) % 24, backup_timezone='Africa/Cairo')
    reason = response.allowlisted(response.current(), 'NILEHOPE\\ahmed', 'HOSP-FILE01')
    assert reason and 'inside the backup window' in reason
    settings(client, headers, backup_window_enabled=True, backup_start_hour=(cairo_hour + 2) % 24,
             backup_end_hour=(cairo_hour + 3) % 24, backup_timezone='Africa/Cairo')
    assert response.allowlisted(response.current(), 'NILEHOPE\\ahmed', 'HOSP-FILE01') is None

    # The window from the finding, at fixed instants: the hours are Cairo wall-clock hours.
    saved = settings(client, headers, backup_window_enabled=True, backup_start_hour=20,
                     backup_end_hour=6, backup_timezone='Africa/Cairo')
    assert saved['backup_timezone'] == 'Africa/Cairo'
    inside = datetime(2026, 11, 30, 19, 0, tzinfo=timezone.utc)
    response_settings = response.current()
    assert response._in_window(response_settings, inside) is True
    # 15:00 UTC is 17:00 in Cairo: outside the window.
    assert response._in_window(response_settings, datetime(2026, 11, 30, 15, 0, tzinfo=timezone.utc)) is False
    bad = client.post('/api/console/response',
                      json={**response.current(), 'backup_timezone': 'Cairo time'}, headers=headers)
    assert bad.status_code == 400 and 'IANA time zone' in bad.json['error']


def test_switching_the_response_off_still_alerts(app, client, monkeypatch):
    headers = sign_in(client)
    directory = fake_directory(monkeypatch)
    settings(client, headers, auto_respond=False, backup_window_enabled=False)
    add_device()
    add_events('HOSP-FILE01', 320)
    assert burst.check_once(Mailbox())['detected'] == 1
    assert response.list_responses() == []
    assert directory['calls'] == []
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='response.skipped'", one=True)['c'] == 1


def test_a_failed_directory_step_is_reported_as_failed_not_handled(app, client, monkeypatch):
    headers = sign_in(client)
    client.post('/api/console/alerts', json=SMTP, headers=headers)

    def broken(username, enabled):
        raise ValueError('the directory is not reachable')

    monkeypatch.setattr('app.ad_auth.set_account_enabled', broken)
    mailbox = Mailbox()
    monkeypatch.setattr('app.alerts.deliver', mailbox)
    settings(client, headers, backup_window_enabled=False)
    add_device()
    add_events('HOSP-FILE01', 320)
    burst.check_once(mailbox)
    record = response.list_responses()[0]
    assert record['ad_state'] == 'failed'
    assert 'not reachable' in record['ad_detail']
    cut_mail = [m for m in mailbox.messages if 'cut off' in m['subject']][0]
    assert 'Directory account: failed' in cut_mail['body']


def test_no_double_cut_inside_the_cooldown(app, client, monkeypatch):
    headers = sign_in(client)
    directory = fake_directory(monkeypatch)
    settings(client, headers, backup_window_enabled=False)
    add_device()
    add_events('HOSP-FILE01', 320)
    burst.check_once(Mailbox())
    burst.check_once(Mailbox())
    assert len(response.list_responses()) == 1
    assert directory['calls'] == [('NILEHOPE\\ahmed', False)]


def test_an_admin_can_put_the_account_back(app, client, monkeypatch):
    headers = sign_in(client)
    directory = fake_directory(monkeypatch)
    settings(client, headers, backup_window_enabled=False)
    add_device()
    add_events('HOSP-FILE01', 320)
    burst.check_once(Mailbox())
    response_id = response.list_responses()[0]['id']

    result = client.post(f'/api/console/response/{response_id}/reenable', headers=headers)
    assert result.status_code == 200, result.json
    assert result.json['response']['reenabled_by'] == 'admin'
    assert directory['disabled'] is False
    assert directory['calls'][-1] == ('NILEHOPE\\ahmed', True)
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='response.reenable'", one=True)['c'] == 1

    again = client.post(f'/api/console/response/{response_id}/reenable', headers=headers)
    assert again.status_code == 200  # idempotent: one re-enable, not a loop of them
    assert len([call for call in directory['calls'] if call[1] is True]) == 1


def test_only_an_admin_changes_the_settings_and_an_approver_can_reenable(app, client, monkeypatch):
    add_account('it.supervisor', 'approver')
    fake_directory(monkeypatch)
    settings(client, sign_in(client), backup_window_enabled=False)
    add_device()
    add_events('HOSP-FILE01', 320)
    burst.check_once(Mailbox())
    response_id = response.list_responses()[0]['id']

    headers = sign_in(client, 'it.supervisor')
    assert client.post('/api/console/response', json=response.current(), headers=headers).status_code == 403
    page = client.get('/api/console/response')
    assert page.status_code == 200 and page.json['can_edit'] is False
    assert client.post(f'/api/console/response/{response_id}/reenable', headers=headers).status_code == 200


def test_the_settings_are_validated(app, client):
    headers = sign_in(client)
    for bad in (
        {'auto_respond': 'yes'},
        {'backup_start_hour': 24},
        {'allow_accounts': 'bad account!'},
        {'allow_machines': 'bad machine!'},
    ):
        payload = {**response.current(), **bad}
        assert client.post('/api/console/response', json=payload, headers=headers).status_code == 400, bad
    saved = settings(client, headers, allow_accounts='svc-veeam, NILEHOPE\\backup')
    assert saved['allow_accounts'] == ['svc-veeam', 'NILEHOPE\\backup']
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='response.settings.save'", one=True)['c'] == 1


def test_reenable_refuses_when_nothing_was_disabled(app, client):
    headers = sign_in(client)
    response_id = db.q(
        "INSERT INTO security_responses (ts,device,account) VALUES (?,?,?) RETURNING id",
        (audit.now(), 'HOSP-FILE01', 'NILEHOPE\\ahmed'), one=True,
    )['id']
    result = client.post(f'/api/console/response/{response_id}/reenable', headers=headers)
    assert result.status_code == 400
    assert 'nothing to restore' in result.json['error']
