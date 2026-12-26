"""Offline test harness for the off-chain bot.

Loaded by pytest before any test module, so the set-up below happens before any bot module is imported:

1. Dummy configuration: `client_consts` reads API_KEY / WALLET_PASS from the environment at import time, so we
   set obvious dummy values (overriding any real ones in the shell) and point the node and explorer URLs at
   unreachable `.invalid` hosts.
2. No log files: `logger.set_logger` would write `main.log` into the current directory; in tests it returns a
   plain logger instead (pytest's `caplog` still sees every message).
3. No network: TCP connects, DNS lookups and database connections raise `NetworkBlocked`, and any attempt fails
   the test even if the bot code catches the exception.
4. `fake_requests` fixture: replaces `requests.get` / `requests.post` with queued canned responses and records
   every call. It also replaces `time.sleep`, so retry loops run instantly. Only those two functions are faked
   (all the bot uses today); a `requests.Session` or `requests.request` call is not, and is stopped by the
   network block instead.

Nothing here talks to a node, an explorer or a wallet, and nothing is ever signed or submitted.
"""
import json
import logging
import os
import socket
import sys

import pytest

# Keep __pycache__ out of the bot's folders (pytest has already cached this file in tests/__pycache__).
sys.dont_write_bytecode = True

# ---------------------------------------------------------------------------------------------------------------
# 1. Dummy configuration

NODE_URL = "http://node.invalid:9053"
EXPLORER_URL = "https://explorer.invalid/api/v1"
DUMMY_API_KEY = "dummy-test-key"
DUMMY_WALLET_PASS = "dummy-test-pass"

os.environ["API_KEY"] = DUMMY_API_KEY
os.environ["WALLET_PASS"] = DUMMY_WALLET_PASS
os.environ.pop("DATABASE_URL", None)

import client_consts  # noqa: E402  (must come after the environment is set)

# Other modules copy these with `from client_consts import ...`, so they must be replaced before those imports.
client_consts.node_url = NODE_URL
client_consts.explorer_url = EXPLORER_URL

# ---------------------------------------------------------------------------------------------------------------
# 2. No log files

import logger as bot_logger  # noqa: E402


def _test_logger(name, log_file=None):
    log = logging.getLogger(name)
    log.setLevel(logging.DEBUG)
    return log


bot_logger.set_logger = _test_logger

# ---------------------------------------------------------------------------------------------------------------
# 3. No network


class NetworkBlocked(RuntimeError):
    pass


network_attempts = []  # every blocked attempt, so a test fails even if the bot swallows the exception


def _block(what):
    def blocked(*args, **kwargs):
        network_attempts.append(f"{what}{args}")
        raise NetworkBlocked(f"real network access is disabled in tests: {what}{args}")
    return blocked


socket.socket.connect = _block("socket.connect")
socket.socket.connect_ex = _block("socket.connect_ex")
socket.create_connection = _block("socket.create_connection")
socket.getaddrinfo = _block("socket.getaddrinfo")
socket.gethostbyname = _block("socket.gethostbyname")
socket.gethostbyname_ex = _block("socket.gethostbyname_ex")

import psycopg2  # noqa: E402

psycopg2.connect = _block("psycopg2.connect")  # connects from C code, so the socket patches above do not see it


@pytest.fixture(autouse=True)
def fail_on_network_attempt():
    network_attempts.clear()
    yield
    if network_attempts:
        attempts = list(network_attempts)
        network_attempts.clear()
        pytest.fail(f"test tried to use the real network: {attempts}")


# ---------------------------------------------------------------------------------------------------------------
# 4. Fake requests


class FakeResponse:
    """The parts of requests.Response the bot uses (status_code, text, json(), raise_for_status()), plus ok and headers."""

    def __init__(self, status_code=200, json_body=None, text=None, headers=None):
        self.status_code = status_code
        self.text = text if text is not None else ("" if json_body is None else json.dumps(json_body))
        self.headers = dict(headers or {})

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        # Like requests: only 4xx / 5xx raise. Without this, bot code that calls it inside `except Exception`
        # would treat every canned response as an error.
        if self.status_code >= 400:
            import requests
            raise requests.exceptions.HTTPError(f"{self.status_code} error (fake response)", response=self)


class FakeRequests:
    """Queue of canned HTTP responses plus a record of every call.

        fake_requests.add("GET", f"{EXPLORER_URL}/boxes/abc", json={"boxId": "abc"})
        fake_requests.add("POST", f"{NODE_URL}/wallet/transaction/send", status_code=400, text="bad tx")
        fake_requests.add("GET", NODE_URL, raises=requests.exceptions.ConnectionError("down"))
        fake_requests.add("GET", NODE_URL, headers={"Content-Type": "application/json"})

    A response matches when the method is equal and the requested URL starts with the given URL. Each queued
    response is used once, oldest first (add the same one several times to answer repeated calls). A call with
    no queued response fails the test, so a test can never fall through to the real network.
    """

    def __init__(self):
        self.queue = []   # [(method, url_prefix, FakeResponse or exception)]
        self.calls = []   # [dict(method, url, headers, json, data, params, kwargs)]
        self.sleeps = []  # seconds passed to time.sleep

    def add(self, method, url, json=None, text=None, status_code=200, raises=None, headers=None):
        answer = raises if raises is not None else FakeResponse(status_code, json, text, headers)
        self.queue.append((method.upper(), url, answer))
        return self

    def _request(self, method, url, params=None, data=None, json=None, headers=None, **kwargs):
        self.calls.append({"method": method, "url": url, "headers": headers, "json": json, "data": data,
                           "params": params, "kwargs": kwargs})
        for i, (m, prefix, answer) in enumerate(self.queue):
            if m == method and url.startswith(prefix):
                del self.queue[i]
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        pytest.fail(f"unexpected HTTP call (no canned response queued): {method} {url}")

    def get(self, url, params=None, **kwargs):
        return self._request("GET", url, params=params, **kwargs)

    def post(self, url, data=None, json=None, **kwargs):
        return self._request("POST", url, data=data, json=json, **kwargs)

    def urls(self, method=None):
        return [c["url"] for c in self.calls if method is None or c["method"] == method.upper()]


@pytest.fixture
def fake_requests(monkeypatch):
    """Replace requests.get / requests.post and time.sleep for one test; see FakeRequests.

    requests.Session and requests.request are not faked: such a call hits the network block and fails the test.
    """
    import time

    import requests

    fake = FakeRequests()
    monkeypatch.setattr(requests, "get", fake.get)
    monkeypatch.setattr(requests, "post", fake.post)
    monkeypatch.setattr(time, "sleep", fake.sleeps.append)
    return fake
