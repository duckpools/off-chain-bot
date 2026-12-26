"""v2 lend and withdraw hand the next job the pool's borrow-token count, not its value with interest.

The jobs of one run share the pool state as {"txId": ..., "finalBorrowed": ...}. The interest index is 1.05 here, so
mixing up the two numbers shows. sign_tx and all box lookups are replaced, so nothing reaches a node or an explorer.
"""
import pytest

import helpers.job_helpers as job_helpers
import token_pools.t_lend_proxy_sUsd as lend
import token_pools.t_repay_to_pool_susd as repay
import token_pools.t_withdraw_proxy_sigusd as withdraw
from consts import MAX_BORROW_TOKENS, TX_FEE

POOL_NFT, LEND, BORROW, SUSD = "a1" * 32, "a2" * 32, "a3" * 32, "a4" * 32
LEND_SUPPLY = 9000000000000010
BORROWED = 1_000_000
REPAID = 400_000
POOL = {"version": 2, "pool": "POOL", "POOL_NFT": POOL_NFT, "interest": "INT", "INTEREST_NFT": "b1" * 32,
        "parameter": "PARAM", "PARAMETER_NFT": "b2" * 32, "thresholds": [10 ** 12, 10 ** 13],
        "LEND_TOKEN": LEND, "CURRENCY_ID": SUSD}


def _box(box_id, token, amount, *more):
    return {"boxId": box_id, "value": 10 * TX_FEE, "assets": [{"tokenId": token, "amount": amount}, *more],
            "additionalRegisters": {"R4": {"renderedValue": "user-tree"}}}


LEND_ORDER = _box("c1" * 32, SUSD, 10 ** 6)
WITHDRAW_ORDER = _box("c2" * 32, LEND, 10 ** 6)
REPAYMENT = _box("c3" * 32, BORROW, REPAID, {"tokenId": SUSD, "amount": 420_000})


@pytest.fixture
def sent(monkeypatch):
    """Every transaction the jobs send. The pool box a job finds is output 0 of the last one, as in the mempool."""
    txs = []
    confirmed = {"boxId": "confirmed", "value": 10 ** 7,
                 "assets": [{"tokenId": POOL_NFT, "amount": 1}, {"tokenId": LEND, "amount": LEND_SUPPLY - 10 ** 9},
                            {"tokenId": BORROW, "amount": MAX_BORROW_TOKENS - BORROWED},
                            {"tokenId": SUSD, "amount": 10 ** 9}]}

    def sign_tx(tx):
        txs.append(tx)
        return f"tx{len(txs)}"

    def pending_pool_box(tx_id):
        output = txs[int(tx_id[2:]) - 1]["requests"][0]
        assets = [{"tokenId": a["tokenId"], "amount": int(a["amount"])} for a in output["assets"]]
        return {"boxId": "pool-of-" + tx_id, "value": output["value"], "assets": assets}

    monkeypatch.setattr(job_helpers, "get_pool_box", lambda address, nft: confirmed)
    monkeypatch.setattr(job_helpers, "get_pool_box_from_tx", pending_pool_box)
    for module in (lend, repay, withdraw):
        monkeypatch.setattr(module, "sign_tx", sign_tx)
        monkeypatch.setattr(module, "box_id_to_binary", lambda box_id: box_id)
        monkeypatch.setattr(module, "tree_to_address", lambda tree: "ADDR", raising=False)
        monkeypatch.setattr(module, "get_pool_param_box", lambda address, nft: {
            "boxId": "param", "additionalRegisters": {"R5": {"renderedValue": "fee-tree"}}})
        monkeypatch.setattr(module, "get_interest_box", lambda address, nft: {
            "boxId": "interest", "additionalRegisters": {"R5": {"renderedValue": "CBigInt(10500000000000000)"}}})
    return txs


def _borrow_tokens(tx):
    return int(tx["requests"][0]["assets"][2]["amount"])


@pytest.mark.parametrize("process, order", [(lend.process_lend_proxy_box_v2, LEND_ORDER),
                                            (withdraw.process_withdraw_proxy_box_v2, WITHDRAW_ORDER)],
                         ids=["lend", "withdraw"])
def test_the_borrow_token_count_is_passed_on(sent, process, order):
    head = process(POOL, order, None)
    assert head == {"txId": "tx1", "finalBorrowed": BORROWED}
    assert _borrow_tokens(sent[0]) == MAX_BORROW_TOKENS - BORROWED


@pytest.mark.parametrize("process, order", [(lend.process_lend_proxy_box_v2, LEND_ORDER),
                                            (withdraw.process_withdraw_proxy_box_v2, WITHDRAW_ORDER)],
                         ids=["lend", "withdraw"])
def test_a_following_repayment_returns_every_borrow_token_to_the_pool(sent, process, order):
    head = process(POOL, order, None)
    head = repay.process_repay_to_pool_box_v2(POOL, REPAYMENT, head)
    assert head["finalBorrowed"] == BORROWED - REPAID
    assert _borrow_tokens(sent[1]) == _borrow_tokens(sent[0]) + REPAID


def test_an_order_after_a_lend_is_priced_from_the_same_debt(sent):
    # Withdrawing right after a lend: the order before it does not change how many borrow tokens are out.
    head = lend.process_lend_proxy_box_v2(POOL, LEND_ORDER, None)
    head = withdraw.process_withdraw_proxy_box_v2(POOL, WITHDRAW_ORDER, head)
    assert head["finalBorrowed"] == BORROWED

    def value_per_lend_token(tx):
        assets = [int(a["amount"]) for a in tx["requests"][0]["assets"]]
        return (assets[3] + BORROWED * 105 // 100) / (LEND_SUPPLY - assets[1])

    assert value_per_lend_token(sent[1]) >= value_per_lend_token(sent[0])
