"""Only an admin may point the console at an outbound address.

An approver could save a Veeam address and press "poll", and the console then sent the Veeam service
account password (Basic auth, from FC_VEEAM_PASSWORD) to whatever host they typed. SMTP and the
WhatsApp gateway had the same shape. These tests run a real listener and prove the password never
reaches it.
"""

import base64
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from app import audit, db
from werkzeug.security import generate_password_hash

PASSWORD = 'TestPassword123!'
SECRET = 'veeam-service-secret-Zx81'


@pytest.fixture(autouse=True)
def application_context(app):
    with app.app_context():
        yield


@pytest.fixture
def listener():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get('Authorization', ''))
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"data": []}')

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}', seen
    server.shutdown()
    server.server_close()


def add_account(username, role):
    db.q(
        'INSERT INTO admins (username,password_hash,created_at,role,active,must_change_password) '
        'VALUES (?,?,?,?,1,0)',
        (username, generate_password_hash(PASSWORD), audit.now(), role),
    )


def sign_in(client, username):
    session = client.get('/api/console/session').json
    result = client.post(
        '/api/console/login',
        json={'username': username, 'password': PASSWORD},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert result.status_code == 200, result.json
    return {'X-CSRF-Token': result.json['csrf']}


def veeam_body(url):
    return {'enabled': True, 'base_url': url, 'username': 'svc-veeam', 'poll_minutes': 15}


def test_an_approver_cannot_send_the_veeam_password_to_a_host_they_choose(app, client, listener, monkeypatch):
    url, seen = listener
    monkeypatch.setenv('FC_VEEAM_PASSWORD', SECRET)
    add_account('it.approver', 'approver')
    headers = sign_in(client, 'it.approver')

    saved = client.post('/api/console/veeam', json=veeam_body(url), headers=headers)
    client.post('/api/console/veeam/poll', json={}, headers=headers)

    assert saved.status_code == 403
    assert seen == []
    assert SECRET not in ' '.join(seen)


def test_an_admin_can_still_set_the_veeam_address_and_the_poll_uses_it(app, client, listener, monkeypatch):
    url, seen = listener
    monkeypatch.setenv('FC_VEEAM_PASSWORD', SECRET)
    headers = sign_in(client, 'admin')

    assert client.post('/api/console/veeam', json=veeam_body(url), headers=headers).status_code == 200
    assert client.post('/api/console/veeam/poll', json={}, headers=headers).status_code == 200
    expected = 'Basic ' + base64.b64encode(f'svc-veeam:{SECRET}'.encode()).decode()
    assert seen == [expected]


@pytest.mark.parametrize(
    'path,payload',
    [
        ('/api/console/veeam', veeam_body('http://attacker.example')),
        ('/api/console/alerts', {'enabled': True, 'smtp_host': 'attacker.example', 'smtp_port': 25,
                                 'smtp_security': 'none', 'mail_from': 'a@b.example',
                                 'recipients': 'a@b.example'}),
        ('/api/console/whatsapp', {'enabled': True, 'provider': 'gateway',
                                   'gateway_url': 'http://attacker.example/send'}),
    ],
)
def test_every_outbound_address_needs_an_admin_to_change(app, client, path, payload):
    add_account('it.approver', 'approver')
    approver = sign_in(client, 'it.approver')
    before = db.q('SELECT COUNT(*) AS c FROM audit', one=True)['c']
    assert client.post(path, json=payload, headers=approver).status_code == 403
    assert db.q('SELECT COUNT(*) AS c FROM audit', one=True)['c'] > before  # the refusal is logged
