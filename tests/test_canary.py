import pytest
from app import audit, canary, db, response, signals


def add_device(hostname='HOSP-FILESRV01'):
    db.q("INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
         (hostname, 'z' * 64, audit.now(), audit.now()))
    db.q("INSERT INTO folders (path,state,target_os,target_host) VALUES (?,?,?,?)",
         (r'\\HOSP-FILESRV01\Finance', 'Monitored', 'windows', hostname))
    db.q("INSERT INTO folders (path,state,target_os,target_host) VALUES (?,?,?,?)",
         (r'\\HOSP-FILESRV01\Scans', 'Monitored', 'windows', hostname))


def no_backup_window():
    response.save({'auto_respond': True, 'cut_smb': True, 'disable_ad': True,
                   'allow_accounts': '', 'allow_machines': '', 'backup_window_enabled': False,
                   'backup_start_hour': 20, 'backup_end_hour': 6}, 'admin')


def test_planting_queues_one_command_per_share_and_name(app):
    with app.app_context():
        add_device()
        app.config['ENABLE_REMOTE_COMMANDS'] = True
        folders = [r'\\HOSP-FILESRV01\Finance', r'\\HOSP-FILESRV01\Scans']
        canary.save({'enabled': True, 'names': ['Payroll-2026.xlsx', 'Salaries.xlsx']}, 'admin')
        assert canary.plant('HOSP-FILESRV01', 'admin', folders) == 4
        assert canary.plant('HOSP-FILESRV01', 'admin', folders) == 0, 'already queued, so nothing twice'
        rows = canary.listing('HOSP-FILESRV01')
        assert len(rows) == 4 and {row['state'] for row in rows} == {'pending'}
        assert db.q("SELECT COUNT(*) AS c FROM device_commands WHERE command='plant_canary'",
                    one=True)['c'] == 4


def test_a_planting_command_that_succeeded_is_recorded_as_planted(app):
    with app.app_context():
        add_device()
        app.config['ENABLE_REMOTE_COMMANDS'] = True
        canary.save({'enabled': True, 'names': ['Payroll-2026.xlsx']}, 'admin')
        canary.plant('HOSP-FILESRV01', 'admin', [r'\\HOSP-FILESRV01\Finance'])
        from app import services
        command = db.q("SELECT * FROM device_commands ORDER BY id DESC", one=True)
        db.q("UPDATE device_commands SET status='sent' WHERE id=?", (command['id'],))
        services.finish_device_command(command['device_id'], command['id'], 'Decoy file planted', True)
        row = canary.listing('HOSP-FILESRV01')[0]
        assert row['state'] == 'planted' and row['planted_at']


def test_touching_a_decoy_alerts_and_cuts_the_account(app):
    with app.app_context():
        add_device()
        no_backup_window()
        app.config['ENABLE_REMOTE_COMMANDS'] = True
        from app import response
        response.save({**response.current(), 'armed': True, 'allow_accounts': 'svc-veeam'}, 'admin')
        canary.save({'enabled': True, 'names': ['Payroll-2026.xlsx']}, 'admin')
        canary.plant('HOSP-FILESRV01', 'admin', [r'\\HOSP-FILESRV01\Finance'])
        db.q("UPDATE canaries SET state='planted' WHERE device=?", ('HOSP-FILESRV01',))
        hit = canary.touched('HOSP-FILESRV01', r'\\HOSP-FILESRV01\Finance\Payroll-2026.xlsx',
                             'NILEHOPE\\ahmed')
        assert hit, 'a planted decoy must match'
        result = signals.record(
            'HOSP-FILESRV01',
            {'kind': 'canary_touch', 'file': r'\\HOSP-FILESRV01\Finance\Payroll-2026.xlsx',
             'account': 'NILEHOPE\\ahmed', 'detail': 'a decoy file was opened (ReadData)'},
        )
        assert result['alerted'] is True
        assert 'response started' in result['response']
        assert db.q("SELECT COUNT(*) AS c FROM security_responses", one=True)['c'] == 1


def test_a_turned_off_decoy_never_alerts(app):
    with app.app_context():
        canary.save({'enabled': False, 'names': ['Payroll-2026.xlsx']}, 'admin')
        assert canary.touched('HOSP-FILESRV01', r'\\HOSP-FILESRV01\Finance\Payroll-2026.xlsx', 'x') is None
        result = signals.record('HOSP-FILESRV01', {'kind': 'canary_touch', 'detail': 'x'})
        assert result['stored'] is False and 'turned off' in result['reason']


def test_names_are_file_names_not_paths(app):
    with app.app_context():
        with pytest.raises(ValueError, match='not a path'):
            canary.save({'enabled': True, 'names': [r'C:\Windows\Payroll.xlsx']}, 'admin')
        with pytest.raises(ValueError, match='at most 20'):
            canary.save({'enabled': True, 'names': [f'file{i}.xlsx' for i in range(25)]}, 'admin')
