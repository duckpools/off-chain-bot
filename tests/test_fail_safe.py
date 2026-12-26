"""No action on missing data: v2 decision paths that main.py runs for token pools.

A missing DEX box, interest box or interest index must lead to no action for that box (no exit, no rebalance,
no interest tx), one warning with the reason, and the loop going on. With good data the bot must build the
same transaction as before.

All chain lookups are replaced with dicts via monkeypatch; `sign_tx` is replaced with a recorder, so nothing is
ever signed or sent.
"""
import logging

import pytest

import token_pools.auto_balance as ab
import token_pools.repayments.automatic_repayment_spend_nft as ar
import token_pools.t_interest_rate_susd as ti
from consts import BORROW_TOKEN_DENOMINATION, INTEREST_FREQUENCY_POLL, INTEREST_MULTIPLIER
from helpers.serializer import encode_bigint, encode_long

SPEND_NFT = "ab" * 32
SECTOK = "5e" * 32  # secondary collateral token id; real hex because it is encoded into quote registers
INDEX_ONE = "CBigInt(%d)" % BORROW_TOKEN_DENOMINATION  # interest index 1.0
GOOD_HEIGHT = 1_000_000


def warnings_from(caplog, module):
    return [r.getMessage() for r in caplog.records if r.name == module.__name__ and r.levelno == logging.WARNING]


def dex_box(nft, erg, tokens, token_id, box_id):
    return {"boxId": box_id, "value": erg,
            "assets": [{"tokenId": nft, "amount": 1}, {"tokenId": "lp", "amount": 1},
                       {"tokenId": token_id, "amount": tokens}],
            "additionalRegisters": {"R4": {"renderedValue": "997"}}}


# 1 ERG ~ 2 loan-token units of 10^6; 1 SECTOK unit ~ 0.01 ERG.
PRIMARY_DEX = dex_box("dexnft", 1_000_000 * 10**9, 2_000_000 * 10**6, "usd", "dex1")
SECONDARY_DEX = dex_box("secdex", 10_000 * 10**9, 1_000_000, SECTOK, "dex2")
INTEREST_BOX = {"boxId": "ibox", "value": 10**9, "assets": [{"tokenId": "inft", "amount": 1}],
                "additionalRegisters": {"R4": {"renderedValue": "100"}, "R5": {"renderedValue": INDEX_ONE}}}


class Chain:
    """What the lookups return. Tests delete entries to simulate missing boxes."""

    def __init__(self):
        self.dex = {"dexnft": PRIMARY_DEX, "secdex": SECONDARY_DEX}
        self.interest_box = dict(INTEREST_BOX)
        self.by_address = {}
        self.signed = []

    def sign_tx(self, tx):
        self.signed.append(tx)
        return "txid"


def patch_common(monkeypatch, module, chain):
    monkeypatch.setattr(module, "get_dex_box", lambda nft: chain.dex.get(nft))
    monkeypatch.setattr(module, "get_interest_box", lambda address, nft: chain.interest_box)
    monkeypatch.setattr(module, "get_unspent_boxes_by_address", lambda addr, *a, **k: chain.by_address.get(addr, []))
    monkeypatch.setattr(module, "box_id_to_binary", lambda box_id: "bin-" + box_id)
    monkeypatch.setattr(module, "sign_tx", chain.sign_tx)


# ---------------------------------------------------------------------------------------------------------------
# Automatic repayment (forced exit)

QUOTE = {"quoteNFT": "qnft", "quoteScript": "QUOTE_ADDR", "quote_fund": "FUND_ADDR",
         "primarySupportedCollateral": {"DEXNFT": "dexnft"},
         "secondarySupportedCollateral": [{"DEXNFT": "secdex"}]}
AR_POOL = {"version": 2, "interest": "INTEREST_ADDR", "INTEREST_NFT": "inft", "CURRENCY_ID": "usd",
           "repayment": "REPAY_ADDR", "collateral": "COLL_ADDR", "spend_nft_address": "SPEND_ADDR",
           "quotes": [QUOTE]}


def loan_box():
    # 5 ERG + 1000 SECTOK (~10 ERG) backing a 20-token loan: healthy at 125% only if the SECTOK is counted.
    return {"boxId": "loan1", "value": 5 * 10**9,
            "assets": [{"tokenId": "borrow", "amount": 20 * 10**6}, {"tokenId": SECTOK, "amount": 1000}],
            "additionalRegisters": {"R8": {"renderedValue": SPEND_NFT + "01" * 8}}}


def spend_nft_box(threshold):
    regs = {r: {"serializedValue": "s" + r} for r in ("R4", "R5", "R6", "R7", "R8", "R9")}
    regs["R4"]["renderedValue"] = "user-tree"
    regs["R6"]["renderedValue"] = "[%d, 0, 0]" % threshold
    regs["R7"]["renderedValue"] = "qnft"
    regs["R8"]["renderedValue"] = "01" * 8
    return {"boxId": "spend1", "address": "SPEND_ADDR", "value": 10**6,
            "assets": [{"tokenId": SPEND_NFT, "amount": 1}], "additionalRegisters": regs}


LOGIC_BOX = {"boxId": "logic1", "value": 10**6, "assets": [{"tokenId": "qnft", "amount": 1}],
             "additionalRegisters": {"R4": {"renderedValue": "[1, 2, 3, 4, 5, 6, 7, 8, 9, 10]"},
                                     "R5": {"serializedValue": "sR5"},
                                     "R6": {"renderedValue": "[1400, 1500]", "serializedValue": "sR6"}}}
FUNDING_BOX = {"boxId": "fund1", "address": "FUND_ADDR", "value": 10**9,
               "assets": [{"tokenId": "usd", "amount": 10**12}]}


@pytest.fixture
def ar_chain(monkeypatch):
    chain = Chain()
    patch_common(monkeypatch, ar, chain)
    monkeypatch.setattr(ar, "get_logic_box", lambda address, nft: LOGIC_BOX)
    monkeypatch.setattr(ar, "current_height", lambda: GOOD_HEIGHT)
    monkeypatch.setattr(ar, "tree_to_address", lambda tree: "USER_ADDR")
    chain.by_address["COLL_ADDR"] = [loan_box()]
    chain.by_address["FUND_ADDR"] = [FUNDING_BOX]
    return chain


def test_healthy_loan_with_secondary_collateral_is_not_exited(ar_chain):
    needs, quote_price, owed = ar.needs_automatic_repayment(loan_box(), 1250, AR_POOL, QUOTE)
    assert needs is False
    assert quote_price > owed * 1250 // 1000


def test_missing_secondary_dex_box_means_no_exit_decision(ar_chain, caplog):
    del ar_chain.dex["secdex"]
    assert ar.needs_automatic_repayment(loan_box(), 1250, AR_POOL, QUOTE) == (False, None, None)
    assert warnings_from(caplog, ar) == [
        "Secondary DEX box secdex not found; no repayment decision for box loan1"]


@pytest.mark.parametrize("missing, reason", [
    ("primary_dex", "Primary DEX box dexnft not found"),
    ("interest_box", "Interest box not found"),
    ("index_zero", "Interest index missing or zero (0)"),
    ("index_unparsable", "Interest index missing or zero (None)"),
])
def test_missing_price_or_index_means_no_exit_decision(ar_chain, caplog, missing, reason):
    if missing == "primary_dex":
        del ar_chain.dex["dexnft"]
    elif missing == "interest_box":
        ar_chain.interest_box = None
    elif missing == "index_zero":
        ar_chain.interest_box["additionalRegisters"] = {"R5": {"renderedValue": "CBigInt(0)"}}
    else:
        ar_chain.interest_box["additionalRegisters"] = {"R5": {"renderedValue": "garbage"}}
    # Threshold 2000 would make this loan due for exit if the data were there.
    assert ar.needs_automatic_repayment(loan_box(), 2000, AR_POOL, QUOTE) == (False, None, None)
    [message] = warnings_from(caplog, ar)
    assert message.startswith(reason)


def test_job_does_not_exit_healthy_loan_when_secondary_dex_box_is_missing(ar_chain, caplog):
    # Missing on both reads (decision and tx build); the next test covers a lookup that fails only once.
    ar_chain.by_address["SPEND_ADDR"] = [spend_nft_box(1250)]
    del ar_chain.dex["secdex"]
    ar.automatic_repayment_job(AR_POOL)
    assert ar_chain.signed == []
    assert len(warnings_from(caplog, ar)) == 1


def test_job_does_not_exit_healthy_loan_when_secondary_dex_lookup_fails_once(ar_chain, monkeypatch):
    # A flaky explorer: the decision read misses the secondary DEX box, the tx build finds it again.
    ar_chain.by_address["SPEND_ADDR"] = [spend_nft_box(1250)]
    calls = []

    def secondary_missing_once(nft):
        calls.append(nft)
        return None if nft == "secdex" and calls.count("secdex") == 1 else ar_chain.dex.get(nft)

    monkeypatch.setattr(ar, "get_dex_box", secondary_missing_once)
    ar.automatic_repayment_job(AR_POOL)
    assert ar_chain.signed == []


def test_job_still_exits_unhealthy_loan_with_good_data(ar_chain):
    ar_chain.by_address["SPEND_ADDR"] = [spend_nft_box(2000)]
    ar.automatic_repayment_job(AR_POOL)
    [tx] = ar_chain.signed
    assert tx["inputsRaw"] == ["bin-loan1", "bin-spend1", "bin-fund1", "bin-logic1"]
    assert tx["dataInputsRaw"] == ["bin-ibox", "bin-dex1", "bin-dex2"]
    # Index 1.0: the debt is the loan amount; the bot repays it plus 1.
    assert tx["requests"][0]["assets"][1] == {"tokenId": "usd", "amount": 20 * 10**6 + 1}


def test_repayment_tx_is_not_built_from_a_zero_index(ar_chain, caplog):
    # The decision can come from an earlier read; the tx build reads the index again.
    ar_chain.interest_box["additionalRegisters"] = {"R5": {"renderedValue": "CBigInt(0)"}}
    assert ar.process_automatic_repayment(AR_POOL, spend_nft_box(2000), loan_box(), QUOTE) is None
    assert ar_chain.signed == []
    assert warnings_from(caplog, ar) == ["Interest index missing or zero (0); not building repayment for box loan1"]


# ---------------------------------------------------------------------------------------------------------------
# Auto-balance (rebalance)

AB_POOL = {"version": 2, "interest": "INTEREST_ADDR", "INTEREST_NFT": "inft", "collateral": "COLL_ADDR",
           "auto_balance_address": "AB_ADDR", "quotes": [QUOTE]}
GROUP = "[0101010101010101, 0202020202020202]"


def ab_collateral_box(box_id, special, erg, sectok):
    assets = [{"tokenId": "borrow", "amount": 10 * 10**6}]
    if sectok:
        assets.append({"tokenId": SECTOK, "amount": sectok})
    return {"boxId": box_id, "value": erg, "assets": assets,
            "additionalRegisters": {
                "R4": {"serializedValue": "sR4"}, "R5": {"serializedValue": "sR5"},
                "R7": {"renderedValue": "qnft", "serializedValue": "sR7"},
                "R8": {"renderedValue": SPEND_NFT + special, "serializedValue": "sR8"},
                "R9": {"renderedValue": "[1400, 50, 3, 4, 5, 6, 7, 8]"}}}


AUTOBALANCE_BOX = {"boxId": "abox", "address": "AB_ADDR", "value": 10**6, "assets": [{"tokenId": SPEND_NFT, "amount": 1}],
                   "additionalRegisters": {"R4": {"renderedValue": SPEND_NFT, "serializedValue": "sR4"},
                                           "R5": {"renderedValue": GROUP, "serializedValue": "sR5"},
                                           "R9": {"renderedValue": GROUP, "serializedValue": "sR9"}}}


@pytest.fixture
def ab_chain(monkeypatch, capsys):
    chain = Chain()
    patch_common(monkeypatch, ab, chain)
    logic_boxes = [dict(LOGIC_BOX, boxId="logic%d" % i) for i in range(1, 5)]
    monkeypatch.setattr(ab, "get_logic_boxes", lambda address, nft, count=2: logic_boxes)
    # Box 1 holds about twice the value of box 2: well over the 10% rebalance threshold.
    chain.by_address["COLL_ADDR"] = [ab_collateral_box("col1", "01" * 8, 10 * 10**9, 1000),
                                      ab_collateral_box("col2", "02" * 8, 5 * 10**9, 500)]
    chain.by_address["AB_ADDR"] = [AUTOBALANCE_BOX]
    return chain


def test_missing_secondary_dex_box_means_no_price(ab_chain, caplog):
    box = ab_chain.by_address["COLL_ADDR"][0]
    assert ab.price_collateral_box(box, AB_POOL, QUOTE) > 0
    del ab_chain.dex["secdex"]
    assert ab.price_collateral_box(box, AB_POOL, QUOTE) is None
    assert warnings_from(caplog, ab) == ["Secondary DEX box secdex not found; cannot price box col1"]


def test_job_rebalances_imbalanced_group_with_good_data(ab_chain):
    ab.auto_balance_job(AB_POOL)
    [tx] = ab_chain.signed
    assert tx["inputsRaw"][:3] == ["bin-col1", "bin-col2", "bin-abox"]
    assert tx["dataInputsRaw"] == ["bin-ibox", "bin-dex1", "bin-dex2"]


def test_job_does_not_rebalance_when_secondary_dex_box_is_missing(ab_chain, caplog):
    del ab_chain.dex["secdex"]
    ab.auto_balance_job(AB_POOL)
    assert ab_chain.signed == []
    assert warnings_from(caplog, ab) == [
        "Secondary DEX box secdex not found; cannot price box col1",
        "Secondary DEX box secdex not found; cannot price box col2",
        "Could not price every collateral box of autobalance box abox; skipping"]


def test_missing_secondary_dex_box_does_not_fake_an_imbalance(ab_chain, caplog):
    # 10 ERG versus 5 ERG + 500 SECTOK (~5 ERG): balanced, and still not rebalanced when the SECTOK has no price.
    ab_chain.by_address["COLL_ADDR"] = [ab_collateral_box("col1", "01" * 8, 10 * 10**9, 0),
                                        ab_collateral_box("col2", "02" * 8, 5 * 10**9, 500)]
    ab.auto_balance_job(AB_POOL)
    assert ab_chain.signed == []  # good data: balanced, nothing to do
    del ab_chain.dex["secdex"]
    ab.auto_balance_job(AB_POOL)
    assert ab_chain.signed == []
    assert warnings_from(caplog, ab) == [
        "Secondary DEX box secdex not found; cannot price box col2",
        "Could not price every collateral box of autobalance box abox; skipping"]


def test_job_does_not_rebalance_when_primary_dex_box_is_missing(ab_chain, caplog):
    del ab_chain.dex["dexnft"]
    ab.auto_balance_job(AB_POOL)
    assert ab_chain.signed == []
    assert warnings_from(caplog, ab) == [
        "Primary DEX box dexnft not found; cannot price box col1",
        "Primary DEX box dexnft not found; cannot price box col2",
        "Could not price every collateral box of autobalance box abox; skipping"]


def test_rebalance_tx_is_not_built_without_every_secondary_dex_box(ab_chain, monkeypatch, caplog):
    # Pricing saw the secondary DEX box, the tx build does not (it re-reads the DEX boxes).
    group = ab_chain.by_address["COLL_ADDR"]
    real_get_dex_box = ab.get_dex_box
    seen = []

    def secondary_disappears(nft):
        seen.append(nft)
        return None if nft == "secdex" and seen.count("secdex") > 2 else real_get_dex_box(nft)

    monkeypatch.setattr(ab, "get_dex_box", secondary_disappears)
    assert ab.construct_autobalance_transaction(AB_POOL, AUTOBALANCE_BOX, ["col1", "col2"], group, QUOTE) is None
    assert ab_chain.signed == []
    assert warnings_from(caplog, ab) == ["Secondary DEX box secdex not found; not building rebalance tx"]


# ---------------------------------------------------------------------------------------------------------------
# Interest update (v2)

TI_POOL = {"version": 2, "interest": "INTEREST_ADDR", "INTEREST_NFT": "inft", "pool": "POOL_ADDR", "POOL_NFT": "pnft",
           "interest_parameter": "IP_ADDR", "INTEREST_PARAMETER_NFT": "ipnft"}
POOL_BOX = {"boxId": "pbox", "value": 10**9,
            "assets": [{"tokenId": "pnft", "amount": 1}, {"tokenId": "lend", "amount": 10**15},
                       {"tokenId": "borrowtok", "amount": 9_000_000_000_000_000 - 500 * 10**6},
                       {"tokenId": "usd", "amount": 1500 * 10**6}]}
PARAM_BOX = {"boxId": "ipbox", "additionalRegisters": {"R4": {"renderedValue": "[1000000, 2000000, 0, 0, 0, 0]"}}}
DUMMY_BOX = {"boxId": "dummy", "address": "DUMMY_ADDR",
             "assets": [{"tokenId": "d1", "amount": 1}, {"tokenId": "d2", "amount": 1}]}
FEE = 1_100_000


@pytest.fixture
def ti_chain(monkeypatch):
    chain = Chain()
    chain.pool_box = POOL_BOX
    chain.param_box = PARAM_BOX
    monkeypatch.setattr(ti, "get_interest_box", lambda address, nft: chain.interest_box)
    monkeypatch.setattr(ti, "get_pool_box", lambda address, nft: chain.pool_box)
    monkeypatch.setattr(ti, "get_pool_box_from_tx", lambda tx_id: chain.pool_box)
    monkeypatch.setattr(ti, "get_interest_param_box", lambda address, nft: chain.param_box)
    monkeypatch.setattr(ti, "get_dummy_box", lambda script: DUMMY_BOX)
    monkeypatch.setattr(ti, "box_id_to_binary", lambda box_id: "bin-" + box_id)
    monkeypatch.setattr(ti, "sign_tx", chain.sign_tx)
    return chain


def test_interest_update_with_good_data(ti_chain, capsys):
    ti.t_update_interest_rate(TI_POOL, 200, None, "dummy-script", FEE)
    [tx] = ti_chain.signed
    # Utilisation 1/4 -> rate = M + a + b*x/D with x = M/4.
    util = INTEREST_MULTIPLIER // 4
    rate = INTEREST_MULTIPLIER + 1000000 + 2000000 * util // 100000000
    registers = tx["requests"][0]["registers"]
    assert registers["R4"] == encode_long(100 + INTEREST_FREQUENCY_POLL)
    assert registers["R5"] == encode_bigint(BORROW_TOKEN_DENOMINATION * rate // INTEREST_MULTIPLIER)
    assert tx["inputsRaw"] == ["bin-ibox", "bin-dummy"]
    assert tx["dataInputsRaw"] == ["bin-pbox", "bin-ipbox"]
    assert tx["fee"] == FEE + 90000  # the box is more than 40 blocks late


def test_interest_update_with_good_data_from_mempool_pool_box(ti_chain, capsys):
    # The borrowed amount comes from the pending tx instead of the pool box; same utilisation -> same index.
    ti.t_update_interest_rate(TI_POOL, 200, {"txId": "tx1", "finalBorrowed": 500 * 10**6}, "dummy-script", FEE)
    [tx] = ti_chain.signed
    util = INTEREST_MULTIPLIER // 4
    rate = INTEREST_MULTIPLIER + 1000000 + 2000000 * util // 100000000
    assert tx["requests"][0]["registers"]["R5"] == encode_bigint(BORROW_TOKEN_DENOMINATION * rate // INTEREST_MULTIPLIER)
    assert tx["dataInputsRaw"] == ["bin-pbox", "bin-ipbox"]


@pytest.mark.parametrize("missing, latest_tx, reason", [
    ("interest_box", None, "Interest box not found"),
    ("pool_box", None, "Pool box not found"),
    ("pool_box", {"txId": "tx1", "finalBorrowed": 1}, "Pool box of tx tx1 not found in mempool"),
    ("param_box", None, "Interest parameter box not found"),
    ("index_zero", None, "Interest index missing or zero (0)"),
    ("index_unparsable", None, "Interest index missing or zero (None)"),
])
def test_interest_update_with_missing_data_sends_nothing(ti_chain, caplog, capsys, missing, latest_tx, reason):
    if missing == "interest_box":
        ti_chain.interest_box = None
    elif missing == "pool_box":
        ti_chain.pool_box = None
    elif missing == "param_box":
        ti_chain.param_box = None
    else:
        value = "CBigInt(0)" if missing == "index_zero" else "garbage"
        ti_chain.interest_box["additionalRegisters"] = {"R4": {"renderedValue": "100"}, "R5": {"renderedValue": value}}
    ti.t_update_interest_rate(TI_POOL, 200, latest_tx, "dummy-script", FEE)  # returns instead of raising
    assert ti_chain.signed == []
    [message] = warnings_from(caplog, ti)
    assert message.startswith(reason)
