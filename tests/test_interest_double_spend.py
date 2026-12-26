"""Interest updaters: fee drawn per call, and bounded resends after "Double spending attempt".

The box lookups and sign_tx are replaced on the module under test (monkeypatch), so nothing reaches a node or
an explorer; the fake sign_tx only records each transaction and returns a canned answer.
"""
import logging

import pytest

import erg_pool.e_interest_rate as e_ir
import token_pools.t_interest_rate_susd as t_ir
from consts import DOUBLE_SPENDING_ATTEMPT, ERROR, MAX_DOUBLE_SPEND_RETRIES, MIN_BOX_VALUE, TX_FEE, \
    INTEREST_FREQUENCY_POLL

HEIGHT = 1_000_000
FEE_MIN, FEE_MAX = 1_100_000, 1_300_000
COEFFS = "[2000000, 10000000, 0, 50000000, 0, 0]"


def _dummy_box():
    return {"boxId": "dummybox", "address": "DUMMY", "value": MIN_BOX_VALUE,
            "assets": [{"tokenId": "d1", "amount": 1}, {"tokenId": "d2", "amount": 1}]}


def _pool_box():
    return {"boxId": "poolbox", "value": 10 ** 12,
            "assets": [{"tokenId": "pnft", "amount": 1}, {"tokenId": "lp", "amount": 1},
                       {"tokenId": "borrow", "amount": 8 * 10 ** 15}, {"tokenId": "quacks", "amount": 10 ** 12}]}


def _param_box():
    return {"boxId": "parambox", "additionalRegisters": {"R4": {"renderedValue": COEFFS}}}


def _v2_interest_box(next_height):
    return {"boxId": "interestbox", "value": 10 * MIN_BOX_VALUE, "assets": [{"tokenId": "inft", "amount": 1}],
            "additionalRegisters": {"R4": {"renderedValue": str(next_height)},
                                    "R5": {"renderedValue": "CBigInt(10000000000000000)"}}}


def _v1_child_box(last_height):
    return {"boxId": "childbox", "value": 10 * TX_FEE, "assets": [{"tokenId": "cnft", "amount": 1}],
            "additionalRegisters": {"R4": {"renderedValue": "[100000000]"},
                                    "R5": {"renderedValue": str(last_height)},
                                    "R6": {"serializedValue": "0402"}}}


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


def _wire(monkeypatch, module, answers, head_box):
    signer = FakeSigner(answers)
    monkeypatch.setattr(module, "sign_tx", signer)
    monkeypatch.setattr(module, "get_dummy_box", lambda script: _dummy_box())
    monkeypatch.setattr(module, "get_pool_box", lambda addr, nft: _pool_box())
    monkeypatch.setattr(module, "get_interest_param_box", lambda addr, nft: _param_box())
    monkeypatch.setattr(module, "box_id_to_binary", lambda box_id: "bin-" + box_id)
    if module is t_ir:
        monkeypatch.setattr(module, "get_interest_box", lambda addr, nft: head_box)
    monkeypatch.setattr(module, "get_head_child", lambda *args: head_box)
    return signer


# Each case: (module, update function, pool, box that makes an update due now and not late, so no fee bump)
T_V2 = (t_ir, t_ir.t_update_interest_rate, {"version": 2, "interest": "I", "INTEREST_NFT": "inft", "pool": "P",
        "POOL_NFT": "pnft", "interest_parameter": "IP", "INTEREST_PARAMETER_NFT": "ipnft"},
        lambda: _v2_interest_box(HEIGHT - 1))
T_V1 = (t_ir, t_ir.t_update_interest_rate, {"version": 1, "child": "C", "CHILD_NFT": "cnft", "parent": "PA",
        "PARENT_NFT": "pa", "pool": "P", "POOL_NFT": "pnft", "interest_parameter": "IP",
        "INTEREST_PARAMETER_NFT": "ipnft"}, lambda: _v1_child_box(HEIGHT - INTEREST_FREQUENCY_POLL - 1))
E_V1 = (e_ir, e_ir.e_update_interest_rate, dict(T_V1[2]), lambda: _v1_child_box(HEIGHT - INTEREST_FREQUENCY_POLL - 1))
CASES = pytest.mark.parametrize("case", [T_V2, T_V1, E_V1], ids=["token-v2", "token-v1", "erg-v1"])


def _run(monkeypatch, case, answers, **kwargs):
    module, update, pool, make_box = case
    signer = _wire(monkeypatch, module, answers, make_box())
    assert update(pool, HEIGHT, None, "DUMMY", **kwargs) is None  # returns normally, never raises
    return signer


# ---------------------------------------------------------------- fee default


@pytest.mark.parametrize("module", [e_ir, t_ir])
def test_random_fee_in_range_and_drawn_per_call(module):
    fees = [module.random_interest_fee() for _ in range(50)]
    assert all(FEE_MIN <= fee <= FEE_MAX for fee in fees)
    assert len(set(fees)) > 1


@CASES
def test_first_attempt_fee_in_range_and_differs_across_calls(monkeypatch, case):
    fees = []
    for _ in range(20):
        fees += _run(monkeypatch, case, ["txid"]).fees()
    assert len(fees) == 20  # one send per call
    assert all(FEE_MIN <= fee <= FEE_MAX for fee in fees)
    assert len(set(fees)) > 1  # was one fixed value for the whole process before


# ---------------------------------------------------------------- double spend


@CASES
def test_success_sends_once(monkeypatch, case):
    signer = _run(monkeypatch, case, ["txid"], fee=1_200_000)
    assert signer.fees() == [1_200_000]


@CASES
def test_double_spend_forever_gives_up_after_bounded_retries(monkeypatch, case, caplog):
    with caplog.at_level(logging.INFO):
        signer = _run(monkeypatch, case, [DOUBLE_SPENDING_ATTEMPT], fee=1_200_000)

    assert len(signer.txs) == 1 + MAX_DOUBLE_SPEND_RETRIES
    # Each resend 2000 nanoERG higher, as before.
    assert signer.fees() == [1_200_000 + 2000 * i for i in range(1 + MAX_DOUBLE_SPEND_RETRIES)]
    give_ups = [r for r in caplog.records if "giving up" in r.getMessage()]
    assert len(give_ups) == 1 and give_ups[0].levelno == logging.WARNING


@CASES
def test_double_spend_once_then_success_retries_once(monkeypatch, case, caplog):
    with caplog.at_level(logging.INFO):
        signer = _run(monkeypatch, case, [DOUBLE_SPENDING_ATTEMPT, "txid"], fee=1_200_000)
    assert signer.fees() == [1_200_000, 1_202_000]
    assert not any("giving up" in r.getMessage() for r in caplog.records)


@CASES
def test_resent_transaction_is_unchanged_except_fee(monkeypatch, case):
    signer = _run(monkeypatch, case, [DOUBLE_SPENDING_ATTEMPT, "txid"], fee=1_200_000)
    first, second = signer.txs
    assert second["inputsRaw"] == first["inputsRaw"] and second["dataInputsRaw"] == first["dataInputsRaw"]
    assert second["requests"][0] == first["requests"][0]  # the updated interest box
    # The fee comes out of the bot's change output.
    assert first["requests"][1]["value"] - second["requests"][1]["value"] == 2000


@CASES
def test_error_is_not_retried(monkeypatch, case, caplog):
    with caplog.at_level(logging.INFO):
        signer = _run(monkeypatch, case, [ERROR], fee=1_200_000)
    assert len(signer.txs) == 1
    assert any("Failed to submit transaction" in r.getMessage() for r in caplog.records)
    assert not any("giving up" in r.getMessage() for r in caplog.records)


def test_worst_case_fee_still_leaves_positive_change(monkeypatch):
    # Highest random fee, update very late (largest bump, which is re-added on every resend), all
    # retries used: the fee must still fit in the 1.9 * MIN_BOX_VALUE the interest box gives up.
    module, update, pool, _ = T_V2
    signer = _wire(monkeypatch, module, [DOUBLE_SPENDING_ATTEMPT], _v2_interest_box(HEIGHT - 100))
    update(pool, HEIGHT, None, "DUMMY", fee=FEE_MAX)
    assert len(signer.txs) == 1 + MAX_DOUBLE_SPEND_RETRIES
    assert signer.fees() == sorted(set(signer.fees()))  # strictly rising
    assert all(tx["requests"][1]["value"] > 0 for tx in signer.txs)


def test_not_due_sends_nothing(monkeypatch):
    module, update, pool, _ = T_V2
    signer = _wire(monkeypatch, module, ["txid"], _v2_interest_box(HEIGHT + 5))
    update(pool, HEIGHT, None, "DUMMY")
    assert signer.txs == []
