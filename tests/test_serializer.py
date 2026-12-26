"""Pin today's behaviour of the pure register-encoding helpers in helpers/serializer.py."""
import importlib
import random

import pytest

from helpers.serializer import (blake2b256, bytesLike, encode_bigint, encode_coll_coll_byte, encode_coll_int,
                                encode_int, encode_int_tuple, encode_long, encode_long_pair, encode_long_tuple,
                                extract_number, hex_to_base58, parse_coll_bytes, vlq)


@pytest.mark.parametrize("value, expected", [
    (0, "0500"),
    (1, "0502"),
    (-1, "0501"),
    (63, "057e"),
    (64, "058001"),
    (100, "05c801"),
    (1_000_000, "0580897a"),
])
def test_encode_long(value, expected):
    # Ergo SLong constant: type byte 0x05, then the ZigZag + VLQ encoded value.
    assert encode_long(value) == expected


def test_encode_int():
    assert encode_int(0) == "0400"
    assert encode_int(100) == "04c801"


def test_encode_long_pair_and_tuple():
    assert encode_long_pair(1, 100) == "5902c801"
    assert encode_long_tuple([1, 100]) == "110202c801"


def test_encode_bigint():
    assert encode_bigint(0) == "060100"
    assert encode_bigint(255) == "060200ff"
    assert encode_bigint(-1) == "0601ff"


def test_hex_to_base58_keeps_leading_zero_bytes():
    assert hex_to_base58("00") == "1"
    assert hex_to_base58("0001") == "12"
    assert hex_to_base58("ff") == "5Q"


def test_blake2b256():
    assert blake2b256(bytesLike("")) == "0e5751c026e543b2e8ab2eb06099daa1d1e5df47778f7787faab45cdf12fe3a8"


@pytest.mark.parametrize("rendered, expected", [
    ("CBigInt(12345)", 12345),
    ("12345", None),
    ("", None),
])
def test_extract_number(rendered, expected):
    assert extract_number(rendered) == expected


@pytest.mark.parametrize("rendered, expected", [
    ("[019bc6ca0c2d6e1c]", ["019bc6ca0c2d6e1c"]),
    ("[abc123, def456]", ["abc123", "def456"]),
    ("[]", []),
    ("", []),
    (None, []),
    (["ab", "cd"], ["ab", "cd"]),
    (42, []),
])
def test_parse_coll_bytes(rendered, expected):
    assert parse_coll_bytes(rendered) == expected


# ---------------------------------------------------------------------------------------------------------------
# The same outputs as before for the inputs the bot really produces, the encoding fixes, range checks,
# and a cross-check against sigma-rust (ergo-lib-python), an independent implementation of the Sigma serializer.

TOKEN_IDS = ["9916d75132593c8b07fe18bd8d583bda1652eed7565cf41a4738ddd90fc992ec",
             "1d5afc59838920bb5ef2a8f9d63825a55b1d48e269d7cecee335d637c3ff5f3f",
             "1b694b15467c62f0cd4525e368dbdea2329c713aa200b73df4a622e950551b40"]


def old_bad_encode_arr(items):
    # The helper that five token_pools modules each had a copy of, kept here to show nothing changed below 16 items.
    resp = "1a0" + format(len(items), 'x')
    for item in items:
        resp += "20" + item
    return resp


# Expected strings were produced by the serializer *before* this change, on inputs shaped like the call sites:
# heights and buffers (encode_long / encode_long_pair), quote reports, interest history and ordered collateral
# amounts (encode_long_tuple), R9 box indices (encode_coll_int), interest lengths (encode_int_tuple), borrow token
# values (encode_bigint).
@pytest.mark.parametrize("fn, args, expected", [
    (encode_long, (1461282,), "05c4b0b201"),
    (encode_long, (100000000,), "058084af5f"),
    (encode_long, (-5,), "0509"),
    (encode_long, (2 ** 63 - 1,), "05feffffffffffffffff01"),
    (encode_long, (-2 ** 63,), "05ffffffffffffffffff01"),
    (encode_int, (1,), "0402"),
    (encode_int, (150,), "04ac02"),
    (encode_int, (-1,), "0401"),
    (encode_long_pair, (1462002, 100000000), "59e4bbb2018084af5f"),
    (encode_long_pair, (0, 1461286), "5900ccb0b201"),
    (encode_long_tuple, ([100000000000, 0, 0, 30, 15000000, 8, 0, 50, 15, 20000000],),
     "110a80a0b787e90500003c8087a70e1000641e80b48913"),
    (encode_long_tuple, ([100000000, 100012345, 100024690],), "11038084af5ff2c4b05fe485b25f"),
    (encode_long_tuple, ([5000000000, 1234567890123, 1450, 50, 1000000, 100000000, 0, 7, 8, 9],),
     "110a80c8afa0259693d89fee47d4166480897a8084af5f000e1012"),
    (encode_long_tuple, ([0, 25000, 0],), "110300d0860300"),
    (encode_long_tuple, ([42],), "110154"),
    (encode_coll_int, ([1, 1],), "10020202"),
    (encode_coll_int, ([3, 1],), "10020602"),
    (encode_coll_int, ([-1, 1],), "10020102"),
    (encode_coll_int, ([-2, 1],), "10020302"),
    (encode_coll_int, ([2, 2],), "10020404"),
    (encode_int_tuple, ([3, 0],), "40040600"),
    (encode_int_tuple, ([0, 99],), "400400c601"),
    (encode_int_tuple, ([12, 149],), "400418aa02"),
    (encode_bigint, (10 ** 16,), "06072386f26fc10000"),
    (encode_bigint, (1000123456789012345,), "06080de126fc2d71df79"),
    (encode_bigint, (0,), "060100"),
    (encode_coll_coll_byte, ([],), "1a00"),
    (encode_coll_coll_byte, (TOKEN_IDS[:1],), "1a0120" + TOKEN_IDS[0]),
    (encode_coll_coll_byte, (TOKEN_IDS,), "1a03" + "".join("20" + t for t in TOKEN_IDS)),
])
def test_call_site_outputs_unchanged(fn, args, expected):
    assert fn(*args) == expected


@pytest.mark.parametrize("module_name", [
    "token_pools.auto_balance",
    "token_pools.repayments.automatic_repayment_spend_nft",
    "token_pools.t_liquidation_susd_v2",
    "token_pools.t_borrow_proxy_susd",
    "token_pools.t_partial_repay_proxy_susd",
])
@pytest.mark.parametrize("count", [0, 1, 3, 15])
def test_module_bad_encode_arr_unchanged_below_16_items(module_name, count):
    module = importlib.import_module(module_name)
    items = ["%064x" % (i + 1) for i in range(count)]
    assert module.bad_encode_arr(items) == old_bad_encode_arr(items)


@pytest.mark.parametrize("count", [0, 1, 3, 9])
def test_pool_creation_bad_encode_arr_unchanged_below_10_items(count):
    # The bootstrap script's copy wrote the length in decimal ("1a0" + str(len)), the same as hex below 10 items.
    module = importlib.import_module("bootstrapping.pool_creation")
    items = ["%064x" % (i + 1) for i in range(count)]
    assert module.bad_encode_arr(items) == "1a0" + str(count) + "".join("20" + it for it in items)


def test_vlq_zero_is_one_byte():
    assert vlq(0) == [0]
    assert vlq(127) == [0x7f]
    assert vlq(128) == [0x80, 0x01]
    with pytest.raises(ValueError):
        vlq(-1)  # used to loop forever


def test_empty_collections_keep_their_length_byte():
    assert encode_long_tuple([]) == "1100"  # was "11": no length, the node cannot parse it
    assert encode_coll_int([]) == "1000"
    assert encode_coll_coll_byte([]) == "1a00"


def test_coll_int_length_is_vlq():
    # 130 elements: length 130 is VLQ 0x82 0x01 (it used to be the single byte 0x82)
    assert encode_coll_int([0] * 130) == "108201" + "00" * 130


def test_coll_coll_byte_from_16_items_and_other_item_sizes():
    items = ["%064x" % i for i in range(16)]
    assert encode_coll_coll_byte(items) == "1a10" + "".join("20" + it for it in items)  # old helper: "1a010..."
    assert old_bad_encode_arr(items).startswith("1a010")
    assert encode_coll_coll_byte(["", "ab", "00" * 200]) == "1a03" + "00" + "01ab" + "c801" + "00" * 200


def test_coll_coll_byte_writes_lower_case_hex():
    # The same bytes as the lower-case form; the output does not depend on how the caller spelled the hex.
    assert encode_coll_coll_byte(["AB" * 32, "Cd"]) == "1a02" + "20" + "ab" * 32 + "01cd"


@pytest.mark.parametrize("values", [[], [1], [1, 2, 3]])
def test_int_tuple_is_a_pair_only(values):
    # "4004" is the (Int, Int) type header; a 3rd value used to be appended and silently left out of the value
    with pytest.raises(ValueError):
        encode_int_tuple(values)


@pytest.mark.parametrize("call", [
    lambda: encode_long(2 ** 63),
    lambda: encode_long(-2 ** 63 - 1),
    lambda: encode_long_pair(1, 2 ** 63),
    lambda: encode_long_tuple([0, 2 ** 64]),
    lambda: encode_int(2 ** 31),
    lambda: encode_int(-2 ** 31 - 1),
    lambda: encode_coll_int([2 ** 31]),
    lambda: encode_int_tuple([1, -2 ** 31 - 1]),
    lambda: encode_bigint(2 ** 255),
    lambda: encode_bigint(-2 ** 255),  # this encoder would need 33 bytes for it; the chain allows 32
    lambda: encode_coll_coll_byte(["abc"]),
    lambda: encode_coll_coll_byte(["ab cd"]),
    lambda: encode_coll_coll_byte(["zz"]),
])
def test_values_that_do_not_fit_raise(call):
    with pytest.raises(ValueError):
        call()


@pytest.mark.parametrize("call", [
    lambda: encode_long(1.0),  # floats already failed (TypeError from >>); still TypeError, clearer message
    lambda: encode_long(True),
    lambda: encode_long("5"),
    lambda: encode_int(None),
    lambda: encode_long_tuple([1, 2.5]),
    lambda: encode_bigint(10.0),
])
def test_non_int_values_raise_type_error(call):
    with pytest.raises(TypeError):
        call()


def test_range_limits_are_accepted():
    assert encode_int(2 ** 31 - 1) == "04feffffff0f"
    assert encode_int(-2 ** 31) == "04ffffffff0f"
    assert encode_coll_int([-2 ** 31, 2 ** 31 - 1]) == "1002ffffffff0ffeffffff0f"
    assert encode_bigint(2 ** 255 - 1) == "0620" + "7f" + "ff" * 31
    assert encode_bigint(-2 ** 255 + 1) == "0620" + "80" + "00" * 30 + "01"


# --- sigma-rust cross-check ------------------------------------------------------------------------------------
# sigma-rust serializes a Constant it builds itself, and we compare bytes. Three known, harmless differences are
# compared by parsing our bytes with sigma-rust instead (same value, our bytes kept as they are):
# - (Int, Int): sigma-rust writes the one-byte header 0x58, we write the equivalent two-byte "4004".
# - Int values with |n| >= 2**30: sigma-rust (like the Scala node) sign-extends them to a 10-byte VLQ; our 5 bytes
#   read back as the same Int. The bot's Ints (lengths, box indices) are far below 2**30.
# - Negative BigInts equal to -2**(8m-1) (-128, -32768, ...): we write one more (0xff) leading byte than needed.
#   The bot only writes positive ones.
# Constant.from_bytes ignores trailing bytes, so for these cases _assert_parses_exactly checks that sigma-rust
# reads exactly our bytes: a value too long or too short (like the old 3-value tuple) would break the sentinel.

def _sigma():
    return pytest.importorskip("ergo_lib_python.chain", reason="ergo-lib-python not installed")


def _sigma_hex(constant):
    return bytes(constant).hex()


def _parsed(hex_value):
    chain = _sigma()
    return chain.Constant.from_bytes(bytes.fromhex(hex_value))


SENTINEL = -0x1234567890


def _assert_parses_exactly(hex_value, expected, type_len=2):
    """Wrap our value as the first element of a (T, Long) pair, followed by a sentinel Long, and parse the pair.
    type_len is the length of our type header in hex characters (4 for the "4004" pair header)."""
    chain = _sigma()
    assert _parsed(hex_value) == expected
    pair = "3c" + hex_value[:type_len] + "05" + hex_value[type_len:] + encode_long(SENTINEL)[2:]
    assert _parsed(pair) == chain.Constant((expected, chain.Constant.from_i64(SENTINEL)))


# One seeded RNG per list (not one per value), so the 50 values differ and the run is still the same every time.
_rng_long, _rng_int = random.Random(7), random.Random(8)
LONGS = [0, 1, -1, 63, 64, -65, 2 ** 31, -2 ** 31 - 1, 2 ** 63 - 1, -2 ** 63]
LONGS += [_rng_long.randint(-2 ** 63, 2 ** 63 - 1) for _ in range(50)]
SHORT_INTS = [0, 1, -1, 63, 64, -65, 2 ** 30 - 1, -2 ** 30]
SHORT_INTS += [_rng_int.randint(-2 ** 30, 2 ** 30 - 1) for _ in range(50)]
LONG_FORM_INTS = [2 ** 30, -2 ** 30 - 1, 2 ** 31 - 1, -2 ** 31, -1173789389]


def test_exact_parse_check_catches_trailing_bytes():
    # The old 3-value tuple bug: "4004" + three Ints reads as the pair (1, 2) and leaves the 3rd value behind.
    chain = _sigma()
    old_three_value_tuple = "4004" + "02" + "04" + "06"
    pair = chain.Constant((chain.Constant.from_i32(1), chain.Constant.from_i32(2)))
    assert _parsed(old_three_value_tuple) == pair  # a plain parse does not notice
    with pytest.raises(AssertionError):  # the 3rd value is read as the sentinel, so the pair differs
        _assert_parses_exactly(old_three_value_tuple, pair, type_len=4)


def test_sigma_rust_long_and_long_pair():
    chain = _sigma()
    for v in LONGS:
        assert encode_long(v) == _sigma_hex(chain.Constant.from_i64(v))
    for a, b in zip(LONGS, reversed(LONGS)):
        pair = chain.Constant((chain.Constant.from_i64(a), chain.Constant.from_i64(b)))
        assert encode_long_pair(a, b) == _sigma_hex(pair)


def test_sigma_rust_int():
    chain = _sigma()
    for v in SHORT_INTS:
        assert encode_int(v) == _sigma_hex(chain.Constant.from_i32(v))
    for v in LONG_FORM_INTS:
        _assert_parses_exactly(encode_int(v), chain.Constant.from_i32(v))


@pytest.mark.parametrize("n", [0, 1, 2, 10, 127, 128, 130, 300])
def test_sigma_rust_coll_long_and_coll_int(n):
    chain = _sigma()
    longs = (LONGS * 6)[:n]
    ints = (SHORT_INTS * 6)[:n]
    expected_long = chain.Constant([chain.Constant.from_i64(v) for v in longs], chain.SType.SLong())
    expected_int = chain.Constant([chain.Constant.from_i32(v) for v in ints], chain.SType.SInt())
    assert encode_long_tuple(longs) == _sigma_hex(expected_long)
    assert encode_coll_int(ints) == _sigma_hex(expected_int)
    long_form = (LONG_FORM_INTS * 60)[:n]
    expected_long_form = chain.Constant([chain.Constant.from_i32(v) for v in long_form], chain.SType.SInt())
    _assert_parses_exactly(encode_coll_int(long_form), expected_long_form)


def test_sigma_rust_int_pair():
    chain = _sigma()
    for a, b in [(0, 0), (3, 0), (12, 149)] + list(zip(SHORT_INTS, reversed(SHORT_INTS))):
        expected = chain.Constant((chain.Constant.from_i32(a), chain.Constant.from_i32(b)))
        assert encode_int_tuple([a, b]) == "4004" + _sigma_hex(expected)[2:]  # sigma-rust: "58" + the same values
    for a, b in zip(LONG_FORM_INTS, reversed(LONG_FORM_INTS)):
        expected = chain.Constant((chain.Constant.from_i32(a), chain.Constant.from_i32(b)))
        _assert_parses_exactly(encode_int_tuple([a, b]), expected, type_len=4)


def test_sigma_rust_bigint():
    chain = _sigma()
    for v in [0, 1, 127, 128, 255, -1, -127, -129, 10 ** 16, 1000123456789012345, 2 ** 255 - 1]:
        assert encode_bigint(v) == _sigma_hex(chain.Constant.from_i256(v))
    for v in [-128, -32768, -2 ** 64, -2 ** 255 + 1]:
        _assert_parses_exactly(encode_bigint(v), chain.Constant.from_i256(v))


@pytest.mark.parametrize("n", [0, 1, 3, 15, 16, 17, 130])
def test_sigma_rust_coll_coll_byte(n):
    chain = _sigma()
    items = ["%064x" % (i * 7919) for i in range(n)]
    expected = chain.Constant([chain.Constant(bytes.fromhex(it)) for it in items], chain.SType.SColl(chain.SType.SByte()))
    assert encode_coll_coll_byte(items) == _sigma_hex(expected)
    mixed = ["", "ab", "00" * 200]
    assert encode_coll_coll_byte(mixed) == _sigma_hex(chain.Constant([chain.Constant(bytes.fromhex(it)) for it in mixed]))


def test_sigma_rust_agrees_with_the_call_site_vectors():
    # The pinned call-site outputs above parse in sigma-rust to exactly the values they were built from.
    chain = _sigma()
    assert _parsed("110a80a0b787e90500003c8087a70e1000641e80b48913") == chain.Constant(
        [chain.Constant.from_i64(v) for v in [100000000000, 0, 0, 30, 15000000, 8, 0, 50, 15, 20000000]])
    assert _parsed("10020102") == chain.Constant([chain.Constant.from_i32(-1), chain.Constant.from_i32(1)])
    assert _parsed("400418aa02") == chain.Constant((chain.Constant.from_i32(12), chain.Constant.from_i32(149)))
    assert _parsed("59e4bbb2018084af5f") == chain.Constant(
        (chain.Constant.from_i64(1462002), chain.Constant.from_i64(100000000)))
    assert _parsed("06072386f26fc10000") == chain.Constant.from_i256(10 ** 16)
    assert _parsed("1a03" + "".join("20" + t for t in TOKEN_IDS)) == chain.Constant(
        [chain.Constant(bytes.fromhex(t)) for t in TOKEN_IDS])
