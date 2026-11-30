"""The OVR sheet: one page per alert, and the reference that ties it to the quality file."""

import pytest
from app import audit, db, gahar, gahar_doc, ovr, ovr_doc


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def seed_alert(kind='burst', detail='210 deletes in 90 seconds'):
    now = audit.now()
    alert_id = db.q(
        'INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) '
        'VALUES (?,?,?,?,?,?,?) RETURNING id',
        (now, kind, 'HOSP-FILESRV01', detail, 210, 210, 'console and email; WhatsApp sent to 2'),
        one=True,
    )['id']
    db.q(
        'INSERT INTO security_responses (ts,account,device,smb_state,ad_state) VALUES (?,?,?,?,?)',
        (now, 'NILEHOPE\\ahmed', 'HOSP-FILESRV01', 'sessions cut', 'account disabled'),
    )
    return int(alert_id)


def test_the_sheet_is_one_page_of_facts(app):
    alert_id = seed_alert()
    body, filename, payload = ovr.sheet(alert_id)
    assert body.startswith(b'%PDF')
    assert filename == f'ovr-alert-{alert_id}.pdf'
    assert payload['alert']['device'] == 'HOSP-FILESRV01'
    assert payload['responses'][0]['account'] == 'NILEHOPE\\ahmed'
    page = ovr_doc.html(payload)
    assert 'تقرير حادث أمني' in page and 'إدارة الجودة' in page
    assert 'لم يُدخل بعد' in page
    assert page.count('class="page ') == 1, 'a sheet that runs to a second page stops being a sheet'
    entry = db.q("SELECT * FROM audit WHERE action='alert.ovr.sheet' ORDER BY id DESC", one=True)
    assert entry is not None


def test_the_ovr_reference_is_saved_and_validated(app):
    alert_id = seed_alert()
    saved = ovr.set_reference(alert_id, 'OVR-2026-014', 'admin')
    assert saved['ovr_ref'] == 'OVR-2026-014'
    body, _, payload = ovr.sheet(alert_id)
    assert payload['alert']['ovr_ref'] == 'OVR-2026-014'
    assert 'OVR-2026-014' in ovr_doc.html(ovr.data(alert_id))
    cleared = ovr.set_reference(alert_id, '   ', 'admin')
    assert cleared['ovr_ref'] == ''
    with pytest.raises(ValueError, match='at most 64'):
        ovr.set_reference(alert_id, 'X' * 65, 'admin')
    with pytest.raises(ValueError, match='letters, digits'):
        ovr.set_reference(alert_id, 'OVR#2026', 'admin')


def test_a_fire_drill_sheet_says_it_is_a_drill(app):
    alert_id = seed_alert()
    db.q('UPDATE security_alerts SET drill=1 WHERE id=?', (alert_id,))
    body, _, _ = ovr.sheet(alert_id)
    assert 'تجربة على ملفات طعم' in ovr_doc.html(ovr.data(alert_id))


def test_the_pack_carries_the_ovr_reference(app):
    alert_id = seed_alert()
    ovr.set_reference(alert_id, 'OVR-2026-014', 'admin')
    data = gahar.evidence()
    section = {item['standard']: item for item in data['sections']}['QPI.10']
    headings, rows = section['table'][1], section['table'][2]
    assert 'OVR' in headings
    assert any(row[-1] == 'OVR-2026-014' for row in rows)
    assert 'OVR reference' in section['source']
    assert 'OVR-2026-014' in gahar_doc.html(data)


def test_the_console_saves_the_reference_and_prints_the_sheet(app, client):
    alert_id = seed_alert()
    session = client.get('/api/console/session').json
    login = client.post(
        '/api/console/login', json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    token = login.json['csrf']
    saved = client.post(
        f'/api/console/alerts/{alert_id}/ovr', json={'reference': 'OVR-2026-020'},
        headers={'X-CSRF-Token': token},
    )
    assert saved.status_code == 200, saved.json
    assert saved.json['alert']['ovr_ref'] == 'OVR-2026-020'
    pdf = client.get(f'/api/console/alerts/{alert_id}/ovr.pdf')
    assert pdf.status_code == 200
    assert pdf.mimetype == 'application/pdf'
    assert pdf.data.startswith(b'%PDF')
    # The filed list keeps acknowledged alerts, which is where the OVR number is entered.
    burst = client.get('/api/console/burst').json
    assert any(row['id'] == alert_id for row in burst['recent'])
