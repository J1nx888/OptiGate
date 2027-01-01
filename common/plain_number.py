#!/usr/bin/env python3
"""Whole numbers written in plain ASCII digits (internal #463).

str.isdigit() also accepts characters such as "²" that int() refuses, and
an unbounded run of digits makes a number SQLite can't store: both turned
a crafted query value into a 500. Stdlib only.
"""
from __future__ import annotations

# Enough for any id, page, port or millisecond timestamp here; SQLite's
# integers hold 19 digits.
MOST_DIGITS = 18


def parse(text: object, most_digits: int = MOST_DIGITS) -> int | None:
    """`text` (surrounding spaces allowed) as a whole number, or None when
    it is anything else."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    if not text or len(text) > most_digits or not (text.isascii() and text.isdigit()):
        return None
    return int(text)
