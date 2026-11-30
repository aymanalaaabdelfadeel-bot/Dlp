"""Removable drives: a stick that appears is news, and files landing on it are the story."""

import pytest
from app import audit, db, removable


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def write_events(count, volume='E:', user='NILEHOPE\\ahmed'):
    return [
        {
            'ts': audit.now(),
            'path': f'{volume}\\Patients\\scan-{index}.pdf',
            'user': user,
            'action': 'WriteData',
        }
        for index in range(count)
    ]


def test_it_ships_on_with_a_five_file_threshold(app):
    settings = removable.current()
    assert settings['enabled'] is True
    assert settings['alert_on_connect'] is True
    assert settings['min_files'] == 5
    assert settings['window_minutes'] == 10


def test_a_new_drive_is_reported_once(app):
    result = removable.connect('HOSP-FILESRV01', {'volume': 'E:', 'label': 'KINGSTON', 'serial': '1A2B'})
    assert result['new'] is True and result['alerted'] is True
    alert = db.q("SELECT * FROM security_alerts WHERE kind='removable_connect'", one=True)
    assert 'E:' in alert['detail'] and 'KINGSTON' in alert['detail']
    again = removable.connect('HOSP-FILESRV01', {'volume': 'E:', 'label': 'KINGSTON', 'serial': '1A2B'})
    assert again['new'] is False
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)['c'] == 1


def test_the_same_letter_with_a_new_stick_is_a_new_drive(app):
    removable.connect('HOSP-FILESRV01', {'volume': 'E:', 'label': 'KINGSTON', 'serial': '1A2B'})
    result = removable.connect('HOSP-FILESRV01', {'volume': 'E:', 'label': 'SANDISK', 'serial': '9Z9Z'})
    assert result['new'] is True
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)['c'] == 2


def test_an_expected_drive_stays_quiet(app):
    removable.save({**removable.current(), 'allow_devices': ['IT-BACKUP']}, 'admin')
    result = removable.connect('HOSP-FILESRV01', {'volume': 'F:', 'label': 'IT-BACKUP', 'serial': '77'})
    assert result['recorded'] is True and result['alerted'] is False
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)['c'] == 0


def test_connect_reports_can_be_switched_off(app):
    removable.save({**removable.current(), 'alert_on_connect': False}, 'admin')
    removable.connect('HOSP-FILESRV01', {'volume': 'E:', 'label': 'X', 'serial': '1'})
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)['c'] == 0


def test_files_landing_on_a_known_drive_are_counted_and_reported(app):
    removable.connect('HOSP-FILESRV01', {'volume': 'E:', 'label': 'KINGSTON', 'serial': '1A2B'})
    db.q("DELETE FROM security_alerts")
    removable.inspect_events('HOSP-FILESRV01', write_events(6))
    alert = db.q("SELECT * FROM security_alerts WHERE kind='removable_write'", one=True)
    assert alert and '6 file(s)' in alert['detail'] and 'E:' in alert['detail']
    assert db.q("SELECT COUNT(*) AS c FROM removable_writes", one=True)['c'] == 6


def test_one_file_copied_five_times_is_one_file(app):
    """F-07: the threshold counted event rows, so one file written repeatedly looked like a copy."""
    removable.connect('HOSP-FILESRV01', {'volume': 'E:', 'label': 'STICK', 'size_mb': 8000})
    # Two different files, one of them written eight more times: two files, not ten events.
    removable.inspect_events('HOSP-FILESRV01', write_events(2, volume='E:'))
    repeated = [write_events(1, volume='E:')[0] for _ in range(8)]
    removable.inspect_events('HOSP-FILESRV01', repeated)
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts WHERE kind='removable_write'", one=True)['c'] == 0
    assert db.q("SELECT COUNT(*) AS c FROM removable_writes", one=True)['c'] == 10
    # Five different files by one account are still a copy.
    removable.inspect_events('HOSP-FILESRV01', write_events(5, volume='E:'))
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts WHERE kind='removable_write'", one=True)['c'] == 1


def test_a_few_files_are_not_a_copy(app):
    removable.connect('HOSP-FILESRV01', {'volume': 'E:', 'label': 'KINGSTON', 'serial': '1A2B'})
    db.q("DELETE FROM security_alerts")
    removable.inspect_events('HOSP-FILESRV01', write_events(3))
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)['c'] == 0


def test_a_volume_the_console_never_heard_of_is_ignored(app):
    removable.inspect_events('HOSP-FILESRV01', write_events(9, volume='G:'))
    assert db.q("SELECT COUNT(*) AS c FROM removable_writes", one=True)['c'] == 0


def test_an_allowlisted_account_is_not_counted(app):
    removable.connect('HOSP-FILESRV01', {'volume': 'E:', 'label': 'KINGSTON', 'serial': '1A2B'})
    removable.save({**removable.current(), 'allow_accounts': ['NILEHOPE\\svc-veeam']}, 'admin')
    removable.inspect_events('HOSP-FILESRV01', write_events(9, user='NILEHOPE\\svc-veeam'))
    assert db.q("SELECT COUNT(*) AS c FROM removable_writes", one=True)['c'] == 0


def test_the_cooldown_holds_a_second_copy_report_back(app):
    removable.connect('HOSP-FILESRV01', {'volume': 'E:', 'label': 'KINGSTON', 'serial': '1A2B'})
    removable.inspect_events('HOSP-FILESRV01', write_events(6))
    removable.inspect_events('HOSP-FILESRV01', write_events(6))
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts WHERE kind='removable_write'", one=True)['c'] == 1


def test_switching_it_off_stops_both_halves(app):
    removable.save({**removable.current(), 'enabled': False}, 'admin')
    result = removable.connect('HOSP-FILESRV01', {'volume': 'E:', 'label': 'X', 'serial': '1'})
    assert result['recorded'] is False
    removable.inspect_events('HOSP-FILESRV01', write_events(9))
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts", one=True)['c'] == 0


def test_save_rejects_what_cannot_work(app):
    settings = removable.current()
    with pytest.raises(ValueError, match='1-10000'):
        removable.save({**settings, 'min_files': 0}, 'admin')
    with pytest.raises(ValueError, match='1-1440'):
        removable.save({**settings, 'window_minutes': 0}, 'admin')
    with pytest.raises(ValueError, match='15-10080'):
        removable.save({**settings, 'cooldown_minutes': 5}, 'admin')
    with pytest.raises(ValueError, match='drive letter'):
        removable.connect('HOSP-FILESRV01', {'volume': 'USB-STICK'})


def test_the_console_saves_it(app, client):
    session = client.get('/api/console/session').json
    login = client.post(
        '/api/console/login', json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert login.status_code == 200, login.json
    token = login.json['csrf']
    page = client.get('/api/console/removable').json
    assert page['settings']['min_files'] == 5
    saved = client.post(
        '/api/console/removable',
        json={**page['settings'], 'min_files': 12, 'allow_devices': ['IT-BACKUP']},
        headers={'X-CSRF-Token': token},
    )
    assert saved.status_code == 200, saved.json
    assert saved.json['settings']['min_files'] == 12
    assert saved.json['settings']['allow_devices'] == ['IT-BACKUP']
