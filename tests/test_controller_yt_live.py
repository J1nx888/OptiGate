"""Live streams (internal #171): the sync's third playlist (controller/yt_sync.py)
and the frequent live check (controller/yt_live.py). yt_api's network
functions are monkeypatched."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import db
import yt_api
import yt_policy
import yt_sync
from yt_live import LiveCheck

CH = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
UULF, UUSH, UULV = ("UULF" + CH[2:], "UUSH" + CH[2:], "UULV" + CH[2:])


def _vid(n):
    return f"{n:011d}"


@pytest.fixture
def channel(conn):
    db.set_setting(conn, yt_policy.API_KEY_SETTING, "k")
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    conn.execute("INSERT INTO yt_channels (channel_id, title, everyone, approved_at) VALUES (?, 'C', 1, ?)",
                 (CH, db.now_iso()))
    return conn


def _row(conn):
    return conn.execute("SELECT * FROM yt_channels WHERE channel_id = ?", (CH,)).fetchone()


def _fake_api(monkeypatch, playlists, states):
    """playlists: {playlist_id: [ids]} (one page each). states: {video_id:
    live_state as videos.list reports it}; an id missing from it is gone."""
    calls = []

    def playlist_video_ids(conn, playlist_id, token=None, *, purpose="sync"):
        calls.append(playlist_id)
        return playlists.get(playlist_id, []), None

    def get_videos(conn, ids, *, purpose):
        calls.append(("videos", tuple(ids)))
        return [{"video_id": v, "channel_id": CH, "channel_title": "C", "title": f"T{v}", "thumbnail_url": None,
                 "published_at": None, "duration_seconds": 0, "embeddable": 1, "made_for_kids": None,
                 "is_short": 0, "last_synced_at": db.now_iso(), "live_state": states[v],
                 "live_starts_at": "2026-10-15T18:00:00Z"} for v in ids if v in states]

    monkeypatch.setattr(yt_api, "playlist_video_ids", playlist_video_ids)
    monkeypatch.setattr(yt_api, "get_videos", get_videos)
    return calls


def _states(conn):
    return dict(conn.execute("SELECT video_id, live_state FROM yt_videos ORDER BY video_id").fetchall())


def test_streams_are_read_only_while_the_channels_live_switch_is_on(channel, monkeypatch):
    calls = _fake_api(monkeypatch, {UULV: [_vid(1)]}, {_vid(1): "live"})
    yt_sync.sync_channel(channel, _row(channel))
    assert UULV not in calls and _states(channel) == {}

    channel.execute("UPDATE yt_channels SET include_live = 1")
    assert yt_sync.sync_channel(channel, _row(channel)) == 1
    assert _states(channel) == {_vid(1): "live"}
    assert channel.execute("SELECT is_short FROM yt_videos").fetchone()[0] == 0, "never a Short"
    assert tuple(channel.execute("SELECT streams, done FROM yt_channel_live").fetchone()) == (1, 1)


def test_a_recording_from_the_live_playlist_is_a_stream_and_a_premiere_in_the_uploads_is_not(
    channel, monkeypatch
):
    channel.execute("UPDATE yt_channels SET include_live = 1")
    _fake_api(monkeypatch, {UULV: [_vid(1)], UULF: [_vid(2)]}, {_vid(1): None, _vid(2): "ended"})
    yt_sync.sync_channel(channel, _row(channel))
    assert _states(channel) == {_vid(1): "ended", _vid(2): None}


def test_a_channel_without_streams_is_no_error_and_never_checked_often(channel, monkeypatch):
    channel.execute("UPDATE yt_channels SET include_live = 1")
    _fake_api(monkeypatch, {}, {})
    yt_sync.sync_channel(channel, _row(channel))
    assert tuple(channel.execute("SELECT streams, done FROM yt_channel_live").fetchone()) == (0, 1)

    calls = _fake_api(monkeypatch, {}, {})
    LiveCheck(channel).run()
    assert calls == []


def test_streams_have_their_own_limit_and_do_not_use_up_the_videos(channel, monkeypatch):
    monkeypatch.setitem(yt_policy.INT_SETTINGS, yt_policy.CHANNEL_VIDEO_LIMIT_SETTING, (1, 1, 1))
    channel.execute("UPDATE yt_channels SET include_live = 1")
    _fake_api(monkeypatch, {UULV: [_vid(1)], UULF: [_vid(2)]}, {_vid(1): "ended", _vid(2): None})
    yt_sync.sync_channel(channel, _row(channel))
    assert _states(channel) == {_vid(1): "ended", _vid(2): None}


def _streaming(conn):
    conn.execute("UPDATE yt_channels SET include_live = 1")
    conn.execute("INSERT INTO yt_channel_live (channel_id, done, streams, updated_at) VALUES (?, 1, 1, ?)",
                 (CH, db.now_iso()))


def test_the_live_check_finds_a_new_stream_and_follows_one_to_its_end(channel, monkeypatch):
    _streaming(channel)
    _fake_api(monkeypatch, {UULV: [_vid(1)]}, {_vid(1): "upcoming"})
    assert LiveCheck(channel).run() == {"channels": 1, "new_streams": 1, "refreshed": 1}
    assert _states(channel) == {_vid(1): "upcoming"}

    _fake_api(monkeypatch, {UULV: [_vid(1)]}, {_vid(1): "live"})
    LiveCheck(channel).run()
    assert _states(channel) == {_vid(1): "live"}

    _fake_api(monkeypatch, {UULV: [_vid(1)]}, {_vid(1): None})
    LiveCheck(channel).run()
    assert _states(channel) == {_vid(1): "ended"}


def test_a_cancelled_stream_is_ended_and_no_longer_offered(channel, monkeypatch):
    _streaming(channel)
    _fake_api(monkeypatch, {UULV: [_vid(1)]}, {_vid(1): "upcoming"})
    LiveCheck(channel).run()

    _fake_api(monkeypatch, {UULV: []}, {})
    LiveCheck(channel).run()
    assert tuple(channel.execute("SELECT live_state, embeddable FROM yt_videos").fetchone()) == ("ended", 0)


def _at(minutes_ago):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_a_check_is_due_every_fifteen_minutes_or_after_five_when_the_watch_page_asks(channel):
    check = LiveCheck(channel)
    assert check.due(), "never checked"

    db.set_setting(channel, yt_policy.LIVE_CHECKED_SETTING, _at(6))
    assert not check.due()

    db.set_setting(channel, yt_policy.LIVE_CHECK_REQUESTED_SETTING, _at(1))
    assert check.due()

    db.set_setting(channel, yt_policy.LIVE_CHECKED_SETTING, _at(2))
    db.set_setting(channel, yt_policy.LIVE_CHECK_REQUESTED_SETTING, _at(1))
    assert not check.due(), "the last check is too recent"

    db.set_setting(channel, yt_policy.LIVE_CHECKED_SETTING, _at(16))
    assert check.due()


def test_the_live_check_is_the_first_thing_to_stop_when_quota_runs_short(channel):
    check = LiveCheck(channel)
    assert check.allowed()

    channel.execute(
        "INSERT INTO yt_api_calls (ts, quota_day, method, units, purpose, outcome) VALUES (?, ?, 'videos', ?, "
        "'sync', 'ok')", (db.now_iso(), yt_api.quota_day(), yt_api.daily_limit(channel) * LiveCheck.STOP_AT_PERCENT // 100),
    )
    assert not check.allowed()

    channel.execute("DELETE FROM yt_api_calls")
    db.set_setting(channel, yt_policy.ENABLED_SETTING, "0")
    assert not check.allowed()
