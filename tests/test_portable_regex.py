"""common/portable_regex.py: which hand-written site patterns every program that runs one reads alike (internal #823)."""
from __future__ import annotations

import pytest

import integration_registry
import matching
from portable_regex import PortableRegex


@pytest.mark.parametrize("pattern", [
    r"example\.com",
    r"cdn[0-9]+\.example\.com",
    r"(a|b)?\.example\.com",
    r"(?:ads|track)\d{1,3}\.example\.com",
    r"[\w-]{2,}?\.a\-b\.com",
    r"^example\.com$",
    r".*\.example",
])
def test_plain_regular_expressions_are_accepted(pattern):
    assert PortableRegex(pattern).is_portable()


@pytest.mark.parametrize("pattern", [
    r"(?a:site)\.com",           # HAProxy refuses its whole list
    r"(?P<a>ads)\.site\.com",    # the DNS App skips the rule
    r"a{,3}\.com",               # a count in Python, plain text elsewhere
    r"(?>a)b\.com",
    r"a*+b\.com",
    r"(?=x)site\.com",
    r"(a)\1\.com",
    r"[[:alpha:]]\.com",
    r"[a-z-[b]]\.com",
    r"[\d-z]\.com",
    r"\x41\.com",
    r"(ab){3}\.com",
    r"(a*)*b\.com",
    "b\u00fccher\\.example",
    "bad\n\\.example",
    "tab\t\\.example",
    "",
    "a" * 5000,
])
def test_what_one_program_would_read_differently_is_refused(pattern):
    assert not PortableRegex(pattern).is_portable()


@pytest.mark.parametrize("pattern", ["(unclosed", "a)|(b", "a{3,2}", "[z-a]"])
def test_a_pattern_that_is_no_regular_expression_is_refused(pattern):
    """`a)|(b` compiles once wrapped, and then matches any name holding an `a`."""
    assert not PortableRegex(pattern).is_portable()


@pytest.mark.parametrize("typed", ["example.com", "*mqtt*.example.com", "a-b.example.co.uk", "*." * 90 + "example.com"])
def test_every_wildcard_form_is_accepted(typed):
    assert PortableRegex(matching.wildcard_to_pattern(typed)).is_portable()


def test_every_pattern_optigate_adds_itself_is_accepted(conn):
    stored = [row["pattern"] for row in conn.execute("SELECT pattern FROM domains")]

    refused = [pattern for pattern in {*stored, *integration_registry.decrypted_patterns()}
               if not PortableRegex(pattern).is_portable()]

    assert refused == []
