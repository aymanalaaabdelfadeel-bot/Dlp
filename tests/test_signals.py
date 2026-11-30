import pytest
from app import audit, db, signals


def mail_ready():
    from app import alerts
    alerts.save({'enabled': True, 'smtp_host': 'smtp.example.test', 'smtp_port': 587,
                 'smtp_security': 'starttls', 'smtp_username': '', 'mail_from': 'dlp@example.test',
                 'recipients': 'it@example.test', 'offline_seconds': 300, 'cooldown_minutes': 60},
                'admin')


class Mailbox:
    def __init__(self):
        self.messages = []

    def __call__(self, settings, subject, body):
        self.messages.append({'subject': subject, 'body': body})


def test_a_deleted_shadow_copy_alerts_on_its_own(app):
    with app.app_context():
        mail_ready()
        box = Mailbox()
        result = signals.record(
            'HOSP-FILESRV01',
            {'kind': 'shadow_copy_delete', 'account': 'NILEHOPE\\admin2',
             'detail': 'VSS event 98: shadow copy deleted'},
            sender=box,
        )
        assert result['stored'] is True and result['alerted'] is True
        assert len(box.messages) == 1, 'a deleted shadow copy is worth one email immediately'
        alert = db.q("SELECT * FROM security_alerts WHERE kind='shadow_copy_delete'", one=True)
        assert alert and alert['device'] == 'HOSP-FILESRV01'
        assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='signal.detected'", one=True)['c'] == 1


def test_the_same_renamed_file_is_not_emailed_twice(app):
    with app.app_context():
        mail_ready()
        box = Mailbox()
        payload = {'kind': 'ransomware_extension', 'file': r'\\HOSP-FILESRV01\Finance\a.docx.locky',
                   'account': 'NILEHOPE\\ahmed', 'detail': 'file ends in .locky'}
        first = signals.record('HOSP-FILESRV01', payload, sender=box)
        second = signals.record('HOSP-FILESRV01', payload, sender=box)
        assert first['alerted'] is True and second['stored'] is False
        assert len(box.messages) == 1


def test_entropy_only_adds_weight_and_never_alerts(app):
    with app.app_context():
        box = Mailbox()
        result = signals.record(
            'HOSP-FILESRV01',
            {'kind': 'entropy', 'file': r'\\HOSP-FILESRV01\Finance\x.docx', 'confidence': 7.9,
             'detail': 'content turned random'},
            sender=box,
        )
        assert result['stored'] is True and result['alerted'] is False
        assert box.messages == []
        assert 'high-entropy' in signals.confidence('HOSP-FILESRV01', 600)


def test_a_turned_off_signal_is_stored_nowhere(app):
    with app.app_context():
        signals.save({'shadow_copy': False, 'entropy': True, 'extensions': True, 'processes': True,
                      'entropy_threshold': 7.5}, 'admin')
        result = signals.record('HOSP-FILESRV01', {'kind': 'shadow_copy_delete', 'detail': 'x'})
        assert result['stored'] is False and 'turned off' in result['reason']
        assert db.q("SELECT COUNT(*) AS c FROM signal_events", one=True)['c'] == 0


def test_reported_events_are_inspected_for_extensions_and_processes(app):
    with app.app_context():
        from app import signals as module
        settings = module.current()
        events = [
            {'path': r'\\HOSP-FILESRV01\Finance\report.docx.locky', 'user': 'NILEHOPE\\ahmed',
             'process': 'explorer.exe'},
            {'path': r'\\HOSP-FILESRV01\Finance\b.docx', 'user': 'NILEHOPE\\ahmed',
             'process': 'vssadmin.exe'},
        ]
        found = module.inspect_events('HOSP-FILESRV01', events)
        assert [row['kind'] for row in found] == ['ransomware_extension', 'suspicious_process']
        assert settings['extension_list'][0] == '.locky'


def test_the_lists_are_validated(app):
    with app.app_context():
        with pytest.raises(ValueError, match='with the dot'):
            signals.save({'extension_list': ['locky'], 'shadow_copy': True}, 'admin')
        with pytest.raises(ValueError, match='between 5.0 and 8.0'):
            signals.save({'entropy_threshold': 9, 'shadow_copy': True}, 'admin')
        saved = signals.save({'shadow_copy': True, 'entropy': True, 'extensions': True,
                              'processes': True, 'extension_list': ['.LOCKY', ' .basta '],
                              'process_list': ['VSSADMIN.EXE'], 'entropy_threshold': 7.2}, 'admin')
        assert saved['extension_list'] == ['.locky', '.basta']
        assert saved['process_list'] == ['vssadmin.exe']
        assert saved['entropy_threshold'] == 7.2


def test_a_shadow_copy_signal_with_an_account_enters_the_response_chain(app):
    with app.app_context():
        db.q("INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
             ('HOSP-FILESRV01', 'x' * 64, audit.now(), audit.now()))
        from app import response
        response.save({'auto_respond': True, 'cut_smb': True, 'disable_ad': True,
                       'allow_accounts': 'svc-veeam', 'allow_machines': '', 'backup_window_enabled': False,
                       'backup_start_hour': 20, 'backup_end_hour': 6, 'armed': True}, 'admin')
        app.config['ENABLE_REMOTE_COMMANDS'] = True
        result = signals.record(
            'HOSP-FILESRV01',
            {'kind': 'shadow_copy_delete', 'account': 'NILEHOPE\\ahmed',
             'detail': 'command running: vssadmin delete shadows /all /quiet'},
        )
        assert result['alerted'] is True
        assert 'response started' in result['response']
        row = db.q("SELECT * FROM security_responses ORDER BY id DESC", one=True)
        assert row and row['account'] == 'NILEHOPE\\ahmed'
        assert db.q("SELECT COUNT(*) AS c FROM device_commands WHERE command='cut_smb_user'",
                    one=True)['c'] == 1


def test_a_shadow_copy_signal_without_an_account_only_alerts(app):
    with app.app_context():
        result = signals.record(
            'HOSP-FILESRV01',
            {'kind': 'shadow_copy_delete', 'detail': 'shadow copy count dropped from 4 to 0'},
        )
        assert result['alerted'] is True
        assert 'no account attributed' in result['response']
        assert db.q("SELECT COUNT(*) AS c FROM security_responses", one=True)['c'] == 0
        assert db.q("SELECT COUNT(*) AS c FROM device_commands", one=True)['c'] == 0


def test_an_allowlisted_account_is_never_cut_by_a_signal(app):
    with app.app_context():
        signals.save({'shadow_copy': True, 'entropy': True, 'extensions': True, 'processes': True,
                      'entropy_threshold': 7.5}, 'admin')
        from app import response
        response.save({'auto_respond': True, 'cut_smb': True, 'disable_ad': True,
                       'allow_accounts': 'svc-veeam', 'allow_machines': '', 'backup_window_enabled': False,
                       'backup_start_hour': 20, 'backup_end_hour': 6, 'armed': True}, 'admin')
        db.q("INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
             ('HOSP-FILESRV01', 'y' * 64, audit.now(), audit.now()))
        app.config['ENABLE_REMOTE_COMMANDS'] = True
        result = signals.record(
            'HOSP-FILESRV01',
            {'kind': 'shadow_copy_delete', 'account': 'NILEHOPE\\svc-veeam', 'detail': 'vssadmin delete'},
        )
        assert result['alerted'] is True
        assert 'not run' in result['response']
        assert db.q("SELECT COUNT(*) AS c FROM device_commands", one=True)['c'] == 0


def test_the_recovery_worker_entropy_sample_becomes_a_signal(app, client):
    with app.app_context():
        import hashlib

        from app import recovery
        db.q("INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
             ('HOSP-FILESRV01', 'k' * 64, audit.now(), audit.now()))
        device = db.q("SELECT * FROM devices WHERE hostname=?", ('HOSP-FILESRV01',), one=True)
        payload = {'events': [{
            'eventId': 'a' * 20, 'ts': '2026-11-30T00:00:00Z', 'kind': 'version_captured',
            'relativePath': 'Finance/report.docx', 'versionId': 'b' * 20,
            'sha256': hashlib.sha256(b'x').hexdigest(), 'bytes': 4096,
            'message': 'Stable content preserved', 'entropy': 7.94,
        }]}
        with app.test_request_context(json=payload):
            recovery.ingest(device, payload)
        row = db.q("SELECT * FROM signal_events ORDER BY id DESC", one=True)
        assert row and row['kind'] == 'entropy' and row['source'] == 'recovery-worker'
        assert abs(row['confidence'] - 7.94) < 0.01
        assert row['alert_id'] is None, 'entropy never alerts on its own'


def test_a_capture_without_an_entropy_sample_creates_no_signal(app):
    with app.app_context():
        import hashlib

        from app import recovery
        db.q("INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
             ('HOSP-FILESRV02', 'm' * 64, audit.now(), audit.now()))
        device = db.q("SELECT * FROM devices WHERE hostname=?", ('HOSP-FILESRV02',), one=True)
        payload = {'events': [{
            'eventId': 'c' * 20, 'ts': '2026-11-30T00:00:00Z', 'kind': 'version_captured',
            'relativePath': 'Scans/ct.dcm', 'versionId': 'd' * 20,
            'sha256': hashlib.sha256(b'y').hexdigest(), 'bytes': 10, 'message': 'ok',
        }]}
        with app.test_request_context(json=payload):
            recovery.ingest(device, payload)
        assert db.q("SELECT COUNT(*) AS c FROM signal_events", one=True)['c'] == 0

def test_a_signal_from_an_unenrolled_host_alerts_and_queues_nothing(app):
    with app.app_context():
        mail_ready()
        box = Mailbox()
        from app import response
        response.save({'auto_respond': True, 'cut_smb': True, 'disable_ad': False,
                       'allow_accounts': 'svc-veeam', 'allow_machines': '', 'backup_window_enabled': False,
                       'backup_start_hour': 20, 'backup_end_hour': 6, 'armed': True}, 'admin')
        app.config['ENABLE_REMOTE_COMMANDS'] = True
        result = signals.record(
            'HOSP-NOT-ENROLLED',
            {'kind': 'shadow_copy_delete', 'account': 'NILEHOPE\\ahmed', 'detail': 'vssadmin delete'},
            sender=box,
        )
        assert result['alerted'] is True, 'the alert must go out whatever the enrollment state is'
        assert len(box.messages) == 1
        row = db.q("SELECT * FROM security_responses ORDER BY id DESC", one=True)
        assert row['smb_state'] == 'skipped' and 'not enrolled' in row['smb_detail']
        assert db.q("SELECT COUNT(*) AS c FROM device_commands", one=True)['c'] == 0
