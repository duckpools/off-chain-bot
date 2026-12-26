"""client_consts reads the node and explorer URLs from the environment (NODE_URL required, EXPLORER_URL optional).

Each test loads a fresh copy of client_consts.py under another module name, so the copy the other tests and bot
modules use (configured by conftest) is never touched.
"""
import importlib.util
import pathlib
import re

import pytest

import client_consts

PUBLIC_EXPLORER = "https://api.ergoplatform.com/api/v1"


def load_client_consts():
    path = pathlib.Path(client_consts.__file__)
    spec = importlib.util.spec_from_file_location("client_consts_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("value", [None, "", "   "])
def test_missing_node_url_is_a_clear_error(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("NODE_URL", raising=False)
    else:
        monkeypatch.setenv("NODE_URL", value)
    with pytest.raises(RuntimeError, match="NODE_URL is not set"):
        load_client_consts()


def test_node_url_from_environment_is_used(monkeypatch):
    monkeypatch.setenv("NODE_URL", "http://my-node.invalid:9053")
    assert load_client_consts().node_url == "http://my-node.invalid:9053"


@pytest.mark.parametrize("value", ["http://my-node.invalid:9053/", " http://my-node.invalid:9053// \n"])
def test_node_url_trailing_slash_and_spaces_are_dropped(monkeypatch, value):
    # The bot joins node_url + "/path", so a trailing "/" would give "//path".
    monkeypatch.setenv("NODE_URL", value)
    assert load_client_consts().node_url == "http://my-node.invalid:9053"


def test_explorer_url_from_environment_is_used(monkeypatch):
    monkeypatch.setenv("EXPLORER_URL", "https://my-explorer.invalid/api/v1/")
    assert load_client_consts().explorer_url == "https://my-explorer.invalid/api/v1"


@pytest.mark.parametrize("value", [None, "", "  "])
def test_explorer_url_defaults_to_public_explorer(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("EXPLORER_URL", raising=False)
    else:
        monkeypatch.setenv("EXPLORER_URL", value)
    assert load_client_consts().explorer_url == PUBLIC_EXPLORER


def test_other_settings_unchanged(monkeypatch):
    monkeypatch.setenv("API_KEY", "dummy-test-key-2")
    monkeypatch.setenv("WALLET_PASS", "dummy-test-pass-2")
    module = load_client_consts()
    assert module.headers == {"api_key": "dummy-test-key-2"}
    assert module.node_pass == "dummy-test-pass-2"
    assert module.AUTOMATIC_PROCESSING_ENABLED is True


# Values with no host, or not http(s)://host.
NOT_A_NODE_URL = [
    "https://", "https:", "https:///", " https:// \n", "http://", "http:", "https://@",
    "my-node.invalid:18080",            # no scheme
    "my-node.invalid",
    "ftp://my-node.invalid",
    "http://my-node.invalid:18080?x=1",
    "http://my-node.invalid:18080?",
    "http://my-node.invalid:18080#",
    "http://my-node.invalid:port",      # port is not a number
]


@pytest.mark.parametrize("value", NOT_A_NODE_URL)
def test_node_url_without_a_host_is_rejected(monkeypatch, value):
    monkeypatch.setenv("NODE_URL", value)
    with pytest.raises(RuntimeError, match="NODE_URL is not a valid URL"):
        load_client_consts()


@pytest.mark.parametrize("value", ["https://", "explorer.invalid/api/v1", "ftp://explorer.invalid"])
def test_explorer_url_without_a_host_is_rejected(monkeypatch, value):
    monkeypatch.setenv("EXPLORER_URL", value)
    with pytest.raises(RuntimeError, match="EXPLORER_URL is not a valid URL"):
        load_client_consts()


@pytest.mark.parametrize("value", ["/", " / ", "//"])
def test_explorer_url_of_only_slashes_falls_back_to_default(monkeypatch, value):
    monkeypatch.setenv("EXPLORER_URL", value)
    assert load_client_consts().explorer_url == PUBLIC_EXPLORER


def test_invalid_url_error_does_not_print_the_value(monkeypatch):
    monkeypatch.setenv("NODE_URL", "ftp://marker-host.invalid/marker-path")
    with pytest.raises(RuntimeError) as error:
        load_client_consts()
    assert "marker" not in str(error.value)


GOOD_NODE_URLS = [
    ("http://my-node.invalid:18080", "http://my-node.invalid:18080"),
    ("https://my-node.invalid", "https://my-node.invalid"),
    ("https://my-node.invalid/node/", "https://my-node.invalid/node"),  # behind a reverse proxy path
    ("http://[::1]:18080/", "http://[::1]:18080"),
    ("http://localhost:18080", "http://localhost:18080"),
]


@pytest.mark.parametrize("value, expected", GOOD_NODE_URLS)
def test_normal_node_urls_are_accepted(monkeypatch, value, expected):
    monkeypatch.setenv("NODE_URL", value)
    assert load_client_consts().node_url == expected


@pytest.mark.parametrize("value, expected", GOOD_NODE_URLS)
def test_api_key_goes_to_the_node_and_not_to_the_explorer(monkeypatch, fake_requests, value, expected):
    # End to end: the node URL as client_consts reads it, used by the API-key check in get_request.
    from helpers import generic_calls

    monkeypatch.setenv("NODE_URL", value)
    monkeypatch.setattr(generic_calls, "node_url", load_client_consts().node_url)
    fake_requests.add("GET", f"{PUBLIC_EXPLORER}/info", json={})
    fake_requests.add("GET", f"{expected}/info", json={})

    generic_calls.get_request(f"{PUBLIC_EXPLORER}/info", headers={"api_key": "dummy-test-key"})
    generic_calls.get_request(f"{expected}/info", headers={"api_key": "dummy-test-key"})

    explorer_call, node_call = fake_requests.calls
    assert explorer_call["headers"] == {}
    assert node_call["headers"] == {"api_key": "dummy-test-key"}


def test_no_ip_address_is_hard_coded():
    # The node comes only from NODE_URL.
    source = pathlib.Path(client_consts.__file__).read_text()
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", source)
