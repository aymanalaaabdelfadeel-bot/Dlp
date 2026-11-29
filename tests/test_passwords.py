"""Self-service passwords: a generated password must be replaced before anything else opens."""

import pytest
from app import audit, auth, db
from werkzeug.security import generate_password_hash

PASSWORD = 'TestPassword123!'
NEW = 'a longer passphrase 42'


def sign_in(client, username='admin', password=PASSWORD):
    session = client.get('/api/console/session').json
    result = client.post(
        '/api/console/login',
        json={'username': username, 'password': password},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert result.status_code == 200, result.json
    return result.json


def attempt(client, username, password):
    """A sign-in attempt the way the console makes one: CSRF token first, then the POST."""
    token = client.get('/api/console/session').json['csrf']
    return client.post(
        '/api/console/login',
        json={'username': username, 'password': password},
        headers={'X-CSRF-Token': token},
    )


def add_account(username, role='viewer', must_change=0, password=PASSWORD):
    db.q(
        'INSERT INTO admins (username,password_hash,created_at,role,active,must_change_password) '
        'VALUES (?,?,?,?,1,?)',
        (username, generate_password_hash(password), audit.now(), role, must_change),
    )


@pytest.fixture(autouse=True)
def application_context(app):
    with app.app_context():
        yield


def test_a_generated_password_must_be_replaced_before_the_console_opens(app, client):
    headers = {'X-CSRF-Token': sign_in(client)['csrf']}
    created = client.post(
        '/api/console/users', json={'username': 'it.new', 'role': 'viewer'}, headers=headers
    )
    assert created.status_code == 201 and created.json['must_change_password'] is True
    generated = created.json['password']
    client.post('/api/console/logout', json={}, headers=headers)

    login = sign_in(client, 'it.new', generated)
    assert login['must_change_password'] is True
    assert client.get('/api/console/session').json['must_change_password'] is True
    headers = {'X-CSRF-Token': login['csrf']}

    blocked = client.get('/api/console/overview')
    assert blocked.status_code == 403 and blocked.json['code'] == 'password_change_required'

    assert client.post('/api/console/password', json={
        'current_password': 'not-the-password', 'new_password': NEW}, headers=headers).status_code == 400
    assert client.post('/api/console/password', json={
        'current_password': generated, 'new_password': 'short'}, headers=headers).status_code == 400
    assert client.post('/api/console/password', json={
        'current_password': generated, 'new_password': NEW,
        'confirm_password': 'something-else-entirely'}, headers=headers).status_code == 400
    assert client.post('/api/console/password', json={
        'current_password': generated, 'new_password': generated}, headers=headers).status_code == 400

    changed = client.post('/api/console/password', json={
        'current_password': generated, 'new_password': NEW, 'confirm_password': NEW}, headers=headers)
    assert changed.status_code == 200 and changed.json['must_change_password'] is False
    headers = {'X-CSRF-Token': changed.json['csrf']}
    assert client.get('/api/console/overview').status_code == 200
    assert client.get('/api/console/session').json['must_change_password'] is False

    # The generated password stops working once it has been replaced.
    client.post('/api/console/logout', json={}, headers=headers)
    assert attempt(client, 'it.new', generated).status_code == 401
    assert sign_in(client, 'it.new', NEW)['must_change_password'] is False


def test_any_signed_in_account_can_change_its_own_password(app, client):
    add_account('it.lead', 'approver')
    login = sign_in(client, 'it.lead')
    headers = {'X-CSRF-Token': login['csrf']}
    assert client.get('/api/console/overview').status_code == 200
    assert client.post('/api/console/password', json={
        'current_password': 'wrong-password', 'new_password': NEW}, headers=headers).status_code == 400
    changed = client.post('/api/console/password', json={
        'current_password': PASSWORD, 'new_password': NEW}, headers=headers)
    assert changed.status_code == 200
    client.post('/api/console/logout', json={}, headers={'X-CSRF-Token': changed.json['csrf']})
    assert attempt(client, 'it.lead', PASSWORD).status_code == 401
    assert sign_in(client, 'it.lead', NEW)['must_change_password'] is False


def test_the_audit_records_the_change_and_never_the_password(app, client):
    add_account('it.audit', 'admin')
    login = sign_in(client, 'it.audit')
    assert client.post('/api/console/password', json={
        'current_password': PASSWORD, 'new_password': NEW},
        headers={'X-CSRF-Token': login['csrf']}).status_code == 200
    with app.app_context():
        rows = db.q("SELECT actor,target,outcome FROM audit WHERE action='user.password'")
        assert [(row['actor'], row['outcome']) for row in rows] == [('it.audit', 'changed')]
        trail = db.q('SELECT actor,action,target,outcome FROM audit')
        text = ' '.join(
            str(row[column]) for row in trail
            for column in ('actor', 'action', 'target', 'outcome')
        )
    assert NEW not in text and PASSWORD not in text


def test_the_server_rendered_pages_redirect_a_new_account_to_the_form(app, client):
    with app.app_context():
        add_account('it.nurse', 'viewer', must_change=1)

    assert client.get('/login').status_code == 200
    with client.session_transaction() as session:
        token = session['csrf']
    signin = client.post('/login', data={'username': 'it.nurse', 'password': PASSWORD, 'csrf': token})
    assert signin.status_code == 302 and '/account/password' in signin.headers['Location']
    with client.session_transaction() as session:
        token = session['csrf']  # signing in rotates the token
    assert client.get('/').status_code == 302  # nothing else opens yet
    assert client.get('/account/password').status_code == 200

    mismatch = client.post('/account/password', data={
        'current_password': PASSWORD, 'new_password': NEW, 'confirm_password': 'different-value',
        'csrf': token})
    assert mismatch.status_code == 200 and b'do not match' in mismatch.data
    wrong = client.post('/account/password', data={
        'current_password': 'nope', 'new_password': NEW, 'confirm_password': NEW, 'csrf': token})
    assert wrong.status_code == 200 and b'current password is not correct' in wrong.data
    # A viewer may still set their own password: the role gate lets this one POST through.
    saved = client.post('/account/password', data={
        'current_password': PASSWORD, 'new_password': NEW, 'confirm_password': NEW, 'csrf': token})
    assert saved.status_code == 302
    assert client.get('/').status_code == 200


def test_the_policy_is_length_and_not_symbol_theatre():
    assert auth.password_problem('short') is not None
    assert auth.password_problem('            ') is not None
    assert auth.password_problem(' padded-passphrase ') is not None
    assert auth.password_problem('it.supervisor', 'it.supervisor') is not None
    assert auth.password_problem('a perfectly fine passphrase') is None
