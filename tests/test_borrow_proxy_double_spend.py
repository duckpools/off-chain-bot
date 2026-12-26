"""ERG borrow proxy: bounded resends after "Double spending attempt", the resend's result is returned, and no refund
after giving up. Also sign_tx: the status code is checked before the "Double spending attempt" text.

The box lookups and sign_tx are replaced on the module under test (monkeypatch), so nothing reaches a node or an
explorer; the fake sign_tx only records each transaction and returns a canned answer. The sign_tx tests use the
fake_requests fixture from conftest.
"""
import logging

import pytest

import erg_pool.e_borrow_proxy as e_bp
import helpers.job_helpers as job_helpers
from conftest import NODE_URL
from consts import DOUBLE_SPENDING_ATTEMPT, ERROR, MAX_DOUBLE_SPEND_RETRIES, TX_FEE, SIG_USD_ID
from helpers.node_calls import sign_tx

BORROWED = 1_000
AMOUNT = 5_000_000_000
POOL = {"version": 1, "pool": "POOL", "POOL_NFT": "pnft", "collateral": "COLL", "parent": "PA", "PARENT_NFT": "pa",
        "child": "C", "CHILD_NFT": "cnft", "parameter": "PARAM", "PARAMETER_NFT": "parnft",
        "proxy_forced_liquidation": 100, "proxy_borrow": "PROXY"}
LATEST_TX = {"txId": "earlier-tx", "finalBorrowed": BORROWED}  # the previous job's pool transaction


def _proxy_box(box_id="proxybox"):
    return {"boxId": box_id, "transactionId": "t-" + box_id, "creationHeight": 1_600_000, "value": 10 * TX_FEE,
            "assets": [{"tokenId": SIG_USD_ID, "amount": 100}],
            "additionalRegisters": {"R4": {"renderedValue": "usertree", "serializedValue": "0e01aa"},
                                    "R5": {"renderedValue": str(AMOUNT)},
                                    "R7": {"serializedValue": "r7"}, "R8": {"serializedValue": "r8"},
                                    "R9": {"serializedValue": "r9"}}}


def _pool_box(box_id):
    return {"boxId": box_id, "value": 10 ** 12,
            "assets": [{"tokenId": "pnft", "amount": 1}, {"tokenId": "lp", "amount": 1},
                       {"tokenId": "borrow", "amount": 10 ** 15}]}


class FakeSigner:
    """Stands in for sign_tx: records every transaction and answers from a list (the last answer repeats)."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.txs = []

    def __call__(self, tx):
        self.txs.append(tx)
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    def fees(self):
        return [tx["fee"] for tx in self.txs]

    def refunds(self):
        # The refund spends only the proxy box; a borrow spends the pool box and the proxy box.
        return [tx for tx in self.txs if len(tx["inputsRaw"]) == 1]


def _wire(monkeypatch, answers):
    signer = FakeSigner(answers)

    def latest_pool_info(pool, latest_tx):
        # Like the real one: no earlier tx -> confirmed pool box; otherwise the pool output of that tx.
        if latest_tx is None:
            return _pool_box("confirmed-poolbox"), BORROWED
        return _pool_box("out-of-" + str(latest_tx["txId"])), latest_tx["finalBorrowed"]

    monkeypatch.setattr(e_bp, "sign_tx", signer)
    monkeypatch.setattr(e_bp, "latest_pool_info", latest_pool_info)
    monkeypatch.setattr(e_bp, "get_dex_box", lambda nft: {"boxId": "dexbox"})
    monkeypatch.setattr(e_bp, "get_parent_box", lambda addr, nft: {
        "boxId": "parentbox", "additionalRegisters": {"R4": {"renderedValue": "[1, 2]"}}})
    monkeypatch.setattr(e_bp, "get_head_child", lambda *args: {
        "boxId": "childbox", "additionalRegisters": {"R4": {"renderedValue": "[1, 2, 3]"}}})
    monkeypatch.setattr(e_bp, "get_pool_param_box", lambda addr, nft: {"boxId": "parambox"})
    monkeypatch.setattr(e_bp, "current_height", lambda: 1_600_100)
    monkeypatch.setattr(e_bp, "tree_to_address", lambda tree: "USER")
    monkeypatch.setattr(e_bp, "box_id_to_binary", lambda box_id: "bin-" + box_id)
    return signer


def _giving_up(caplog):
    return [r for r in caplog.records if "giving up" in r.getMessage()]


# ---------------------------------------------------------------- process_borrow_proxy_box


@pytest.mark.parametrize("process", [e_bp.process_borrow_proxy_box_v1, e_bp.process_borrow_proxy_box_v2],
                         ids=["v1", "v2"])
def test_success_sends_once_and_returns_the_tx(monkeypatch, process):
    signer = _wire(monkeypatch, ["tx1"])

    result = process(POOL, _proxy_box(), LATEST_TX)

    assert result == {"txId": "tx1", "finalBorrowed": BORROWED + AMOUNT}
    assert signer.fees() == [TX_FEE]
    assert signer.txs[0]["inputsRaw"] == ["bin-out-of-earlier-tx", "bin-proxybox"]


@pytest.mark.parametrize("process", [e_bp.process_borrow_proxy_box_v1, e_bp.process_borrow_proxy_box_v2],
                         ids=["v1", "v2"])
def test_double_spend_once_then_success_returns_the_resends_tx(monkeypatch, process, caplog):
    signer = _wire(monkeypatch, [DOUBLE_SPENDING_ATTEMPT, "tx2"])

    with caplog.at_level(logging.INFO):
        result = process(POOL, _proxy_box(), LATEST_TX)

    # Before: the caller got {"txId": 1409, ...} from the first attempt and the next job broke on it.
    assert result == {"txId": "tx2", "finalBorrowed": BORROWED + AMOUNT}
    assert signer.fees() == [TX_FEE, TX_FEE + 120]  # fee rises by 120 nanoERG, as before
    first, second = signer.txs
    assert {k: v for k, v in first.items() if k != "fee"} == {k: v for k, v in second.items() if k != "fee"}
    assert signer.refunds() == []
    assert _giving_up(caplog) == []


@pytest.mark.parametrize("latest_tx", [LATEST_TX, None], ids=["after-earlier-tx", "first-job"])
def test_double_spend_forever_stops_after_bounded_resends_without_refund(monkeypatch, caplog, latest_tx):
    signer = _wire(monkeypatch, [DOUBLE_SPENDING_ATTEMPT])

    with caplog.at_level(logging.INFO):
        result = e_bp.process_borrow_proxy_box_v1(POOL, _proxy_box(), latest_tx)

    assert len(signer.txs) == 1 + MAX_DOUBLE_SPEND_RETRIES
    assert signer.fees() == [TX_FEE + 120 * i for i in range(1 + MAX_DOUBLE_SPEND_RETRIES)]
    # No refund: the box may already be spent by a borrow still in the mempool.
    assert signer.refunds() == []
    # The chain goes on from the same pool state as before this box.
    assert result is latest_tx
    give_ups = _giving_up(caplog)
    assert len(give_ups) == 1 and give_ups[0].levelno == logging.WARNING
    assert give_ups[0].getMessage() == (
        f"Double spending attempt, giving up on proxy box proxybox after {MAX_DOUBLE_SPEND_RETRIES} retries")


@pytest.mark.parametrize("missing", ["dex", "interest"])
@pytest.mark.parametrize("latest_tx", [LATEST_TX, None], ids=["after-earlier-tx", "first-job"])
def test_missing_box_returns_latest_tx_and_sends_nothing(monkeypatch, missing, latest_tx):
    signer = _wire(monkeypatch, ["tx1"])
    if missing == "dex":
        monkeypatch.setattr(e_bp, "get_dex_box", lambda nft: None)
    else:
        monkeypatch.setattr(e_bp, "get_head_child", lambda *args: None)

    result = e_bp.process_borrow_proxy_box_v1(POOL, _proxy_box(), latest_tx)

    # Nothing was sent, so the chain is unchanged (before: None, and the next job used the confirmed pool box).
    assert result is latest_tx
    assert signer.txs == []


@pytest.mark.parametrize("missing", ["dex", "interest"])
def test_missing_box_on_a_resend_returns_latest_tx(monkeypatch, missing):
    signer = _wire(monkeypatch, [DOUBLE_SPENDING_ATTEMPT])
    real_lookup = getattr(e_bp, "get_dex_box" if missing == "dex" else "get_head_child")
    calls = []

    def lookup_gone_after_first_call(*args):
        calls.append(args)
        return real_lookup(*args) if len(calls) == 1 else None

    monkeypatch.setattr(e_bp, "get_dex_box" if missing == "dex" else "get_head_child", lookup_gone_after_first_call)

    result = e_bp.process_borrow_proxy_box_v1(POOL, _proxy_box(), LATEST_TX)

    assert result is LATEST_TX
    assert signer.fees() == [TX_FEE]  # the resend found the box missing and sent nothing
    assert signer.refunds() == []


def test_error_still_refunds_and_is_not_retried(monkeypatch, caplog):
    signer = _wire(monkeypatch, [ERROR, "refund-tx"])

    with caplog.at_level(logging.INFO):
        result = e_bp.process_borrow_proxy_box_v1(POOL, _proxy_box(), LATEST_TX)

    assert result is LATEST_TX
    assert len(signer.txs) == 2
    borrow, refund = signer.txs
    assert len(borrow["inputsRaw"]) == 2
    assert refund == {
        "requests": [{"address": "USER", "value": 10 * TX_FEE - TX_FEE,
                      "assets": [{"tokenId": SIG_USD_ID, "amount": 100}],
                      "registers": {"R4": "0e20proxybox"}}],
        "fee": TX_FEE,
        "inputsRaw": ["bin-proxybox"],
        "dataInputsRaw": ["bin-dexbox", "bin-childbox"],
    }
    assert any("Successfully submitted refund" in r.getMessage() for r in caplog.records)
    assert _giving_up(caplog) == []


def test_double_spend_then_error_refunds(monkeypatch):
    # Unchanged: an ERROR on a resend goes to the refund path, like an ERROR on the first attempt.
    # Changed: the caller now gets that path's result (latest_tx), not the first attempt's {"txId": 1409, ...}.
    signer = _wire(monkeypatch, [DOUBLE_SPENDING_ATTEMPT, ERROR, "refund-tx"])

    result = e_bp.process_borrow_proxy_box_v1(POOL, _proxy_box(), LATEST_TX)

    assert result is LATEST_TX
    assert signer.fees() == [TX_FEE, TX_FEE + 120, TX_FEE]
    assert len(signer.refunds()) == 1


# ---------------------------------------------------------------- through the job processor (the caller)


def _run_job(monkeypatch, boxes, curr_tx_obj):
    monkeypatch.setattr(job_helpers.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(job_helpers, "get_unspent_boxes_by_address", lambda address: boxes)
    return e_bp.e_borrow_proxy_job(POOL, curr_tx_obj)


def test_job_chains_on_the_resends_tx(monkeypatch):
    signer = _wire(monkeypatch, [DOUBLE_SPENDING_ATTEMPT, "tx2", "tx3"])

    result = _run_job(monkeypatch, [_proxy_box("box-a"), _proxy_box("box-b")], LATEST_TX)

    # box-b spends the pool output of box-a's resend (tx2), not of the failed first attempt.
    assert signer.txs[2]["inputsRaw"] == ["bin-out-of-tx2", "bin-box-b"]
    assert result == {"txId": "tx3", "finalBorrowed": BORROWED + 2 * AMOUNT}


def test_job_after_giving_up_moves_on_from_the_same_pool_state(monkeypatch):
    answers = [DOUBLE_SPENDING_ATTEMPT] * (1 + MAX_DOUBLE_SPEND_RETRIES) + ["tx-b"]
    signer = _wire(monkeypatch, answers)

    result = _run_job(monkeypatch, [_proxy_box("box-a"), _proxy_box("box-b")], LATEST_TX)

    assert len(signer.txs) == 1 + MAX_DOUBLE_SPEND_RETRIES + 1
    assert signer.refunds() == []
    # Before: box-b was built on txId 1409 (the double-spend code) and failed; now it uses the same pool box.
    assert signer.txs[-1]["inputsRaw"] == ["bin-out-of-earlier-tx", "bin-box-b"]
    assert result == {"txId": "tx-b", "finalBorrowed": BORROWED + AMOUNT}


# ---------------------------------------------------------------- sign_tx: status before text

SEND_URL = f"{NODE_URL}/wallet/transaction/send"


@pytest.mark.parametrize("status", [400, 500])
def test_sign_tx_refused_with_double_spend_text(fake_requests, status):
    fake_requests.add("POST", SEND_URL, status_code=status,
                      text='{"error": 400, "reason": "bad.request", "detail": "Double spending attempt"}')
    assert sign_tx({"requests": []}) == DOUBLE_SPENDING_ATTEMPT


def test_sign_tx_refused_without_double_spend_text(fake_requests):
    fake_requests.add("POST", SEND_URL, status_code=400, text='{"error": 400, "detail": "bad input"}')
    assert sign_tx({"requests": []}) == ERROR


def test_sign_tx_200_is_a_sent_tx_even_if_the_body_mentions_double_spend(fake_requests):
    # Before: any body containing the text was taken as a double spend and resent, even on a 200.
    fake_requests.add("POST", SEND_URL, status_code=200, json="Double spending attempt")
    assert sign_tx({"requests": []}) == "Double spending attempt"


def test_sign_tx_200_returns_the_tx_id(fake_requests):
    fake_requests.add("POST", SEND_URL, status_code=200, json="abc123")
    assert sign_tx({"requests": []}) == "abc123"


def test_sign_tx_200_with_bad_json_is_error(fake_requests):
    fake_requests.add("POST", SEND_URL, status_code=200, text="not json")
    assert sign_tx({"requests": []}) == ERROR
