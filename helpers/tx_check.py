"""
Check a transaction's inputs before the node signs it.
"""
import json
from hashlib import blake2b

from client_consts import node_url
from consts import HTTP_NOT_FOUND, pools
from helpers.generic_calls import get_request

# The contracts that the jobs spend from: the pools, and the orders and loans of users.
SPENDABLE_CONTRACTS = {pool[name] for pool in pools for name in (
    "pool", "collateral", "repayment", "proxy_lend", "proxy_withdraw", "proxy_borrow", "proxy_repay",
    "proxy_partial_repay")}


class ForeignInput(Exception):
    """A transaction spends a box that is not at a contract of the pools."""


def _node_json(path):
    response = get_request(node_url + path)
    if response is None or response == HTTP_NOT_FOUND:
        raise RuntimeError(f"The node gave no answer for {path}")
    return json.loads(response.text)


def check_inputs(inputs_raw):
    """
    Check that a transaction spends only boxes at contracts of the pools, by asking the node where each box is.

    :param inputs_raw: The inputs of the transaction, as the bytes of each box in hex.
    :raises ForeignInput: If an input is somewhere else, or if there are no inputs.
    """
    if not inputs_raw:
        raise ForeignInput("Not signing: the transaction names no inputs")
    for box_bytes in inputs_raw:
        box_id = blake2b(bytes.fromhex(box_bytes), digest_size=32).hexdigest()  # a box's ID is the hash of its bytes
        box = _node_json("/utxo/withPool/byId/" + box_id)
        address = _node_json("/utils/ergoTreeToAddress/" + box["ergoTree"])["address"]
        if address not in SPENDABLE_CONTRACTS:
            raise ForeignInput(f"Not signing: input {box_id} is at {address}")
