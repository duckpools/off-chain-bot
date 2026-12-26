"""Smoke test: every bot module imports with the dummy configuration from conftest, without a node or a DB.

Entry-point scripts (main.py, setup.py, collection.py, verify_*.py, scripts/, bootstrapping/, risk_rating/) are
deliberately not imported: they are meant to be run, and some of them do work at import time.
"""
import importlib
from pathlib import Path

import pytest

TOP_LEVEL_MODULES = ["consts", "client_consts", "logger", "current_pools", "proposed_pools"]
REPO = Path(__file__).resolve().parent.parent
PACKAGES = ["contracts", "helpers", "erg_pool", "token_pools", "database", "database_services"]


def _modules_in(package):
    # Walk the files, not pkgutil: some folders have no __init__.py, and pkgutil skips those.
    for path in sorted((REPO / package).rglob("*.py")):
        yield ".".join(path.relative_to(REPO).with_suffix("").parts).removesuffix(".__init__")


ALL_MODULES = TOP_LEVEL_MODULES + [name for package in PACKAGES for name in _modules_in(package)]


@pytest.mark.parametrize("module_name", ALL_MODULES)
def test_module_imports(module_name):
    importlib.import_module(module_name)


def test_bot_modules_see_dummy_config():
    import client_consts
    import helpers.generic_calls
    import helpers.node_calls
    import helpers.explorer_calls
    from conftest import NODE_URL, EXPLORER_URL, DUMMY_API_KEY, DUMMY_WALLET_PASS

    assert helpers.generic_calls.node_url == NODE_URL
    assert helpers.node_calls.node_url == NODE_URL
    assert helpers.explorer_calls.explorer_url == EXPLORER_URL
    assert client_consts.headers == {"api_key": DUMMY_API_KEY}
    assert helpers.node_calls.node_pass == DUMMY_WALLET_PASS
