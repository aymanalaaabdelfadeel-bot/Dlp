import pytest
from app import usage_settings


def test_defaults_scan_daily_after_two(app):
    with app.app_context():
        settings = usage_settings.current()
        assert settings['enabled'] is True
        assert settings['interval_hours'] == 24 and settings['start_hour'] == 2
        assert 'System Volume Information' in settings['exclude_names']


def test_save_validates_and_audits(app):
    with app.app_context():
        saved = usage_settings.save(
            {'enabled': False, 'interval_hours': 6, 'start_hour': 23,
             'exclude_names': ['$RECYCLE.BIN', ' tmp ', '$recycle.bin']}, 'it.supervisor')
        assert saved['enabled'] is False and saved['interval_hours'] == 6
        assert saved['start_hour'] == 23
        assert saved['exclude_names'] == ['$RECYCLE.BIN', 'tmp'], 'duplicates are folded, case-insensitively'
        from app import db
        entry = db.q("SELECT * FROM audit WHERE action='usage.settings.save' ORDER BY id DESC", one=True)
        assert entry['actor'] == 'it.supervisor'
        assert entry['target'] == 'share scan'


def test_bad_values_are_refused(app):
    with app.app_context():
        with pytest.raises(ValueError, match='between 1 and 168'):
            usage_settings.save({'interval_hours': 0}, 'admin')
        with pytest.raises(ValueError, match='between 0 and 23'):
            usage_settings.save({'start_hour': 24}, 'admin')
        with pytest.raises(ValueError, match='not a path'):
            usage_settings.save({'exclude_names': ['C:\\Temp']}, 'admin')
        with pytest.raises(ValueError, match='whole number'):
            usage_settings.save({'interval_hours': 'often'}, 'admin')


def test_the_agent_gets_the_schedule_and_its_last_scan(app):
    with app.app_context():
        from app import audit, db
        db.q("INSERT INTO devices (hostname, ring, api_key_hash, created_at) VALUES (?,?,?,?)",
             ('HOSP-FILESRV01', 'pilot', 'x', audit.now()))
        device = db.q("SELECT * FROM devices WHERE hostname=?", ('HOSP-FILESRV01',), one=True)
        handed = usage_settings.for_agent(device)
        assert handed['enabled'] is True and handed['interval_hours'] == 24
        assert handed['last_scan_finished'] == '', 'never scanned yet'
        db.q("INSERT INTO usage_scans (device_id,root,started_at,finished_at,errors,owner_count,"
             "file_count,byte_count) VALUES (?,?,?,?,?,?,?,?)",
             (device['id'], r'\\HOSP-FILESRV01\Finance', '2026-11-29T01:00:00Z',
              '2026-11-29T01:40:00Z', '', 3, 10, 100))
        assert usage_settings.for_agent(device)['last_scan_finished'] == '2026-11-29T01:40:00Z'
