"""A fixture for this folder's tests; not a conftest.py, which would hide
the main suite's."""
from __future__ import annotations

from urllib.error import URLError

import pytest


@pytest.fixture(autouse=True)
def amazon_unreachable(monkeypatch):
    """No test asks Amazon; one that needs an answer gives its own."""
    from og_integrations.kindle import amazon

    def unreachable(*_args, **_kwargs):
        raise URLError("a test")

    monkeypatch.setattr(amazon._OPENER, "open", unreachable)
