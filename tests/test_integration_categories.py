"""common/integration_categories.py's entry matching: which category
entries count as a service's own (internal #152). The behaviour over a real
integration is in that integration's folder tests."""
from __future__ import annotations

import pytest

from integration_categories import entry_host, under

OWNED = ("example.tv", "examplecdn.net")


@pytest.mark.parametrize("pattern, host", [
    (r"example\.tv", "example.tv"),
    ("www.example.tv", "www.example.tv"),
    (r"my\-site\.com", "my-site.com"),
    (r"(?i)^.*\.example\.tv$", None),   # a hand-typed regex is never a plain entry
    ("", None),
])
def test_entry_host(pattern, host):
    assert entry_host(pattern) == host


@pytest.mark.parametrize("host, owned", [
    ("example.tv", True),
    ("gql.example.tv", True),
    ("a.b.examplecdn.net", True),
    ("exampletv.com", False),
    ("notexample.tv", False),           # ends like it, isn't under it
    ("example.tv.evil.com", False),
])
def test_under(host, owned):
    assert under(host, OWNED) is owned
