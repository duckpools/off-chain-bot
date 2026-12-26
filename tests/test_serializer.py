"""Pin today's behaviour of the pure register-encoding helpers in helpers/serializer.py."""
import pytest

from helpers.serializer import (blake2b256, bytesLike, encode_bigint, encode_int, encode_long, encode_long_pair,
                                encode_long_tuple, extract_number, hex_to_base58, parse_coll_bytes)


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
