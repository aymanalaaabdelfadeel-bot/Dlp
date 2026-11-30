"""His scenario "worker restart": the loop is stopped and started again, and nothing is sent twice or skipped.

The worker used to be a module-level `while True`, so a restart could only be observed by waiting half a
minute. The pass is now `run_once(app)`, and these tests run it twice: the second call is the restarted
process. Everything a pass depends on is read from the database, which is what makes that safe.
"""

from datetime import datetime, timezone

from app import audit, db, health, report
from app.worker import run_once
from werkzeug.security import generate_password_hash

PASSWORD = 'TestPassword123!'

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


def sign_in(client):
    session = client.get('/api/console/session').json
    result = client.post(
        '/api/console/login',
        json={'username': 'admin', 'password': PASSWORD},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert result.status_code == 200, result.json
    return {'X-CSRF-Token': result.json['csrf']}


def add_account(username='admin', role='admin'):
    db.q(
        'INSERT INTO admins (username,password_hash,created_at,role,active) VALUES (?,?,?,?,1)',
        (username, generate_password_hash(PASSWORD), audit.now(), role),
    )


def worker_card():
    return next(card for card in health.snapshot()['cards'] if card['key'] == 'worker')


def test_a_worker_restart_does_not_send_the_weekly_report_twice(app, client, monkeypatch):
    headers = sign_in(client)
    assert client.post('/api/console/alerts', json=SMTP, headers=headers).status_code == 200
    # Due now, whatever the hour: today is the scheduled day and the slot is midnight.
    with app.app_context():
        report.save({**report.current(), 'enabled': True,
                     'weekday': datetime.now(timezone.utc).weekday(), 'hour': 0}, 'admin')
    sent = []
    monkeypatch.setattr(
        'app.alerts.deliver',
        lambda settings, subject, body, attachments=(): sent.append(subject),
    )
    run_once(app)
    assert len([s for s in sent if 'Weekly report' in s]) == 1, 'The first pass must send the report it is due.'
    run_once(app)  # the process died and came back: the same pass runs again
    assert len([s for s in sent if 'Weekly report' in s]) == 1, 'A restarted worker must not send the same report again.'
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='report.sent'", one=True)['c'] == 1


def test_a_restarted_worker_comes_back_from_offline(app):
    with app.app_context():
        db.q("DELETE FROM settings WHERE key_name='_worker_heartbeat'")
        assert worker_card()['state'] == 'bad'
        assert 'No heartbeat recorded' in worker_card()['detail']
        run_once(app)  # the worker starts again and finishes its first pass
        card = worker_card()
        assert card['state'] == 'ok', card
        assert 's ago' in card['value']


def test_a_failing_step_is_reported_and_does_not_stop_the_pass_or_the_restart(app, monkeypatch):
    calls = []

    def directory_down():
        calls.append(audit.now())
        raise RuntimeError('the directory server is unreachable')

    monkeypatch.setattr('app.alerts.check_once', directory_down)
    run_once(app)
    assert len(calls) == 1
    with app.app_context():
        # The step that failed must not take the heartbeat with it, or the console would call a
        # working worker dead.
        assert worker_card()['state'] == 'ok'
    run_once(app)
    assert len(calls) == 2, 'The restarted worker must try the failing step again.'
