"""Each approved channel's past broadcasts, step 1 of internal #332: the daily
read of Get Videos into tw_broadcasts, what is kept when a broadcast
drops off the page, gone broadcasts and their approvals, and the read
in the poll's round. Twitch is faked by fake_twitch.py."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import db
import integration_switch as switch
import stored_secrets
from fake_twitch import CLIENT_ID, SECRET, FakeTwitch
from og_integrations.twitch import broadcasts, config, helix, migrate
from og_integrations.twitch.broadcasts import duration_seconds
from og_integrations.twitch.live import LivePoll, iso

TWITCH = "twitch"
NOW = datetime(2026, 11, 2, 18, 0, 0, tzinfo=timezone.utc)
CHANNEL = "1001"
OTHER = "1002"


@pytest.fixture
def twitch(conn, monkeypatch):
    fake = FakeTwitch()
    monkeypatch.setattr(helix._OPENER, "open", fake.open)
    return fake


def _channel(conn, channel_id, user_id):
    conn.execute("INSERT INTO tw_channels (channel_id, login, display_name, approved_at, refreshed_at) "
                 "VALUES (?, ?, ?, ?, ?)",
                 (channel_id, f"streamer{channel_id}", f"Streamer {channel_id}", iso(NOW), iso(NOW)))
    conn.execute("INSERT INTO tw_channel_users (channel_id, user_id) VALUES (?, ?)", (channel_id, user_id))


@pytest.fixture
def kid(conn):
    """Twitch set up and switched on for one kid with one approved
    channel, and the labels and names read today."""
    kid = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                       "VALUES ('kid', 'Kid', 'x', ?)", (db.now_iso(),)).lastrowid
    db.set_setting(conn, config.CLIENT_ID_SETTING, CLIENT_ID)
    stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, SECRET)
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
        switch.set_person(conn, TWITCH, kid, True)
    _channel(conn, CHANNEL, kid)
    conn.execute("INSERT INTO tw_labels (label_id, name, read_at) VALUES ('MatureGame', 'Mature-rated game', ?)",
                 (iso(NOW),))
    return kid


def _video(video_id, *, channel_id=CHANNEL, days_ago=1, kind="archive", stream_id=None, **extra):
    return {"id": video_id, "stream_id": stream_id or f"s{video_id}", "user_id": channel_id,
            "user_login": f"streamer{channel_id}", "user_name": f"Streamer {channel_id}", "title": f"Stream {video_id}",
            "description": "", "created_at": iso(NOW - timedelta(days=days_ago)),
            "published_at": iso(NOW - timedelta(days=days_ago)), "url": f"https://www.twitch.tv/videos/{video_id}",
            "thumbnail_url": f"https://static-cdn.jtvnw.net/cf_vods/x/{video_id}/thumb-%{{width}}x%{{height}}.jpg",
            "viewable": "public", "view_count": 10, "language": "en", "type": kind, "duration": "1h2m3s",
            "muted_segments": None, **extra}


def _serve(twitch, page, *, more=False, by_id=None):
    """Get Videos: the channel's page for a user_id query (with a cursor
    when `more`), else the videos asked for by id, from `by_id`."""
    by_id = {v["id"]: v for v in (by_id if by_id is not None else page)}

    def answer(q):
        if "user_id" in q:
            return {"data": [v for v in page if v["user_id"] == q["user_id"][0]],
                    "pagination": {"cursor": "next"} if more else {}}
        return {"data": [by_id[i] for i in q["id"] if i in by_id], "pagination": {}}
    twitch.route("videos", answer)


def _list(conn, now=NOW):
    return LivePoll(conn, now=lambda: now).broadcasts


def _rows(conn):
    return {r["video_id"]: dict(r) for r in conn.execute("SELECT * FROM tw_broadcasts ORDER BY video_id")}


def _approve(conn, video_id, channel_id=CHANNEL, at=NOW):
    conn.execute("INSERT INTO tw_broadcast_approvals (video_id, channel_id, approved_at, approved_by) "
                 "VALUES (?, ?, ?, 'parent')", (video_id, channel_id, iso(at)))


def _approvals(conn):
    return {r["video_id"]: r["missing_since"] for r in conn.execute("SELECT * FROM tw_broadcast_approvals")}


# ---- reading the page ----

def test_the_newest_page_of_past_broadcasts_is_read_and_stored(conn, twitch, kid):
    _serve(twitch, [_video("201"), _video("202", days_ago=3)])
    assert _list(conn).refresh() == 2
    assert twitch.calls("videos") == [{"user_id": [CHANNEL], "type": ["archive"], "first": ["100"]}]
    row = _rows(conn)["201"]
    assert (row["channel_id"], row["stream_id"], row["title"], row["duration_s"], row["type"]) == (
        CHANNEL, "s201", "Stream 201", 3723, "archive")
    assert row["created_at"] == iso(NOW - timedelta(days=1)) and row["first_seen"] == iso(NOW)
    assert row["thumbnail_url"].startswith("https://static-cdn.jtvnw.net/")
    assert row["gone_since"] is None
    calls = conn.execute("SELECT method, purpose FROM tw_api_calls WHERE method = 'videos'").fetchall()
    assert [tuple(r) for r in calls] == [("videos", "refresh")]


def test_only_this_channels_well_formed_past_broadcasts_are_kept(conn, twitch, kid):
    _serve(twitch, [
        _video("201"),
        _video("202", kind="highlight"),
        _video("203", kind="upload"),
        _video("204", channel_id=OTHER),
        _video("v205"),
        _video("206", created_at="yesterday"),
        _video("207", title="   ", thumbnail_url="http://example.com/x.jpg", duration="soon"),
    ])
    _list(conn).refresh()
    rows = _rows(conn)
    assert set(rows) == {"201", "207"}
    assert (rows["207"]["title"], rows["207"]["thumbnail_url"], rows["207"]["duration_s"]) == ("(no title)", None, None)


def test_the_description_is_stored_trimmed_and_cut(conn, twitch, kid):
    _serve(twitch, [_video("201", description="  Speedrun of world 1  "), _video("202", description="x" * 1500),
                    _video("203", description="   ")])
    _list(conn).refresh()
    rows = _rows(conn)
    assert rows["201"]["description"] == "Speedrun of world 1"
    assert len(rows["202"]["description"]) == 1000
    assert rows["203"]["description"] is None


def test_what_a_stream_played_comes_first_in_the_order_played(conn, kid):
    from og_integrations.twitch.broadcasts import seen_in_streams
    for category_id, name, at in (("2", "Chess", 2), ("1", "Minecraft", 1)):
        conn.execute("INSERT INTO tw_stream_categories (stream_id, channel_id, category_id, category_name, "
                     "first_seen_at, last_seen_at) VALUES ('s9', ?, ?, ?, ?, ?)",
                     (CHANNEL, category_id, name, iso(NOW + timedelta(minutes=at)), iso(NOW + timedelta(minutes=at))))
    conn.execute("INSERT INTO tw_watch_events (ts, channel_id, event, stream_id, category_id, category_name) "
                 "VALUES (?, ?, 'play', 's9', '3', 'Art')", (iso(NOW), CHANNEL))
    assert list(seen_in_streams(conn, ["s9"])["s9"]["categories"].items()) == [
        ("1", "Minecraft"), ("2", "Chess"), ("3", "Art")]


def test_a_broadcast_whose_stream_is_still_live_waits_until_it_ends(conn, twitch, kid):
    conn.execute("INSERT INTO tw_live (channel_id, live, stream_id, checked_at) VALUES (?, 1, 's201', ?)",
                 (CHANNEL, iso(NOW)))
    _serve(twitch, [_video("201", days_ago=0), _video("202")])
    _list(conn).refresh()
    assert set(_rows(conn)) == {"202"}
    conn.execute("UPDATE tw_live SET live = 0, stream_id = NULL")
    _list(conn).refresh([CHANNEL])
    assert set(_rows(conn)) == {"201", "202"}


def test_each_channel_is_read_once_a_day(conn, twitch, kid):
    _serve(twitch, [_video("201")])
    assert _list(conn).due() == [CHANNEL]
    _list(conn).refresh()
    assert _list(conn).due() == []
    assert _list(conn, NOW + timedelta(hours=23)).due() == []
    assert _list(conn, NOW + timedelta(days=1)).due() == [CHANNEL]


def test_a_refresh_keeps_first_seen_and_the_wont_play_mark_and_takes_twitchs_new_title(conn, twitch, kid):
    _serve(twitch, [_video("201")])
    _list(conn).refresh()
    conn.execute("INSERT INTO tw_broadcast_wont_play (video_id, user_id, reported_at) VALUES ('201', ?, ?)",
                 (kid, iso(NOW)))
    _serve(twitch, [_video("201", title="Renamed")])
    _list(conn, NOW + timedelta(days=1)).refresh()
    row = _rows(conn)["201"]
    assert (row["title"], row["first_seen"]) == ("Renamed", iso(NOW))
    assert [mark["video_id"] for mark in conn.execute("SELECT video_id FROM tw_broadcast_wont_play")] == ["201"]


def test_a_mark_shared_by_every_child_goes_when_marks_become_theirs_gh823(conn, twitch, kid):
    _serve(twitch, [_video("201")])
    _list(conn).refresh()
    conn.execute("ALTER TABLE tw_broadcasts ADD COLUMN wont_play_at TEXT")
    conn.execute("UPDATE tw_broadcasts SET wont_play_at = ?", (iso(NOW),))
    for _ in range(2):
        migrate.MIGRATIONS[-1].apply(conn)
    assert "wont_play_at" not in _rows(conn)["201"].keys()
    assert _rows(conn)["201"]["title"] is not None


def test_a_failed_read_keeps_the_list_reads_the_other_channels_and_then_raises(conn, twitch, kid):
    _channel(conn, OTHER, kid)
    _serve(twitch, [_video("201")])
    _list(conn).refresh()
    conn.execute("DELETE FROM tw_broadcast_reads")

    def answer(q):
        if q.get("user_id") == [CHANNEL]:
            return (503, {"message": "Service Unavailable"}, None)
        return {"data": [_video("301", channel_id=OTHER)], "pagination": {}}
    twitch.route("videos", answer)
    with pytest.raises(helix.HelixError):
        _list(conn).refresh()
    assert set(_rows(conn)) == {"201", "301"}
    assert _list(conn).due() == [CHANNEL]


# ---- broadcasts that leave the page ----

def test_one_missing_from_a_whole_list_is_gone_and_its_approval_marked(conn, twitch, kid):
    _serve(twitch, [_video("201"), _video("202", days_ago=2)])
    _list(conn).refresh()
    _approve(conn, "202")
    _serve(twitch, [_video("201")])
    _list(conn, NOW + timedelta(days=1)).refresh()
    gone_at = iso(NOW + timedelta(days=1))
    assert _rows(conn)["202"]["gone_since"] == gone_at and _rows(conn)["201"]["gone_since"] is None
    assert _approvals(conn) == {"202": gone_at}


def test_one_listed_again_is_back_with_its_approval(conn, twitch, kid):
    _serve(twitch, [_video("201")])
    _list(conn).refresh()
    _approve(conn, "201")
    _serve(twitch, [])
    _list(conn, NOW + timedelta(days=1)).refresh()
    _serve(twitch, [_video("201")])
    _list(conn, NOW + timedelta(days=2)).refresh()
    assert _rows(conn)["201"]["gone_since"] is None
    assert _approvals(conn) == {"201": None}


def test_a_newer_one_missing_from_a_full_page_is_gone(conn, twitch, kid):
    _serve(twitch, [_video("201", days_ago=1), _video("202", days_ago=3), _video("203", days_ago=5)])
    _list(conn).refresh()
    # A full page now: 202 is newer than its oldest, so it would be on it.
    _serve(twitch, [_video("201", days_ago=1), _video("203", days_ago=5)], more=True)
    _list(conn, NOW + timedelta(days=1)).refresh()
    assert _rows(conn)["202"]["gone_since"] is not None
    assert twitch.calls("videos")[-1] == {"user_id": [CHANNEL], "type": ["archive"], "first": ["100"]}


def test_one_pushed_off_the_page_is_dropped_unless_approved(conn, twitch, kid):
    _serve(twitch, [_video("201", days_ago=10), _video("202", days_ago=11)])
    _list(conn).refresh()
    _approve(conn, "202")
    newer = [_video(str(300 + n), days_ago=n / 10) for n in range(3)]
    _serve(twitch, newer, more=True, by_id=newer + [_video("202", days_ago=11)])
    _list(conn, NOW + timedelta(days=1)).refresh()
    rows = _rows(conn)
    assert "201" not in rows  # no longer offered
    assert rows["202"]["gone_since"] is None  # approved, and Twitch still has it
    assert twitch.calls("videos")[-1] == {"id": ["202"]}


def test_an_approved_one_pushed_off_that_twitch_no_longer_has_is_gone(conn, twitch, kid):
    _serve(twitch, [_video("202", days_ago=11)])
    _list(conn).refresh()
    _approve(conn, "202")
    newer = [_video("301", days_ago=1)]
    _serve(twitch, newer, more=True, by_id=newer)
    _list(conn, NOW + timedelta(days=1)).refresh()
    assert _rows(conn)["202"]["gone_since"] == iso(NOW + timedelta(days=1))
    assert _approvals(conn) == {"202": iso(NOW + timedelta(days=1))}


def test_an_approved_one_a_bad_read_marked_gone_is_looked_up_again(conn, twitch, kid):
    _serve(twitch, [_video("202", days_ago=11)])
    _list(conn).refresh()
    _approve(conn, "202")
    _serve(twitch, [])  # a read that went wrong: nothing listed
    _list(conn, NOW + timedelta(days=1)).refresh()
    assert _rows(conn)["202"]["gone_since"] is not None
    # Next day it is older than the whole page, but Twitch still has it.
    newer = [_video("301", days_ago=1)]
    _serve(twitch, newer, more=True, by_id=newer + [_video("202", days_ago=11)])
    _list(conn, NOW + timedelta(days=2)).refresh()
    assert _rows(conn)["202"]["gone_since"] is None
    assert _approvals(conn) == {"202": None}
    assert twitch.calls("videos")[-1] == {"id": ["202"]}


def test_a_stored_broadcast_of_the_stream_live_again_is_left_alone(conn, twitch, kid):
    _serve(twitch, [_video("201", days_ago=0), _video("202")])
    _list(conn).refresh()
    _approve(conn, "201")
    # The same stream is live again (a short drop): Twitch lists its
    # broadcast, which waits, and must not be marked gone.
    conn.execute("INSERT INTO tw_live (channel_id, live, stream_id, checked_at) VALUES (?, 1, 's201', ?)",
                 (CHANNEL, iso(NOW)))
    _list(conn, NOW + timedelta(days=1)).refresh()
    assert _rows(conn)["201"]["gone_since"] is None
    assert _approvals(conn) == {"201": None}


def test_a_restored_approval_is_looked_up_and_its_broadcast_stored(conn, twitch, kid):
    _approve(conn, "150", at=NOW - timedelta(days=40))
    _approve(conn, "151", at=NOW - timedelta(days=40))
    newer = [_video("301")]
    _serve(twitch, newer, more=True, by_id=newer + [_video("150", days_ago=40)])
    _list(conn).refresh()
    assert set(_rows(conn)) == {"150", "301"}
    assert _approvals(conn) == {"150": None, "151": iso(NOW)}
    # Not pruned by its age: only a week after Twitch stopped answering.
    assert _list(conn, NOW + timedelta(days=6)).prune() == 0
    assert _list(conn, NOW + timedelta(days=8)).prune() == 1
    assert _approvals(conn) == {"150": None}


def test_a_hundred_ids_per_look_up(conn, twitch, kid):
    for n in range(150):
        _approve(conn, str(1000 + n))
    _serve(twitch, [_video("301")], more=True, by_id=[])
    _list(conn).refresh()
    assert [len(q["id"]) for q in twitch.calls("videos") if "id" in q] == [100, 50]


# ---- pruning ----

def test_gone_broadcasts_and_their_approvals_go_a_week_later(conn, twitch, kid):
    _serve(twitch, [_video("201"), _video("202", days_ago=2)])
    _list(conn).refresh()
    _approve(conn, "202")
    _serve(twitch, [_video("201")])
    _list(conn).refresh([CHANNEL])
    assert _list(conn, NOW + timedelta(days=broadcasts.GONE_DAYS) - timedelta(minutes=1)).prune() == 0
    later = NOW + timedelta(days=broadcasts.GONE_DAYS, minutes=1)
    assert LivePoll(conn, now=lambda: later).prune() >= 2
    assert set(_rows(conn)) == {"201"} and _approvals(conn) == {}


def test_removing_a_channel_removes_its_broadcasts_and_approvals(conn, twitch, kid):
    _serve(twitch, [_video("201")])
    _list(conn).refresh()
    _approve(conn, "201")
    conn.execute("DELETE FROM tw_channels WHERE channel_id = ?", (CHANNEL,))
    assert _rows(conn) == {} and _approvals(conn) == {}
    assert conn.execute("SELECT COUNT(*) FROM tw_broadcast_reads").fetchone()[0] == 0


def test_only_past_broadcasts_can_be_stored(conn, kid):
    with pytest.raises(Exception, match="CHECK"):
        conn.execute("INSERT INTO tw_broadcasts (video_id, channel_id, title, created_at, type, first_seen) "
                     "VALUES ('1', ?, 't', ?, 'highlight', ?)", (CHANNEL, iso(NOW), iso(NOW)))


# ---- in the poll's round ----

def test_the_round_reads_past_broadcasts_after_the_poll(conn, twitch, kid):
    order = []
    twitch.route("streams", lambda q: order.append("streams") or {"data": [], "pagination": {}})
    twitch.route("channels", lambda q: order.append("channels") or {"data": [{"broadcaster_id": CHANNEL}]})
    twitch.route("videos", lambda q: order.append("videos") or {"data": [_video("201")], "pagination": {}})
    LivePoll(conn, now=lambda: NOW).run_round()
    assert order == ["streams", "channels", "videos"]
    assert set(_rows(conn)) == {"201"}
    order.clear()
    LivePoll(conn, now=lambda: NOW + timedelta(minutes=5)).run_round()
    assert order == ["streams", "channels"]  # read today


def test_nothing_is_read_while_twitch_is_off(conn, twitch, kid):
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, False)
    assert LivePoll(conn, now=lambda: NOW).run_round() is None
    assert twitch.seen == []


# ---- durations ----

@pytest.mark.parametrize(("text", "seconds"), [
    ("3h8m33s", 11313), ("19m56s", 1196), ("45s", 45), ("2h", 7200), ("1h0m0s", 3600),
    ("", None), ("soon", None), (None, None), (90, None), ("1d2h", None),
])
def test_durations(text, seconds):
    assert duration_seconds(text) == seconds
