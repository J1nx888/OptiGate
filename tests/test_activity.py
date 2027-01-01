"""The Activity page's lists (internal #771): one row per site and person, each
time behind it, and the sites recorded most."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from api_factories import make_access_log_row, make_device, make_user
from services import activity

DAY = {"range": "24h"}


@pytest.fixture
def ava(signed_in) -> int:
    return make_user("ava", "Ava")


def _ago(minutes: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _view(signed_in, **params) -> dict:
    return signed_in.get("/api/v1/report", query_string={**DAY, **params}).get_json()


def _rows(signed_in, **params) -> list[tuple]:
    return [(row["domain"], row["times"]) for row in _view(signed_in, **params)["rows"]]


def _times(signed_in, log_id, **params):
    return signed_in.get("/api/v1/report/times", query_string={**DAY, "log_id": log_id, **params})


# ---- one row per site and person ----

def test_the_same_site_for_the_same_child_is_one_row_with_the_newest_as_its_own(signed_in, ava):
    tablet, laptop = make_device("aa:bb:cc:dd:ee:01", label="Tablet"), make_device("aa:bb:cc:dd:ee:02", label="Laptop")
    make_access_log_row("games.example", user_id=ava, device_id=tablet, ts=_ago(30))
    make_access_log_row("games.example", user_id=ava, device_id=tablet, ts=_ago(20))
    newest = make_access_log_row("games.example", user_id=ava, device_id=laptop, ts=_ago(10))

    (row,) = _view(signed_in)["rows"]

    assert (row["id"], row["times"], row["devices"]) == (newest, 3, 2)
    assert (row["person"], row["device_label"]) == ("Ava", "Laptop")


def test_the_last_time_is_the_latest_even_when_a_later_row_was_logged_first(signed_in, ava):
    latest = _ago(5)
    make_access_log_row("games.example", user_id=ava, ts=latest)
    make_access_log_row("games.example", user_id=ava, ts=_ago(9))

    assert _view(signed_in)["rows"][0]["ts"] == latest


def test_another_child_another_result_another_show_and_another_page_are_rows_of_their_own(signed_in, ava):
    ben = make_user("ben", "Ben")
    make_access_log_row("games.example", user_id=ava)
    make_access_log_row("games.example", user_id=ben, username="ben")
    make_access_log_row("games.example", user_id=ava, allowed=1, reason="user_domain")
    make_access_log_row("tv.example", user_id=ava, series_id="GR1", series_name="One")
    make_access_log_row("tv.example", user_id=ava, series_id="GR2", series_name="Two")
    make_access_log_row("comics.example", user_id=ava, reason="path_not_allowed", path="/one?page=1")
    make_access_log_row("comics.example", user_id=ava, reason="path_not_allowed", path="/one?page=2")
    make_access_log_row("comics.example", user_id=ava, reason="path_not_allowed", path="/two")

    assert _rows(signed_in) == [("comics.example", 1), ("comics.example", 2), ("tv.example", 1), ("tv.example", 1),
                                ("games.example", 1), ("games.example", 1), ("games.example", 1)]


def test_a_block_that_cant_be_approved_never_hides_one_that_can(signed_in, ava):
    make_access_log_row("games.example", user_id=ava, reason="dns_category_deny")
    make_access_log_row("games.example", user_id=ava, reason="dns_hard_deny")
    make_access_log_row("games.example", user_id=ava, reason="address_unverified")

    assert [(row["times"], row["approvable"]) for row in _view(signed_in)["rows"]] == [(1, False), (2, True)]


def test_without_a_child_the_device_or_the_address_is_who(signed_in):
    tv, console = make_device("aa:bb:cc:dd:ee:01", label="TV"), make_device("aa:bb:cc:dd:ee:02", label="Console")
    for who in ({"device_id": tv}, {"device_id": tv}, {"device_id": console}, {"ip_address": "192.168.1.200"}):
        make_access_log_row("tracker.example", username="(unauthenticated)", **who)

    assert _rows(signed_in) == [("tracker.example", 1), ("tracker.example", 1), ("tracker.example", 2)]


def test_the_count_covers_the_whole_period_not_the_newest_rows(signed_in, ava, monkeypatch):
    monkeypatch.setattr(activity, "GROUP_LIMIT", 2)
    for minutes in range(5):
        make_access_log_row("games.example", user_id=ava, ts=_ago(minutes))
    make_access_log_row("b.example", user_id=ava)
    make_access_log_row("c.example", user_id=ava)
    make_access_log_row("games.example", user_id=ava)

    view = _view(signed_in)

    assert [(row["domain"], row["times"]) for row in view["rows"]] == [("games.example", 6), ("c.example", 1)]
    assert view["row_total"] == 3
    assert view["totals"]["total"] == 8


def test_a_row_pruned_between_the_reads_takes_only_its_own_group_away(signed_in, ava, monkeypatch):
    older, newer = _ago(8), _ago(4)
    make_access_log_row("a.example", user_id=ava, ts=_ago(9))
    make_access_log_row("a.example", user_id=ava, ts=older)
    pruned = make_access_log_row("b.example", user_id=ava, ts=_ago(7))
    for ts in (_ago(6), _ago(5), newer):
        make_access_log_row("c.example", user_id=ava, ts=ts)
    read = activity.report.rows_by_id
    monkeypatch.setattr(activity.report, "rows_by_id", lambda conn, ids: [r for r in read(conn, ids) if r["id"] != pruned])

    view = _view(signed_in)

    assert [(row["domain"], row["times"], row["ts"]) for row in view["rows"]] == [
        ("c.example", 3, newer), ("a.example", 2, older)]
    assert [site["domain"] for site in view["top_sites"] if site["allow"]] == ["c.example", "a.example"]


def test_a_groups_key_stays_while_its_newest_row_changes(signed_in, ava):
    def keys():
        return {(row["domain"], row["allowed"]): row["key"] for row in _view(signed_in)["rows"]}

    make_access_log_row("comics.example", user_id=ava, reason="path_not_allowed", path="/one?page=1", ts=_ago(9))
    make_access_log_row("games.example", user_id=ava, allowed=1, reason="user_domain", ts=_ago(9))
    before = keys()
    make_access_log_row("comics.example", user_id=ava, reason="path_not_allowed", path="/one?page=2")
    make_access_log_row("games.example", user_id=ava, allowed=1, reason="global_domain", device_id=make_device())

    assert keys() == before


def test_no_two_groups_share_a_key(signed_in, ava):
    device = make_device()
    assert device == ava  # The same number, as a child and as a device.
    make_access_log_row("a.example", user_id=ava)
    make_access_log_row("a.example", device_id=device)
    make_access_log_row("a.example", ip_address=str(device))
    make_access_log_row("a.example", user_id=ava, series_id="b")
    make_access_log_row('a.example","b', user_id=ava)
    make_access_log_row("a.example", user_id=ava, allowed=1, reason="user_domain")
    make_access_log_row("a.example", user_id=ava, reason="path_not_allowed", path="/b")
    make_access_log_row("a.example", user_id=ava, reason="address_unverified")
    make_access_log_row("a.example", user_id=ava, reason="address_mismatch")

    keys = [row["key"] for row in _view(signed_in)["rows"]]
    assert len(set(keys)) == len(keys) == 9


def test_only_the_periods_rows_are_counted(signed_in, ava):
    make_access_log_row("games.example", user_id=ava, ts=_ago(3 * 24 * 60))
    make_access_log_row("games.example", user_id=ava)

    assert _rows(signed_in) == [("games.example", 1)]
    assert _rows(signed_in, range="7d") == [("games.example", 2)]


# ---- each time ----

def test_each_time_lists_the_rows_behind_one_row_newest_first(signed_in, ava):
    tablet = make_device(label="Tablet")
    first = make_access_log_row("games.example", user_id=ava, device_id=tablet, ts=_ago(20))
    second = make_access_log_row("games.example", user_id=ava, ts=_ago(10))
    make_access_log_row("games.example", user_id=ava, allowed=1, reason="user_domain")
    make_access_log_row("games.example", user_id=ava, ts=_ago(3 * 24 * 60))

    body = _times(signed_in, second).get_json()

    assert [row["id"] for row in body["items"]] == [second, first]
    assert body["items"][1]["device_label"] == "Tablet"
    assert body["total"] == 2


def test_each_time_is_capped_and_says_how_many_there_are(signed_in, ava, monkeypatch):
    monkeypatch.setattr(activity, "TIMES_LIMIT", 2)
    ids = [make_access_log_row("games.example", user_id=ava, ts=_ago(9 - n)) for n in range(3)]

    body = _times(signed_in, ids[0]).get_json()

    assert [row["id"] for row in body["items"]] == [ids[2], ids[1]]
    assert body["total"] == 3


@pytest.mark.parametrize("log_id", ["999", "x", ""])
def test_each_time_of_a_row_that_is_gone_says_so(signed_in, log_id):
    resp = _times(signed_in, log_id)
    assert resp.status_code == 404
    assert resp.get_json()["error"]["code"] == "report.approve.not_found"


def test_each_time_needs_a_session(api_client):
    assert api_client.get("/api/v1/report/times?log_id=1").status_code == 401


# ---- the sites recorded most ----

def _top(signed_in, **params) -> list[dict]:
    return _view(signed_in, **params)["top_sites"]


def test_top_sites_say_how_often_and_whose_the_busiest_first(signed_in, ava):
    ben = make_user("ben", "Ben")
    tv = make_device(label="TV")
    make_access_log_row("school.example", user_id=ava, allowed=1, reason="user_domain")
    for _ in range(2):
        make_access_log_row("school.example", user_id=ben, username="ben", allowed=1, reason="user_domain")
    make_access_log_row("video.example", username="TV", device_id=tv, allowed=1, reason="user_domain")

    assert _top(signed_in) == [
        {"domain": "school.example", "times": 3, "blocked": 0, "may_open": True, "who": ["Ben", "Ava"], "allow": None},
        {"domain": "video.example", "times": 1, "blocked": 0, "may_open": True, "who": ["TV"], "allow": None},
    ]


def test_a_site_one_child_never_got_into_can_be_allowed_from_there(signed_in, ava):
    make_access_log_row("games.example", user_id=ava)
    newest = make_access_log_row("games.example", user_id=ava)

    (site,) = _top(signed_in)

    assert (site["blocked"], site["may_open"], site["allow"]["id"], site["allow"]["approvable"]) == (
        2, False, newest, True)


def _tried(domain, *, reason="dns_category_deny", opened_as=None, **of):
    """A site blocked for someone, and an ordinary lookup of theirs that was let through at another time."""
    make_access_log_row(domain, reason=reason, ts=_ago(60), **of)
    make_access_log_row(opened_as or domain, allowed=1, reason="dns_tier_allowed", ts=_ago(30), **of)


@pytest.mark.parametrize("filters", [{}, {"status": "blocked"}])
@pytest.mark.parametrize("who", ["child", "device", "address"])
def test_a_site_that_opened_in_rows_the_filters_hide_is_neither_all_blocked_nor_offered(signed_in, ava, who, filters):
    """A site blocked only at school looked like one that never opens (internal #803)."""
    _tried("social.example", **{
        "child": {"user_id": ava},
        "device": {"username": "TV", "device_id": make_device(label="TV")},
        "address": {"username": "-", "ip_address": "192.168.1.200"},
    }[who])

    (site,) = _top(signed_in, **filters)

    assert (site["times"], site["blocked"], site["may_open"], site["allow"]) == (1, 1, True, None)


def test_a_lookup_logged_under_its_site_counts_for_the_name_that_was_blocked(signed_in, ava):
    _tried("www.social.example", opened_as="social.example", user_id=ava)
    assert _top(signed_in)[0]["may_open"] is True


@pytest.mark.parametrize("reason", ["domain_not_assigned", "path_not_allowed"])
def test_a_lookup_says_nothing_about_a_site_the_proxy_refused(signed_in, ava, reason):
    """The name resolved, and then the page was refused."""
    _tried("tv.example", reason=reason, user_id=ava)
    assert _top(signed_in)[0]["may_open"] is False


@pytest.mark.parametrize("other", [
    {"username": "ben"},
    {"username": "-", "ip_address": "192.168.1.200"},
    {"user_id": 1, "ts": _ago(3 * 24 * 60)},
])
def test_only_the_same_person_in_the_same_period_makes_a_blocked_site_one_that_may_open(signed_in, ava, other):
    assert ava == 1
    make_access_log_row("games.example", user_id=ava, reason="dns_category_deny")
    make_access_log_row("games.example", allowed=1, reason="dns_tier_allowed", **other)

    (site,) = _top(signed_in)

    assert (site["who"], site["may_open"]) == (["Ava"], False)
    assert site["allow"] is not None


def test_a_device_is_told_from_another_of_the_same_name(signed_in):
    tv, other = make_device("aa:bb:cc:dd:ee:01", label="TV"), make_device("aa:bb:cc:dd:ee:02", label="TV")
    make_access_log_row("games.example", username="TV", device_id=tv, reason="dns_category_deny")
    make_access_log_row("games.example", username="TV", device_id=other, allowed=1, reason="dns_tier_allowed")

    assert _top(signed_in)[0]["may_open"] is False


@pytest.mark.parametrize("row", [
    {"reason": "address_unverified"},
    {"reason": "path_not_allowed", "path": "/one"},
    {"series_id": "GR1", "series_name": "One", "reason": "show_not_approved"},
])
def test_a_show_a_page_or_a_block_that_cant_be_approved_is_not_allowed_as_a_whole_site(signed_in, ava, row):
    make_access_log_row("tv.example", user_id=ava, **row)
    assert _top(signed_in)[0]["allow"] is None


def test_a_site_two_children_were_kept_off_is_answered_on_its_rows(signed_in, ava):
    make_access_log_row("games.example", user_id=ava)
    make_access_log_row("games.example", user_id=make_user("ben", "Ben"), username="ben")
    assert _top(signed_in)[0]["allow"] is None


def test_a_deleted_childs_rows_still_show(signed_in):
    make_access_log_row("games.example", username="chloe", ip_address="192.168.1.200")
    make_access_log_row("other.example", username="chloe")
    assert [(site["domain"], site["who"]) for site in _top(signed_in)] == [
        ("games.example", ["192.168.1.200"]), ("other.example", ["chloe"])]
