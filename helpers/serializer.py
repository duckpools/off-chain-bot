import hashlib
import re

# Ergo's Int and Long are signed 32- and 64-bit numbers; a BigInt may take at most 32 bytes (signed 256-bit).
INT_MIN, INT_MAX = -2 ** 31, 2 ** 31 - 1
LONG_MIN, LONG_MAX = -2 ** 63, 2 ** 63 - 1
BIGINT_MIN, BIGINT_MAX = -2 ** 255 + 1, 2 ** 255 - 1  # encode_bigint would write -2 ** 255 with 33 bytes


def check_range(n, lo, hi, name):
    """Return n if it is an int in [lo, hi], else raise. These values go into transaction registers: a value
    that does not fit would be encoded into bytes the chain reads differently or rejects, so fail loudly here."""
    if isinstance(n, bool) or not isinstance(n, int):
        raise TypeError(f"{name} must be an int, got {type(n).__name__}")
    if not lo <= n <= hi:
        raise ValueError(f"{name} out of range: {n}")
    return n


def zigzag(i):
    return (i >> 63) ^ (i << 1)


def vlq(i):
    if i < 0:
        raise ValueError(f"vlq() needs a non-negative int, got {i}")  # a negative value would loop forever
    if i == 0:
        return [0]  # zero is one 0x00 byte; [] made an empty Coll[Long] lose its length byte
    ret = []
    while i != 0:
        b = i & 0x7F
        i >>= 7
        if i > 0:
            b |= 0x80
        ret.append(b)
    return ret


def encode_long(n):
    check_range(n, LONG_MIN, LONG_MAX, "Long")
    if n == 0:
        return "0500"
    z = zigzag(n)
    v = vlq(z)
    r = '05' + ''.join(['{0:02x}'.format(i) for i in v])
    return r


def encode_int(n: int):
    check_range(n, INT_MIN, INT_MAX, "Int")
    if n == 0:
        return "0400"
    z = zigzag(n)
    v = vlq(z)
    r = '04' + ''.join(['{0:02x}'.format(i) for i in v])
    return r


def bad_encode_long(n: int):
    check_range(n, LONG_MIN, LONG_MAX, "Long")
    if n == 0:
        return "00"
    z = zigzag(n)
    v = vlq(z)
    r = ''.join(['{0:02x}'.format(i) for i in v])
    return r


def encode_long_tuple(arr):
    res = "11"
    length_vlq = vlq(len(arr))
    res += ''.join(['{0:02x}'.format(i) for i in length_vlq])
    for long in arr:
        res += bad_encode_long(long)
    return res


def encode_long_pair(entry1, entry2):
    return '59' + encode_long(entry1)[2:] + encode_long(entry2)[2:]


def encode_coll_int(arr):
    # The length is VLQ-encoded like in every Coll; a plain hex byte was wrong from 128 elements on.
    res = "10" + ''.join(['{0:02x}'.format(i) for i in vlq(len(arr))])
    for long in arr:
        res += bad_encode_long(check_range(long, INT_MIN, INT_MAX, "Int"))
    return res


def encode_int_tuple(arr):
    # The type header "4004" declares exactly (Int, Int). A third value used to be written after the pair,
    # where the chain never reads it; no caller needs more than a pair, so refuse anything else.
    if len(arr) != 2:
        raise ValueError(f"encode_int_tuple encodes an (Int, Int) pair, got {len(arr)} values")
    res = "4004"
    for long in arr:
        res += bad_encode_long(check_range(long, INT_MIN, INT_MAX, "Int"))
    return res


def encode_coll_coll_byte(items):
    """Encode a list of hex strings (e.g. token ids) as Coll[Coll[Byte]] (type 0x1a).
    Both the outer length and each item's length are VLQ-encoded. This replaces the copies of `bad_encode_arr`
    that wrote the outer length as "0" + hex (wrong from 16 items on) and assumed every item is 32 bytes."""
    res = "1a" + ''.join(['{0:02x}'.format(i) for i in vlq(len(items))])
    for item in items:
        data = bytes.fromhex(item)
        if data.hex() != item.lower():  # bytes.fromhex() skips spaces; accept plain hex only
            raise ValueError(f"not a plain hex string: {item!r}")
        # write the checked bytes, not the caller's string, so upper-case input still gives the usual lower-case hex
        res += ''.join(['{0:02x}'.format(i) for i in vlq(len(data))]) + data.hex()
    return res


def hex_to_base58(hex_string):
    base58_alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

    # Convert hex string to an integer
    num = int(hex_string, 16)

    # Encode the integer to Base58
    base58_string = ""
    while num > 0:
        num, remainder = divmod(num, 58)
        base58_string = base58_alphabet[remainder] + base58_string

    # Handle leading zeros
    num_leading_zeros = len(hex_string) - len(hex_string.lstrip('0'))
    num_leading_zeros //= 2  # Each pair of hex digits represents a byte

    return '1' * num_leading_zeros + base58_string

def bytesLike(hex_text):
    """
    This function Convert ergo tree addresses into bytes-like values.
    """
    return bytes.fromhex(hex_text)

def blake2b256(bytes_value):
    """
    This function compute blake2b256 hash
    """
    h = hashlib.blake2b(person = b'', digest_size=32)
    h.update(bytes_value)
    return h.hexdigest()

def encode_bigint(v):
    check_range(v, BIGINT_MIN, BIGINT_MAX, "BigInt")
    # Determine the minimum number of bytes needed to represent the integer
    num_bytes = (v.bit_length() + 8) // 8  # add an extra bit for signed representation if needed
    # Convert integer to a bytearray in big-endian byte order
    bytes_array = v.to_bytes(num_bytes, byteorder='big', signed=True)

    # Encode the length of the bytearray using VLQ
    length_encoded = vlq(len(bytes_array))

    # Convert all parts to hexadecimal strings
    num_bytes_hex = ''.join(f'{byte:02x}' for byte in length_encoded)
    bytes_hex = ''.join(f'{byte:02x}' for byte in bytes_array)

    # Combine parts into the final serialized format
    result = num_bytes_hex + bytes_hex
    return "06" + result


def extract_number(s):
    """
    Extracts the number from a string formatted as CBigInt(number).

    Parameters:
    s (str): The input string containing the number.

    Returns:
    str: The extracted number as a string, or None if no number is found.
    """
    match = re.search(r'CBigInt\((\d+)\)', s)
    if match:
        return int(match.group(1))
    else:
        return None


def parse_coll_bytes(s):
    """
    Parse a rendered Coll[Coll[Byte]] or Coll[Byte] value from Ergo box registers.

    The rendered value comes as a bracket array with comma-separated hex strings
    like "[019bc6ca0c2d6e1c, abcd1234...]" which is not valid JSON since hex
    strings are unquoted.

    Parameters:
    s (str or list): The rendered value string or already-parsed list.

    Returns:
    list: List of hex strings, or empty list if parsing fails.

    Examples:
    >>> parse_coll_bytes("[019bc6ca0c2d6e1c]")
    ['019bc6ca0c2d6e1c']
    >>> parse_coll_bytes("[abc123, def456]")
    ['abc123', 'def456']
    >>> parse_coll_bytes("")
    []
    """
    if not s:
        return []

    # Already a list, return as-is
    if isinstance(s, list):
        return [str(item) for item in s]

    if not isinstance(s, str):
        return []

    s = s.strip()

    # Remove outer brackets if present
    if s.startswith('[') and s.endswith(']'):
        s = s[1:-1]

    # Empty after removing brackets
    if not s:
        return []

    # Split by comma and strip whitespace from each element
    return [item.strip() for item in s.split(',') if item.strip()]