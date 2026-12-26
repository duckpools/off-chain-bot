import pytest

from client_consts import node_url
from helpers.node_calls import compile_script, generate_dummy_script, generate_dummy_script_liquidations


@pytest.mark.parametrize("call", [compile_script, generate_dummy_script, generate_dummy_script_liquidations])
def test_the_node_is_told_the_tree_version(fake_requests, call):
    fake_requests.add("POST", f"{node_url}/script/p2sAddress", json={"address": "ADDRESS"})
    assert call("9x") == "ADDRESS"
    assert fake_requests.calls[0]["json"]["treeVersion"] == 0
