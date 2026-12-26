"""Pin today's behaviour of helpers.generic_calls.get_request, using the fake_requests fixture."""
import requests

from conftest import NODE_URL, EXPLORER_URL, DUMMY_API_KEY
from consts import REQUEST_DELAY
from helpers.generic_calls import get_request


def test_returns_response_on_200(fake_requests):
    fake_requests.add("GET", f"{EXPLORER_URL}/boxes/abc", json={"boxId": "abc"})

    response = get_request(f"{EXPLORER_URL}/boxes/abc")

    assert response.json() == {"boxId": "abc"}
    assert fake_requests.sleeps == []


def test_returns_404_code_on_not_found(fake_requests):
    fake_requests.add("GET", f"{EXPLORER_URL}/boxes/missing", status_code=404)

    assert get_request(f"{EXPLORER_URL}/boxes/missing") == 404
    assert len(fake_requests.calls) == 1


def test_retries_errors_then_succeeds(fake_requests):
    url = f"{NODE_URL}/info"
    fake_requests.add("GET", url, status_code=500)
    fake_requests.add("GET", url, raises=requests.exceptions.ConnectionError("node down"))
    fake_requests.add("GET", url, json={"fullHeight": 1})

    response = get_request(url)

    assert response.json() == {"fullHeight": 1}
    assert len(fake_requests.calls) == 3
    assert fake_requests.sleeps == [REQUEST_DELAY, 2 * REQUEST_DELAY]  # exponential backoff


def test_gives_up_after_max_retries(fake_requests):
    url = f"{NODE_URL}/info"
    for _ in range(3):
        fake_requests.add("GET", url, status_code=503)

    assert get_request(url, max_retries=3) is None
    assert len(fake_requests.calls) == 3


def test_api_key_goes_to_the_node_only(fake_requests):
    fake_requests.add("GET", f"{NODE_URL}/info", json={})
    fake_requests.add("GET", f"{EXPLORER_URL}/info", json={})

    get_request(f"{NODE_URL}/info")
    get_request(f"{EXPLORER_URL}/info")

    node_call, explorer_call = fake_requests.calls
    assert node_call["headers"] == {"api_key": DUMMY_API_KEY}
    assert explorer_call["headers"] == {}
