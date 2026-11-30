"""Enrollment is closed until an operator opens it, and the window closes itself."""

import pytest
from app import db, enrollment

PASSWORD = 'TestPassword123!'


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        # These tests exercise the console window, so the legacy environment path is off.
        app.config['ENROLLMENT_ENABLED'] = False
        yield


def enroll(client, token, host='RECOVERY-LAB01'):
    return client.post('/api/agent/enroll', json={'hostname': host, 'token': token})


def sign_in(client, role='admin'):
    session = client.get('/api/console/session').json
    result = client.post(
        '/api/console/login',
        json={'username': 'admin', 'password': PASSWORD},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert result.status_code == 200, result.json
    return {'X-CSRF-Token': result.json['csrf']}


def test_enrollment_is_closed_until_someone_opens_it(app, client):
    assert enroll(client, 'test-enrollment-token').status_code == 403
    assert enrollment.current()['open'] is False


def test_opening_returns_the_token_once_and_that_token_enrolls(app, client):
    window = enrollment.open_window('admin', 24)
    assert window['token'] and window['expires_at']
    # The token is not readable afterwards, only its digest is kept.
    assert 'token' not in enrollment.current()
    assert db.q('SELECT token_hash FROM enrollment_settings WHERE id=1', one=True)['token_hash'] != window['token']
    assert enroll(client, window['token']).status_code == 200
    assert enroll(client, 'test-enrollment-token').status_code == 403


def test_the_window_closes_itself_when_it_runs_out(app, client):
    window = enrollment.open_window('admin', 1)
    db.q("UPDATE enrollment_settings SET expires_at='2020-01-01T00:00:00Z' WHERE id=1")
    assert enroll(client, window['token']).status_code == 403
    assert enrollment.current()['open'] is False


def test_closing_refuses_the_token_it_issued(app, client):
    window = enrollment.open_window('admin', 24)
    enrollment.close('admin')
    assert enroll(client, window['token']).status_code == 403


def test_opening_again_replaces_the_previous_token(app, client):
    first = enrollment.open_window('admin', 24)
    second = enrollment.open_window('admin', 24)
    assert first['token'] != second['token']
    assert enroll(client, first['token']).status_code == 403
    assert enroll(client, second['token']).status_code == 200


def test_the_hours_are_bounded(app):
    with pytest.raises(ValueError):
        enrollment.open_window('admin', 0)
    with pytest.raises(ValueError):
        enrollment.open_window('admin', 1000)


def test_the_console_shows_when_it_closes_and_never_the_token(app, client):
    headers = sign_in(client)
    assert client.get('/api/console/enrollment').json['open'] is False
    opened = client.post('/api/console/enrollment/open', json={'hours': 24}, headers=headers)
    assert opened.status_code == 201
    body = opened.json
    assert body['token'] and body['open'] is True and body['minutes_remaining'] > 0
    later = client.get('/api/console/enrollment', headers=headers).json
    assert 'token' not in later and later['open'] is True
    assert client.post('/api/console/enrollment/close', headers=headers).json['open'] is False
