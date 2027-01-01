"""controller/yt_sync.py: channel sync, refresh, pruning, quota warnings
and the due logic. yt_api's network functions are monkeypatched."""
from __future__ import annotations

import pytest

import db
import yt_api
import yt_policy
import yt_sync
from periodic import RunNowRequest

CH = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
OLD = "2000-01-01T00:00:00Z"


def _vid(n):
    return f"{n:011d}"


@pytest.fixture
def channel(conn):
    db.set_setting(conn, yt_policy.API_KEY_SETTING, "k")
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    conn.execute("INSERT INTO yt_channels (channel_id, title, everyone, approved_at) VALUES (?, 'C', 1, ?)",
                 (CH, db.now_iso()))
    return conn.execute("SELECT * FROM yt_channels").fetchone()


def _fake_api(monkeypatch, playlists, *, missing=()):
    """playlists: {playlist_id: [pages of ids]}. get_videos returns a row
    for every id not in `missing`."""
    calls = []

    def playlist_video_ids(conn, playlist_id, token=None, *, purpose="sync"):
        calls.append((playlist_id, token))
        pages = playlists.get(playlist_id, [[]])
        index = int(token or 0)
        next_token = str(index + 1) if index + 1 < len(pages) else None
        return pages[index], next_token

    def get_videos(conn, ids, *, purpose):
        return [{"video_id": v, "channel_id": CH, "channel_title": "C", "title": f"T{v}", "thumbnail_url": None,
                 "published_at": None, "duration_seconds": 60, "embeddable": 1, "made_for_kids": None,
                 "is_short": None, "last_synced_at": db.now_iso()} for v in ids if v not in missing]

    monkeypatch.setattr(yt_api, "playlist_video_ids", playlist_video_ids)
    monkeypatch.setattr(yt_api, "get_videos", get_videos)
    return calls


def test_first_sync_stores_regular_videos_and_shorts_with_their_kind(conn, channel, monkeypatch):
    _fake_api(monkeypatch, {"UULF" + CH[2:]: [[_vid(1), _vid(2)]], "UUSH" + CH[2:]: [[_vid(3)]]})
    assert yt_sync.sync_channel(conn, channel) == 3
    kinds = dict(conn.execute("SELECT video_id, is_short FROM yt_videos").fetchall())
    assert kinds == {_vid(1): 0, _vid(2): 0, _vid(3): 1}
    assert conn.execute("SELECT last_synced_at FROM yt_channels").fetchone()[0] is not None


def _cursor(conn, is_short=0):
    row = conn.execute(
        "SELECT page_token, done FROM yt_channel_backfill WHERE channel_id = ? AND is_short = ?", (CH, is_short)
    ).fetchone()
    return None if row is None else (row["page_token"], row["done"])


def _set_cursor(conn, token, done, is_short=0):
    conn.execute(
        "INSERT OR REPLACE INTO yt_channel_backfill (channel_id, is_short, page_token, done, updated_at) "
        "VALUES (?, ?, ?, ?, ?)", (CH, is_short, token, done, db.now_iso()),
    )


def _pages(count, start=1):
    """`count` one-video playlist pages, newest first."""
    return [[_vid(n)] for n in range(start, start + count)]


def test_new_uploads_stop_at_the_first_already_cached_video(conn, channel, monkeypatch):
    conn.execute("INSERT INTO yt_videos (video_id, channel_id, title, last_synced_at) VALUES (?, ?, 't', ?)",
                 (_vid(2), CH, db.now_iso()))
    _set_cursor(conn, None, 1)
    calls = _fake_api(monkeypatch, {"UULF" + CH[2:]: [[_vid(1), _vid(2)], [_vid(9)]]})
    assert yt_sync.sync_channel(conn, channel) == 1
    assert ("UULF" + CH[2:], "1") not in calls, "the second page must not be fetched"
    assert conn.execute("SELECT is_short FROM yt_videos WHERE video_id = ?", (_vid(2),)).fetchone()[0] == 0


def test_older_videos_load_a_few_pages_per_run_until_the_channel_is_complete(conn, channel, monkeypatch):
    total = yt_sync.BACKFILL_PAGES_PER_RUN + 3
    _fake_api(monkeypatch, {"UULF" + CH[2:]: _pages(total)})

    assert yt_sync.sync_channel(conn, channel) == yt_sync.BACKFILL_PAGES_PER_RUN
    assert _cursor(conn) == (str(yt_sync.BACKFILL_PAGES_PER_RUN), 0), "the place is saved for the next run"
    assert _cursor(conn, is_short=1) == (None, 1), "a channel with no Shorts is complete at once"

    assert yt_sync.sync_channel(conn, channel) == 3
    assert _cursor(conn) == (None, 1)
    assert conn.execute("SELECT COUNT(*) FROM yt_videos").fetchone()[0] == total

    calls = _fake_api(monkeypatch, {"UULF" + CH[2:]: _pages(total)})
    assert yt_sync.sync_channel(conn, channel) == 0
    assert calls == [("UULF" + CH[2:], None), ("UUSH" + CH[2:], None)], "only the newest page is checked afterwards"


def test_a_channel_synced_before_the_change_loads_its_older_videos(conn, channel, monkeypatch):
    conn.execute("INSERT INTO yt_videos (video_id, channel_id, title, is_short, last_synced_at) "
                 "VALUES (?, ?, 't', 0, ?)", (_vid(1), CH, db.now_iso()))
    _fake_api(monkeypatch, {"UULF" + CH[2:]: _pages(3)})
    assert yt_sync.sync_channel(conn, channel) == 2
    assert _cursor(conn) == (None, 1)


def test_older_videos_stop_at_the_limit_but_new_uploads_still_arrive(conn, channel, monkeypatch):
    monkeypatch.setitem(yt_policy.INT_SETTINGS, yt_policy.CHANNEL_VIDEO_LIMIT_SETTING, (2, 2, 2))
    monkeypatch.setattr(yt_api, "BATCH", 1)
    _fake_api(monkeypatch, {"UULF" + CH[2:]: _pages(5, start=10)})
    assert yt_sync.sync_channel(conn, channel) == 2
    assert _cursor(conn) == ("2", 0), "not done: raising the limit would carry on"

    _fake_api(monkeypatch, {"UULF" + CH[2:]: _pages(6, start=9)})
    assert yt_sync.sync_channel(conn, channel) == 1, "the new upload, and nothing older"
    assert conn.execute("SELECT COUNT(*) FROM yt_videos").fetchone()[0] == 3


def test_older_videos_wait_once_half_the_days_quota_is_used(conn, channel, monkeypatch):
    monkeypatch.setattr(yt_sync, "_percent_used", lambda conn: yt_sync.BACKFILL_MAX_PERCENT)
    _fake_api(monkeypatch, {"UULF" + CH[2:]: _pages(yt_sync.FIRST_SYNC_PAGES + 2)})

    assert yt_sync.sync_channel(conn, channel) == yt_sync.FIRST_SYNC_PAGES, "a new channel still gets its first pages"
    assert yt_sync.sync_channel(conn, channel) == 0
    assert _cursor(conn) == (str(yt_sync.FIRST_SYNC_PAGES), 0)


def test_a_page_token_youtube_rejects_starts_the_older_videos_again(conn, channel, monkeypatch):
    _set_cursor(conn, "stale", 0)
    _set_cursor(conn, None, 1, is_short=1)

    def playlist_video_ids(conn, playlist_id, token=None, *, purpose="sync"):
        if token == "stale":
            raise yt_api.ApiHttpError(400, "invalidPageToken")
        return [], None

    monkeypatch.setattr(yt_api, "playlist_video_ids", playlist_video_ids)
    monkeypatch.setattr(yt_api, "get_videos", lambda conn, ids, *, purpose: [])
    assert yt_sync.sync_channel(conn, channel) == 0
    assert _cursor(conn) is None


def test_refresh_marks_videos_youtube_no_longer_returns_as_not_embeddable(conn, channel, monkeypatch):
    for n in (1, 2):
        conn.execute("INSERT INTO yt_videos (video_id, channel_id, title, last_synced_at) VALUES (?, ?, 't', ?)",
                     (_vid(n), CH, OLD))
    _fake_api(monkeypatch, {}, missing={_vid(2)})
    assert yt_sync.refresh_stale(conn) == 1
    rows = dict(conn.execute("SELECT video_id, embeddable FROM yt_videos").fetchall())
    assert rows == {_vid(1): 1, _vid(2): 0}


def test_prune_removes_expired_rows_but_never_approved_content(conn, channel):
    conn.execute("INSERT INTO yt_search_items (video_id, title, channel_id, last_seen_at) VALUES ('a', 't', 'c', ?)", (OLD,))
    conn.execute("INSERT INTO yt_search_items (video_id, title, channel_id, last_seen_at) VALUES ('b', 't', 'c', ?)",
                 (db.now_iso(),))
    conn.execute("INSERT INTO yt_videos (video_id, channel_id, title, last_synced_at) VALUES (?, 'UCother', 't', ?)",
                 (_vid(5), OLD))
    conn.execute("INSERT INTO yt_videos (video_id, channel_id, title, last_synced_at) VALUES (?, ?, 't', ?)",
                 (_vid(6), CH, OLD))  # an approved channel's video: kept (and refreshed instead)
    yt_sync.prune(conn)
    assert [r[0] for r in conn.execute("SELECT video_id FROM yt_search_items")] == ["b"]
    assert [r[0] for r in conn.execute("SELECT video_id FROM yt_videos")] == [_vid(6)]


def test_retention_setting_controls_saved_results(conn):
    conn.execute("INSERT INTO yt_search_items (video_id, title, channel_id, last_seen_at) VALUES ('a', 't', 'c', ?)",
                 (db.iso_secs_ago(3 * 86400),))
    db.set_setting(conn, yt_policy.SEARCH_RETENTION_SETTING, "5")
    yt_sync.prune(conn)
    assert conn.execute("SELECT COUNT(*) FROM yt_search_items").fetchone()[0] == 1
    db.set_setting(conn, yt_policy.SEARCH_RETENTION_SETTING, "1")
    yt_sync.prune(conn)
    assert conn.execute("SELECT COUNT(*) FROM yt_search_items").fetchone()[0] == 0


def _spend(conn, units, method="videos"):
    purpose = "search" if method == "search" else "sync"
    conn.execute("INSERT INTO yt_api_calls (ts, quota_day, method, units, purpose, outcome) VALUES (?, ?, ?, ?, ?, 'ok')",
                 (db.now_iso(), yt_api.quota_day(), method, units, purpose))


def test_searches_do_not_slow_the_sync(conn):
    _spend(conn, 100, "search")
    assert yt_sync._interval_seconds(conn) == 3 * 3600


def test_quota_warnings_fire_once_each_per_day(conn):
    _spend(conn, 100, "search")   # the day's search allowance
    yt_sync.check_quota_alerts(conn)
    yt_sync.check_quota_alerts(conn)
    _spend(conn, 9_100)           # the other requests' units, past 90 %
    yt_sync.check_quota_alerts(conn)
    yt_sync.check_quota_alerts(conn)
    messages = [r[0] for r in conn.execute("SELECT message FROM system_events WHERE source = 'yt_quota' ORDER BY id")]
    assert len(messages) == 2
    assert "searches are paused" in messages[0] and "slows to every 6 hours" in messages[1]


def test_interval_slows_down_past_90_percent(conn):
    assert yt_sync._interval_seconds(conn) == 3 * 3600
    _spend(conn, 9_000)
    assert yt_sync._interval_seconds(conn) == 6 * 3600


def test_sync_once_does_nothing_while_the_integration_is_off(conn, channel, monkeypatch):
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "0")
    monkeypatch.setattr(yt_api, "playlist_video_ids", lambda *a, **k: pytest.fail("integration off: no calls"))
    assert yt_sync.sync_once(conn)["channels"] == 0


def test_sync_once_does_nothing_without_a_key(conn, monkeypatch):
    monkeypatch.setattr(yt_api, "playlist_video_ids", lambda *a, **k: pytest.fail("no key: no calls"))
    assert yt_sync.sync_once(conn)["channels"] == 0


def test_a_failing_channel_is_recorded_and_reported_after_the_others_sync(conn, channel, monkeypatch):
    conn.execute("INSERT INTO yt_channels (channel_id, title, everyone, approved_at) VALUES ('UCbad0000000000000000000', 'B', 1, ?)",
                 (db.now_iso(),))
    _fake_api(monkeypatch, {})  # get_videos; playlist_video_ids is replaced below

    def flaky(conn_, playlist_id, token=None, *, purpose="sync"):
        if "bad" in playlist_id:
            raise yt_api.ApiHttpError(500, "backendError")
        return ([_vid(1)], None) if playlist_id.startswith("UULF") else ([], None)

    monkeypatch.setattr(yt_api, "playlist_video_ids", flaky)
    with pytest.raises(RuntimeError):
        yt_sync.sync_once(conn)
    assert conn.execute("SELECT sync_error FROM yt_channels WHERE channel_id LIKE 'UCbad%'").fetchone()[0]
    assert conn.execute("SELECT COUNT(*) FROM yt_videos").fetchone()[0] == 1
    assert db.get_setting(conn, yt_policy.LAST_SYNC_ERROR_SETTING)


def test_run_now_is_consumed_once(conn):
    run_now = RunNowRequest(yt_policy.SYNC_RUN_NOW_SETTING, "")
    db.set_setting(conn, yt_policy.SYNC_RUN_NOW_SETTING, "2026-10-02T20:00:00Z")
    assert run_now.consume(conn) is True
    assert run_now.consume(conn) is False
