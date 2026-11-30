"""The GAHAR evidence pack: what it counts, what it refuses, and that it produces a real PDF."""

import pytest
from app import audit, db, gahar, gahar_pdf


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def seed():
    """One of each thing the pack counts, all inside the period."""
    now = audit.now()
    db.q(
        'INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)',
        (now, 'NILEHOPE\\ahmed', 'HOSP-FILESRV01', 'ReadData', 'D:\\Shares\\Patients\\p-1.pdf', 'allowed'),
    )
    db.q(
        'INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)',
        (now, 'NILEHOPE\\mona', 'HOSP-FILESRV01', 'WriteData', 'D:\\Shares\\Patients\\p-2.pdf', 'allowed'),
    )
    db.q(
        'INSERT INTO security_alerts (ts,kind,device,detail) VALUES (?,?,?,?)',
        (now, 'afterhours', 'HOSP-FILESRV01', '18 files after hours'),
    )
    db.q(
        'INSERT INTO security_alerts (ts,kind,device,detail) VALUES (?,?,?,?)',
        (now, 'burst', 'HOSP-FILESRV01', '210 deletes in 90 seconds'),
    )
    db.q(
        'INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)',
        ('HOSP-FILESRV01', 'hash', now, now),
    )
    device = db.q("SELECT id FROM devices WHERE hostname='HOSP-FILESRV01'", one=True)['id']
    db.q(
        'INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,message) VALUES (?,?,?,?,?,?)',
        ('k1', now, device, 'version_captured', 'D:\\Shares\\Patients\\p-1.pdf', 'captured'),
    )
    db.q(
        'INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,message) VALUES (?,?,?,?,?,?)',
        ('k2', now, device, 'restored', 'D:\\Shares\\Patients\\p-1.pdf', 'restored by admin'),
    )
    db.q(
        'INSERT INTO recovery_purges (grant_key,ts,device_id,relative_path,reason,actor,expires_at,state) '
        'VALUES (?,?,?,?,?,?,?,?)',
        ('g1', now, device, 'D:\\Shares\\Old\\scan.pdf', 'retention 2026', 'admin', now, 'approved'),
    )
    db.q(
        'INSERT INTO canaries (device,path,state) VALUES (?,?,?)',
        ('HOSP-FILESRV01', 'D:\\Shares\\Patients\\zz-decoy.docx', 'planted'),
    )
    return device


def test_it_ships_with_a_working_default(app):
    settings = gahar.current()
    assert settings['hospital_name'] == 'Nile of Hope Hospital'
    assert settings['period_days'] == 30
    assert settings['policy_refs_prefilled'] is True
    assert settings['policy_refs'][0] == 'IMT.05=EHA-IMT-05'
    assert len(settings['sections']) == 10
    assert settings['asks']['IMT.06'].startswith('Patient records are protected')


def test_policy_references_are_standard_equals_reference(app):
    saved = gahar.save(
        {
            'hospital_name': 'Nile of Hope Hospital',
            'policy_refs': ['imt.05 = QM-07', 'QPI.10=IC-02'],
            'period_days': 90,
        },
        'admin',
    )
    assert saved['policy_refs'] == ['IMT.05=QM-07', 'QPI.10=IC-02']
    assert saved['period_days'] == 90
    assert saved['updated_by'] == 'admin'
    entry = db.q(
        "SELECT * FROM audit WHERE action='gahar.settings.save' ORDER BY id DESC", one=True
    )
    assert entry is not None and '90 days' in entry['target']


@pytest.mark.parametrize(
    'payload,fragment',
    [
        ({'hospital_name': ''}, 'hospital name'),
        ({'policy_refs': ['no equals sign']}, 'STANDARD=your reference'),
        ({'policy_refs': ['IMT.99=X']}, 'not one of the standards'),
        ({'policy_refs': ['IMT.05=']}, 'Give the policy reference'),
        ({'period_days': 0}, '1-366'),
        ({'period_days': 400}, '1-366'),
        ({'period_days': 'soon'}, 'whole number'),
        ({'policy_refs': [f'IMT.05=R{i}' for i in range(41)]}, 'at most 40'),
    ],
)
def test_it_refuses_what_it_cannot_print(app, payload, fragment):
    with pytest.raises(ValueError, match=fragment):
        gahar.save({**gahar.current(), 'policy_refs': [], **payload}, 'admin')


def test_the_numbers_come_from_the_record(app):
    seed()
    gahar.save(
        {'hospital_name': 'Nile of Hope Hospital', 'policy_refs': ['IMT.05=QM-07'], 'period_days': 30},
        'admin',
    )
    data = gahar.evidence()
    sections = {section['standard']: section for section in data['sections']}
    metrics = {label: value for label, value in sections['IMT.05']['metrics']}
    assert metrics['File events recorded'] == '2'
    assert metrics['Accounts seen'] == '2'
    assert metrics['After-hours alerts'] == '1'
    assert sections['IMT.05']['ref'] == 'QM-07'
    assert {row[0] for row in sections['IMT.05']['table'][2]} == {'NILEHOPE\\ahmed', 'NILEHOPE\\mona'}
    versions = {label: value for label, value in sections['IMT.06']['metrics']}
    assert versions['Versions kept'] == '1'
    assert versions['Restores performed'] == '1'
    assert versions['Decoy files planted'] == '1'
    purges = {label: value for label, value in sections['IMT.07']['metrics']}
    assert purges['Approved deletions'] == '1'
    assert {row[0] for row in sections['IMT.08']['table'][2]} == {'ReadData', 'WriteData'}
    reporting = {label: value for label, value in sections['IMT.11']['metrics']}
    assert reporting['Machines reporting now'] == '1'
    assert sections['IMT.12']['table'][2][0][1] == 'HOSP-FILESRV01'
    assert {label: value for label, value in sections['QPI.10']['metrics']}['Security alerts recorded'] == '2'


def test_a_quiet_period_still_makes_a_pack(app):
    data = gahar.evidence()
    body = gahar_pdf.build(data)
    assert body.startswith(b'%PDF-1.4')
    assert b'/Count 13' in body  # cover + ten standards + test summary + closing page
    assert b'Nothing recorded in this period.' in body


def test_the_pack_prints_the_policy_reference(app):
    gahar.save(
        {'hospital_name': 'Nile of Hope Hospital', 'policy_refs': ['IMT.05=QM-07'], 'period_days': 30},
        'admin',
    )
    body = gahar_pdf.build(gahar.evidence())
    assert b'Hospital policy reference: QM-07' in body
    assert b'not entered for this standard' in body


def test_the_hospital_name_reaches_the_pack(app):
    gahar.save(
        {'hospital_name': 'Nile of Hope Hospital - Alexandria', 'policy_refs': [], 'period_days': 7},
        'admin',
    )
    body = gahar_pdf.build(gahar.evidence())
    assert b'Nile of Hope Hospital - Alexandria' in body
    assert b'GAHAR evidence pack' in body


def test_taking_the_pack_is_audited(app):
    seed()
    body, filename, data = gahar_pdf.render('admin')
    assert body.startswith(b'%PDF')
    assert filename.startswith('gahar-evidence-') and filename.endswith('.pdf')
    assert data['days'] == 30
    entry = db.q("SELECT * FROM audit WHERE action='gahar.pack.export' ORDER BY id DESC", one=True)
    assert entry is not None
    assert '10 standards' in entry['target']


def test_the_console_previews_and_downloads_it(app, client):
    session = client.get('/api/console/session').json
    login = client.post(
        '/api/console/login', json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert login.status_code == 200, login.json
    token = login.json['csrf']
    page = client.get('/api/console/gahar').json
    assert page['settings']['period_days'] == 30
    assert len(page['preview']['sections']) == 10
    saved = client.post(
        '/api/console/gahar',
        json={
            'hospital_name': 'Nile of Hope Hospital',
            'policy_refs': ['IMT.05=QM-07'],
            'period_days': 90,
        },
        headers={'X-CSRF-Token': token},
    )
    assert saved.status_code == 200, saved.json
    assert saved.json['settings']['period_days'] == 90
    bad = client.post(
        '/api/console/gahar', json={'policy_refs': ['oops']}, headers={'X-CSRF-Token': token}
    )
    assert bad.status_code == 400
    pdf = client.get('/api/console/gahar/pdf?days=90')
    assert pdf.status_code == 200
    assert pdf.mimetype == 'application/pdf'
    assert pdf.data.startswith(b'%PDF-1.4')
    assert 'attachment; filename="gahar-evidence-' in pdf.headers['Content-Disposition']


def test_the_two_mapping_corrections_are_in_the_pack(app):
    data = gahar.evidence()
    sources = {section['standard']: section['source'] for section in data['sections']}
    # EHA-IMT-12 is the hospital's Oracle RMAN backup; ours is the file-level layer under it.
    assert 'supporting EHA-IMT-12' in sources['IMT.12']
    assert 'Oracle RMAN' in sources['IMT.12']
    # The paper borrow register is theirs; the movement log is the electronic equivalent.
    assert 'borrow register stays the medical records department' in sources['IMT.06']
    assert 'IMT.08' in sources['IMT.06']


def test_all_twelve_policy_codes_are_known_and_the_pack_says_which_it_answers(app):
    settings = gahar.current()
    assert len(settings['policy_codes']) == 12
    assert settings['policy_codes'][0] == 'EHA-IMT-01'
    assert settings['policy_codes'][-1] == 'EHA-IMT-12'
    # Every standard in the pack carries its own policy code, prefilled.
    refs = dict(line.split('=', 1) for line in settings['policy_refs'])
    assert refs['IMT.05'] == 'EHA-IMT-05'
    assert refs['IMT.12'] == 'EHA-IMT-12'
    # A quality standard has no IMT policy of its own: only the IMT standards carry one.
    assert 'QPI.10' not in refs
    # The policies FileGuard produces no evidence for are named as the hospital's own.
    assert settings['policy_set']['covered'] == ['EHA-IMT-05', 'EHA-IMT-06', 'EHA-IMT-07',
                                                 'EHA-IMT-08', 'EHA-IMT-10', 'EHA-IMT-11',
                                                 'EHA-IMT-12']
    assert len(settings['policy_set']['elsewhere']) == 5
    assert 'EHA-IMT-01' in settings['policy_set']['elsewhere']
    body = gahar_pdf.build(gahar.evidence())
    assert b'EHA-IMT-05' in body
    assert b'EHA-IMT-01' in body


def test_the_hospital_can_overwrite_a_prefilled_reference(app):
    saved = gahar.save(
        {'hospital_name': 'Nile of Hope Hospital', 'policy_refs': ['IMT.05=QM-07'], 'period_days': 30},
        'admin',
    )
    assert saved['policy_refs'] == ['IMT.05=QM-07']
    assert saved['policy_refs_prefilled'] is False


def test_the_failures_are_on_the_backup_page(app):
    device = seed()
    now = audit.now()
    for key, kind, path in (
        ('f1', 'scan_failed', ''),
        ('f2', 'restore_failed', 'D:\\Shares\\Patients\\p-2.pdf'),
    ):
        db.q(
            'INSERT INTO recovery_events (event_key,ts,device_id,kind,relative_path,message) '
            'VALUES (?,?,?,?,?,?)',
            (key, now, device, kind, path, 'failed'),
        )
    data = gahar.evidence()
    section = {item['standard']: item for item in data['sections']}['IMT.12']
    metrics = dict(section['metrics'])
    assert metrics['Copies that failed'] == '1'
    assert metrics['Restores that failed'] == '1'
    # One enrolled machine, still reporting: nothing silent.
    assert metrics['Machines silent now'] == '0'
    body = gahar_pdf.build(data)
    assert b'COPIES THAT FAILED' in body
    assert b'MACHINES SILENT NOW' in body


def test_imt10_and_the_test_summary_page(app):
    """IMT.10 asks whether the system is tested. The drill record answers it, and the page says so."""
    now = audit.now()
    db.q(
        'INSERT INTO drill_runs (ts,actor,file_count,detected,alerted,mailed,responded,cleaned,result,detail) '
        'VALUES (?,?,?,?,?,?,?,?,?,?)',
        (now, 'admin', 500, 1, 1, 'it@hospital.local', 1, 1, 'pass', 'all steps passed'),
    )
    data = gahar.evidence()
    section = {item['standard']: item for item in data['sections']}['IMT.10']
    metrics = dict(section['metrics'])
    assert metrics['Tests run'] == '1'
    assert metrics['Passed'] == '1/1'
    assert section['ref'] == 'EHA-IMT-10'
    kinds = {kind['name']: kind for kind in data['tests']['kinds']}
    assert kinds['Alarm chain (fire drill)']['runs'] == 1
    assert data['tests']['runs'][0]['result'] == 'pass'
    body = gahar_pdf.build(data)
    assert b'Test summary' in body
    assert b'TESTS AND HOW OFTEN THEY RAN' in body
    assert b'does not prove that a restore brings real bytes back' in body


def test_the_test_summary_page_says_not_run_rather_than_nothing(app):
    data = gahar.evidence()
    kinds = {kind['name']: kind for kind in data['tests']['kinds']}
    assert kinds['Alarm chain (fire drill)']['runs'] == 0
    assert kinds['Restore verification']['runs'] == 0
    body = gahar_pdf.build(data)
    assert b'not run' in body
