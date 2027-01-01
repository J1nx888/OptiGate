"""Twitch's live poll, step B3 of internal #152: tw_live from Get Streams and
Get Channel Information, stale state read as unknown (design check 5),
the daily name and label refreshes, and tw_stream_flags for the parent's
summary. Twitch is faked by fake_twitch.py."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

import db
import integration_folders
import integration_switch as switch
import stored_secrets
from fake_twitch import CLIENT_ID, SECRET, FakeTwitch
from og_integrations.twitch import config, helix
from og_integrations.twitch.controller import PollLoop
from og_integrations.twitch.live import LivePoll, LiveState, iso

TWITCH = "twitch"
NOW = datetime(2026, 10, 23, 18, 0, 0, tzinfo=timezone.utc)
LIVE = "1001"
OFFLINE = "1002"


@pytest.fixture
def twitch(conn, monkeypatch):
    fake = FakeTwitch()
    monkeypatch.setattr(helix._OPENER, "open", fake.open)
    return fake


def _user(conn, name):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name, name.title(), db.now_iso()),
    ).lastrowid


def _channel(conn, channel_id, *, user_id=None, everyone=0, refreshed_at=None):
    conn.execute("INSERT INTO tw_channels (channel_id, login, display_name, everyone, approved_at, refreshed_at) "
                 "VALUES (?, ?, ?, ?, ?, ?)",
                 (channel_id, f"streamer{channel_id}", f"Streamer {channel_id}", everyone, iso(NOW),
                  refreshed_at or iso(NOW)))
    if user_id is not None:
        conn.execute("INSERT INTO tw_channel_users (channel_id, user_id) VALUES (?, ?)", (channel_id, user_id))


@pytest.fixture
def kid(conn):
    """Twitch set up and switched on for one kid, with two approved
    channels and Twitch's label list read today."""
    kid = _user(conn, "kid")
    db.set_setting(conn, config.CLIENT_ID_SETTING, CLIENT_ID)
    stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, SECRET)
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
        switch.set_person(conn, TWITCH, kid, True)
    _channel(conn, LIVE, user_id=kid)
    _channel(conn, OFFLINE, user_id=kid)
    conn.execute("INSERT INTO tw_labels (label_id, name, read_at) VALUES ('MatureGame', 'Mature-rated game', ?)",
                 (iso(NOW),))
    return kid


def _stream(channel_id, stream_id="s1", game_id="509658", game_name="Just Chatting", labels=()):
    return {"id": stream_id, "user_id": channel_id, "user_login": f"streamer{channel_id}", "type": "live",
            "title": "Today's stream", "game_id": game_id, "game_name": game_name,
            "started_at": "2026-10-23T17:00:00Z", "is_mature": False, **({"content_classification_labels":
                                                                          list(labels)} if labels else {})}


def _info(channel_id, labels=(), game_id="509658", game_name="Just Chatting"):
    return {"broadcaster_id": channel_id, "broadcaster_login": f"streamer{channel_id}", "game_id": game_id,
            "game_name": game_name, "title": "Channel title", "content_classification_labels": list(labels),
            "is_branded_content": False}


def _serve(twitch, streams, infos):
    """Twitch answers with these streams and channel information, each
    filtered to the channels asked for, as Twitch does."""
    twitch.route("streams", lambda q: {"data": [s for s in streams if s["user_id"] in q.get("user_id", [])],
                                       "pagination": {}})
    twitch.route("channels", lambda q: {"data": [i for i in infos if i["broadcaster_id"] in q["broadcaster_id"]]})
    # A round also reads the channels' past broadcasts (test_twitch_broadcasts.py).
    twitch.route("videos", lambda q: {"data": [], "pagination": {}})


def _poll(conn, now=NOW):
    return LivePoll(conn, now=lambda: now)


def _flags(conn):
    return [(r["channel_id"], r["stream_id"], json.loads(r["labels"]), r["category_id"])
            for r in conn.execute("SELECT * FROM tw_stream_flags ORDER BY channel_id, stream_id")]


# ---- the poll and tw_live ----

def test_one_round_asks_twice_and_stores_every_channel(conn, twitch, kid):
    _serve(twitch, [_stream(LIVE)], [_info(LIVE), _info(OFFLINE, game_id="", game_name="")])
    summary = _poll(conn).poll()
    assert (summary.channels, summary.live, summary.failed) == (2, 1, 0)
    assert twitch.calls("streams") == [{"user_id": [LIVE, OFFLINE], "first": ["100"]}]
    assert twitch.calls("channels") == [{"broadcaster_id": [LIVE, OFFLINE]}]

    live = LiveState.read(conn, LIVE, now=NOW)
    assert (live.live, live.stream_id, live.category_id, live.category_name, live.labels) == (
        True, "s1", "509658", "Just Chatting", frozenset())
    offline = LiveState.read(conn, OFFLINE, now=NOW)
    assert (offline.live, offline.stream_id, offline.category_id) == (False, None, None)
    rows = conn.execute("SELECT method, purpose, outcome FROM tw_api_calls WHERE method <> 'oauth2/token'")
    assert [tuple(r) for r in rows] == [("streams", "poll", "ok"), ("channels", "poll", "ok")]


def test_a_hundred_channels_per_call(conn, twitch, kid):
    for n in range(150):
        _channel(conn, str(5000 + n), user_id=kid)
    _serve(twitch, [], [_info(str(5000 + n)) for n in range(150)] + [_info(LIVE), _info(OFFLINE)])
    _poll(conn).poll()
    assert [len(q["user_id"]) for q in twitch.calls("streams")] == [100, 52]
    assert [len(q["broadcaster_id"]) for q in twitch.calls("channels")] == [100, 52]


def test_the_channels_labels_and_the_streams_are_both_kept(conn, twitch, kid):
    _serve(twitch, [_stream(LIVE, labels=["Gambling"])], [_info(LIVE, labels=["MatureGame"]), _info(OFFLINE)])
    _poll(conn).poll()
    assert LiveState.read(conn, LIVE, now=NOW).labels == {"Gambling", "MatureGame"}


def test_no_category_set_is_stored_as_none(conn, twitch, kid):
    _serve(twitch, [_stream(LIVE, game_id="", game_name="")], [_info(LIVE), _info(OFFLINE)])
    _poll(conn).poll()
    assert LiveState.read(conn, LIVE, now=NOW).category_id is None


def test_only_approved_channels_are_asked_about(conn, twitch, kid):
    _serve(twitch, [], [_info(LIVE), _info(OFFLINE)])
    _poll(conn).poll()
    asked = {c for q in twitch.calls("streams") for c in q["user_id"]}
    assert asked == {LIVE, OFFLINE}
    assert {r[0] for r in conn.execute("SELECT channel_id FROM tw_live")} == {LIVE, OFFLINE}


# ---- unknown state fails closed (design check 5) ----

def test_state_older_than_the_setting_is_unknown(conn, twitch, kid):
    _serve(twitch, [_stream(LIVE)], [_info(LIVE), _info(OFFLINE)])
    _poll(conn).poll()
    assert LiveState.read(conn, LIVE, now=NOW + timedelta(seconds=300)) is not None
    assert LiveState.read(conn, LIVE, now=NOW + timedelta(seconds=301)) is None
    db.set_setting(conn, config.STATE_MAX_AGE_SETTING, "600")
    assert LiveState.read(conn, LIVE, now=NOW + timedelta(seconds=500)) is not None


def test_never_polled_or_damaged_state_is_unknown(conn, kid):
    assert LiveState.read(conn, LIVE, now=NOW) is None
    conn.execute("INSERT INTO tw_live (channel_id, live, labels, checked_at) VALUES (?, 1, 'not json', ?)",
                 (LIVE, iso(NOW)))
    assert LiveState.read(conn, LIVE, now=NOW) is None
    conn.execute("UPDATE tw_live SET labels = '[1]' WHERE channel_id = ?", (LIVE,))
    assert LiveState.read(conn, LIVE, now=NOW) is None
    conn.execute("UPDATE tw_live SET labels = '[]', checked_at = 'yesterday' WHERE channel_id = ?", (LIVE,))
    assert LiveState.read(conn, LIVE, now=NOW) is None


def test_a_channel_twitch_did_not_answer_for_keeps_its_old_state_which_goes_stale(conn, twitch, kid):
    _serve(twitch, [_stream(LIVE)], [_info(LIVE), _info(OFFLINE)])
    _poll(conn).poll()
    _serve(twitch, [], [_info(OFFLINE)])
    later = NOW + timedelta(seconds=240)
    summary = _poll(conn, later).poll()
    assert summary.failed == 1
    assert LiveState.read(conn, LIVE, now=later).checked_at == iso(NOW)
    assert LiveState.read(conn, LIVE, now=NOW + timedelta(seconds=301)) is None


def test_a_failed_call_raises_and_writes_nothing(conn, twitch, kid):
    twitch.route("streams", lambda q: (500, {"message": "Internal Server Error"}, None))
    with pytest.raises(helix.HelixError):
        _poll(conn).poll()
    assert conn.execute("SELECT COUNT(*) FROM tw_live").fetchone()[0] == 0


# ---- the summary ----

def test_a_refused_label_is_flagged_once_per_stream(conn, twitch, kid):
    _serve(twitch, [_stream(LIVE)], [_info(LIVE, labels=["MatureGame"]), _info(OFFLINE)])
    assert _poll(conn).poll().flagged == 1
    _serve(twitch, [_stream(LIVE)], [_info(LIVE, labels=["Gambling"]), _info(OFFLINE)])
    _poll(conn, NOW + timedelta(minutes=1)).poll()
    assert _flags(conn) == [(LIVE, "s1", ["Gambling", "MatureGame"], None)]
    row = conn.execute("SELECT first_seen_at, last_seen_at FROM tw_stream_flags").fetchone()
    assert tuple(row) == (iso(NOW), iso(NOW + timedelta(minutes=1)))
    _serve(twitch, [_stream(LIVE, stream_id="s2")], [_info(LIVE, labels=["MatureGame"]), _info(OFFLINE)])
    _poll(conn, NOW + timedelta(hours=5)).poll()
    assert [f[1] for f in _flags(conn)] == ["s1", "s2"]


def test_an_allowed_label_or_a_standing_exception_is_not_flagged(conn, twitch, kid):
    conn.execute("INSERT INTO tw_user_labels (user_id, label_id) VALUES (?, 'MatureGame')", (kid,))
    conn.execute("INSERT INTO tw_label_exceptions (user_id, channel_id, label_id, created_at) "
                 "VALUES (?, ?, 'Gambling', ?)", (kid, LIVE, iso(NOW)))
    _serve(twitch, [_stream(LIVE)], [_info(LIVE, labels=["MatureGame", "Gambling"]), _info(OFFLINE)])
    _poll(conn).poll()
    assert _flags(conn) == []


def test_a_label_refused_for_one_of_two_people_is_flagged(conn, twitch, kid):
    sam = _user(conn, "sam")
    with db.transaction(conn):
        switch.set_person(conn, TWITCH, sam, True)
    conn.execute("UPDATE tw_channels SET everyone = 1 WHERE channel_id = ?", (LIVE,))
    conn.execute("INSERT INTO tw_user_labels (user_id, label_id) VALUES (?, 'MatureGame')", (kid,))
    _serve(twitch, [_stream(LIVE)], [_info(LIVE, labels=["MatureGame"]), _info(OFFLINE)])
    _poll(conn).poll()
    assert _flags(conn) == [(LIVE, "s1", ["MatureGame"], None)]


def test_people_twitch_is_off_for_dont_count(conn, twitch, kid):
    sam = _user(conn, "sam")
    conn.execute("INSERT INTO tw_channel_users (channel_id, user_id) VALUES (?, ?)", (LIVE, sam))
    conn.execute("INSERT INTO tw_user_labels (user_id, label_id) VALUES (?, 'MatureGame')", (kid,))
    _serve(twitch, [_stream(LIVE)], [_info(LIVE, labels=["MatureGame"]), _info(OFFLINE)])
    _poll(conn).poll()
    assert _flags(conn) == []


def test_a_device_without_a_person_does_not_count(conn, twitch, kid):
    """Never switched on, so never refused (decision.py check 1)."""
    conn.execute("INSERT INTO tw_user_labels (user_id, label_id) VALUES (?, 'MatureGame')", (kid,))
    device = conn.execute("INSERT INTO devices (mac_address, label, created_at) VALUES ('aa:bb:cc:dd:ee:01', 'tv', ?)",
                          (db.now_iso(),)).lastrowid
    conn.execute("INSERT INTO tw_channel_devices (channel_id, device_id) VALUES (?, ?)", (LIVE, device))
    _serve(twitch, [_stream(LIVE)], [_info(LIVE, labels=["MatureGame"]), _info(OFFLINE)])
    _poll(conn).poll()
    assert _flags(conn) == []


def test_a_blocked_category_is_flagged_whatever_the_labels(conn, twitch, kid):
    conn.execute("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('category', '509658', "
                 "'Just Chatting', ?)", (iso(NOW),))
    _serve(twitch, [_stream(LIVE)], [_info(LIVE), _info(OFFLINE)])
    _poll(conn).poll()
    assert _flags(conn) == [(LIVE, "s1", [], "509658")]


def test_an_offline_channel_is_never_flagged(conn, twitch, kid):
    _serve(twitch, [], [_info(LIVE, labels=["MatureGame"]), _info(OFFLINE, labels=["MatureGame"])])
    _poll(conn).poll()
    assert _flags(conn) == []


def _played(conn):
    return [(r["stream_id"], r["category_id"], r["category_name"], r["first_seen_at"], r["last_seen_at"])
            for r in conn.execute("SELECT * FROM tw_stream_categories ORDER BY stream_id, first_seen_at")]


def test_each_category_a_live_stream_is_seen_in_is_recorded(conn, twitch, kid):
    _serve(twitch, [_stream(LIVE, game_id="27471", game_name="Minecraft")], [_info(LIVE), _info(OFFLINE)])
    _poll(conn).poll()
    _poll(conn, NOW + timedelta(minutes=1)).poll()
    _serve(twitch, [_stream(LIVE)], [_info(LIVE), _info(OFFLINE)])
    later = NOW + timedelta(minutes=2)
    _poll(conn, later).poll()
    assert _played(conn) == [
        ("s1", "27471", "Minecraft", iso(NOW), iso(NOW + timedelta(minutes=1))),
        ("s1", "509658", "Just Chatting", iso(later), iso(later)),
    ]


def test_an_offline_channel_or_no_category_records_nothing(conn, twitch, kid):
    _serve(twitch, [_stream(LIVE, game_id="", game_name="")], [_info(LIVE), _info(OFFLINE)])
    _poll(conn).poll()
    assert _played(conn) == []


def test_stream_categories_are_kept_sixty_days(conn, kid):
    for stream_id, seen in (("old", NOW - timedelta(days=61)), ("new", NOW - timedelta(days=59))):
        conn.execute("INSERT INTO tw_stream_categories (stream_id, channel_id, category_id, category_name, "
                     "first_seen_at, last_seen_at) VALUES (?, ?, '1', 'Chess', ?, ?)",
                     (stream_id, LIVE, iso(seen), iso(seen)))
    assert _poll(conn).prune() == 1
    assert [p[0] for p in _played(conn)] == ["new"]


def test_flags_older_than_thirty_days_are_pruned(conn, kid):
    for stream_id, seen in (("old", NOW - timedelta(days=31)), ("new", NOW - timedelta(days=29))):
        conn.execute("INSERT INTO tw_stream_flags (channel_id, stream_id, first_seen_at, last_seen_at) "
                     "VALUES (?, ?, ?, ?)", (LIVE, stream_id, iso(seen), iso(seen)))
    assert _poll(conn).prune() == 1
    assert [f[1] for f in _flags(conn)] == ["new"]


def test_logs_and_answered_requests_older_than_thirty_days_are_pruned(conn, kid):
    old, new = iso(NOW - timedelta(days=31)), iso(NOW - timedelta(days=29))
    for ts in (old, new):
        conn.execute("INSERT INTO tw_api_calls (ts, quota_day, method, units, purpose, outcome) "
                     "VALUES (?, '2026-10-24', 'streams', 1, 'poll', 'ok')", (ts,))
        conn.execute("INSERT INTO tw_watch_events (ts, channel_id, event) VALUES (?, ?, 'play')", (ts, LIVE))
        conn.execute("INSERT INTO tw_searches (ts, query) VALUES (?, 'castle')", (ts,))
        conn.execute("INSERT INTO tw_stream_exceptions (user_id, channel_id, stream_id, created_at) "
                     "VALUES (?, ?, ?, ?)", (kid, LIVE, ts, ts))
        conn.execute("INSERT INTO tw_requests (user_id, kind, target_id, title, status, created_at, decided_at) "
                     "VALUES (?, 'channel', ?, 'x', 'declined', ?, ?)", (kid, ts, ts, ts))
    # A request still waiting is kept however old.
    conn.execute("INSERT INTO tw_requests (user_id, kind, target_id, title, created_at) "
                 "VALUES (?, 'channel', 'waiting', 'x', ?)", (kid, old))
    assert _poll(conn).prune() == 5
    for table, column in (("tw_api_calls", "ts"), ("tw_watch_events", "ts"), ("tw_searches", "ts"),
                          ("tw_stream_exceptions", "created_at")):
        assert [r[0] for r in conn.execute(f"SELECT {column} FROM {table}")] == [new], table
    assert sorted(r[0] for r in conn.execute("SELECT target_id FROM tw_requests")) == [new, "waiting"]


# ---- the daily refreshes ----

LABELS_ANSWER = {"data": [
    {"id": "DebatedSocialIssuesAndPolitics", "description": "...", "name": "Politics and Sensitive Social Issues"},
    {"id": "Gambling", "description": "...", "name": "Gambling"},
]}


def test_the_label_list_is_read_daily_and_replaced(conn, twitch, kid):
    conn.execute("UPDATE tw_labels SET read_at = ?", (iso(NOW - timedelta(days=1)),))
    assert _poll(conn).labels_due()
    twitch.route("content_classification_labels", lambda q: LABELS_ANSWER)
    assert _poll(conn).refresh_labels() == 2
    assert twitch.calls("content_classification_labels") == [{"locale": ["en-US"]}]
    names = dict(conn.execute("SELECT label_id, name FROM tw_labels").fetchall())
    assert names == {"DebatedSocialIssuesAndPolitics": "Politics and Sensitive Social Issues", "Gambling": "Gambling"}
    assert not _poll(conn, NOW + timedelta(hours=23)).labels_due()


def test_an_empty_label_list_changes_nothing(conn, twitch, kid):
    twitch.route("content_classification_labels", lambda q: {"data": []})
    with pytest.raises(helix.HelixError):
        _poll(conn).refresh_labels()
    assert conn.execute("SELECT label_id FROM tw_labels").fetchall()[0][0] == "MatureGame"


def test_a_renamed_channel_is_reread_daily_by_its_id(conn, twitch, kid):
    conn.execute("UPDATE tw_channels SET refreshed_at = ?", (iso(NOW - timedelta(days=1)),))
    assert _poll(conn).channels_due() == [LIVE, OFFLINE]
    twitch.route("users", lambda q: {"data": [
        {"id": LIVE, "login": "newname", "display_name": "NewName", "profile_image_url": "https://static-cdn.jtvnw.net/p.png"},
    ]})
    assert _poll(conn).refresh_channels() == 1
    assert twitch.calls("users") == [{"id": [LIVE, OFFLINE]}]
    rows = {r["channel_id"]: tuple(r)[1:] for r in conn.execute(
        "SELECT channel_id, login, display_name, picture_url, refreshed_at FROM tw_channels")}
    assert rows[LIVE] == ("newname", "NewName", "https://static-cdn.jtvnw.net/p.png", iso(NOW))
    # Not returned (a closed channel): kept as it was, asked about tomorrow.
    assert rows[OFFLINE] == (f"streamer{OFFLINE}", f"Streamer {OFFLINE}", None, iso(NOW))
    assert _poll(conn).channels_due() == []


def test_a_newly_approved_channel_is_read_on_the_next_round(conn, kid):
    conn.execute("UPDATE tw_channels SET refreshed_at = NULL WHERE channel_id = ?", (LIVE,))
    assert _poll(conn).channels_due() == [LIVE]


# ---- a round, and the controller's loop ----

def test_nothing_is_asked_while_twitch_is_off_on_for_nobody_or_not_set_up(conn, twitch, kid):
    with db.transaction(conn):
        switch.set_person(conn, TWITCH, kid, False)
    assert _poll(conn).run_round() is None
    with db.transaction(conn):
        switch.set_person(conn, TWITCH, kid, True)
        switch.set_enabled(conn, TWITCH, False)
    assert _poll(conn).run_round() is None
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
    conn.execute("DELETE FROM settings WHERE key = ?", (config.CLIENT_SECRET_SETTING,))
    assert _poll(conn).run_round() is None
    assert twitch.seen == []


def test_a_round_refreshes_what_is_due_then_polls(conn, twitch, kid):
    conn.execute("DELETE FROM tw_labels")
    twitch.route("content_classification_labels", lambda q: LABELS_ANSWER)
    _serve(twitch, [_stream(LIVE)], [_info(LIVE), _info(OFFLINE)])
    summary = _poll(conn).run_round()
    assert summary.live == 1
    assert twitch.calls("users") == []  # names were read today
    assert conn.execute("SELECT COUNT(*) FROM tw_labels").fetchone()[0] == 2


def test_a_failed_refresh_still_polls_and_then_raises(conn, twitch, kid):
    conn.execute("DELETE FROM tw_labels")
    twitch.route("content_classification_labels", lambda q: (503, {"message": "Service Unavailable"}, None))
    _serve(twitch, [_stream(LIVE)], [_info(LIVE), _info(OFFLINE)])
    with pytest.raises(helix.HelixError):
        _poll(conn).run_round()
    assert LiveState.read(conn, LIVE, now=NOW) is not None


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_the_loop_runs_a_round_once_per_poll_interval(conn, twitch, kid):
    _serve(twitch, [_stream(LIVE)], [_info(LIVE), _info(OFFLINE)])
    clock = _Clock()
    loop = PollLoop(conn, clock=clock, now=lambda: NOW)
    loop.tick()
    clock.now += 59
    loop.tick()
    assert len(twitch.calls("streams")) == 1
    clock.now += 1
    loop.tick()
    assert len(twitch.calls("streams")) == 2
    db.set_setting(conn, config.POLL_SECONDS_SETTING, "120")
    clock.now += 60
    loop.tick()
    assert len(twitch.calls("streams")) == 2


def test_the_controller_starts_the_poll():
    tasks = {name: module.TASKS for name, module in integration_folders.FOLDERS.modules("controller")}
    assert [task.source for task in tasks[TWITCH]] == ["tw_poll"]
