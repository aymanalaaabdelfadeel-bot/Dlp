"""Sensitive file names: names only, counted per account, reported as a volume."""

import pytest
from app import audit, db, sensitive


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def events(count, name='patient-list-{i}.xlsx', user='NILEHOPE\\ahmed', action='ReadData'):
    return [
        {'ts': audit.now(), 'path': f'D:\\Shares\\Patients\\{name.format(i=index)}',
         'user': user, 'action': action}
        for index in range(count)
    ]


def test_it_ships_on_with_the_obvious_names(app):
    settings = sensitive.current()
    assert settings['enabled'] is True
    assert 'patient' in settings['patterns'] and 'salary' in settings['patterns']
    assert settings['min_files'] == 10


def test_a_name_is_matched_not_a_path(app):
    settings = sensitive.current()
    assert sensitive.matches('patient-list.xlsx', settings) == 'patient'
    assert sensitive.matches('invoice-2026.pdf', settings) is None
    # The folder is not read: a neutral file inside a folder called Patients is not a hit.
    sensitive.inspect_events(
        'HOSP-FILESRV01',
        [{'ts': audit.now(), 'path': 'D:\\Shares\\Patients\\invoice-2026.pdf',
          'user': 'NILEHOPE\\ahmed', 'action': 'ReadData'}],
    )
    assert db.q("SELECT COUNT(*) AS c FROM sensitive_hits", one=True)['c'] == 0


def test_a_regular_expression_pattern_works(app):
    settings = sensitive.save(
        {**sensitive.current(), 'patterns': ['patient', 're:^\\d{14}-']}, 'admin'
    )
    assert sensitive.matches('20260101123456-scan.pdf', settings) == 're:^\\d{14}-'
    with pytest.raises(ValueError, match='regular expression'):
        sensitive.save({**sensitive.current(), 'patterns': ['re:[unclosed']}, 'admin')


def test_ten_patient_files_by_one_account_is_reported(app):
    sensitive.inspect_events('HOSP-FILESRV01', events(10))
    alert = db.q("SELECT * FROM security_alerts WHERE kind='sensitive_access'", one=True)
    assert alert and '10 sensitive file(s)' in alert['detail']
    assert 'patient (10)' in alert['detail']
    assert db.q("SELECT COUNT(*) AS c FROM sensitive_hits", one=True)['c'] == 10


def test_one_file_saved_fifty_times_is_one_file(app):
    """F-07: the threshold counted event rows, so a single document saved repeatedly raised an alert."""
    sensitive.inspect_events('HOSP-FILESRV01', events(50, name='patient-list.xlsx'))
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)['c'] == 0
    assert db.q("SELECT COUNT(*) AS c FROM sensitive_hits", one=True)['c'] == 50
    # Ten different files by the same account are still a pattern.
    sensitive.inspect_events('HOSP-FILESRV01', events(10))
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)['c'] == 1


def test_a_ward_round_stays_quiet(app):
    sensitive.inspect_events('HOSP-FILESRV01', events(4))
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)['c'] == 0


def test_the_cooldown_holds_a_second_report_back(app):
    sensitive.inspect_events('HOSP-FILESRV01', events(12))
    sensitive.inspect_events('HOSP-FILESRV01', events(12))
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)['c'] == 1


def test_an_allowlisted_account_is_not_counted(app):
    sensitive.save({**sensitive.current(), 'allow_accounts': ['NILEHOPE\\hr.team']}, 'admin')
    sensitive.inspect_events('HOSP-FILESRV01', events(20, user='NILEHOPE\\hr.team'))
    assert db.q("SELECT COUNT(*) AS c FROM sensitive_hits", one=True)['c'] == 0


def test_switching_it_off_stops_the_counting(app):
    sensitive.save({**sensitive.current(), 'enabled': False}, 'admin')
    sensitive.inspect_events('HOSP-FILESRV01', events(20))
    assert db.q("SELECT COUNT(*) AS c FROM sensitive_hits", one=True)['c'] == 0


def test_save_rejects_what_cannot_work(app):
    settings = sensitive.current()
    with pytest.raises(ValueError, match='1-10000'):
        sensitive.save({**settings, 'min_files': 0}, 'admin')
    with pytest.raises(ValueError, match='15-10080'):
        sensitive.save({**settings, 'cooldown_minutes': 1}, 'admin')
    with pytest.raises(ValueError, match='not a path'):
        sensitive.save({**settings, 'patterns': ['D:\\Shares\\patient']}, 'admin')
    with pytest.raises(ValueError, match='at most 60'):
        sensitive.save({**settings, 'patterns': [f'name{i}' for i in range(61)]}, 'admin')


def test_the_console_saves_it(app, client):
    session = client.get('/api/console/session').json
    login = client.post(
        '/api/console/login', json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert login.status_code == 200, login.json
    token = login.json['csrf']
    page = client.get('/api/console/sensitive').json
    assert page['settings']['min_files'] == 10
    saved = client.post(
        '/api/console/sensitive',
        json={**page['settings'], 'patterns': ['patient', 'passport'], 'min_files': 25},
        headers={'X-CSRF-Token': token},
    )
    assert saved.status_code == 200, saved.json
    assert saved.json['settings']['patterns'] == ['patient', 'passport']
    assert saved.json['settings']['min_files'] == 25
