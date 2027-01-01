"""dashboard/services/dns_list_check.py (internal #208): what the household's lists decide for one device, as the OptiGate
DNS App's explain query answers."""
from __future__ import annotations

import pytest

import db
from services.dns_list_check import KIND_CATEGORY, KIND_SAFETY_FILTER, FilterLists, FilterListsUnavailable, ListBlock

IP = "192.168.1.30"
HEAD = [b"v=1", b"policy=none", b"name=x.example", b"qtype=A", b"client=192.168.1.30"]


class FakeApp:
    """ExplainLookup's shape: the answer for each name (allowed when not given), and what was asked. A down App
    doesn't answer; a failing one answers with an error."""

    def __init__(self, answers=None, down=False, failing=False):
        self.answers = answers or {}
        self.down = down
        self.failing = failing
        self.asked = []

    def ask(self, request, client):
        self.asked.append((request.name, request.qtype, client.address))
        if self.down:
            raise OSError("the DNS server didn't answer")
        if self.failing:
            return [b"v=1", b"error=failed"]
        return HEAD + self.answers.get(request.name, [b"kind=allow", b"step=13"])


@pytest.fixture
def adult(conn):
    return conn.execute("INSERT INTO categories (name, created_at) VALUES ('Adult', ?)", (db.now_iso(),)).lastrowid


def test_the_dns_app_is_asked_for_the_devices_address_and_an_address_lookup(conn):
    app = FakeApp()
    lists = FilterLists(conn, IP, app)

    assert lists.consulted and lists.block("Fine.Example") is None
    assert app.asked == [("fine.example", "A", IP)]
    assert FilterLists.TIMEOUT <= 2


def test_a_caller_without_an_ipv4_address_is_asked_about_as_an_unknown_device(conn):
    app = FakeApp()

    FilterLists(conn, "::1", app).block("fine.example")

    assert app.asked == [("fine.example", "A", None)]


def test_a_category_block_names_the_category(conn, adult):
    app = FakeApp({"adult.example": [b"kind=block", b"step=5", b"reason=dns_category_deny", b"category=%d" % adult]})

    assert FilterLists(conn, IP, app).block("adult.example") == ListBlock(KIND_CATEGORY, "Adult")


def test_a_filter_list_block_is_a_safety_filter(conn):
    app = FakeApp({"ads.example": [b"kind=block", b"step=11", b"reason=dns_native_filter_deny", b"list=1"]})

    assert FilterLists(conn, IP, app).block("ads.example") == ListBlock(KIND_SAFETY_FILTER)


@pytest.mark.parametrize("answer", [
    [b"kind=block", b"step=6", b"reason=dns_hard_deny", b"block_page=1"],
    [b"kind=nxdomain", b"step=4"],
    [b"kind=safesearch", b"step=12", b"target=forcesafesearch.google.com"],
    [b"kind=bypass", b"step=10"],
    [b"kind=local", b"step=9", b"a=192.168.1.60"],
], ids=["own rule", "nxdomain", "safesearch", "bypass", "local name"])
def test_what_optigates_own_rules_or_no_list_decide_is_not_a_list_block(conn, answer):
    assert FilterLists(conn, IP, FakeApp({"site.example": answer})).block("site.example") is None


def test_a_name_no_device_can_look_up_is_not_asked(conn):
    app = FakeApp()

    assert FilterLists(conn, IP, app).block("not a site") is None
    assert app.asked == []


@pytest.mark.parametrize("app", [FakeApp(down=True), FakeApp(failing=True)], ids=["down", "failing"])
def test_a_dns_app_that_doesnt_explain_is_asked_once(conn, app):
    lists = FilterLists(conn, IP, app)

    with pytest.raises(FilterListsUnavailable):
        lists.block("a.example")
    with pytest.raises(FilterListsUnavailable):
        lists.block("b.example")
    assert len(app.asked) == 1
