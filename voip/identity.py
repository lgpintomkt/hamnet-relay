"""HAMNET two-digit pairs. Never strip leading zeros or silently drop suffixes."""
import re

import access

ROWS = ("0", "1", "2ABC", "3DEF", "4GHI", "5JKL", "6MNO", "7PQRS", "8TUV", "9WXYZ")
PAIRS = {str(r) + str(c): ch for r, row in enumerate(ROWS) for c, ch in enumerate(row)}
DIGITS = {ch: pair for pair, ch in PAIRS.items()}


def number(call):
    if not isinstance(call, str) or not call.isascii() or "/" in call:
        raise ValueError("Unsupported callsign")
    return "".join(DIGITS[ch] for ch in access.callsign(call))


def decode(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9]{2}){3,16}", value):
        raise ValueError("Invalid HAMNET ID")
    try:
        return access.callsign("".join(PAIRS[value[i:i+2]] for i in range(0, len(value), 2)))
    except KeyError:
        raise ValueError("Invalid HAMNET ID") from None
