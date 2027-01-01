"""dashboard/services/curated_requests.py: kids' requests over a request
table that is not YouTube's, so another curated integration gets
asking, cancelling, clearing, the cap, a parent's answer and "declined
before" by describing its own table."""
from __future__ import annotations

import pytest

import db
from services import curated_requests as requests
from services import watch_viewer
from services.result import ServiceError, not_found

IP = "192.168.1.200"
SPEC = requests.RequestTable(
    table="ex_requests",
    kinds=("show", "episode"),
    copied=("title", "show_id"),
    parent=("show_id", "show"),
    max_pending=2,
    not_found=lambda: not_found("ex.request.not_found", "Gone."),
    already_decided=lambda: ServiceError("ex.request.already_decided", "Answered.", status=409),
)
TARGETS = {("show", "s1"): {"title": "Show One", "show_id": "s1"},
           ("episode", "e1"): {"title": "Episode One", "show_id": "s1"},
           ("episode", "e2"): {"title": "Episode Two", "show_id": "s1"},
           ("episode", "e3"): {"title": "Episode Three", "show_id": "s1"}}


@pytest.fixture
def table(conn):
    conn.executescript("""
        CREATE TABLE ex_requests (
            id INTEGER PRIMARY KEY, user_id INTEGER, device_id INTEGER, kind TEXT NOT NULL,
            target_id TEXT NOT NULL, title TEXT NOT NULL, show_id TEXT,
            status TEXT NOT NULL DEFAULT 'pending', parent_note TEXT, created_at TEXT NOT NULL,
            decided_at TEXT, kid_dismissed INTEGER NOT NULL DEFAULT 0,
            declined_by_block INTEGER NOT NULL DEFAULT 0);
    """)
    return conn


def _viewer(conn, name="Ava", mac="aa:bb:cc:dd:60:01", ip=IP, person=True):
    uid = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name.lower(), name, db.now_iso()),
    ).lastrowid if person else None
    did = conn.execute(
        "INSERT INTO devices (mac_address, user_id, label, bump_enabled, is_authenticated, created_at) "
        "VALUES (?, ?, 'Tablet', 1, 1, ?)", (mac, uid, db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
        "active) VALUES (?, ?, ?, ?, ?, 'active_scan', 1)", (did, mac, ip, db.now_iso(), db.now_iso()),
    )
    return watch_viewer.resolve_viewer(conn, ip)


def _ask(conn, viewer, kind, target_id, refuse=lambda *a: None):
    return requests.create(conn, SPEC, viewer, kind, target_id,
                           lookup=lambda c, k, t: TARGETS.get((k, t)), refuse=refuse)


def _code(call):
    with pytest.raises(ServiceError) as caught:
        call()
    return caught.value.code


def test_a_request_copies_the_targets_own_columns(table):
    ava = _viewer(table)
    assert _ask(table, ava, "episode", "e1").code == "watch.request.sent"
    row = requests.own_list(table, SPEC, ava)[0]
    assert (row["title"], row["show_id"], row["user_id"], row["device_id"]) == (
        "Episode One", "s1", ava.user["id"], None)
    assert requests.pending(table, SPEC, ava) == {("episode", "e1")}


def test_a_device_without_a_person_asks_as_the_device(table):
    tablet = _viewer(table, person=False)
    _ask(table, tablet, "show", "s1")
    assert requests.own_list(table, SPEC, tablet)[0]["device_id"] == tablet.device["id"]


def test_refusals_in_order(table):
    ava = _viewer(table)
    assert _code(lambda: _ask(table, ava, "movie", "s1")) == "watch.request.bad_kind"
    assert _code(lambda: _ask(table, ava, "show", "nope")) == "watch.request.unknown"

    def blocked(*_):
        raise ServiceError("ex.blocked", "Blocked.", status=403)
    assert _code(lambda: _ask(table, ava, "show", "s1", refuse=blocked)) == "ex.blocked"
    assert requests.own_list(table, SPEC, ava) == []


def test_one_open_request_per_target_and_the_cap(table):
    ava = _viewer(table)
    _ask(table, ava, "episode", "e1")
    assert _ask(table, ava, "episode", "e1").code == "watch.request.already_pending"
    _ask(table, ava, "episode", "e2")
    assert _code(lambda: _ask(table, ava, "episode", "e3")) == "watch.request.limit_reached"
    assert len(requests.own_list(table, SPEC, ava)) == 2


def test_a_kid_only_touches_their_own_requests(table):
    ava = _viewer(table)
    ben = _viewer(table, "Ben", "aa:bb:cc:dd:60:02", "192.168.1.201")
    _ask(table, ava, "show", "s1")
    request_id = requests.own_list(table, SPEC, ava)[0]["id"]
    assert requests.own_list(table, SPEC, ben) == []
    assert _code(lambda: requests.cancel(table, SPEC, ben, request_id)) == "watch.request.not_found"
    assert _code(lambda: requests.dismiss(table, SPEC, ava, request_id)) == "watch.request.still_waiting"
    assert requests.cancel(table, SPEC, ava, request_id).code == "watch.request.cancelled"
    assert requests.pending_count(table, SPEC) == 0


def test_a_parents_answer_and_the_kid_clearing_it(table):
    ava = _viewer(table)
    _ask(table, ava, "show", "s1")
    _ask(table, ava, "episode", "e1")
    first, second = sorted(r["id"] for r in requests.own_list(table, SPEC, ava))

    assert requests.open_request(table, SPEC, first)["title"] == "Show One"
    requests.answer(table, SPEC, first, "approved", "Enjoy")
    assert _code(lambda: requests.open_request(table, SPEC, first)) == "ex.request.already_decided"
    assert _code(lambda: requests.open_request(table, SPEC, 999)) == "ex.request.not_found"
    assert _code(lambda: requests.cancel(table, SPEC, ava, first)) == "watch.request.already_answered"

    rows = requests.parent_list(table, SPEC)
    assert [r["id"] for r in rows] == [second, first] and rows[0]["user_name"] == "Ava"
    assert requests.pending_count(table, SPEC) == 1

    assert requests.dismiss_answered(table, SPEC, ava).code == "watch.request.dismissed_all"
    assert [r["id"] for r in requests.own_list(table, SPEC, ava)] == [second]
    assert len(requests.parent_list(table, SPEC)) == 2


def test_declined_before_covers_the_target_and_what_it_belongs_to(table):
    ava = _viewer(table)
    ben = _viewer(table, "Ben", "aa:bb:cc:dd:60:02", "192.168.1.201")
    _ask(table, ben, "show", "s1")
    _ask(table, ava, "episode", "e1")
    show_id, episode_id = (requests.own_list(table, SPEC, v)[0]["id"] for v in (ben, ava))
    requests.answer(table, SPEC, show_id, "declined", "Too old for you")
    requests.answer(table, SPEC, episode_id, "declined")
    _ask(table, ava, "episode", "e1")
    again = next(r for r in requests.own_list(table, SPEC, ava) if r["status"] == "pending")

    previous = requests.DeclineHistory(table, SPEC).for_request(again)
    assert [(p["name"], p["same_requester"], p["count"]) for p in previous["item"]] == [("Ava", True, 1)]
    assert [(p["name"], p["note"]) for p in previous["channel"]] == [("Ben", "Too old for you")]


def test_requester_scope_is_the_person_else_the_device():
    assert requests.requester_scope({"user_id": 4, "device_id": None}).user_ids == {4}
    assert requests.requester_scope({"user_id": None, "device_id": 7}).device_ids == {7}
