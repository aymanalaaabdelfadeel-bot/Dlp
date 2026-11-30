"""The session cookie must be Secure whenever the browser reached the console over TLS."""

PASSWORD = 'TestPassword123!'


def sign_in_over(client, base_url):
    session = client.get('/api/console/session', base_url=base_url).json
    return client.post(
        '/api/console/login',
        json={'username': 'admin', 'password': PASSWORD},
        headers={'X-CSRF-Token': session['csrf']},
        base_url=base_url,
    )


def test_a_login_over_tls_gets_a_secure_cookie_even_on_the_testing_defaults(app, client):
    # FC_ENV is unset in the test environment, which is exactly the mis-set case this guards.
    response = sign_in_over(client, 'https://console.hospital.example')
    assert response.status_code == 200
    assert 'Secure' in response.headers.get('Set-Cookie', '')


def test_a_proxy_that_reports_https_is_treated_as_tls(app, client):
    session = client.get('/api/console/session').json
    response = client.post(
        '/api/console/login',
        json={'username': 'admin', 'password': PASSWORD},
        headers={'X-CSRF-Token': session['csrf'], 'X-Forwarded-Proto': 'https'},
    )
    assert response.status_code == 200
    assert 'Secure' in response.headers.get('Set-Cookie', '')


def test_plain_http_on_the_testing_defaults_does_not_mark_it_secure(app, client):
    response = sign_in_over(client, 'http://127.0.0.1:8000')
    assert response.status_code == 200
    assert 'Secure' not in response.headers.get('Set-Cookie', '')
