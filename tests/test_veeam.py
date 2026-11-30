"""The Veeam feed: what it reads, what it keeps, and the fields it refuses to guess at."""

import json

import pytest
from app import db, veeam

SAMPLE = {
    "data": [
        {
            "id": "job-1",
            "name": "File servers nightly",
            "type": "Backup",
            "status": "Stopped",
            "lastResult": {
                "status": "Success",
                "startTime": "2026-11-30T01:00:00Z",
                "endTime": "2026-11-30T01:42:30Z",
            },
            "schedule": {"type": "Daily", "time": "01:00"},
            "nextRun": "2026-12-01T01:00:00Z",
            "repositoryUid": "repo-9",
            "description": "all file servers",
            "objectsCount": 4,
        },
        {
            "id": "job-2",
            "name": "Radiology archive",
            "type": "Backup Copy",
            "status": "Stopped",
            "lastResult": {
                "status": "Failed",
                "startTime": "2026-11-30T02:00:00Z",
                "endTime": "2026-11-30T02:00:40Z",
            },
            "schedule": {"type": "Daily", "time": "02:00"},
            "brandNewVeeamField": "something we have not seen",
        },
    ]
}


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def test_it_ships_off_with_a_readable_default(app):
    settings = veeam.current()
    assert settings['enabled'] is False
    assert settings['poll_minutes'] == 30
    assert settings['password_set'] is False


def test_it_reads_a_job_list_and_lists_the_fields_it_did_not_recognise(app):
    jobs, unknown = veeam.parse_jobs(SAMPLE)
    assert [job['name'] for job in jobs] == ['File servers nightly', 'Radiology archive']
    first = jobs[0]
    assert first['last_result'] == 'Success'
    assert first['duration_seconds'] == 2550
    assert first['next_run'] == '2026-12-01T01:00:00Z'
    assert json.loads(first['schedule'])['time'] == '01:00'
    # The field nobody has seen is reported, not stored as if it meant something.
    assert 'brandNewVeeamField' in unknown


def test_what_it_stores_is_what_the_page_and_the_report_read(app):
    jobs, unknown = veeam.parse_jobs(SAMPLE)
    assert veeam.store(jobs, unknown) == 2
    summary = veeam.summary()
    assert summary['jobs'] == 2
    assert summary['failed'] == 1
    assert summary['success'] == 1
    assert summary['unknown_fields'] == ['brandNewVeeamField']
    # A failed job sorts first: the page opens on what went wrong.
    assert summary['rows'][0]['name'] == 'Radiology archive'
    assert [job['name'] for job in veeam.failed()] == ['Radiology archive']
    assert summary['last_poll'] != ''


def test_a_second_poll_updates_rather_than_duplicates(app):
    jobs, unknown = veeam.parse_jobs(SAMPLE)
    veeam.store(jobs, unknown)
    changed = json.loads(json.dumps(SAMPLE))
    changed['data'][1]['lastResult']['status'] = 'Success'
    jobs, unknown = veeam.parse_jobs(changed)
    veeam.store(jobs, unknown)
    assert db.q("SELECT COUNT(*) AS c FROM veeam_jobs", one=True)['c'] == 2
    assert veeam.summary()['failed'] == 0


def test_the_address_and_the_cadence_are_validated(app):
    with pytest.raises(ValueError, match='must start with https'):
        veeam.save({'enabled': True, 'base_url': 'veeam01:9419'}, 'admin')
    with pytest.raises(ValueError, match='before switching the feed on'):
        veeam.save({'enabled': True, 'base_url': ''}, 'admin')
    with pytest.raises(ValueError, match='5-1440'):
        veeam.save({'enabled': False, 'base_url': 'https://veeam01:9419', 'poll_minutes': 1}, 'admin')
    saved = veeam.save(
        {'enabled': True, 'base_url': 'https://veeam01:9419/', 'username': 'svc-fileguard',
         'poll_minutes': 60}, 'admin'
    )
    assert saved['base_url'] == 'https://veeam01:9419'
    assert saved['enabled'] is True
    entry = db.q("SELECT * FROM audit WHERE action='veeam.settings.save'", one=True)
    assert entry is not None


def test_a_poll_without_a_password_says_so_and_never_pretends(app, monkeypatch):
    monkeypatch.delenv(veeam.PASSWORD_ENV, raising=False)
    veeam.save({'enabled': True, 'base_url': 'https://veeam01:9419', 'username': 'svc'}, 'admin')
    result = veeam.poll_once()
    assert result is not None and veeam.PASSWORD_ENV in result['error']
    entry = db.q("SELECT * FROM audit WHERE action='veeam.poll'", one=True)
    assert entry is not None and entry['target'] == 'failed'


REPORT_BODY = """Veeam Backup & Replication
Job name: File servers nightly
Job status: Failed
Start time: 11/30/2026 1:00:00 AM
End time: 11/30/2026 1:04:12 AM
Duration: 0:04:12
Retention policy: 14 days
"""


def test_a_job_report_email_is_read_as_one_job(app):
    jobs, unknown = veeam.parse_report("[Failed] File servers nightly", REPORT_BODY)
    job = jobs[0]
    assert job['name'] == 'File servers nightly'
    assert job['last_result'] == 'Failed'
    assert job['duration_seconds'] == 252
    assert job['last_run'].startswith('11/30/2026')
    # A line nobody recognises is reported, not silently dropped.
    assert 'Retention policy' in unknown


def test_the_subject_carries_the_name_and_the_result_when_the_body_is_thin(app):
    jobs, _ = veeam.parse_report("Job 'Radiology archive' finished with Success", "Duration: 1:02:03")
    assert jobs[0]['name'] == 'Radiology archive'
    assert jobs[0]['last_result'] == 'Success'
    assert jobs[0]['duration_seconds'] == 3723


def test_an_email_report_lands_in_the_same_job_list_as_the_api(app):
    veeam.ingest_report('[Failed] File servers nightly', REPORT_BODY, 'admin')
    summary = veeam.summary()
    assert summary['failed'] == 1
    assert summary['rows'][0]['name'] == 'File servers nightly'
    entry = db.q("SELECT * FROM audit WHERE action='veeam.report'", one=True)
    assert entry is not None and entry['target'] == 'File servers nightly'
    with pytest.raises(ValueError, match='does not name the job'):
        veeam.ingest_report('', '', 'admin')


def test_the_console_reads_the_settings_the_jobs_and_a_pasted_report(app, client):
    session = client.get('/api/console/session').json
    login = client.post(
        '/api/console/login', json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    token = login.json['csrf']
    page = client.get('/api/console/veeam').json
    assert page['settings']['poll_minutes'] == 30
    assert page['password_env'] == 'FC_VEEAM_PASSWORD'
    saved = client.post(
        '/api/console/veeam',
        json={'enabled': True, 'base_url': 'https://veeam01:9419', 'username': 'svc-fileguard',
              'poll_minutes': 60},
        headers={'X-CSRF-Token': token},
    )
    assert saved.status_code == 200, saved.json
    pasted = client.post(
        '/api/console/veeam/report', json={'subject': '[Failed] File servers nightly', 'body': REPORT_BODY},
        headers={'X-CSRF-Token': token},
    )
    assert pasted.status_code == 200, pasted.json
    assert pasted.json['summary']['failed'] == 1


def test_a_failed_job_alerts_once_and_comes_back_when_it_recovers(app):
    veeam.save({'enabled': True, 'base_url': 'https://veeam01:9419', 'username': 'svc'}, 'admin')
    jobs, unknown = veeam.parse_jobs(SAMPLE)
    veeam.store(jobs, unknown)
    assert veeam.check_once() == 1
    alert = db.q("SELECT * FROM security_alerts WHERE kind='veeam_job_failed'", one=True)
    assert alert is not None
    assert 'Radiology archive' in alert['detail']
    assert alert['notified'] == 'console only'  # no SMTP password in the test environment
    # The same failure does not alert twice.
    assert veeam.check_once() == 0
    # A recovery clears the mark, so a later failure is news again.
    fixed = json.loads(json.dumps(SAMPLE))
    fixed['data'][1]['lastResult']['status'] = 'Success'
    jobs, unknown = veeam.parse_jobs(fixed)
    veeam.store(jobs, unknown)
    assert veeam.check_once() == 0
    broken = json.loads(json.dumps(SAMPLE))
    veeam.store(*veeam.parse_jobs(broken))
    assert veeam.check_once() == 1


def test_the_morning_note_and_the_weekly_report_name_the_failed_jobs(app):
    from app import digest, report

    veeam.save({'enabled': True, 'base_url': 'https://veeam01:9419', 'username': 'svc'}, 'admin')
    veeam.store(*veeam.parse_jobs(SAMPLE))
    note = digest.summary()
    assert note['veeam_failed'] == ['Radiology archive']
    english = digest.body(note)
    assert 'Veeam jobs that failed: 1' in english
    assert 'Radiology archive' in english
    arabic = digest.body_ar(note)
    assert 'جوبات Veeam فاشلة: 1' in arabic
    week = report.summary()
    assert week['veeam_jobs'] == 2 and week['veeam_failed'] == 1
    assert 'Veeam backup jobs: 2 in all, 1 failed' in report.body(week)
