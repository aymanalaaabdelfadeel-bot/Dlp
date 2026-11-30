"""Active Directory sign-in over LDAPS: mapped roles, local break-glass, nothing secret in the log."""

import os

import pytest
from app import ad_auth, audit, db, directory
from werkzeug.security import generate_password_hash

PASSWORD = 'TestPassword123!'
AD_PASSWORD = 'Directory-Password-9'
IT_GROUP = 'CN=FileGuard-IT,OU=Groups,DC=hospital,DC=local'
DOC_GROUP = 'CN=FileGuard-Docs,OU=Groups,DC=hospital,DC=local'

SETTINGS = {
    'enabled': True,
    'server': 'dc01.hospital.local',
    'port': 636,
    'transport': 'ldaps',
    'base_dn': 'DC=hospital,DC=local',
    'bind_dn': 'CN=svc-fileguard,OU=Service,DC=hospital,DC=local',
    'ca_cert_file': '/etc/ssl/certs/hospital-ca.pem',
    'group_map': {IT_GROUP: 'admin', DOC_GROUP: 'viewer'},
}


def sign_in(client, username, password):
    token = client.get('/api/console/session').json['csrf']
    return client.post(
        '/api/console/login',
        json={'username': username, 'password': password},
        headers={'X-CSRF-Token': token},
    )


def admin_headers(client):
    result = sign_in(client, 'admin', PASSWORD)
    assert result.status_code == 200, result.json
    return {'X-CSRF-Token': result.json['csrf']}


def add_account(username, role='viewer', source='local'):
    db.q(
        'INSERT INTO admins (username,password_hash,created_at,role,active,must_change_password,source) '
        'VALUES (?,?,?,?,1,0,?)',
        (username, generate_password_hash(PASSWORD), audit.now(), role, source),
    )


@pytest.fixture(autouse=True)
def application_context(app):
    with app.app_context():
        yield


def enable_directory(client):
    headers = admin_headers(client)
    response = client.post('/api/console/ad', json=SETTINGS, headers=headers)
    assert response.status_code == 200, response.json
    return headers


def fake_directory(monkeypatch, groups_by_user=None, password=AD_PASSWORD):
    groups_by_user = groups_by_user or {}
    calls = []

    def verify(username, supplied):
        calls.append(username)
        if supplied != password:
            return None
        return {
            'dn': f'CN={username},OU=Staff,DC=hospital,DC=local',
            'display': username.replace('.', ' ').title(),
            'groups': groups_by_user.get(username, [IT_GROUP]),
        }

    monkeypatch.setattr(ad_auth, 'verify', verify)
    return calls


def test_a_directory_user_signs_in_and_gets_the_role_their_group_maps_to(app, client, monkeypatch):
    enable_directory(client)
    fake_directory(monkeypatch, {'it.mona': [DOC_GROUP, IT_GROUP]})  # both groups: the higher wins
    result = sign_in(client, 'it.mona', AD_PASSWORD)
    assert result.status_code == 200, result.json
    assert result.json['role'] == 'admin'
    assert result.json['must_change_password'] is False
    with app.app_context():
        row = db.q('SELECT role,source FROM admins WHERE username=?', ('it.mona',), one=True)
        outcome = db.q("SELECT outcome FROM audit WHERE action='login' AND actor=?", ('it.mona',), one=True)
    assert row['role'] == 'admin' and row['source'] == 'ad'
    assert outcome['outcome'] == 'success_ad'


def test_a_wrong_directory_password_is_a_normal_failure(app, client, monkeypatch):
    enable_directory(client)
    fake_directory(monkeypatch)
    assert sign_in(client, 'it.mona', 'not-the-password').status_code == 401
    with app.app_context():
        assert db.q("SELECT COUNT(*) AS c FROM admins WHERE username=?", ('it.mona',), one=True)['c'] == 0
        row = db.q("SELECT outcome FROM audit WHERE action='login' AND target=?", ('it.mona',), one=True)
    assert row['outcome'] == 'failed'


def test_a_directory_user_without_a_mapped_group_is_refused_and_recorded(app, client, monkeypatch):
    enable_directory(client)
    fake_directory(monkeypatch, {'nurse.raw': ['CN=All Staff,OU=Groups,DC=hospital,DC=local']})
    response = sign_in(client, 'nurse.raw', AD_PASSWORD)
    assert response.status_code == 403
    with app.app_context():
        row = db.q("SELECT outcome FROM audit WHERE action='login' AND target=?", ('nurse.raw',), one=True)
        assert db.q("SELECT COUNT(*) AS c FROM admins WHERE username=?", ('nurse.raw',), one=True)['c'] == 0
    assert row['outcome'] == 'ad_denied:no-mapped-group'


def test_a_local_account_of_the_same_name_keeps_its_local_password(app, client, monkeypatch):
    # The fixture's 'admin' account is local: that is the break-glass account.
    enable_directory(client)
    fake_directory(monkeypatch, {'admin': [DOC_GROUP]})
    # The local password still works and the role is not taken over by the directory.
    local = sign_in(client, 'admin', PASSWORD)
    assert local.status_code == 200 and local.json['role'] == 'admin'
    # The directory password for that name does not open the console.
    client.post('/api/console/logout', json={}, headers={'X-CSRF-Token': local.json['csrf']})
    assert sign_in(client, 'admin', AD_PASSWORD).status_code == 401
    with app.app_context():
        row = db.q('SELECT role,source FROM admins WHERE username=?', ('admin',), one=True)
    assert row['role'] == 'admin' and row['source'] == 'local'


def test_a_directory_mirrored_account_cannot_be_used_with_a_local_password(app, client, monkeypatch):
    enable_directory(client)
    fake_directory(monkeypatch)
    assert sign_in(client, 'it.mona', AD_PASSWORD).status_code == 200
    client.post('/api/console/logout', json={})
    assert sign_in(client, 'it.mona', 'some-local-guess-1').status_code == 401


def test_directory_sign_in_is_not_attempted_when_it_is_switched_off(app, client, monkeypatch):
    calls = fake_directory(monkeypatch)
    assert sign_in(client, 'it.mona', AD_PASSWORD).status_code == 401
    assert calls == []


def test_the_directory_password_never_reaches_the_audit_trail(app, client, monkeypatch):
    enable_directory(client)
    fake_directory(monkeypatch)
    assert sign_in(client, 'it.mona', AD_PASSWORD).status_code == 200
    with app.app_context():
        trail = db.q('SELECT actor,action,target,outcome FROM audit')
        stored = db.q('SELECT * FROM ad_settings WHERE id=1', one=True)
    text = ' '.join(
        str(row[column]) for row in trail for column in ('actor', 'action', 'target', 'outcome')
    )
    assert AD_PASSWORD not in text
    assert AD_PASSWORD not in ' '.join(str(value) for value in tuple(stored))


def test_directory_settings_are_validated_and_only_an_admin_may_save_them(app, client):
    with app.app_context():
        add_account('it.supervisor', 'approver')
    viewer = sign_in(client, 'it.supervisor', PASSWORD)
    assert viewer.status_code == 200
    viewer_headers = {'X-CSRF-Token': viewer.json['csrf']}
    assert client.post('/api/console/ad', json=SETTINGS, headers=viewer_headers).status_code == 403

    headers = admin_headers(client)
    for bad in (
        {**SETTINGS, 'transport': 'ldap'},          # plain LDAP without the acknowledged-risk tick
        {**SETTINGS, 'transport': 'ldap', 'plaintext_acknowledged': 'yes'},
        {**SETTINGS, 'transport': 'nonsense'},
        {**SETTINGS, 'group_map': {IT_GROUP: 'owner'}},
        {**SETTINGS, 'base_dn': ''},
        {**SETTINGS, 'port': 0},
        {**SETTINGS, 'enabled': 'yes'},
        {**SETTINGS, 'group_map': {'not a dn': 'admin'}},
    ):
        assert client.post('/api/console/ad', json=bad, headers=headers).status_code == 400, bad
    page = client.get('/api/console/ad').json
    assert page['can_edit'] is True
    assert page['settings']['transport'] == 'ldaps'


def test_the_role_mapping_picks_the_highest_group():
    mapping = {IT_GROUP.lower(): 'admin', DOC_GROUP.lower(): 'viewer'}
    assert ad_auth.role_for([DOC_GROUP], mapping) == 'viewer'
    assert ad_auth.role_for([DOC_GROUP, IT_GROUP], mapping) == 'admin'
    assert ad_auth.role_for(['CN=Other,DC=hospital,DC=local'], mapping) is None


def test_plain_ldap_is_allowed_only_with_the_acknowledged_risk_tick(app, client):
    headers = admin_headers(client)
    refused = client.post('/api/console/ad', json={**SETTINGS, 'transport': 'ldap'}, headers=headers)
    assert refused.status_code == 400
    assert 'unencrypted' in refused.json['error']

    accepted = client.post(
        '/api/console/ad',
        json={**SETTINGS, 'transport': 'ldap', 'port': 389, 'plaintext_acknowledged': True},
        headers=headers,
    )
    assert accepted.status_code == 200, accepted.json
    assert accepted.json['settings']['transport'] == 'ldap'
    assert accepted.json['settings']['plaintext_acknowledged'] is True
    entry = db.q("SELECT outcome FROM audit WHERE action='ad.settings.save' ORDER BY id DESC", one=True)
    assert 'plain LDAP acknowledged' in entry['outcome']


def test_ldaps_is_still_the_default_and_switching_back_clears_the_tick(app, client):
    headers = admin_headers(client)
    client.post(
        '/api/console/ad',
        json={**SETTINGS, 'transport': 'ldap', 'port': 389, 'plaintext_acknowledged': True},
        headers=headers,
    )
    page = client.get('/api/console/ad').json['settings']
    assert page['transport'] == 'ldap' and page['plaintext_acknowledged'] is True

    back = client.post('/api/console/ad', json=SETTINGS, headers=headers).json['settings']
    assert back['transport'] == 'ldaps'
    assert back['plaintext_acknowledged'] is False
    assert ad_auth.current()['transport'] == 'ldaps'


class FakeLdap3:
    """Enough of ldap3 to record how each transport opens its connection."""

    ALL = 'ALL'
    AUTO_BIND_TLS_BEFORE_BIND = 'starttls-before-bind'

    def __init__(self):
        self.servers = []
        self.connections = []
        outer = self

        class Entry:
            entry_dn = 'CN=Ahmed,OU=Staff,DC=hospital,DC=local'
            memberOf = [IT_GROUP]
            displayName = 'Ahmed'

        class Connection:
            def __init__(self, server, user=None, password=None, auto_bind=None, **kwargs):
                self.server = server
                self.user = user
                self.auto_bind = auto_bind
                self.bound = True
                self.entries = [Entry()]
                outer.connections.append(self)

            def search(self, *args, **kwargs):
                return True

            def unbind(self):
                return None

        class Server:
            def __init__(self, host, port=None, use_ssl=False, tls=None, **kwargs):
                self.host, self.port, self.use_ssl, self.tls = host, port, use_ssl, tls
                outer.servers.append(self)

        self.Connection = Connection
        self.Server = Server
        self.Tls = lambda **kwargs: ('tls', kwargs)


@pytest.fixture
def fake_ldap3(monkeypatch):
    import sys

    fake = FakeLdap3()
    module = type(sys)('ldap3')
    module.ALL, module.AUTO_BIND_TLS_BEFORE_BIND = fake.ALL, fake.AUTO_BIND_TLS_BEFORE_BIND
    module.Connection, module.Server, module.Tls = fake.Connection, fake.Server, fake.Tls
    utils = type(sys)('ldap3.utils')
    conv = type(sys)('ldap3.utils.conv')
    conv.escape_filter_chars = lambda value: value
    monkeypatch.setitem(sys.modules, 'ldap3', module)
    monkeypatch.setitem(sys.modules, 'ldap3.utils', utils)
    monkeypatch.setitem(sys.modules, 'ldap3.utils.conv', conv)
    monkeypatch.setenv('FC_LDAP_PASSWORD', 'service-secret')
    return fake


def test_each_transport_opens_the_connection_it_promises(app, client, fake_ldap3):
    headers = admin_headers(client)

    def settings(**overrides):
        client.post('/api/console/ad', json={**SETTINGS, **overrides}, headers=headers)

    settings()
    assert ad_auth.verify('ahmed', AD_PASSWORD)
    assert fake_ldap3.servers[-1].use_ssl is True
    assert fake_ldap3.connections[-1].auto_bind is True
    assert fake_ldap3.servers[-1].tls[0] == 'tls'

    settings(transport='starttls', port=389)
    assert ad_auth.verify('ahmed', AD_PASSWORD)
    assert fake_ldap3.servers[-1].use_ssl is False
    # The bind waits for the upgrade: no credential goes out on the clear connection.
    assert fake_ldap3.connections[-1].auto_bind == 'starttls-before-bind'

    settings(transport='ldap', port=389, plaintext_acknowledged=True)
    assert ad_auth.verify('ahmed', AD_PASSWORD)
    assert fake_ldap3.servers[-1].use_ssl is False
    assert fake_ldap3.servers[-1].tls is None
    assert fake_ldap3.connections[-1].auto_bind is True


def test_every_directory_path_reads_the_same_secret(monkeypatch):
    """F-02: the installer wrote LDAP_PASSWORD while sign-in and account disable read FC_LDAP_PASSWORD.

    One name is canonical now, and the old name is mapped once at startup so an install that was
    configured before the change keeps signing in instead of silently binding with an empty password.
    """
    monkeypatch.delenv('FC_LDAP_PASSWORD', raising=False)
    monkeypatch.setenv('LDAP_PASSWORD', 'legacy-secret')
    from app import create_app
    create_app({'TESTING': True, 'SECRET_KEY': 'x'})
    assert os.environ['FC_LDAP_PASSWORD'] == 'legacy-secret'
    assert ad_auth.service_password() == 'legacy-secret'
    # Group writes go through the adapter, and it must resolve the same secret.
    monkeypatch.setenv('LDAP_URI', 'ldaps://dc01.hospital.local:636')
    monkeypatch.setenv('LDAP_BIND_DN', 'CN=svc-fileguard,OU=Service,DC=hospital,DC=local')
    monkeypatch.setenv('LDAP_BASE_DN', 'DC=hospital,DC=local')
    monkeypatch.setenv('AD_GROUP_BASE', 'OU=Groups,DC=hospital,DC=local')
    adapter = directory.from_env()
    assert isinstance(adapter, directory.LdapDirectory)
    assert adapter.password == 'legacy-secret'
    # A new install sets the canonical name only, and everything reads it.
    monkeypatch.setenv('FC_LDAP_PASSWORD', 'new-secret')
    assert ad_auth.service_password() == 'new-secret'
    assert directory.from_env().password == 'new-secret'
    assert ad_auth.current()['bind_password_set'] is True
