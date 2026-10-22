"""dashboard/services/filter_lists.py (internal #208): what AdGuard's own lists
decide for one device, read from its "check host" call."""
from __future__ import annotations

import pytest

import adguard_client
import db
import stored_secrets
from services import filter_lists
from services.filter_lists import FilterLists, FilterListsUnavailable, ListBlock

IP = "192.168.1.200"
ADULT_URL = "https://lists.example/adult.txt"
FILTERS = [
    {"id": 1, "name": "AdGuard DNS filter", "url": "https://lists.example/adguard.txt", "enabled": True},
    {"id": 77, "name": "Adult", "url": ADULT_URL, "enabled": True},
]


class FakeAdGuard:
    """Stands in for adguard_client's two calls and records what was asked."""

    def __init__(self, monkeypatch, answers=None, down=False):
        self.answers = answers or {}
        self.down = down
        self.asked = []
        self.filter_reads = 0
        monkeypatch.setattr(adguard_client, "check_host", self._check_host)
        monkeypatch.setattr(adguard_client, "get_filters_status", self._filters)

    def _check_host(self, url, username, password, name, client=None, timeout=None):
        self.asked.append({"name": name, "client": client, "timeout": timeout, "url": url})

        if self.down:
            raise adguard_client.AdGuardError("could not reach AdGuard")

        return self.answers.get(name, {"reason": "NotFilteredNotFound", "rules": [], "filter_id": 0})

    def _filters(self, url, username, password, timeout=None):
        self.filter_reads += 1

        return FILTERS


def listed(filter_id, reason="FilteredBlackList"):
    return {"reason": reason, "rules": [{"text": "||x^", "filter_list_id": filter_id}], "filter_id": filter_id}


@pytest.fixture
def configured(conn):
    db.set_setting(conn, "adguard_url", "http://127.0.0.1:3000")
    stored_secrets.set_secret(conn, "adguard_password", "not-a-real-password")
    conn.execute(
        "INSERT INTO categories (name, subscription_url, created_at) VALUES ('Adult', ?, ?)", (ADULT_URL, db.now_iso()),
    )
    conn.commit()

    return conn


def test_without_an_adguard_nothing_is_asked_and_nothing_is_blocked(conn, monkeypatch):
    adguard = FakeAdGuard(monkeypatch)
    lists = FilterLists(conn, IP)

    assert not lists.consulted
    assert lists.block("ads.example") is None
    assert adguard.asked == []


def test_it_asks_for_the_devices_own_address_and_does_not_wait_long(configured, monkeypatch):
    adguard = FakeAdGuard(monkeypatch)
    lists = FilterLists(configured, IP)

    assert lists.consulted and lists.block("fine.example") is None
    assert adguard.asked == [
        {"name": "fine.example", "client": IP, "timeout": FilterLists.TIMEOUT, "url": "http://127.0.0.1:3000"},
    ]
    assert FilterLists.TIMEOUT <= 2


def test_a_site_in_a_category_list_is_blocked_by_that_category(configured, monkeypatch):
    FakeAdGuard(monkeypatch, {"adult.example": listed(77)})

    assert FilterLists(configured, IP).block("adult.example") == ListBlock(filter_lists.KIND_CATEGORY, "Adult")


@pytest.mark.parametrize("answer", [
    listed(1),
    listed(999),
    listed(0),
    listed(1, "FilteredSafeBrowsing"),
    listed(1, "FilteredParental"),
    listed(1, "FilteredBlockedService"),
    {"reason": "FilteredBlackList", "rules": [], "filter_id": 1},
])
def test_any_other_list_is_a_safety_filter(configured, monkeypatch, answer):
    FakeAdGuard(monkeypatch, {"ads.example": answer})

    assert FilterLists(configured, IP).block("ads.example") == ListBlock(filter_lists.KIND_SAFETY_FILTER)


@pytest.mark.parametrize("reason", [
    "NotFilteredNotFound", "NotFilteredWhiteList", "RewriteRule", "Rewrite", "FilteredSafeSearch", "SomethingNew",
])
def test_an_allowed_or_rewritten_name_is_not_a_block(configured, monkeypatch, reason):
    FakeAdGuard(monkeypatch, {"site.example": listed(0, reason)})

    assert FilterLists(configured, IP).block("site.example") is None


def test_the_list_of_filters_is_read_once_and_only_when_a_list_blocks(configured, monkeypatch):
    adguard = FakeAdGuard(monkeypatch, {"adult.example": listed(77), "ads.example": listed(1), "own.example": listed(0)})
    lists = FilterLists(configured, IP)

    lists.block("fine.example")
    lists.block("own.example")
    assert adguard.filter_reads == 0

    lists.block("adult.example")
    lists.block("ads.example")
    assert adguard.filter_reads == 1


def test_an_adguard_that_does_not_answer_is_said_so_and_not_asked_again(configured, monkeypatch):
    adguard = FakeAdGuard(monkeypatch, down=True)
    lists = FilterLists(configured, IP)

    with pytest.raises(FilterListsUnavailable):
        lists.block("one.example")

    with pytest.raises(FilterListsUnavailable):
        lists.block("two.example")

    assert [asked["name"] for asked in adguard.asked] == ["one.example"]


def test_a_filter_list_that_cannot_be_read_is_unavailable_too(configured, monkeypatch):
    FakeAdGuard(monkeypatch, {"adult.example": listed(77)})

    def _down(*args, **kwargs):
        raise adguard_client.AdGuardError("timed out")

    monkeypatch.setattr(adguard_client, "get_filters_status", _down)

    with pytest.raises(FilterListsUnavailable):
        FilterLists(configured, IP).block("adult.example")
