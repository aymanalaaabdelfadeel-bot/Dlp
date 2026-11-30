"""Audit export: the CSV, the PDF, the filters, and the record the export itself leaves."""

import pytest
from app import audit, audit_doc, audit_export, db
from werkzeug.security import generate_password_hash

PASSWORD = 'TestPassword123!'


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


_SEQ = {'n': 0}


def add_entry(actor, action, target, outcome='success', ts=None):
    _SEQ['n'] += 1
    db.q(
        'INSERT INTO audit (ts,actor,action,target,outcome,prev_hash,hash,source_machine,source_ip) '
        'VALUES (?,?,?,?,?,?,?,?,?)',
        (ts or audit.now(), actor, action, target, outcome, f'{_SEQ["n"]:064d}', f'{_SEQ["n"]:063d}h',
         'IT-LAPTOP01', '10.20.9.51'),
    )


@pytest.fixture(autouse=True)
def application_context(app):
    with app.app_context():
        yield


def test_the_filters_are_validated(app):
    with pytest.raises(ValueError):
        audit_export.filters({'from': '30/11/2026'})
    with pytest.raises(ValueError):
        audit_export.filters({'from': '2026-11-30', 'to': '2026-11-01'})
    with pytest.raises(ValueError):
        audit_export.filters({'limit': 0})
    with pytest.raises(ValueError):
        audit_export.filters({'limit': 999999})
    with pytest.raises(ValueError):
        audit_export.export({'format': 'docx'}, 'admin')


def test_the_date_range_and_the_actor_filter_narrow_the_rows(app):
    add_entry('admin', 'login', '-', ts='2026-11-01T10:00:00Z')
    add_entry('it.support', 'request.approve', '#4', ts='2026-11-15T10:00:00Z')
    add_entry('admin', 'alert.settings.save', 'offline alerts', ts='2026-11-29T10:00:00Z')

    everything = audit_export.rows(audit_export.filters({}))
    assert len(everything) == 3

    windowed = audit_export.rows(audit_export.filters({'from': '2026-11-10', 'to': '2026-11-20'}))
    assert [row['actor'] for row in windowed] == ['it.support']

    by_actor = audit_export.rows(audit_export.filters({'actor': 'admin'}))
    assert len(by_actor) == 2

    by_action = audit_export.rows(audit_export.filters({'action': 'approve'}))
    assert len(by_action) == 1


def test_the_csv_carries_the_columns_and_keeps_metadata_out_of_formulas(app):
    add_entry('=cmd|calc', 'login', '-')
    body, mimetype, filename, count = audit_export.export({'format': 'csv'}, 'admin')
    text = body.decode()
    assert mimetype == 'text/csv' and filename.endswith('.csv')
    assert text.splitlines()[0] == 'id,ts,actor,source_machine,source_ip,action,target,outcome'
    assert "'=cmd|calc" in text  # a spreadsheet sees text, not a formula
    assert count == 1


def test_the_pdf_is_a_real_pdf_with_a_page_for_every_chunk(app):
    for index in range(120):
        add_entry(f'actor{index}', 'login', f'target-{index}')
    body, mimetype, filename, count = audit_export.export({'format': 'pdf'}, 'admin')
    assert mimetype == 'application/pdf' and filename.endswith('.pdf')
    assert body.startswith(b'%PDF') and body.rstrip().endswith(b'%%EOF')
    page = audit_doc.html(audit_export.rows(audit_export.filters({'format': 'pdf'})))
    assert 'سجل التدقيق' in page and 'مستشفى نيل الأمل' in page
    assert page.count('class="day"') >= 1  # the entries are grouped day by day
    assert 'مرفوض أو فاشل' in page
    assert count == 120


def test_an_export_is_itself_audited_with_the_filters_used(app):
    add_entry('admin', 'login', '-')
    audit_export.export({'format': 'csv', 'from': '2026-11-01', 'actor': 'adm'}, 'it.supervisor')
    entry = db.q("SELECT * FROM audit WHERE action='audit.export'", one=True)
    assert entry['actor'] == 'it.supervisor'
    assert '1 rows csv' == entry['target']
    assert 'from 2026-11-01' in entry['outcome'] and 'actor~adm' in entry['outcome']


def test_a_viewer_cannot_take_a_copy_and_the_refusal_is_audited(app, client):
    add_account('viewer1', 'viewer')
    headers = sign_in(client, 'viewer1')
    assert client.get('/api/console/audit/export?format=csv', headers=headers).status_code == 403
    denied = db.q("SELECT * FROM audit WHERE action='console.denied'", one=True)
    assert 'audit/export' in denied['target']
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='audit.export'", one=True)['c'] == 0


def test_an_approver_gets_the_file_over_the_api(app, client):
    add_entry('admin', 'login', '-')
    headers = sign_in(client, 'admin')
    response = client.get('/api/console/audit/export?format=csv&from=2026-01-01', headers=headers)
    assert response.status_code == 200
    assert response.headers['Content-Disposition'].startswith('attachment; filename="fileguard-audit-')
    assert b'login' in response.data

    pdf = client.get('/api/console/audit/export?format=pdf', headers=headers)
    assert pdf.status_code == 200
    assert pdf.data.startswith(b'%PDF')
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='audit.export'", one=True)['c'] == 2


def test_a_bad_date_is_a_validation_error_not_a_500(app, client):
    headers = sign_in(client, 'admin')
    response = client.get('/api/console/audit/export?from=yesterday', headers=headers)
    assert response.status_code == 400
    assert 'date' in response.json['error']


def test_every_entry_records_the_machine_and_ip_it_came_from(app, client):
    """The trio: who (actor), from which machine, from which address."""
    db.q(
        'INSERT INTO devices (hostname,ip,api_key_hash,created_at,last_seen) VALUES (?,?,?,?,?)',
        ('IT-LAPTOP01', '10.20.9.51', 'z' * 64, audit.now(), audit.now()),
    )
    headers = sign_in(client)
    client.post('/api/console/report', json={'enabled': True, 'weekday': 1, 'hour': 9},
                headers=headers)  # any action that writes an entry
    row = db.q(
        "SELECT actor,source_machine,source_ip FROM audit WHERE action='report.settings.save' "
        "ORDER BY id DESC", one=True,
    )
    assert row['source_ip']  # the request's own address is always recorded
    # The name comes from the device table when the address is an enrolled machine; the test client
    # address is not one, so it stays empty rather than being invented.
    assert row['source_machine'] == ''

    with app.test_request_context(environ_base={'REMOTE_ADDR': '10.20.9.51'}):
        audit.log('it.supervisor', 'login', '-')
    named = db.q("SELECT source_machine,source_ip FROM audit ORDER BY id DESC", one=True)
    assert named['source_machine'] == 'IT-LAPTOP01'
    assert named['source_ip'] == '10.20.9.51'
    assert audit.verify()[0] is True  # the chain still verifies with the new columns


def test_the_export_carries_the_source_columns(app):
    add_entry('admin', 'login', '-')
    body, _, _, _ = audit_export.export({'format': 'csv'}, 'admin')
    header = body.decode().splitlines()[0]
    assert header == 'id,ts,actor,source_machine,source_ip,action,target,outcome'
    assert 'IT-LAPTOP01' in body.decode() and '10.20.9.51' in body.decode()
    pdf, _, _, _ = audit_export.export({'format': 'pdf'}, 'admin')
    page = audit_doc.html(audit_export.rows(audit_export.filters({'format': 'pdf'})))
    assert 'IT-LAPTOP01' in page and '10.20.9.51' in page
    assert 'الجهاز' in page and 'عنوان IP' in page


def test_the_register_groups_the_entries_by_day(app):
    from app import audit_doc, audit_export

    rows = [
        {'id': 2, 'ts': '2026-11-29T10:00:00Z', 'actor': 'admin', 'source_machine': 'IT-LAPTOP01',
         'source_ip': '10.20.9.51', 'action': 'login', 'target': '-', 'outcome': 'success'},
    ]
    charts = {'daily': [{'label': '2026-11-28', 'value': 0}, {'label': '2026-11-29', 'value': 412}],
              'accounts': [{'label': 'NILEHOPE\\ahmed', 'value': 812}]}
    rows.append(
        {'id': 3, 'ts': '2026-11-30T08:00:00Z', 'actor': 'mona', 'source_machine': 'HOSP-CONSOLE',
         'source_ip': '10.20.9.52', 'action': 'settings.save', 'target': 'backup window',
         'outcome': 'allowed'}
    )
    page = audit_doc.html(rows, '2026-11-23', '2026-11-30')
    assert page.count('class="day"') == 2, 'one block per day, each with its own count'
    assert '29 نوفمبر 2026' in page and '30 نوفمبر 2026' in page
    # The charts argument is still accepted and changes nothing: the summary counts the records.
    body = audit_export.pdf_bytes(rows, '2026-11-23', '2026-11-30', charts)
    assert body.startswith(b'%PDF')


def test_the_end_date_includes_the_whole_last_day(app):
    """His finding: a bound of T23:59:59 dropped every event in the last second of the last day."""
    add_entry('admin', 'login', '-', ts='2026-11-30T00:00:00Z')
    add_entry('admin', 'login', '-', ts='2026-11-30T23:59:59Z')
    add_entry('admin', 'login', '-', ts='2026-11-30T23:59:59.999Z')
    add_entry('admin', 'login', '-', ts='2026-12-01T00:00:00Z')  # the next day: outside the range
    rows = audit_export.rows(audit_export.filters({'from': '2026-11-30', 'to': '2026-11-30'}))
    seen = [row['ts'] for row in rows]
    assert '2026-11-30T00:00:00Z' in seen
    assert '2026-11-30T23:59:59Z' in seen
    assert '2026-11-30T23:59:59.999Z' in seen, 'an event in the last fraction of the last day must be in the report'
    assert '2026-12-01T00:00:00Z' not in seen
