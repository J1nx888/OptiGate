"""common/yt_api.py: the Data API client's quota bookkeeping, key
handling, errors and parsing. Network is faked by patching
yt_api._OPENER.open / _PROBE_OPENER.open (tests/conftest.py blocks both)."""
from __future__ import annotations

import io
import json
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError

import pytest

import db
import yt_api
import yt_policy

KEY = "AIzaSyTESTKEY000000000000000000000000000"
VID = "aqz-KE-bpKQ"
CH = "UC_x5XG1OV2P6uZZ5FSM9Ttw"


class _Response(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _http_error(code, reason):
    body = json.dumps({"error": {"errors": [{"reason": reason}]}}).encode()
    return HTTPError("https://www.googleapis.com/x", code, "err", {}, io.BytesIO(body))


@pytest.fixture
def api(conn, monkeypatch):
    """Fake opener: answers each request from a queue of JSON bodies or
    exceptions, and keeps the requests it saw."""
    db.set_setting(conn, yt_policy.API_KEY_SETTING, KEY)
    seen, answers = [], []

    def fake_open(request, timeout=None):
        seen.append(request)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return _Response(json.dumps(answer).encode())

    monkeypatch.setattr(yt_api._OPENER, "open", fake_open)
    return seen, answers


def _calls(conn):
    return [dict(r) for r in conn.execute("SELECT method, units, purpose, outcome FROM yt_api_calls ORDER BY id")]


def test_quota_day_is_the_pacific_date():
    late_evening_pacific = datetime(2026, 10, 3, 4, 30, tzinfo=timezone.utc)  # 21:30 PDT on Oct 2
    assert yt_api.quota_day(late_evening_pacific) == "2026-10-02"
    assert yt_api.next_reset(late_evening_pacific) == datetime(2026, 10, 3, 7, 0, tzinfo=timezone.utc)


def test_no_key_raises_not_configured_without_any_request(conn):
    with pytest.raises(yt_api.NotConfigured):
        yt_api.call(conn, "videos", {"id": VID}, purpose="resolve")
    assert _calls(conn) == []


def test_the_key_travels_in_a_header_never_in_the_url(conn, api):
    seen, answers = api
    answers.append({"items": []})
    yt_api.call(conn, "videos", {"id": VID}, purpose="resolve")
    assert KEY not in seen[0].full_url
    assert seen[0].get_header("X-goog-api-key") == KEY
    assert _calls(conn) == [{"method": "videos", "units": 1, "purpose": "resolve", "outcome": "ok"}]


@pytest.mark.parametrize("answer, worked", [
    ({"items": []}, True), (_http_error(400, "badRequest"), False), (_http_error(403, "accessNotConfigured"), False),
    (URLError("no route"), False),
    # Google knows a key it answers these to.
    (_http_error(404, "playlistNotFound"), None), (_http_error(403, "quotaExceeded"), None),
], ids=["ok", "bad-key", "api-off", "unreachable", "not-found", "quota"])
def test_what_an_answer_says_about_the_key(conn, api, answer, worked):
    api[1].append(answer)
    try:
        yt_api.call(conn, "videos", {"id": VID}, purpose="resolve")
    except yt_api.YouTubeApiError:
        pass
    last = yt_api.KEY_CHECK.last(conn, KEY)
    assert (None if last is None else last["worked"]) is worked


def test_quota_exceeded_marks_the_day_logs_one_event_and_stops_further_requests(conn, api):
    seen, answers = api
    answers.append(_http_error(403, "quotaExceeded"))
    with pytest.raises(yt_api.QuotaExceeded):
        yt_api.call(conn, "videos", {"id": VID}, purpose="resolve")
    assert yt_api.is_exhausted(conn)
    with pytest.raises(yt_api.QuotaExceeded):
        yt_api.call(conn, "channels", {"id": CH}, purpose="approval")
    assert len(seen) == 1, "no request is sent once the quota is known to be used up"
    assert _calls(conn) == [{"method": "videos", "units": 0, "purpose": "resolve", "outcome": "quota_exceeded"}]
    events = conn.execute("SELECT source, severity FROM system_events WHERE source = 'yt_quota'").fetchall()
    assert [tuple(e) for e in events] == [("yt_quota", "error")]


def test_searches_have_their_own_allowance_separate_from_the_units(conn, api):
    """Google counts search.list on its own daily allowance: a refused
    search stops searches only, and lookups keep working."""
    seen, answers = api
    answers.append(_http_error(403, "quotaExceeded"))
    with pytest.raises(yt_api.QuotaExceeded):
        yt_api.call(conn, "search", {"q": "x"}, purpose="search")
    assert yt_api.is_search_exhausted(conn) and not yt_api.is_exhausted(conn)
    with pytest.raises(yt_api.QuotaExceeded):
        yt_api.call(conn, "search", {"q": "y"}, purpose="search")
    assert len(seen) == 1, "no second search is sent"
    answers.append({"items": []})
    yt_api.call(conn, "videos", {"id": VID}, purpose="resolve")
    assert len(seen) == 2, "lookups still work when only the searches are used up"


def test_the_search_allowance_is_also_enforced_by_optigates_own_count(conn, api):
    seen, answers = api
    db.set_setting(conn, yt_policy.SEARCH_QUOTA_SETTING, "2")
    answers.extend([{"items": []}, {"items": []}])
    yt_api.call(conn, "search", {"q": "a"}, purpose="search")
    assert not yt_api.is_search_exhausted(conn)
    yt_api.call(conn, "search", {"q": "b"}, purpose="search")
    assert yt_api.searches_used(conn) == 2 and yt_api.is_search_exhausted(conn)
    assert yt_api.units_used(conn) == 0, "searches don't draw on the shared units"
    with pytest.raises(yt_api.QuotaExceeded):
        yt_api.call(conn, "search", {"q": "c"}, purpose="search")
    assert len(seen) == 2


def test_other_http_errors_are_recorded_with_their_cost_and_reason(conn, api):
    _, answers = api
    answers.append(_http_error(400, "keyInvalid"))
    with pytest.raises(yt_api.ApiHttpError) as raised:
        yt_api.call(conn, "channels", {"id": CH}, purpose="approval")
    assert (raised.value.status, raised.value.reason) == (400, "keyInvalid")
    assert _calls(conn)[0]["outcome"] == "http_400"


def test_a_network_failure_costs_nothing_and_raises(conn, api):
    _, answers = api
    answers.append(TimeoutError())
    with pytest.raises(yt_api.YouTubeApiError):
        yt_api.call(conn, "videos", {"id": VID}, purpose="sync")
    assert _calls(conn) == [{"method": "videos", "units": 0, "purpose": "sync", "outcome": "network_error"}]


@pytest.mark.parametrize("text,seconds", [
    ("PT4M13S", 253), ("PT1H", 3600), ("P1DT2M", 86520), ("PT0S", 0), ("", None), ("P", None), ("junk", None),
])
def test_parse_duration(text, seconds):
    assert yt_api.parse_duration(text) == seconds


def _video_item(video_id, duration="PT10M"):
    return {"id": video_id, "snippet": {"channelId": CH, "channelTitle": "Blender", "title": "T"},
            "contentDetails": {"duration": duration}, "status": {"embeddable": True}}


def test_get_videos_batches_fifty_ids_per_request(conn, api):
    seen, answers = api
    ids = [f"{i:011d}" for i in range(120)]
    answers.extend([{"items": []}, {"items": []}, {"items": []}])
    yt_api.get_videos(conn, ids, purpose="sync")
    assert len(seen) == 3
    assert sum(r["units"] for r in _calls(conn)) == 3


def test_video_row_knows_long_videos_are_not_shorts():
    assert yt_api.video_row(_video_item(VID, "PT10M"))["is_short"] == 0
    assert yt_api.video_row(_video_item(VID, "PT45S"))["is_short"] is None
    assert yt_api.video_row({"id": "bad", "snippet": {"channelId": CH}}) is None


def test_search_costs_one_search_records_who_searched_and_unescapes_titles(conn, api):
    _, answers = api
    answers.append({"items": [{"id": {"videoId": VID}, "snippet": {
        "channelId": CH, "channelTitle": "Tom &amp; Jerry", "title": "It&#39;s fine"}}]})
    results = yt_api.search_videos(conn, "cats", user_id=3, device_id=7)
    assert results[0]["title"] == "It's fine" and results[0]["channel_title"] == "Tom & Jerry"
    row = conn.execute("SELECT units, user_id, device_id FROM yt_api_calls").fetchone()
    assert tuple(row) == (1, 3, 7)


def test_a_missing_playlist_is_an_empty_page(conn, api):
    _, answers = api
    answers.append(_http_error(404, "playlistNotFound"))
    assert yt_api.playlist_video_ids(conn, "UUSHx") == ([], None)


def test_resolve_video_probes_possible_shorts_and_caches_the_row(conn, api, monkeypatch):
    _, answers = api
    answers.append({"items": [_video_item(VID, "PT30S")]})
    monkeypatch.setattr(yt_api, "probe_is_short", lambda video_id: True)
    row = yt_api.resolve_video(conn, VID)
    assert (row["video_id"], row["is_short"], row["channel_id"]) == (VID, 1, CH)


def test_upsert_keeps_a_known_short_flag_and_never_touches_approval(conn):
    row = yt_api.video_row(_video_item(VID, "PT30S"))
    row["is_short"] = 1
    yt_api.upsert_video(conn, row)
    conn.execute("UPDATE yt_videos SET everyone = 1")
    yt_api.upsert_video(conn, yt_api.video_row(_video_item(VID, "PT30S")))  # is_short None this time
    stored = conn.execute("SELECT is_short, everyone FROM yt_videos").fetchone()
    assert tuple(stored) == (1, 1)


def _stream_item(state, duration="P0D"):
    item = _video_item(VID, duration)
    item["snippet"]["liveBroadcastContent"] = state
    item["liveStreamingDetails"] = {"scheduledStartTime": "2026-10-15T18:00:00Z"}
    return item


def test_video_row_knows_a_stream_its_start_and_that_it_is_never_a_short():
    """Live and upcoming streams report a zero duration (internal #171)."""
    live = yt_api.video_row(_stream_item("live"))
    assert (live["live_state"], live["live_starts_at"], live["is_short"]) == ("live", "2026-10-15T18:00:00Z", 0)
    assert yt_api.video_row(_stream_item("upcoming"))["live_state"] == "upcoming"
    assert yt_api.video_row(_stream_item("none", "PT45S"))["live_state"] == "ended"
    assert yt_api.video_row(_video_item(VID, "PT45S"))["live_state"] is None

    garbled = _stream_item("live")
    garbled["liveStreamingDetails"]["scheduledStartTime"] = "<script>"
    assert yt_api.video_row(garbled)["live_starts_at"] is None


def test_a_stored_stream_ends_but_an_ordinary_upload_does_not_become_one(conn):
    yt_api.upsert_video(conn, yt_api.video_row(_stream_item("live")))
    yt_api.upsert_video(conn, yt_api.video_row(_stream_item("none", "PT2H")))
    assert conn.execute("SELECT live_state FROM yt_videos").fetchone()[0] == "ended"

    conn.execute("UPDATE yt_videos SET live_state = NULL")
    yt_api.upsert_video(conn, yt_api.video_row(_stream_item("none", "PT2H")))
    assert conn.execute("SELECT live_state FROM yt_videos").fetchone()[0] is None, "a premiere stays an upload"


def test_videos_are_fetched_with_their_live_details_at_no_extra_cost(conn, api):
    seen, answers = api
    answers.append({"items": []})
    yt_api.get_videos(conn, [VID], purpose="sync")
    assert "liveStreamingDetails" in seen[0].full_url
    assert sum(r["units"] for r in _calls(conn)) == 1


def test_units_used_counts_only_today(conn):
    conn.execute(
        "INSERT INTO yt_api_calls (ts, quota_day, method, units, purpose, outcome) VALUES "
        "('x', '2000-01-01', 'videos', 100, 'sync', 'ok'), (?, ?, 'videos', 1, 'sync', 'ok')",
        (db.now_iso(), yt_api.quota_day()),
    )
    assert yt_api.units_used(conn) == 1


def test_probe_is_short_reads_the_redirect(monkeypatch):
    def redirect(request, timeout=None):
        raise HTTPError(request.full_url, 303, "See Other", {}, io.BytesIO())

    monkeypatch.setattr(yt_api._PROBE_OPENER, "open", redirect)
    assert yt_api.probe_is_short(VID) is False
    monkeypatch.setattr(yt_api._PROBE_OPENER, "open", lambda request, timeout=None: _Response(b""))
    assert yt_api.probe_is_short(VID) is True
