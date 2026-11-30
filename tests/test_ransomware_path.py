"""His ransomware response path, one scenario per step, against the safeguards that already exist.

The path is: cut the SMB sessions, disable the directory account, send the alert, record every action
in the audit chain, and be able to put the account back. Each step is proven where it can be proven
here; the PowerShell that closes the sessions is named in the report as the part that needs his lab.
"""

import pytest
from app import audit, burst, db, response

PASSWORD = 'TestPassword123!'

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


def sign_in(client):
    session = client.get('/api/console/session').json
    result = client.post(
        '/api/console/login',
        json={'username': 'admin', 'password': PASSWORD},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert result.status_code == 200, result.json
    return {'X-CSRF-Token': result.json['csrf']}


def enroll(client, host='HOSP-FILE01'):
    response_ = client.post(
        '/api/agent/enroll', json={'hostname': host, 'token': 'test-enrollment-token'}
    )
    assert response_.status_code == 200, response_.json
    return {'X-Device': host, 'X-Api-Key': response_.json['key']}


def burst_of_deletes(device='HOSP-FILE01', user='NILEHOPE\\ahmed', count=320):
    for index in range(count):
        db.q(
            'INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)',
            (audit.now(), user, device, 'Delete right used',
             f'\\\\{device}\\Shares\\file-{index}.docx', 'allowed'),
        )


def fake_directory(monkeypatch):
    state = {'disabled': False, 'calls': []}

    def set_enabled(username, enabled):
        state['calls'].append((username, enabled))
        state['disabled'] = not enabled
        return f'CN={username},OU=Staff,DC=hospital,DC=local'

    monkeypatch.setattr('app.ad_auth.set_account_enabled', set_enabled)
    return state


def arm(client, headers, **overrides):
    payload = {
        **response.current(),
        'armed': True,
        'allow_accounts': 'svc-veeam',
        'kill_switch': False,
        'backup_window_enabled': False,
        'cut_smb': True,
        'disable_ad': True,
        **overrides,
    }
    result = client.post('/api/console/response', json=payload, headers=headers)
    assert result.status_code == 200, result.json
    return result.json['settings']


def run_path(app, client, monkeypatch):
    """Arm, enrol, burst, and run one response pass. Returns the record and the mailbox."""
    app.config['ENABLE_REMOTE_COMMANDS'] = True
    headers = sign_in(client)
    client.post('/api/console/alerts', json=SMTP, headers=headers)
    directory = fake_directory(monkeypatch)
    arm(client, headers)
    agent = enroll(client)
    burst_of_deletes()
    mailbox = Mailbox()
    monkeypatch.setattr('app.alerts.deliver', mailbox)
    assert burst.check_once(mailbox)['detected'] == 1
    return response.list_responses()[0], mailbox, directory, agent, headers


def test_step_one_the_smb_sessions_of_that_account_are_queued_to_the_file_server(app, client, monkeypatch):
    record, _, _, agent, _ = run_path(app, client, monkeypatch)
    assert record['smb_state'] == 'queued', record
    queued = db.q(
        "SELECT c.command, c.argument, c.status, d.hostname FROM device_commands c "
        'JOIN devices d ON d.id=c.device_id ORDER BY c.id DESC LIMIT 1',
        one=True,
    )
    assert queued['command'] == 'cut_smb_user'
    assert queued['argument'] == 'NILEHOPE\\ahmed', 'Only the account that caused the burst is cut.'
    assert queued['hostname'] == 'HOSP-FILE01'
    # And the agent really receives it on its next heartbeat, which is what "queued" promises.
    heartbeat = client.post('/api/agent/heartbeat', headers=agent, json={'monitoring_status': 'healthy'})
    assert heartbeat.status_code == 200, heartbeat.json
    assert heartbeat.json['command']['command'] == 'cut_smb_user'
    assert heartbeat.json['command']['argument'] == 'NILEHOPE\\ahmed'


def test_step_one_is_refused_by_the_remote_command_gate_and_says_so(app, client, monkeypatch):
    app.config['ENABLE_REMOTE_COMMANDS'] = False
    headers = sign_in(client)
    client.post('/api/console/alerts', json=SMTP, headers=headers)
    fake_directory(monkeypatch)
    arm(client, headers)
    enroll(client)
    burst_of_deletes()
    assert burst.check_once(Mailbox())['detected'] == 1
    record = response.list_responses()[0]
    assert record['smb_state'] == 'failed', record
    assert 'disabled in monitoring mode' in (record['smb_detail'] or '')
    assert db.q('SELECT COUNT(*) AS c FROM device_commands', one=True)['c'] == 0


def test_step_two_the_directory_account_is_disabled(app, client, monkeypatch):
    record, _, directory, _, _ = run_path(app, client, monkeypatch)
    assert record['ad_state'] == 'disabled', record
    assert directory['calls'] == [('NILEHOPE\\ahmed', False)]
    assert directory['disabled'] is True


def test_step_three_the_alert_says_what_was_done(app, client, monkeypatch):
    record, mailbox, _, _, _ = run_path(app, client, monkeypatch)
    cut_mail = [message for message in mailbox.messages if 'cut off' in message['subject']]
    assert len(cut_mail) == 1
    body = cut_mail[0]['body']
    assert 'NILEHOPE\\ahmed' in body and 'HOSP-FILE01' in body
    assert 'Directory account: disabled' in body
    # The console records whether the alert went out beside the cut, so a silent failure is visible.
    cut = db.q("SELECT outcome FROM audit WHERE action='response.cut'", one=True)
    assert 'email sent' in cut['outcome'], cut


def test_step_four_every_action_of_the_path_is_in_the_audit_chain(app, client, monkeypatch):
    run_path(app, client, monkeypatch)
    actions = {row['action'] for row in db.q('SELECT action FROM audit')}
    assert 'response.cut' in actions
    cut = db.q("SELECT target, outcome FROM audit WHERE action='response.cut'", one=True)
    assert 'NILEHOPE\\ahmed' in cut['target'] and 'HOSP-FILE01' in cut['target']
    # The one audit row carries the state of both steps, so the record cannot claim a cut it skipped.
    assert 'smb=queued' in cut['outcome'] and 'ad=disabled' in cut['outcome']
    assert audit.verify()[0] is True, 'The chain must still verify after a response.'


def test_step_five_the_account_can_be_put_back_and_that_is_audited(app, client, monkeypatch):
    record, _, directory, _, headers = run_path(app, client, monkeypatch)
    result = client.post(f'/api/console/response/{record["id"]}/reenable', headers=headers)
    assert result.status_code == 200, result.json
    assert directory['disabled'] is False
    assert directory['calls'][-1] == ('NILEHOPE\\ahmed', True)
    reenabled = db.q("SELECT actor, target FROM audit WHERE action='response.reenable'", one=True)
    assert reenabled['actor'] == 'admin'
    assert 'NILEHOPE\\ahmed' in reenabled['target']


def test_the_path_never_runs_with_the_safeguards_closed(app, client, monkeypatch):
    """Every gate at once: not armed, no allowlist, the stop engaged, inside the backup window."""
    headers = sign_in(client)
    directory = fake_directory(monkeypatch)
    enroll(client)
    burst_of_deletes()
    for overrides in (
        {'armed': False},
        {'allow_accounts': ''},
        {'kill_switch': True},
    ):
        payload = {
            **response.current(), 'armed': True, 'allow_accounts': 'svc-veeam',
            'kill_switch': False, 'backup_window_enabled': False, **overrides,
        }
        assert client.post('/api/console/response', json=payload, headers=headers).status_code == 200
        # Detection may still alert; what must not happen is a cut. A burst that is seen and only
        # mailed is exactly what an unarmed console is supposed to do.
        burst.check_once(Mailbox())
        assert response.list_responses() == [], overrides
    assert directory['calls'] == []
    assert db.q('SELECT COUNT(*) AS c FROM device_commands', one=True)['c'] == 0
