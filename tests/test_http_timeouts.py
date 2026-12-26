"""Every HTTP call has a timeout; GETs retry a bounded number of times, POSTs (sign / submit) are never retried.

All offline: the fake_requests fixture answers every call and records time.sleep instead of sleeping.
"""
import ast
import math
import pathlib

import pytest
import requests

from conftest import NODE_URL, EXPLORER_URL, DUMMY_API_KEY
from consts import ERROR, HTTP_TIMEOUT, REQUEST_DELAY, REQUEST_DELAY_MAX
from helpers import node_calls
from helpers.generic_calls import get_request

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _timeouts(fake_requests):
    return [call["kwargs"].get("timeout") for call in fake_requests.calls]


# --- the constants ------------------------------------------------------------------------------------------------

def test_timeout_is_a_finite_connect_read_pair():
    connect, read = HTTP_TIMEOUT
    assert 0 < connect <= 30 and math.isfinite(connect)
    assert 0 < read <= 120 and math.isfinite(read)


def test_request_delay_is_seconds_not_minutes():
    # It used to be 200 (slept as seconds), i.e. up to 1000 s of sleeping for one failing GET.
    assert 0 < REQUEST_DELAY <= REQUEST_DELAY_MAX <= 60


# --- get_request -----------------------------------------------------------------------------------------------------

def test_get_request_passes_the_timeout_on_every_attempt(fake_requests):
    url = f"{NODE_URL}/info"
    fake_requests.add("GET", url, raises=requests.exceptions.ReadTimeout("slow"))
    fake_requests.add("GET", url, status_code=503)
    fake_requests.add("GET", url, json={})

    assert get_request(url).json() == {}
    assert _timeouts(fake_requests) == [HTTP_TIMEOUT] * 3


def test_get_request_gives_up_after_max_retries_with_capped_backoff(fake_requests):
    url = f"{EXPLORER_URL}/info"
    for _ in range(8):
        fake_requests.add("GET", url, status_code=500)

    assert get_request(url, max_retries=8) is None

    assert len(fake_requests.calls) == 8
    # One wait between attempts (none after the last), doubling from REQUEST_DELAY and capped.
    assert fake_requests.sleeps == [min(REQUEST_DELAY_MAX, REQUEST_DELAY * 2 ** i) for i in range(7)]
    assert max(fake_requests.sleeps) == REQUEST_DELAY_MAX


def test_get_request_default_is_five_attempts_and_under_a_minute_of_waiting(fake_requests):
    url = f"{EXPLORER_URL}/info"
    for _ in range(5):
        fake_requests.add("GET", url, raises=requests.exceptions.ConnectionError("down"))

    assert get_request(url) is None

    assert len(fake_requests.calls) == 5
    assert len(fake_requests.sleeps) == 4
    assert sum(fake_requests.sleeps) < 60


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_get_request_retries_rate_limit_and_server_errors(fake_requests, status):
    url = f"{EXPLORER_URL}/info"
    fake_requests.add("GET", url, status_code=status)
    fake_requests.add("GET", url, json={"ok": True})

    assert get_request(url).json() == {"ok": True}
    assert len(fake_requests.calls) == 2
    assert fake_requests.sleeps == [REQUEST_DELAY]


@pytest.mark.parametrize("status", [400, 401, 403, 405, 302])
def test_get_request_does_not_retry_other_statuses(fake_requests, status):
    url = f"{NODE_URL}/info"
    fake_requests.add("GET", url, status_code=status)

    assert get_request(url) is None
    assert len(fake_requests.calls) == 1
    assert fake_requests.sleeps == []


def test_get_request_404_is_still_returned_at_once(fake_requests):
    fake_requests.add("GET", f"{NODE_URL}/utxo/byId/x", status_code=404)

    assert get_request(f"{NODE_URL}/utxo/byId/x") == 404
    assert len(fake_requests.calls) == 1


@pytest.mark.parametrize("error", [
    requests.exceptions.ConnectionError("refused"),
    requests.exceptions.ConnectTimeout("connect timeout"),
    requests.exceptions.ReadTimeout("read timeout"),
    requests.exceptions.ChunkedEncodingError("connection dropped mid-body"),
])
def test_get_request_retries_network_errors(fake_requests, error):
    url = f"{NODE_URL}/info"
    fake_requests.add("GET", url, raises=error)
    fake_requests.add("GET", url, json={})

    assert get_request(url).json() == {}
    assert len(fake_requests.calls) == 2


def test_get_request_does_not_retry_a_request_that_cannot_work(fake_requests):
    url = f"{NODE_URL}/info"
    fake_requests.add("GET", url, raises=requests.exceptions.InvalidURL("bad url"))

    assert get_request(url) is None
    assert len(fake_requests.calls) == 1
    assert fake_requests.sleeps == []


def test_get_request_keeps_api_key_only_for_the_node_on_retries(fake_requests):
    fake_requests.add("GET", f"{NODE_URL}/info", status_code=502)
    fake_requests.add("GET", f"{NODE_URL}/info", json={})
    fake_requests.add("GET", f"{EXPLORER_URL}/info", status_code=502)
    fake_requests.add("GET", f"{EXPLORER_URL}/info", json={})

    get_request(f"{NODE_URL}/info")
    get_request(f"{EXPLORER_URL}/info")

    assert [c["headers"] for c in fake_requests.calls] == [{"api_key": DUMMY_API_KEY}] * 2 + [{}] * 2


def test_platform_explorer_fetch_no_longer_sleeps_for_minutes(fake_requests):
    # fetch_transaction_data passes delay=REQUEST_DELAY explicitly; three failures used to mean 600 s of sleep.
    from helpers.platform_functions import fetch_transaction_data
    for _ in range(3):
        fake_requests.add("GET", "https://api.ergoplatform.com/api/v1/transactions/abc", status_code=503)

    assert fetch_transaction_data("abc") is None
    assert len(fake_requests.calls) == 3
    assert fake_requests.sleeps == [REQUEST_DELAY, 2 * REQUEST_DELAY]


# --- sign_tx: submitted once, never retried ------------------------------------------------------------------------

SEND_URL = f"{NODE_URL}/wallet/transaction/send"


def test_sign_tx_has_a_timeout_and_returns_the_tx_id(fake_requests):
    fake_requests.add("POST", SEND_URL, json="tx-id-1")

    assert node_calls.sign_tx({"requests": []}) == "tx-id-1"
    assert _timeouts(fake_requests) == [HTTP_TIMEOUT]
    assert fake_requests.calls[0]["headers"] == {"api_key": DUMMY_API_KEY}


def test_sign_tx_read_timeout_is_not_retried(fake_requests, caplog):
    # The node may have signed and broadcast the tx before the answer was lost: sending again is unsafe.
    fake_requests.add("POST", SEND_URL, raises=requests.exceptions.ReadTimeout("no answer"))
    fake_requests.add("POST", SEND_URL, json="tx-id-2")  # would be used by a (wrong) retry

    assert node_calls.sign_tx({"requests": []}) == ERROR
    assert len(fake_requests.calls) == 1
    assert fake_requests.sleeps == []
    assert "may or may not have been sent" in caplog.text


@pytest.mark.parametrize("dropped", [
    requests.exceptions.ConnectionError("Connection aborted. RemoteDisconnected('closed without response')"),
    requests.exceptions.ChunkedEncodingError("connection dropped in the middle of the answer"),
])
def test_sign_tx_dropped_connection_is_not_retried_and_says_outcome_unknown(fake_requests, caplog, dropped):
    # The node closed the connection after reading the request: same unknown outcome as a read timeout.
    fake_requests.add("POST", SEND_URL, raises=dropped)
    fake_requests.add("POST", SEND_URL, json="tx-id-2")  # would be used by a (wrong) retry

    assert node_calls.sign_tx({"requests": []}) == ERROR
    assert len(fake_requests.calls) == 1
    assert fake_requests.sleeps == []
    assert "may or may not have been sent" in caplog.text


def test_sign_tx_connect_timeout_is_not_called_outcome_unknown(fake_requests, caplog):
    # A connect timeout means the request never left: no "maybe sent" warning for the operator.
    fake_requests.add("POST", SEND_URL, raises=requests.exceptions.ConnectTimeout("connect timeout"))

    assert node_calls.sign_tx({"requests": []}) == ERROR
    assert len(fake_requests.calls) == 1
    assert "may or may not have been sent" not in caplog.text


@pytest.mark.parametrize("answer", [
    {"raises": requests.exceptions.ConnectionError("refused")},
    {"raises": requests.exceptions.ConnectTimeout("connect timeout")},
    {"status_code": 500, "text": "internal error"},
    {"status_code": 503, "text": "busy"},
])
def test_sign_tx_other_failures_are_not_retried_either(fake_requests, answer):
    fake_requests.add("POST", SEND_URL, **answer)
    fake_requests.add("POST", SEND_URL, json="tx-id-3")

    assert node_calls.sign_tx({"requests": []}) == ERROR
    assert len(fake_requests.calls) == 1


def test_sign_tx_double_spend_answer_unchanged(fake_requests):
    fake_requests.add("POST", SEND_URL, status_code=400, text="Double spending attempt")

    assert node_calls.sign_tx({"requests": []}) == node_calls.DOUBLE_SPENDING_ATTEMPT


# --- the other direct requests calls in node_calls ------------------------------------------------------------------

@pytest.mark.parametrize("compile_call", [
    lambda: node_calls.generate_dummy_script("9fakeAddress"),
    lambda: node_calls.generate_dummy_script_liquidations("9fakeAddress"),
    lambda: node_calls.compile_script("sigmaProp(true)"),
])
def test_script_compilation_has_a_timeout(fake_requests, compile_call):
    fake_requests.add("POST", f"{NODE_URL}/script/p2sAddress", json={"address": "9compiled"})

    assert compile_call() == "9compiled"
    assert _timeouts(fake_requests) == [HTTP_TIMEOUT]


def test_script_compilation_timeout_returns_none_once(fake_requests):
    fake_requests.add("POST", f"{NODE_URL}/script/p2sAddress", raises=requests.exceptions.ReadTimeout("slow"))

    assert node_calls.compile_script("sigmaProp(true)") is None
    assert len(fake_requests.calls) == 1


def test_unlock_wallet_has_a_timeout_and_is_sent_once(fake_requests):
    fake_requests.add("POST", f"{NODE_URL}/wallet/unlock", status_code=200)

    assert node_calls.unlock_wallet() == 200
    assert _timeouts(fake_requests) == [HTTP_TIMEOUT]


def test_clean_node_has_a_timeout_on_every_call(fake_requests):
    fake_requests.add("GET", "https://api.ergoplatform.com/api/v1/boxes/unspent/byAddress/",
                      json={"items": [{"boxId": "b1", "value": "5000000", "assets": []}]})
    fake_requests.add("GET", f"{NODE_URL}/utxo/withPool/byIdBinary/b1", json={"bytes": "00"})
    fake_requests.add("POST", SEND_URL, json="tx-id-4")

    assert node_calls.clean_node(1000000) == "tx-id-4"
    assert [c["method"] for c in fake_requests.calls] == ["GET", "GET", "POST"]
    assert _timeouts(fake_requests) == [HTTP_TIMEOUT] * 3


# --- nothing in the repository calls requests without a timeout ----------------------------------------------------

def _is_none(value):
    return isinstance(value, ast.Constant) and value.value is None


def _requests_calls_without_timeout():
    # Finds `requests.<verb>(...)` calls with no timeout= or with timeout=None. Known blind spots (none of these
    # patterns is used in the repo today): `import requests as rq`, `from requests import get`, `Session()`
    # calls, and a timeout passed through **kwargs (that one is flagged even when the dict has a timeout).
    missing = []
    for path in REPO_ROOT.rglob("*.py"):
        rel = path.relative_to(REPO_ROOT)
        if rel.parts[0] in ("tests", ".git") or "site-packages" in rel.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(rel))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "requests"
                    and node.func.attr in ("get", "post", "put", "patch", "delete", "head", "request")
                    and not any(k.arg == "timeout" and not _is_none(k.value) for k in node.keywords)):
                missing.append(f"{rel}:{node.lineno}")
    return missing


def test_every_requests_call_in_the_repo_has_a_timeout():
    # Covers the entry-point scripts too (setup.py, risk_rating/), which the tests must not run.
    assert _requests_calls_without_timeout() == []
