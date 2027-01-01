"""Twitch's stream decision, step B4 of internal #152: the eight checks in
order (design "The stream decision"), per-person labels, standing and
one-stream exceptions, and the household block lists."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import pytest

import db
import integration_switch as switch
from og_integrations.twitch import decision
from og_integrations.twitch.decision import StreamPolicy, channel_id_for_login, label_names
from og_integrations.twitch.live import iso

TWITCH = "twitch"
NOW = datetime(2026, 10, 23, 18, 0, 0, tzinfo=timezone.utc)
CHANNEL = "1001"
OTHER = "1002"
GAME = "509658"


def _user(conn, name):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name, name.title(), db.now_iso()),
    ).lastrowid


def _device(conn, mac, *, user_id=None, group_id=None):
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, group_id, bump_enabled, is_authenticated, created_at) "
        "VALUES (?, ?, ?, ?, 1, 1, ?)", (mac, mac, user_id, group_id, db.now_iso())).lastrowid
    return conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()


def _channel(conn, channel_id, *, user_id=None, device_id=None, everyone=0):
    conn.execute("INSERT INTO tw_channels (channel_id, login, display_name, everyone, approved_at) "
                 "VALUES (?, ?, ?, ?, ?)",
                 (channel_id, f"Streamer{channel_id}", f"Streamer {channel_id}", everyone, iso(NOW)))
    if user_id is not None:
        conn.execute("INSERT INTO tw_channel_users (channel_id, user_id) VALUES (?, ?)", (channel_id, user_id))
    if device_id is not None:
        conn.execute("INSERT INTO tw_channel_devices (channel_id, device_id) VALUES (?, ?)", (channel_id, device_id))


def _live(conn, channel_id, *, live=True, stream_id="s1", category=(GAME, "Just Chatting"), labels=(),
          checked=NOW):
    conn.execute(
        "INSERT OR REPLACE INTO tw_live (channel_id, live, stream_id, started_at, title, category_id, "
        "category_name, labels, checked_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (channel_id, int(live), stream_id if live else None, iso(NOW - timedelta(hours=1)) if live else None,
         "Today's stream" if live else None, category[0] if category else None,
         category[1] if category else None, json.dumps(list(labels)), iso(checked)))


def _block(conn, kind, target_id):
    conn.execute("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES (?, ?, ?, ?)",
                 (kind, target_id, f"blocked {target_id}", iso(NOW)))


def _stream_exception(conn, *, user_id=None, device_id=None, stream_id="s1", labels=(), category_id=None,
                      channel_id=CHANNEL):
    conn.execute(
        "INSERT INTO tw_stream_exceptions (user_id, device_id, channel_id, stream_id, labels, category_id, "
        "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, device_id, channel_id, stream_id, json.dumps(list(labels)), category_id, iso(NOW)))


@pytest.fixture
def kid(conn):
    """Twitch on for one kid with one tablet, CHANNEL approved for them
    and live with no labels."""
    kid = _user(conn, "kid")
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
        switch.set_person(conn, TWITCH, kid, True)
    _channel(conn, CHANNEL, user_id=kid)
    _live(conn, CHANNEL)
    return kid


@pytest.fixture
def tablet(conn, kid):
    return _device(conn, "aa:bb:cc:00:00:01", user_id=kid)


def _decide(conn, device, channel_id=CHANNEL, **kwargs):
    return StreamPolicy(conn, now=NOW, **kwargs).decide(device, channel_id)


# ---- check 1: managed ----

def test_an_approved_live_stream_with_nothing_against_it_plays(conn, tablet):
    found = _decide(conn, tablet)
    assert (found.allowed, found.reason, found.state.stream_id) == (True, decision.APPROVED, "s1")
    assert (found.labels, found.category, found.no_category) == ((), None, False)


def test_while_twitch_is_off_or_off_for_the_person_nothing_is_checked(conn, kid, tablet):
    _block(conn, "channel", CHANNEL)
    with db.transaction(conn):
        switch.set_person(conn, TWITCH, kid, False)
    assert (_decide(conn, tablet).allowed, _decide(conn, tablet).reason) == (True, decision.NOT_MANAGED)
    with db.transaction(conn):
        switch.set_person(conn, TWITCH, kid, True)
        switch.set_enabled(conn, TWITCH, False)
    assert _decide(conn, tablet).reason == decision.NOT_MANAGED


def test_a_device_with_no_person_is_not_managed(conn, kid):
    """As for YouTube (internal #150): the DNS rules leave such a device alone
    too, so refusing here would only break it halfway."""
    shared = _device(conn, "aa:bb:cc:00:00:09")
    _channel(conn, OTHER, device_id=shared["id"])
    _live(conn, OTHER, labels=("MatureGame",))
    assert _decide(conn, shared, OTHER).reason == decision.NOT_MANAGED


# ---- check 2: blocked right now ----

def _games_category_for(conn, user_id):
    category_id = conn.execute("INSERT INTO categories (name, is_global, created_at) VALUES ('Games', 0, ?)",
                               (db.now_iso(),)).lastrowid
    conn.execute("INSERT INTO category_domains (category_id, pattern, source, created_at) "
                 "VALUES (?, ?, 'subscription', ?)", (category_id, re.escape("twitch.tv"), db.now_iso()))
    conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (category_id, user_id))


def test_a_category_blocking_twitch_for_the_person_refuses_and_names_itself(conn, kid, tablet):
    _games_category_for(conn, kid)
    found = _decide(conn, tablet)
    assert (found.allowed, found.reason, found.blocked_by) == (False, decision.BLOCKED_NOW, ("category", "Games"))


def test_the_proxy_skips_the_blocked_now_check_which_dns_enforces(conn, kid, tablet):
    _games_category_for(conn, kid)
    assert _decide(conn, tablet, check_blocked_now=False).reason == decision.APPROVED


def test_one_policy_checks_a_device_once_however_many_channels_it_decides(conn, kid, tablet, monkeypatch):
    """internal #463: the Watch page's list decides every approved channel."""
    _channel(conn, OTHER, user_id=kid)
    _live(conn, OTHER)
    checks = []
    real = decision.SitePolicy.first_block
    monkeypatch.setattr(decision.SitePolicy, "first_block",
                        lambda self, *args: checks.append(1) or real(self, *args))
    policy = StreamPolicy(conn, now=NOW)

    found = [policy.decide(tablet, channel).reason for channel in (CHANNEL, OTHER, CHANNEL)]

    assert found == [decision.APPROVED] * 3
    assert checks == [1]


# ---- checks 3 and 4: block list and approval ----

def test_the_channel_block_list_beats_an_approval(conn, tablet):
    _block(conn, "channel", CHANNEL)
    assert (_decide(conn, tablet).allowed, _decide(conn, tablet).reason) == (False, decision.BLOCKED_BY_PARENT)


def test_a_channel_not_approved_for_the_person_is_refused(conn, kid, tablet):
    sibling = _user(conn, "sibling")
    _channel(conn, OTHER, user_id=sibling)
    _live(conn, OTHER)
    assert _decide(conn, tablet, OTHER).reason == decision.NOT_APPROVED
    assert _decide(conn, tablet, "9999").reason == decision.NOT_APPROVED


@pytest.mark.parametrize("scope", ["everyone", "device"])
def test_an_approval_for_everyone_or_for_the_device_counts(conn, tablet, scope):
    _channel(conn, OTHER, everyone=int(scope == "everyone"), device_id=tablet["id"] if scope == "device" else None)
    _live(conn, OTHER)
    assert _decide(conn, tablet, OTHER).reason == decision.APPROVED


# ---- checks 5 and 6: live state ----

def test_never_polled_or_stale_state_is_unknown_and_refused(conn, tablet):
    conn.execute("DELETE FROM tw_live")
    assert _decide(conn, tablet).reason == decision.STATE_UNKNOWN
    _live(conn, CHANNEL, checked=NOW - timedelta(minutes=6))
    found = _decide(conn, tablet)
    assert (found.allowed, found.reason, found.state) == (False, decision.STATE_UNKNOWN, None)
    _live(conn, CHANNEL, checked=NOW - timedelta(minutes=4))
    assert _decide(conn, tablet).allowed


def test_an_offline_channel_is_refused(conn, tablet):
    _live(conn, CHANNEL, live=False)
    found = _decide(conn, tablet)
    assert (found.allowed, found.reason) == (False, decision.NOT_LIVE)


# ---- check 7: the category block list ----

def test_a_blocked_category_refuses_and_names_the_category(conn, tablet):
    _block(conn, "category", GAME)
    found = _decide(conn, tablet)
    assert (found.allowed, found.reason, found.category) == (False, decision.CATEGORY_BLOCKED,
                                                             (GAME, "Just Chatting"))


def test_a_stream_exception_lifts_the_category_it_names_for_that_stream_only(conn, kid, tablet):
    _block(conn, "category", GAME)
    _block(conn, "category", "33214")
    _stream_exception(conn, user_id=kid, category_id=GAME)
    assert _decide(conn, tablet).reason == decision.STREAM_EXCEPTION
    # A new broadcast has a new id.
    _live(conn, CHANNEL, stream_id="s2")
    assert _decide(conn, tablet).reason == decision.CATEGORY_BLOCKED
    # Moving to another blocked category during the stream.
    _live(conn, CHANNEL, category=("33214", "Fortnite"))
    assert _decide(conn, tablet).category == ("33214", "Fortnite")


def test_another_persons_stream_exception_does_not_count(conn, tablet):
    _block(conn, "category", GAME)
    sibling = _user(conn, "sibling")
    _stream_exception(conn, user_id=sibling, category_id=GAME)
    assert _decide(conn, tablet).reason == decision.CATEGORY_BLOCKED


def test_a_stream_with_no_category_passes_the_category_check_and_is_marked(conn, tablet):
    _block(conn, "category", GAME)
    _live(conn, CHANNEL, category=None)
    found = _decide(conn, tablet)
    assert (found.allowed, found.reason, found.no_category) == (True, decision.APPROVED, True)


# ---- check 8: labels ----

def test_every_label_is_refused_until_allowed_and_the_refusal_names_them(conn, kid, tablet):
    _live(conn, CHANNEL, labels=("ViolentGraphic", "MatureGame"), category=None)
    found = _decide(conn, tablet)
    assert (found.allowed, found.reason, found.labels, found.no_category) == (
        False, decision.LABEL_REFUSED, ("MatureGame", "ViolentGraphic"), True)
    conn.execute("INSERT INTO tw_user_labels (user_id, label_id) VALUES (?, 'MatureGame')", (kid,))
    assert _decide(conn, tablet).labels == ("ViolentGraphic",)
    conn.execute("INSERT INTO tw_user_labels (user_id, label_id) VALUES (?, 'ViolentGraphic')", (kid,))
    assert _decide(conn, tablet).reason == decision.APPROVED


def test_a_standing_exception_lifts_its_own_labels_on_its_own_channel_only(conn, kid, tablet):
    _channel(conn, OTHER, user_id=kid)
    for channel_id in (CHANNEL, OTHER):
        _live(conn, channel_id, labels=("MatureGame", "SexualThemes"))
    conn.execute("INSERT INTO tw_label_exceptions (user_id, channel_id, label_id, created_at) "
                 "VALUES (?, ?, 'MatureGame', ?)", (kid, CHANNEL, iso(NOW)))
    assert _decide(conn, tablet).labels == ("SexualThemes",)
    assert _decide(conn, tablet, OTHER).labels == ("MatureGame", "SexualThemes")


def test_a_stream_exception_lifts_exactly_its_labels_and_a_new_label_refuses_again(conn, kid, tablet):
    _live(conn, CHANNEL, labels=("MatureGame",))
    _stream_exception(conn, user_id=kid, labels=("MatureGame",))
    assert (_decide(conn, tablet).allowed, _decide(conn, tablet).reason) == (True, decision.STREAM_EXCEPTION)
    _live(conn, CHANNEL, labels=("MatureGame", "ProfanityVulgarity"))
    found = _decide(conn, tablet)
    assert (found.reason, found.labels) == (decision.LABEL_REFUSED, ("ProfanityVulgarity",))


def test_a_stream_exception_recorded_under_the_device_counts_for_that_device(conn, kid, tablet):
    _live(conn, CHANNEL, labels=("MatureGame",))
    _stream_exception(conn, device_id=tablet["id"], labels=("MatureGame",))
    assert _decide(conn, tablet).reason == decision.STREAM_EXCEPTION
    laptop = _device(conn, "aa:bb:cc:00:00:02", user_id=kid)
    assert _decide(conn, laptop).reason == decision.LABEL_REFUSED


def test_a_damaged_stream_exception_lifts_nothing(conn, kid, tablet):
    _live(conn, CHANNEL, labels=("MatureGame",))
    conn.execute("INSERT INTO tw_stream_exceptions (user_id, channel_id, stream_id, labels, created_at) "
                 "VALUES (?, ?, 's1', 'not json', ?)", (kid, CHANNEL, iso(NOW)))
    assert _decide(conn, tablet).reason == decision.LABEL_REFUSED


# ---- the admin preview ----

def test_the_person_without_a_device_gets_their_own_approvals(conn, kid, tablet):
    _games_category_for(conn, kid)
    policy = StreamPolicy(conn, check_blocked_now=False, now=NOW)
    person_only = {"id": None, "user_id": kid, "group_id": None}
    assert policy.decide(person_only, CHANNEL).reason == decision.APPROVED
    # An approval for one of their devices is that device's, not theirs.
    _channel(conn, OTHER, device_id=tablet["id"])
    _live(conn, OTHER)
    assert policy.decide(person_only, OTHER).reason == decision.NOT_APPROVED


# ---- helpers ----

def test_a_login_name_finds_its_approved_channel_whatever_its_case(conn, kid):
    assert channel_id_for_login(conn, "streamer1001") == CHANNEL
    assert channel_id_for_login(conn, "STREAMER1001") == CHANNEL
    assert channel_id_for_login(conn, "nobody") is None
    assert channel_id_for_login(conn, "streamer1001' OR '1'='1") is None
    assert channel_id_for_login(conn, "") is None
    assert channel_id_for_login(conn, None) is None


def test_label_names_fall_back_to_the_id(conn):
    conn.execute("INSERT INTO tw_labels (label_id, name, read_at) VALUES ('MatureGame', 'Mature-rated game', ?)",
                 (iso(NOW),))
    assert label_names(conn, ["MatureGame", "NewLabel"]) == {"MatureGame": "Mature-rated game",
                                                            "NewLabel": "NewLabel"}


# ---- past broadcasts (internal #332) ----

def _approved_broadcast(conn, video_id="2915015361"):
    conn.execute("INSERT INTO tw_broadcasts (video_id, channel_id, title, created_at, first_seen) "
                 "VALUES (?, ?, 'Race day', ?, ?)", (video_id, CHANNEL, iso(NOW), iso(NOW)))
    conn.execute("INSERT INTO tw_broadcast_approvals (video_id, channel_id, approved_at) VALUES (?, ?, ?)",
                 (video_id, CHANNEL, iso(NOW)))


def test_a_past_broadcast_needs_neither_live_state_nor_allowed_labels(conn, kid, tablet):
    conn.execute("DELETE FROM tw_live")
    _approved_broadcast(conn)
    found = StreamPolicy(conn, now=NOW).decide_broadcast(tablet, "2915015361")
    assert (found.allowed, found.reason, found.channel_id, found.title) == (
        True, decision.BROADCAST_APPROVED, CHANNEL, "Race day")


def test_a_category_blocking_twitch_now_refuses_a_past_broadcast_too(conn, kid, tablet):
    _approved_broadcast(conn)
    _games_category_for(conn, kid)
    found = StreamPolicy(conn, now=NOW).decide_broadcast(tablet, "2915015361")
    assert (found.allowed, found.reason, found.blocked_by) == (False, decision.BLOCKED_NOW, ("category", "Games"))
    found = StreamPolicy(conn, check_blocked_now=False, now=NOW).decide_broadcast(tablet, "2915015361")
    assert found.reason == decision.BROADCAST_APPROVED
