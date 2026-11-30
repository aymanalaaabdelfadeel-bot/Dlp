"""A per-address limit on /api/console/login: off by default, and it reads the real client address
only through a configured trusted proxy."""

import itertools

import pytest

counter = itertools.count()


@pytest.fixture(autouse=True)
def fresh_state(app):
    app.extensions.pop("ratelimit", None)


def attempt(client, peer="10.0.0.5", forwarded=None):
    headers = {"X-CSRF-Token": client.get("/api/console/session").json["csrf"]}
    if forwarded:
        headers["X-Forwarded-For"] = forwarded
    return client.post(
        "/api/console/login",
        json={"username": f"nobody{next(counter)}", "password": "wrong"},  # a new name each time keeps the per-name lockout out of it
        headers=headers,
        environ_base={"REMOTE_ADDR": peer},
    ).status_code


def test_it_ships_off_so_nobody_behind_one_address_is_locked_out(app, client):
    assert app.config["RATE_LIMIT_CONSOLE_LOGIN"] == 0
    assert 429 not in {attempt(client) for _ in range(60)}


def test_once_switched_on_the_fourth_attempt_from_an_address_is_refused(app, client):
    app.config["RATE_LIMIT_CONSOLE_LOGIN"] = 3
    first = [attempt(client) for _ in range(3)]
    assert 429 not in first
    assert attempt(client) == 429
    assert attempt(client, peer="10.0.0.6") != 429  # another address is untouched


def test_a_visitor_cannot_dodge_the_limit_by_writing_x_forwarded_for(app, client):
    app.config["RATE_LIMIT_CONSOLE_LOGIN"] = 3
    app.config["TRUST_PROXY_HEADERS"] = True
    app.config["TRUSTED_PROXIES"] = "172.18.0.0/16"
    # The request comes straight from the visitor, not from the proxy: the header is ignored.
    codes = [attempt(client, peer="203.0.113.9", forwarded=f"198.51.100.{n}") for n in range(5)]
    assert codes[3:] == [429, 429]


def test_trust_proxy_headers_without_a_proxy_list_believes_no_header(app, client):
    app.config["RATE_LIMIT_CONSOLE_LOGIN"] = 3
    app.config["TRUST_PROXY_HEADERS"] = True
    codes = [attempt(client, peer="172.18.0.2", forwarded=f"198.51.100.{n}") for n in range(5)]
    assert codes[3:] == [429, 429]


def test_behind_a_trusted_proxy_each_real_client_has_its_own_count(app, client):
    app.config["RATE_LIMIT_CONSOLE_LOGIN"] = 3
    app.config["TRUST_PROXY_HEADERS"] = True
    app.config["TRUSTED_PROXIES"] = "172.18.0.2"
    for _ in range(3):
        attempt(client, peer="172.18.0.2", forwarded="198.51.100.1")
    assert attempt(client, peer="172.18.0.2", forwarded="198.51.100.1") == 429
    assert attempt(client, peer="172.18.0.2", forwarded="198.51.100.2") != 429


def test_a_fake_left_hand_address_does_not_give_a_client_a_fresh_count(app, client):
    app.config["RATE_LIMIT_CONSOLE_LOGIN"] = 3
    app.config["TRUST_PROXY_HEADERS"] = True
    app.config["TRUSTED_PROXIES"] = "172.18.0.2"
    # The proxy appends the real address on the right; whatever the client put on the left is ignored.
    codes = [attempt(client, peer="172.18.0.2", forwarded=f"1.2.3.{n}, 198.51.100.7") for n in range(5)]
    assert codes[3:] == [429, 429]
