"""Exact money handling (SPEC MON-1, MON-2, §6 "Exact arithmetic").

Amounts travel as decimal strings and are stored as integer cents.
Floats are never used.
"""

import re
from decimal import Decimal, InvalidOperation

from bridge.errors import BridgeError, ErrorCode

# MON-2 pattern. re.ASCII keeps \d to 0-9 (no other Unicode digits);
# fullmatch avoids `$` accepting a trailing newline.
_AMOUNT_RE = re.compile(r"\d+(\.\d{1,2})?", re.ASCII)

# MON-1: cents are stored as 64-bit signed integers.
MAX_CENTS = 2**63 - 1


def decimal_to_cents(value: str) -> int:
    """Convert a decimal string to integer cents, never truncating.

    Second guard behind the MON-2 pattern: if value * 100 is not a whole
    number (e.g. "10.555"), raise VALIDATION_ERROR instead of dropping digits.
    """
    try:
        scaled = Decimal(value) * 100
    except InvalidOperation:
        raise BridgeError(ErrorCode.VALIDATION_ERROR, "amount is not a decimal number") from None
    if not scaled.is_finite() or scaled != scaled.to_integral_value():
        raise BridgeError(ErrorCode.VALIDATION_ERROR, "amount must be a whole number of cents")
    return int(scaled)


def parse_amount(value: str) -> int:
    """Parse a MON-2 amount string into integer cents.

    Raises BridgeError(VALIDATION_ERROR) for anything that is not a string
    matching the pattern, is not a whole number of cents, is not greater
    than zero, or does not fit in 64 bits.
    """
    if not isinstance(value, str) or not _AMOUNT_RE.fullmatch(value):
        raise BridgeError(
            ErrorCode.VALIDATION_ERROR,
            "amount must be a decimal string with at most 2 decimal places, e.g. \"300.00\"",
        )
    cents = decimal_to_cents(value)
    if cents <= 0:
        raise BridgeError(ErrorCode.VALIDATION_ERROR, "amount must be greater than zero")
    if cents > MAX_CENTS:
        raise BridgeError(ErrorCode.VALIDATION_ERROR, "amount is too large")
    return cents


def format_cents(cents: int) -> str:
    """Format integer cents as "D.CC" (e.g. 30 -> "0.30")."""
    if isinstance(cents, bool) or not isinstance(cents, int):
        raise TypeError("cents must be an int")
    sign = "-" if cents < 0 else ""
    dollars, rem = divmod(abs(cents), 100)
    return f"{sign}{dollars}.{rem:02d}"
