"""common/watch_origin.py: the Watch page's origin and the Referer gate
every curated integration's embed check uses (internal #174)."""
from __future__ import annotations

import pytest

import db
import watch_origin


def test_the_only_watch_origin_is_the_kids_origin_on_port_443(conn, monkeypatch):
    """Neither the admin port nor the box's own address is a Watch
    page's origin (internal #174)."""
    monkeypatch.setenv("DASHBOARD_URL", "http://192.168.1.200:8787")

    assert watch_origin.watch_origins(conn) == {"https://optigate.home"}
    assert watch_origin.canonical_watch_origin(conn) == "https://optigate.home"

    db.set_setting(conn, "optigate_hostname_prefix", "house")
    assert watch_origin.watch_origins(conn) == {"https://house.home"}


@pytest.mark.parametrize("referer,origin", [
    ("https://optigate.home:8787/", "https://optigate.home:8787"),
    ("https://OptiGate.Home:8787/watch?x=1", "https://optigate.home:8787"),
    ("https://optigate.home/", "https://optigate.home"),
    ("http://optigate.home:8787/", None),
    ("-", None), ("", None), (None, None), ("https://[bad", None),
])
def test_referer_origin(referer, origin):
    assert watch_origin.referer_origin(referer) == origin
