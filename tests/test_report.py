"""The weekly email report: what it counts, when it is due, and who may change it."""

import io
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from app import audit, db, report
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


_SEQUENCE = {'n': 0}


def add_recovery(device_id, kind, count=1, size=1024, ts=None):
    ts = ts or audit.now()
    for _ in range(count):
        _SEQUENCE['n'] += 1
        index = _SEQUENCE['n']
        db.q(
            'INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,version_id,sha256,bytes,message) '
            'VALUES (?,?,?,?,?,?,?,?,?)',
            (f'{kind}-{index}', ts, device_id, kind, f'shared/file-{index}.docx', f'v{index}', 'a' * 64,
             size, 'recorded'),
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

    def __call__(self, settings, subject, body, attachments=()):
        if self.fail:
            raise OSError('mailbox full')
        self.messages.append(
            {'to': settings['recipients'], 'subject': subject, 'body': body,
             'attachments': list(attachments)}
        )


@pytest.fixture(autouse=True)
def application_context(app):
    with app.app_context():
        yield


def configure_smtp(client, headers):
    assert client.post('/api/console/alerts', json=SMTP, headers=headers).status_code == 200


def test_the_default_schedule_is_monday_morning(app):
    settings = report.current()
    assert settings['enabled'] is True
    assert settings['weekday'] == 0 and settings['weekday_name'] == 'Monday'
    assert settings['hour'] == 8


def test_the_numbers_come_from_the_tables_that_hold_them(app, client):
    device = add_device()
    add_recovery(device, 'version_captured', count=3, size=2 * 1024 * 1024)
    add_recovery(device, 'restored', count=2)
    add_recovery(device, 'restore_failed', count=1)
    add_recovery(device, 'version_captured', count=5, ts=audit.since(30 * 86400))  # last month
    db.q(
        "INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)",
        (audit.now(), 'NILEHOPE\\ahmed', 'HOSP-FILE01', 'File deleted', '\\\\HOSP-FILE01\\Share\\a.pdf', 'observed'),
    )

    data = report.summary()
    assert data['protected_versions'] == 3  # the old month is outside the window
    assert data['restored'] == 2
    assert data['issues'] == 1
    assert data['storage_files'] == 3
    assert data['storage_bytes'] == 6 * 1024 * 1024
    assert data['observed'] == 1
    assert data['devices'] == 1 and data['online'] == 1


def test_the_report_is_only_sent_when_it_is_due(app, client):
    headers = sign_in(client)
    configure_smtp(client, headers)
    mailbox = Mailbox()
    # A fixed clock, so this test does not depend on the hour it happens to run at.
    now = datetime(2026, 11, 30, 3, 0, tzinfo=timezone.utc)

    assert report.send(mailbox, now=now) == {'sent': False, 'reason': 'not due'}
    assert mailbox.messages == []

    # Pretend the clock is inside this week's slot.
    slot = now.replace(hour=report.current()['hour'], minute=5, second=0, microsecond=0)
    result = report.send(mailbox, now=slot)
    if slot.weekday() != report.current()['weekday']:
        assert result['sent'] is False
    else:
        assert result['sent'] is True
        assert mailbox.messages[0]['subject'].startswith('[FileGuard] Weekly report')
        # A second pass in the same week sends nothing.
        assert report.send(mailbox, now=slot) == {'sent': False, 'reason': 'not due'}


def test_a_send_now_ignores_the_schedule_but_not_the_smtp_settings(app, client, monkeypatch):
    headers = sign_in(client)
    mailbox = Mailbox()
    with pytest.raises(ValueError):
        report.send(mailbox, force=True)  # no SMTP configured yet

    configure_smtp(client, headers)
    assert report.send(mailbox, force=True)['sent'] is True
    assert len(mailbox.messages) == 1
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='report.sent'", one=True)['c'] == 1
    monkeypatch.setattr('app.alerts.deliver', mailbox)  # the endpoint sends for real otherwise
    response = client.post('/api/console/report/send', headers=headers)
    assert response.status_code == 200, response.json
    assert response.json['sent'] is True and len(mailbox.messages) == 2


def test_the_message_carries_the_week_and_says_what_it_does_not_claim(app, client):
    headers = sign_in(client)
    configure_smtp(client, headers)
    device = add_device()
    add_recovery(device, 'version_captured', count=4, size=5 * 1024 * 1024)
    add_recovery(device, 'restored', count=1)
    mailbox = Mailbox()
    report.send(mailbox, force=True)
    message = mailbox.messages[0]
    data = report.summary()
    assert f"{data['start']} to {data['end']}" in message['subject']
    assert 'Files protected (new recovery copies): 4' in message['body']
    assert 'Restores completed and verified: 1' in message['body']
    assert '20.0 MB' in message['body']
    assert 'not confirmed deletions' in message['body']


def test_a_mail_failure_is_recorded_and_the_schedule_is_not_advanced(app, client):
    headers = sign_in(client)
    configure_smtp(client, headers)
    with pytest.raises(ValueError):
        report.send(Mailbox(fail=True), force=True)
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='report.failed'", one=True)['c'] == 1
    assert report.current()['last_sent_at'] == ''
    # Move the slot off today, so the worker pass is genuinely not due whatever the hour is.
    report.save(
        {'enabled': True, 'weekday': (datetime.now(timezone.utc).weekday() + 3) % 7,
         'hour': report.current()['hour'], 'top_n': report.current()['top_n']},
        'admin',
    )
    assert report.check_once(Mailbox(fail=True)) == {'sent': False, 'reason': 'not due'}


def test_the_schedule_is_validated_and_saved_with_an_audit_entry(app, client):
    headers = sign_in(client)
    for bad in ({'weekday': 7}, {'hour': 24}, {'weekday': -1}, {'enabled': 'yes'}):
        assert client.post(
            '/api/console/report', json={**report.current(), **bad}, headers=headers
        ).status_code == 400, bad
    saved = client.post(
        '/api/console/report', json={'enabled': True, 'weekday': 2, 'hour': 6}, headers=headers
    ).json['settings']
    assert saved['weekday'] == 2 and saved['weekday_name'] == 'Wednesday' and saved['hour'] == 6
    entry = db.q("SELECT outcome FROM audit WHERE action='report.settings.save'", one=True)
    assert 'Wednesday at 06:00' in entry['outcome']


def test_a_viewer_reads_the_preview_and_cannot_change_or_send(app, client):
    add_account('viewer1', 'viewer')
    headers = sign_in(client, 'viewer1')
    page = client.get('/api/console/report')
    assert page.status_code == 200
    assert page.json['can_edit'] is False
    assert 'protected_versions' in page.json['summary']
    assert client.post('/api/console/report', json=report.current(), headers=headers).status_code == 403
    assert client.post('/api/console/report/send', headers=headers).status_code == 403


def test_switching_the_report_off_stops_the_worker(app, client):
    headers = sign_in(client)
    configure_smtp(client, headers)
    client.post('/api/console/report', json={'enabled': False, 'weekday': 0, 'hour': 8}, headers=headers)
    mailbox = Mailbox()
    assert report.send(mailbox, now=datetime.now(timezone.utc) + timedelta(days=1)) == {
        'sent': False, 'reason': 'not due'
    }
    assert mailbox.messages == []


def test_the_detail_rides_as_a_workbook_attachment_not_in_the_email(app, client):
    headers = sign_in(client)
    configure_smtp(client, headers)
    device = add_device()
    db.q(
        'INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)',
        ('HOSP-FILE02', 'y' * 64, audit.now(), audit.now()),
    )
    file_device = db.q("SELECT id FROM devices WHERE hostname='HOSP-FILE02'", one=True)['id']
    from app import usage

    usage.ingest({'id': file_device, 'hostname': 'HOSP-FILE02'}, {
        'scan': {'root': '\\\\HOSP-FILE02\\Shares', 'startedAt': '2026-11-29T22:00:00Z',
                 'finishedAt': '2026-11-29T22:10:00Z'},
        'owners': [{'owner': 'NILEHOPE\\ahmed', 'files': 40, 'bytes': 4096}],
    })
    for index in range(3):
        db.q(
            'INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)',
            (audit.now(), 'NILEHOPE\\mona', 'HOSP-FILE02', 'File deleted',
             f'\\\\HOSP-FILE02\\Shares\\x{index}.docx', 'observed'),
        )
    mailbox = Mailbox()
    data = report.summary()
    text = report.body(data)
    assert 'NILEHOPE\\ahmed' in text and 'Top 10 people by share usage' in text
    assert 'NILEHOPE\\mona' in text and 'by delete activity' in text
    assert 'What the console accounts did' in text

    sheets = dict(report.detail_rows(data))
    assert sheets['Share usage'][0] == ['Person', 'Files', 'Bytes']
    assert ['NILEHOPE\\ahmed', 40, 4096] in sheets['Share usage']
    assert sheets['Delete activity'][0] == ['Person', 'Files deleted', 'Machine', 'Last seen']
    assert any(
        row[0] == 'NILEHOPE\\mona' and row[1] == 3 and row[2] == 'HOSP-FILE02'
        for row in sheets['Delete activity']
    )
    assert sheets['Console actions'][0] == ['Account', 'Actions', 'Last seen']
    assert device  # the enrolled machine is in the counts

    workbook = report.detail_xlsx(data)
    with zipfile.ZipFile(io.BytesIO(workbook)) as archive:
        assert 'xl/workbook.xml' in archive.namelist()
        assert 'NILEHOPE\\ahmed' in archive.read('xl/worksheets/sheet2.xml').decode()

    report.send(mailbox, force=True)
    assert mailbox.messages  # a sender that cannot take attachments still gets the summary


def test_the_report_hands_the_workbook_to_the_mailer(app, client, monkeypatch):
    from app import alerts as alerts_module

    headers = sign_in(client)
    configure_smtp(client, headers)
    sent = {}

    def fake_deliver(settings, subject, text, attachments=()):
        sent['attachments'] = list(attachments)

    monkeypatch.setattr(alerts_module, 'deliver', fake_deliver)
    data = report.summary()
    assert report.send(force=True)['sent'] is True
    name, content = sent['attachments'][0]
    assert name == f'fileguard-weekly-detail-{data["start"]}.xlsx'
    assert content[:2] == b'PK'


def test_top_n_is_configurable_and_bounded(app, client):
    headers = sign_in(client)
    assert client.post(
        '/api/console/report', json={**report.current(), 'top_n': 0}, headers=headers
    ).status_code == 400
    assert client.post(
        '/api/console/report', json={**report.current(), 'top_n': 51}, headers=headers
    ).status_code == 400
    saved = client.post(
        '/api/console/report', json={**report.current(), 'top_n': 25}, headers=headers
    ).json['settings']
    assert saved['top_n'] == 25
    assert report.summary()['top_n'] == 25


# --- the directory side of the week -------------------------------------------------


def forward(event_id=4728, actor='NILEHOPE\\helpdesk', target='FileGuard Admins', host='HOSP-DC01'):
    from app import ad_alerts

    return ad_alerts.ingest({
        'event_id': event_id,
        'ts': audit.now(),
        'host': host,
        'actor': actor,
        'target': target,
        'detail': 'member added',
    })


def test_the_directory_section_counts_what_the_agents_forwarded(app, client):
    from app import ad_alerts

    ad_alerts.save({'enabled': True, 'watch': [4728]}, 'admin')
    assert forward() == {'stored': 1, 'alerted': 1, 'enabled': True}
    assert forward(event_id=4720, actor='NILEHOPE\\it.admin', target='temp.nurse01') == {
        'stored': 1, 'alerted': 0, 'enabled': True,
    }

    section = report.summary()['directory']
    assert section['watching'] is True
    assert section['events'] == 2 and section['alerted'] == 1
    assert [row['event_id'] for row in section['by_id']] == [4728, 4720]
    assert section['by_id'][0]['title'] == 'An account was added to a group'
    assert section['recent'][0]['target'] == 'FileGuard Admins'


def test_the_directory_section_says_so_when_alerts_are_off(app, client):
    from app import ad_alerts

    ad_alerts.save({'enabled': False}, 'admin')
    assert forward()['alerted'] == 0
    text = report.body(report.summary())
    assert 'Directory alerts are switched off' in text
    assert 'No directory events arrived this week' in text


def test_an_unreachable_directory_reads_as_missing_not_clean(app, client):
    data = report.summary()
    assert data['directory']['hygiene'] is None
    assert data['directory']['hygiene_error']
    text = report.body(data)
    assert 'Directory hygiene check could not run' in text
    assert 'missing from this report, not clean' in text


def test_the_hygiene_findings_ride_in_the_same_report(app, client, monkeypatch):
    from app import ad_auth

    monkeypatch.setattr(ad_auth, 'snapshot', lambda: {
        'users': [{'sam': 'ahmed', 'disabled': False, 'groups': ['FileGuard-IT']}],
        'groups': ['FileGuard-IT'],
    })
    monkeypatch.setattr(ad_auth, 'current', lambda: {'group_map': {
        'FileGuard-IT': 'approver',
        'FileGuard-Admins': 'owner',
    }})
    data = report.summary()
    hygiene = data['directory']['hygiene']
    assert hygiene['high'] == 1 and hygiene['findings'] == 1
    text = report.body(data)
    assert 'A group the console trusts no longer exists: 1' in text
    assert 'FileGuard-Admins' in text


def test_the_directory_events_are_in_the_workbook_too(app, client):
    from app import ad_alerts

    ad_alerts.save({'enabled': True, 'watch': [4728]}, 'admin')
    forward()
    sheets = dict(report.detail_rows(report.summary()))
    assert [4728, 'An account was added to a group', 1, 1] in sheets['Directory events']
    assert any(
        row[0] == 'NILEHOPE\\helpdesk' and row[1] == 4728 and row[2] == 'FileGuard Admins'
        for row in sheets['Directory alerts']
    )
    assert 'Directory hygiene' in sheets


# --- the report in Arabic -----------------------------------------------------------


def test_the_language_defaults_to_english_and_is_validated(app, client):
    assert report.current()['language'] == 'en'
    with pytest.raises(ValueError):
        report.save({**report.current(), 'language': 'fr'}, 'admin')
    saved = report.save({**report.current(), 'language': 'ar'}, 'admin')
    assert saved['language'] == 'ar'


def test_the_arabic_report_carries_the_same_numbers(app, client):
    device = add_device()
    add_recovery(device, 'version_captured', count=3, size=2 * 1024 * 1024)
    add_recovery(device, 'restored', count=2)
    data = report.summary()
    text = report.body_ar(data)
    assert 'تقرير FileGuard الأسبوعي' in text
    assert 'نسخ محفوظة من الملفات المتغيّرة أو المحذوفة: 3' in text
    assert 'استعادات تمّت وتأكّدت: 2' in text
    assert 'المساحة التي تشغلها هذه النسخ: 6.0 MB' in text
    assert 'ليست تأكيدًا لحذف' in text


def test_the_arabic_report_speaks_about_the_directory_too(app, client):
    from app import ad_alerts

    ad_alerts.save({'enabled': True, 'watch': [4728]}, 'admin')
    forward()
    text = report.body_ar(report.summary())
    assert 'الدليل (Active Directory)' in text
    assert 'منها 1 أنتج تنبيهًا' in text


def test_both_sends_english_first_then_arabic(app, client):
    text = report.body_for(report.summary(), 'both')
    assert text.index('FileGuard weekly report') < text.index('تقرير FileGuard الأسبوعي')


def test_an_arabic_report_is_mailed_with_an_arabic_subject(app, client):
    headers = sign_in(client)
    configure_smtp(client, headers)
    report.save({**report.current(), 'language': 'ar'}, 'admin')
    mailbox = Mailbox()
    assert report.send(mailbox, force=True)['sent'] is True
    message = mailbox.messages[0]
    assert message['subject'].startswith('تقرير FileGuard الأسبوعي')
    assert 'ما تم حمايته' in message['body']


def test_the_arabic_report_names_the_month_so_the_date_cannot_flip(app, client):
    data = report.summary()
    text = report.body_ar(data)
    year, month, day = (int(part) for part in data['start'][:10].split('-'))
    assert f"{day} {report.AR_MONTH_NAMES[month]} {year}" in text
    assert f"من {day} {report.AR_MONTH_NAMES[month]} {year}" in text


def test_the_report_names_failed_copies_restores_and_silent_machines(app):
    now = audit.now()
    db.q('INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)',
         ('HOSP-FILESRV01', 'hash', now, now))
    db.q('INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)',
         ('HOSP-FILESRV02', 'hash2', now, '2020-01-01T00:00:00Z'))
    device = db.q("SELECT id FROM devices WHERE hostname='HOSP-FILESRV01'", one=True)['id']
    for key, kind in (('f1', 'scan_failed'), ('f2', 'restore_failed')):
        db.q(
            'INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,message) '
            'VALUES (?,?,?,?,?,?)',
            (key, now, device, kind, 'D:\\Shares\\Patients\\p-1.pdf', 'failed'),
        )
    data = report.summary()
    assert data['failed_copies'] == 1
    assert data['failed_restores'] == 1
    assert data['silent_machines'] == 1
    english = report.body(data)
    assert 'Copies that could not be made: 1' in english
    assert 'Restores that failed: 1' in english
    assert 'Silent now: 1 of 2' in english
    arabic = report.body_ar(data)
    assert 'نسخ تعذّر أخذها: 1' in arabic
    assert 'استعادات فشلت: 1' in arabic


def test_the_weekly_report_can_be_taken_as_a_document(app, client):
    """The email is unchanged; this is the copy that can be filed or printed."""
    headers = sign_in(client, 'admin')
    pdf = client.get('/api/console/report/pdf', headers=headers)
    assert pdf.status_code == 200
    assert pdf.data.startswith(b'%PDF')
    assert 'attachment; filename="fileguard-weekly-' in pdf.headers['Content-Disposition']
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='report.export'", one=True)['c'] == 1
