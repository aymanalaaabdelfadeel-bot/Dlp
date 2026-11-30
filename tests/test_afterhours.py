"""After-hours access: the hospital's clock, a file count, a cooldown and two allowlists."""

from datetime import datetime, timedelta, timezone

import pytest
from app import afterhours, db

# A Wednesday, 03:00 in Cairo (UTC+2), so a weekend test has room on both sides.
WEDNESDAY_3AM = "2026-11-25T01:00:00Z"


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def add_events(count, when=WEDNESDAY_3AM, user='NILEHOPE\\ahmed', device='HOSP-FILESRV01'):
    for index in range(count):
        db.q(
            'INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)',
            (when, user, device, 'ReadData', f'D:\\Shares\\Patients\\p-{index}.pdf', 'allowed'),
        )


def recent_now(seconds_ago=60):
    """The scan only looks at the last 15 minutes, so tests write events close to now."""
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)).strftime(
        '%Y-%m-%dT%H:%M:%SZ'
    )


def quiet_hours_everywhere():
    """Make the current moment 'outside working hours' whatever hour the suite runs at."""
    now = datetime.now(timezone.utc)
    settings = afterhours.current()
    local_hour = afterhours.local_moment(settings, now.strftime('%Y-%m-%dT%H:%M:%SZ')).hour
    return afterhours.save(
        {
            **{key: settings[key] for key in (
                'enabled', 'timezone', 'weekend_days', 'weekend_all_day', 'min_files',
                'cooldown_minutes', 'allow_accounts', 'allow_machines')},
            'work_start_hour': (local_hour + 1) % 24,
            'work_end_hour': (local_hour + 2) % 24,
        },
        'admin',
    )


def test_it_ships_on_with_the_egyptian_weekend(app):
    settings = afterhours.current()
    assert settings['enabled'] is True
    assert settings['weekend_days'] == [4, 5], 'Friday and Saturday'
    assert settings['work_start_hour'] == 8 and settings['work_end_hour'] == 19
    assert settings['timezone'] == 'Africa/Cairo'
    assert settings['min_files'] == 5


def test_the_window_is_read_in_the_hospitals_clock(app):
    settings = afterhours.current()
    # 01:00 UTC is 03:00 in Cairo: outside 08:00-19:00.
    assert afterhours.outside_working_hours(settings, WEDNESDAY_3AM) == (True, 'outside working hours')
    # 09:00 UTC is 11:00 in Cairo: inside the working day.
    assert afterhours.outside_working_hours(settings, '2026-11-25T09:00:00Z')[0] is False
    # Friday 12:00 Cairo is the weekend.
    assert afterhours.outside_working_hours(settings, '2026-11-27T10:00:00Z') == (True, 'weekend')


def test_a_working_day_that_crosses_midnight(app):
    settings = afterhours.save(
        {**afterhours.current(), 'work_start_hour': 22, 'work_end_hour': 6}, 'admin'
    )
    assert afterhours.outside_working_hours(settings, '2026-11-25T21:00:00Z')[0] is False  # 23:00
    assert afterhours.outside_working_hours(settings, '2026-11-25T01:00:00Z')[0] is False  # 03:00
    assert afterhours.outside_working_hours(settings, '2026-11-25T11:00:00Z')[0] is True  # 13:00


def test_a_night_of_reading_alerts_once_and_says_what_it_saw(app):
    quiet_hours_everywhere()
    add_events(6, when=recent_now())
    result = afterhours.check_once(sender=lambda *args: None)
    assert result == {'detected': 1, 'mailed': 0}
    alert = db.q("SELECT * FROM security_alerts WHERE kind='afterhours'", one=True)
    assert 'NILEHOPE\\ahmed' in alert['detail'] and '6 file(s)' in alert['detail']
    assert 'outside working hours' in alert['detail']
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='afterhours.detected'", one=True)['c'] == 1


def test_the_cooldown_holds_a_repeat_back(app):
    quiet_hours_everywhere()
    add_events(6, when=recent_now())
    afterhours.check_once(sender=lambda *args: None)
    add_events(3, when=recent_now(30))
    assert afterhours.check_once(sender=lambda *args: None)['detected'] == 0
    assert db.q("SELECT COUNT(*) AS c FROM security_alerts WHERE kind='afterhours'", one=True)['c'] == 1


def test_a_few_files_are_a_night_shift_not_a_report(app):
    quiet_hours_everywhere()
    add_events(2, when=recent_now())
    assert afterhours.check_once(sender=lambda *args: None)['detected'] == 0


def test_an_allowlisted_account_or_machine_stays_quiet(app):
    settings = quiet_hours_everywhere()
    afterhours.save(
        {**settings, 'allow_accounts': ['NILEHOPE\\svc-veeam'], 'allow_machines': ['HOSP-BACKUP01']},
        'admin',
    )
    add_events(9, when=recent_now(), user='NILEHOPE\\svc-veeam')
    add_events(9, when=recent_now(), user='NILEHOPE\\radiology', device='HOSP-BACKUP01')
    assert afterhours.check_once(sender=lambda *args: None)['detected'] == 0


def test_daytime_work_is_never_reported(app):
    settings = afterhours.current()
    afterhours.save({**settings, 'enabled': True, 'weekend_days': [], 'min_files': 1}, 'admin')
    moment = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    local_hour = afterhours.local_moment(afterhours.current(), moment).hour
    # The window spans the hour on either side: the events are stamped a minute back, so a test that
    # happens to run just after the hour must not fall outside its own working day.
    afterhours.save(
        {**afterhours.current(), 'work_start_hour': (local_hour - 1) % 24,
         'work_end_hour': (local_hour + 2) % 24},
        'admin',
    )
    add_events(20, when=recent_now())
    assert afterhours.check_once(sender=lambda *args: None)['detected'] == 0


def test_it_can_be_switched_off(app):
    afterhours.save({**afterhours.current(), 'enabled': False}, 'admin')
    add_events(20, when=recent_now())
    result = afterhours.check_once(sender=lambda *args: None)
    assert result['detected'] == 0 and 'off' in result['skipped']


def test_save_rejects_what_cannot_work(app):
    settings = afterhours.current()
    with pytest.raises(ValueError, match='differ'):
        afterhours.save({**settings, 'work_start_hour': 8, 'work_end_hour': 8}, 'admin')
    with pytest.raises(ValueError, match='time zone'):
        afterhours.save({**settings, 'timezone': 'Cairo time'}, 'admin')
    with pytest.raises(ValueError, match='1-5000'):
        afterhours.save({**settings, 'min_files': 0}, 'admin')
    with pytest.raises(ValueError, match='15-10080'):
        afterhours.save({**settings, 'cooldown_minutes': 2}, 'admin')
    with pytest.raises(ValueError, match='weekday numbers'):
        afterhours.save({**settings, 'weekend_days': ['Friday']}, 'admin')


def test_the_console_saves_it(app, client):
    session = client.get('/api/console/session').json
    login = client.post(
        '/api/console/login', json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert login.status_code == 200, login.json
    token = login.json['csrf']
    page = client.get('/api/console/afterhours').json
    assert page['settings']['weekend_days'] == [4, 5]
    saved = client.post(
        '/api/console/afterhours',
        json={**page['settings'], 'min_files': 12, 'weekend_days': [5, 6]},
        headers={'X-CSRF-Token': token},
    )
    assert saved.status_code == 200, saved.json
    assert saved.json['settings']['min_files'] == 12
    assert saved.json['settings']['weekend_days'] == [5, 6]


def test_a_night_shift_is_judged_against_its_own_hours(app):
    settings = afterhours.current()
    afterhours.save(
        {
            **settings,
            'weekend_days': [],
            'min_files': 1,
            'overrides': [
                {'account': 'NILEHOPE\\mona', 'work_start_hour': 19, 'work_end_hour': 7,
                 'weekend_days': [], 'note': 'night shift'}
            ],
        },
        'admin',
    )
    saved = afterhours.current()
    assert saved['overrides'][0]['account'] == 'NILEHOPE\\mona'
    assert afterhours.outside_working_hours(saved, WEDNESDAY_3AM) == (True, 'outside working hours')
    assert afterhours.outside_working_hours(saved, WEDNESDAY_3AM, 'NILEHOPE\\mona')[0] is False
    assert afterhours.outside_working_hours(saved, '2026-11-25T09:00:00Z', 'NILEHOPE\\mona')[0] is True


def test_a_night_shift_working_its_own_hours_does_not_alert(app):
    settings = quiet_hours_everywhere()
    # A shift that covers the hour the suite is running in, rather than "0 to 23": the end hour is
    # exclusive, so a 0-23 shift is off the clock between 23:00 and midnight and this test failed
    # whenever CI ran in that hour.
    local_hour = afterhours.local_moment(
        settings, datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    ).hour
    afterhours.save(
        {**settings, 'overrides': [
            {'account': 'NILEHOPE\\mona', 'work_start_hour': local_hour,
             'work_end_hour': (local_hour + 1) % 24, 'weekend_days': [], 'note': 'always on'}
        ]},
        'admin',
    )
    add_events(8, when=recent_now(), user='NILEHOPE\\mona')
    assert afterhours.check_once(sender=lambda *args: None)['detected'] == 0


def test_an_override_needs_one_shift_per_account(app):
    settings = afterhours.current()
    with pytest.raises(ValueError, match='two shifts'):
        afterhours.save(
            {**settings, 'overrides': [
                {'account': 'NILEHOPE\\mona', 'work_start_hour': 19, 'work_end_hour': 7},
                {'account': 'nilehope\\MONA', 'work_start_hour': 20, 'work_end_hour': 8},
            ]},
            'admin',
        )
    with pytest.raises(ValueError, match='needs an account'):
        afterhours.save({**settings, 'overrides': [{'account': '', 'work_start_hour': 19}]}, 'admin')
    with pytest.raises(ValueError, match='differ'):
        afterhours.save(
            {**settings, 'overrides': [
                {'account': 'NILEHOPE\\mona', 'work_start_hour': 7, 'work_end_hour': 7}
            ]},
            'admin',
        )
