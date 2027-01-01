"""common/plain_number.py: whole numbers in plain ASCII digits (internal #463)."""
from __future__ import annotations

import pytest

import plain_number


@pytest.mark.parametrize("text, number", [
    ("0", 0), ("42", 42), (" 7 ", 7),
    ("²", None), ("١٢", None), ("-1", None), ("1.5", None), ("", None), (None, None), (5, None),
    ("9" * plain_number.MOST_DIGITS, int("9" * plain_number.MOST_DIGITS)),
    ("9" * (plain_number.MOST_DIGITS + 1), None),
], ids=["zero", "plain", "spaces", "superscript", "arabic_indic", "negative", "decimal", "empty", "none",
        "not_text", "longest", "too_long"])
def test_parse(text, number):
    assert plain_number.parse(text) == number


def test_parse_takes_a_shorter_limit():
    assert plain_number.parse("1234567", 6) is None
    assert plain_number.parse("123456", 6) == 123456
