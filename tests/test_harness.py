"""Tests for the harness itself: the network really is blocked, and fake_requests behaves as documented."""
import socket
import time

import psycopg2
import pytest
import requests

import conftest
from conftest import NODE_URL, EXPLORER_URL, NetworkBlocked


def test_socket_connect_is_blocked_and_recorded():
    with pytest.raises(NetworkBlocked):
        socket.create_connection(("example.com", 80))
    with pytest.raises(NetworkBlocked):
        socket.socket().connect(("127.0.0.1", 9053))
    assert len(conftest.network_attempts) == 2
    conftest.network_attempts.clear()  # this test made the attempts on purpose


def test_dns_lookup_is_blocked():
    with pytest.raises(NetworkBlocked):
        socket.getaddrinfo("example.com", 443)
    conftest.network_attempts.clear()


def test_database_connection_is_blocked():
    with pytest.raises(NetworkBlocked):
        psycopg2.connect("postgresql://127.0.0.1/any")
    assert len(conftest.network_attempts) == 1
    conftest.network_attempts.clear()


def test_real_requests_call_cannot_reach_the_network():
    # Without the fake_requests fixture, requests goes down to the socket layer and is stopped there.
    with pytest.raises(Exception):
        requests.get(f"{NODE_URL}/info", timeout=1)
    assert conftest.network_attempts, "the attempt must be recorded so the test fails even if it is swallowed"
    conftest.network_attempts.clear()


def test_fake_requests_serves_queued_responses_in_order(fake_requests):
    fake_requests.add("GET", f"{EXPLORER_URL}/boxes/", json={"n": 1})
    fake_requests.add("GET", f"{EXPLORER_URL}/boxes/", status_code=500, text="oops")

    first = requests.get(f"{EXPLORER_URL}/boxes/abc")
    second = requests.get(f"{EXPLORER_URL}/boxes/def")

    assert (first.status_code, first.json()) == (200, {"n": 1})
    assert (second.status_code, second.text, second.ok) == (500, "oops", False)
    assert fake_requests.queue == []


def test_fake_requests_matches_method_and_records_calls(fake_requests):
    url = f"{NODE_URL}/script/p2sAddress"
    fake_requests.add("POST", url, json={"address": "dummy"})

    response = requests.post(url, json={"source": "true"}, headers={"api_key": "x"})

    assert response.json() == {"address": "dummy"}
    assert fake_requests.calls == [{"method": "POST", "url": url, "headers": {"api_key": "x"},
                                    "json": {"source": "true"}, "data": None, "params": None, "kwargs": {}}]
    assert fake_requests.urls("POST") == [url]
    assert fake_requests.urls("GET") == []


def test_fake_requests_can_raise(fake_requests):
    fake_requests.add("GET", NODE_URL, raises=requests.exceptions.ConnectionError("node down"))
    with pytest.raises(requests.exceptions.ConnectionError):
        requests.get(f"{NODE_URL}/info")


def test_fake_requests_fails_on_unexpected_call(fake_requests):
    fake_requests.add("GET", f"{NODE_URL}/info", json={})
    # pytest.fail raises a BaseException, so bot code with `except Exception` cannot hide it.
    with pytest.raises(pytest.fail.Exception, match="unexpected HTTP call"):
        requests.post(f"{NODE_URL}/info")
    with pytest.raises(pytest.fail.Exception, match="unexpected HTTP call"):
        requests.get(f"{EXPLORER_URL}/info")


def test_fake_requests_replaces_sleep(fake_requests):
    time.sleep(200)
    assert fake_requests.sleeps == [200]


def test_fake_response_raise_for_status(fake_requests):
    fake_requests.add("GET", NODE_URL, json={"ok": 1})
    fake_requests.add("GET", NODE_URL, status_code=404, text="not found")

    requests.get(f"{NODE_URL}/info").raise_for_status()  # 200: no error
    missing = requests.get(f"{NODE_URL}/info")
    with pytest.raises(requests.exceptions.HTTPError) as error:
        missing.raise_for_status()
    assert error.value.response is missing


def test_fake_response_headers(fake_requests):
    fake_requests.add("GET", NODE_URL, headers={"X-Test": "1"})
    fake_requests.add("GET", NODE_URL, json={})

    first = requests.get(f"{NODE_URL}/info")
    plain = requests.get(f"{NODE_URL}/info")

    assert first.headers == {"X-Test": "1"}
    assert plain.headers == {}
