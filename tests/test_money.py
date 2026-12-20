"""T2: MON-1 / MON-2 edge cases for parse_amount and format_cents."""

import pytest

from bridge.errors import BridgeError, ErrorCode
from bridge.money import decimal_to_cents, format_cents, parse_amount


@pytest.mark.parametrize(
    ("text", "cents"),
    [("300", 30000), ("300.5", 30050), ("300.00", 30000)],
)
def test_parse_accepts(text, cents):
    assert parse_amount(text) == cents


@pytest.mark.parametrize("text", ["0", "0.00", "-5", "10.555", "abc", "1e3", "", " 5"])
def test_parse_rejects(text):
    with pytest.raises(BridgeError) as exc:
        parse_amount(text)
    assert exc.value.code is ErrorCode.VALIDATION_ERROR


def test_conversion_never_truncates_when_pattern_is_bypassed():
    # Calls the conversion directly, skipping the MON-2 pattern check.
    with pytest.raises(BridgeError) as exc:
        result = decimal_to_cents("10.555")
        pytest.fail(f"expected VALIDATION_ERROR, got {result} (truncated)")
    assert exc.value.code is ErrorCode.VALIDATION_ERROR


@pytest.mark.parametrize(
    ("cents", "text"),
    [(30, "0.30"), (1_000_000, "10000.00")],
)
def test_format(cents, text):
    assert format_cents(cents) == text
