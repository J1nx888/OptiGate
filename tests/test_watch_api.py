"""The Watch page's backend (dashboard/watch_page.py,
services/youtube_watch.py). The test client's address is 127.0.0.1, bound
here to a Curated kid's device."""
from __future__ import annotations

import pytest

import db
import yt_api
import yt_policy
from services import youtube_watch

CH = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
VID, VID2, SHORT, FOREIGN = "aqz-KE-bpKQ", "YE7VzlLtp-4", "shortAAAAAA", "dQw4w9WgXcQ"
JSON_HEADERS = {"X-OptiGate-Watch": "1"}


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, params).lastrowid
    finally:
        conn.close()


@pytest.fixture
def kid(api_app, monkeypatch):
    monkeypatch.delenv("DASHBOARD_URL", raising=False)
    now = db.now_iso()
    _exec("INSERT INTO settings (key, value) VALUES ('yt_enabled', '1')")
    uid = _exec("INSERT INTO users (username, display_name, password_hash, youtube_stage, yt_search_enabled, "
                "created_at) VALUES ('kid', 'Kid', 'x', 'curated', 1, ?)", (now,))
    did = _exec("INSERT INTO devices (mac_address, user_id, bump_enabled, is_authenticated, created_at) "
                "VALUES ('02:00:00:00:00:01', ?, 1, 1, ?)", (uid, now))
    _exec("INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, active) "
          "VALUES (?, '02:00:00:00:00:01', '127.0.0.1', ?, ?, 'snapshot', 1)", (did, now, now))
    _exec("INSERT INTO yt_channels (channel_id, title, everyone, approved_at) VALUES (?, 'Blender', 1, ?)", (CH, now))
    for video_id, short in ((VID, 0), (VID2, 0), (SHORT, 1)):
        _exec("INSERT INTO yt_videos (video_id, channel_id, channel_title, title, is_short, embeddable, "
              "last_synced_at) VALUES (?, ?, 'Blender', ?, ?, 1, ?)", (video_id, CH, f"Video {video_id}", short, now))
    return {"user_id": uid, "device_id": did, "client": api_app.test_client()}


def _post(client, url, body, headers=JSON_HEADERS):
    return client.post(url, json=body, headers=headers)


def test_me_answers_for_anyone_and_explains_the_address(kid):
    body = kid["client"].get("/watch/api/v1/me").get_json()
    assert body["known"] and body["stage"] == "curated" and body["bump_ok"]
    assert body["origin_ok"] is False and body["watch_url"] == "https://optigate.home/watch"
    assert body["integrations"]["youtube"] == {"available": True, "reason": None, "blocked_by": None}

    at_home = kid["client"].get("/watch/api/v1/me", base_url="https://optigate.home").get_json()
    assert at_home["origin_ok"] is True
    on_the_admin_port = kid["client"].get("/watch/api/v1/me", base_url="https://optigate.home:8787").get_json()
    assert on_the_admin_port["origin_ok"] is False


def test_catalog_hides_shorts_unless_included(kid):
    body = kid["client"].get("/watch/api/v1/catalog").get_json()
    assert {v["video_id"] for v in body["recent"]} == {VID, VID2} and body["shorts"] == []
    _exec("UPDATE users SET yt_include_shorts = 1")
    body = kid["client"].get("/watch/api/v1/catalog").get_json()
    assert body["shorts"] == [], "on for the person, but not for this channel"
    _exec("UPDATE yt_channels SET include_shorts = 1")
    body = kid["client"].get("/watch/api/v1/catalog").get_json()
    assert [v["video_id"] for v in body["shorts"]] == [SHORT]
    _exec("UPDATE users SET yt_include_shorts = 0")
    assert kid["client"].get("/watch/api/v1/catalog").get_json()["shorts"] == [], "and the person's option too"


def test_a_channel_not_fetched_yet_is_said_so_instead_of_looking_empty(kid):
    """Approved a moment ago, sync not run yet: the page tells the kid to
    try again later (owner request 2026-10-03)."""
    client = kid["client"]
    assert client.get("/watch/api/v1/catalog").get_json()["syncing"] is False, "it already has videos to show"
    _exec("DELETE FROM yt_videos")
    assert client.get("/watch/api/v1/catalog").get_json()["syncing"] is True
    assert client.get(f"/watch/api/v1/channels/{CH}").get_json()["channel"]["synced"] is False
    _exec("UPDATE yt_channels SET last_synced_at = ?", (db.now_iso(),))
    assert client.get("/watch/api/v1/catalog").get_json()["syncing"] is False
    assert client.get(f"/watch/api/v1/channels/{CH}").get_json()["channel"]["synced"] is True


def test_a_device_that_isnt_curated_gets_nothing(kid):
    _exec("UPDATE users SET youtube_stage = 'kids'")
    resp = kid["client"].get("/watch/api/v1/catalog")
    assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "watch.not_curated"


def test_nothing_while_the_household_switch_is_off(kid):
    _exec("UPDATE settings SET value = '0' WHERE key = 'yt_enabled'")
    resp = kid["client"].get("/watch/api/v1/catalog")
    assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "watch.not_curated"
    assert kid["client"].get("/watch/api/v1/me").get_json()["stage"] is None


def test_blocked_while_a_category_blocks_youtube_for_the_kid(kid):
    """If youtube.com is blocked for the kid right now (a category, a
    schedule, a domain rule), the Watch page is blocked too."""
    cid = _exec("INSERT INTO categories (name, is_global, created_at) VALUES ('Video', 0, ?)", (db.now_iso(),))
    _exec("INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, 'youtube\\.com', 'manual', ?)",
          (cid, db.now_iso()))
    assert kid["client"].get("/watch/api/v1/catalog").status_code == 200
    _exec("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (cid, kid["user_id"]))
    resp = kid["client"].get("/watch/api/v1/catalog")
    assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "watch.blocked_now"
    me = kid["client"].get("/watch/api/v1/me").get_json()
    assert me["blocked_now"] is True and me["stage"] == "curated"
    assert me["blocked_by"] == {"kind": "category", "name": "Video"}


def test_a_device_without_bump_gets_nothing(kid):
    _exec("UPDATE devices SET bump_enabled = 0")
    assert kid["client"].get("/watch/api/v1/catalog").get_json()["error"]["code"] == "watch.needs_bump"


def test_writes_need_the_watch_header_and_json(kid):
    assert _post(kid["client"], "/watch/api/v1/youtube-search", {"q": "x"}, headers={}).status_code == 403
    resp = kid["client"].post("/watch/api/v1/youtube-search", data="q=x", headers=JSON_HEADERS,
                              content_type="application/x-www-form-urlencoded")
    assert resp.status_code == 403


def test_catalog_search_matches_every_word_in_title_or_channel(kid):
    body = kid["client"].get(f"/watch/api/v1/catalog/search?q=blender%20{VID2}").get_json()
    assert [v["video_id"] for v in body["videos"]] == [VID2]


def test_live_search_costs_quota_is_cached_and_counts_against_the_cap(kid, monkeypatch):
    calls = []

    def search(conn, query, **kw):
        calls.append(query)
        return [{"video_id": FOREIGN, "title": "Robots", "channel_id": "UCabcdefghijklmnopqrstuv",
                 "channel_title": "Other", "thumbnail_url": None, "published_at": None}]

    monkeypatch.setattr(yt_api, "search_videos", search)
    _exec("INSERT INTO settings (key, value) VALUES ('yt_api_key', ?)", ("AIza" + "k" * 35,))
    first = _post(kid["client"], "/watch/api/v1/youtube-search", {"q": "  Robots "}).get_json()
    second = _post(kid["client"], "/watch/api/v1/youtube-search", {"q": "robots"}).get_json()
    assert (first["source"], second["source"]) == ("live", "cache") and calls == ["robots"]
    assert first["results"][0]["approved"] is False
    assert second["search"]["remaining_today"] == 9
    # Today's searches, one per distinct search: opening one again is free.
    assert second["search"]["today"] == ["robots"]
    assert kid["client"].get("/watch/api/v1/me").get_json()["search"]["today"] == ["robots"]


def _search_finds(monkeypatch, channel_id, *, short=0, lookup=None):
    """A live search answering with FOREIGN from `channel_id`; the lookup
    of an uncached result answers with a regular video, or a Short."""
    looked_up = []

    def get_videos(conn, ids, *, purpose):
        looked_up.append((list(ids), purpose))
        if lookup is not None:
            return lookup()
        return [{"video_id": v, "channel_id": channel_id, "channel_title": "Blender", "title": "Robots",
                 "thumbnail_url": None, "published_at": None, "duration_seconds": 600, "embeddable": 1,
                 "made_for_kids": None, "is_short": short, "last_synced_at": db.now_iso()} for v in ids]

    monkeypatch.setattr(yt_api, "search_videos", lambda conn, query, **kw: [{
        "video_id": FOREIGN, "title": "Robots", "channel_id": channel_id, "channel_title": "Blender",
        "thumbnail_url": None, "published_at": None}])
    monkeypatch.setattr(yt_api, "get_videos", get_videos)
    _exec("INSERT INTO settings (key, value) VALUES ('yt_api_key', ?)", ("AIza" + "k" * 35,))
    return looked_up


def _search(kid, q="robots"):
    return _post(kid["client"], "/watch/api/v1/youtube-search", {"q": q}).get_json()["results"][0]


def test_a_search_result_from_an_approved_channel_plays_instead_of_asking(kid, monkeypatch):
    """Owner report 2026-10-09: kids were asking for videos from channels
    they already had, because the sync hadn't loaded that video yet."""
    looked_up = _search_finds(monkeypatch, CH)

    assert _search(kid)["approved"] is True
    assert looked_up == [([FOREIGN], "resolve")]
    assert kid["client"].get(f"/watch/api/v1/videos/{FOREIGN}").get_json()["playable"] is True

    # Now it is cached: the same search again needs no lookup.
    assert _search(kid)["approved"] is True
    assert len(looked_up) == 1


def test_a_search_result_from_a_channel_that_is_not_approved_is_never_looked_up(kid, monkeypatch):
    looked_up = _search_finds(monkeypatch, "UCabcdefghijklmnopqrstuv")

    assert _search(kid)["approved"] is False
    assert looked_up == []


def test_a_short_found_by_a_search_still_follows_the_channels_shorts_choice(kid, monkeypatch):
    _search_finds(monkeypatch, CH, short=1)
    assert _search(kid)["approved"] is False, "this channel shows its regular videos only"


def test_a_failed_lookup_leaves_the_result_asking(kid, monkeypatch):
    def down():
        raise yt_api.YouTubeApiError("down")

    _search_finds(monkeypatch, CH, lookup=down)
    assert _search(kid)["approved"] is False


def test_extra_searches_granted_for_today_raise_the_cap_and_lapse_tomorrow(kid, monkeypatch):
    monkeypatch.setattr(yt_api, "search_videos", lambda conn, query, **kw: [])
    _exec("INSERT INTO settings (key, value) VALUES ('yt_api_key', ?)", ("AIza" + "k" * 35,))
    _exec("UPDATE users SET yt_search_daily_limit = 1")
    first = _post(kid["client"], "/watch/api/v1/youtube-search", {"q": "one"}).get_json()
    assert first["source"] == "live" and first["search"]["remaining_today"] == 0
    assert first["search"]["reason"] == "daily_limit"
    second = _post(kid["client"], "/watch/api/v1/youtube-search", {"q": "two"}).get_json()
    assert second["source"] == "saved"

    _exec("UPDATE users SET yt_search_bonus = 2, yt_search_bonus_day = ?", (yt_api.quota_day(),))
    state = kid["client"].get("/watch/api/v1/me").get_json()["search"]
    assert (state["daily_limit"], state["remaining_today"], state["live_available"]) == (3, 2, True)
    third = _post(kid["client"], "/watch/api/v1/youtube-search", {"q": "three"}).get_json()
    assert third["source"] == "live" and third["search"]["remaining_today"] == 1
    # "two" never reached YouTube, so opening it again would cost a search: not listed.
    assert third["search"]["today"] == ["three", "one"]

    _exec("UPDATE users SET yt_search_bonus_day = '2020-01-01'")
    assert kid["client"].get("/watch/api/v1/me").get_json()["search"]["remaining_today"] == 0


def test_search_falls_back_to_saved_results_when_quota_is_out(kid, monkeypatch):
    monkeypatch.setattr(yt_api, "search_videos", lambda *a, **k: pytest.fail("no live search when exhausted"))
    _exec("INSERT INTO settings (key, value) VALUES ('yt_api_key', ?)", ("AIza" + "k" * 35,))
    _exec("INSERT INTO settings (key, value) VALUES (?, ?)", (yt_policy.SEARCH_EXHAUSTED_SETTING, yt_api.quota_day()))
    _exec("INSERT INTO yt_search_items (video_id, title, channel_id, channel_title, last_seen_at) "
          "VALUES (?, 'Lego Robots', 'UCx', 'Bricks', ?)", (FOREIGN, db.now_iso()))
    body = _post(kid["client"], "/watch/api/v1/youtube-search", {"q": "robots lego"}).get_json()
    assert body["source"] == "saved" and [r["video_id"] for r in body["results"]] == [FOREIGN]
    assert body["search"]["reason"] == "quota_exhausted"


def test_search_is_refused_when_switched_off_even_for_saved_results(kid):
    _exec("UPDATE users SET yt_search_enabled = 0")
    resp = _post(kid["client"], "/watch/api/v1/youtube-search", {"q": "robots"})
    assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "watch.search.disabled"


def test_daily_cap_switches_to_saved_results(kid, monkeypatch):
    monkeypatch.setattr(yt_api, "search_videos", lambda *a, **k: pytest.fail("cap reached"))
    _exec("UPDATE users SET yt_search_daily_limit = 1")
    _exec("INSERT INTO yt_searches (ts, quota_day, user_id, query, normalized_query, source) "
          "VALUES (?, ?, ?, 'a', 'a', 'live')", (db.now_iso(), yt_api.quota_day(), kid["user_id"]))
    _exec("INSERT INTO settings (key, value) VALUES ('yt_api_key', ?)", ("AIza" + "k" * 35,))
    body = _post(kid["client"], "/watch/api/v1/youtube-search", {"q": "anything"}).get_json()
    assert body["source"] == "saved" and body["search"]["reason"] == "daily_limit"


def test_requests_use_stored_titles_never_the_body_and_dedupe(kid):
    _exec("INSERT INTO yt_search_items (video_id, title, channel_id, channel_title, last_seen_at) "
          "VALUES (?, 'Lego Robots', 'UCx', 'Bricks', ?)", (FOREIGN, db.now_iso()))
    first = _post(kid["client"], "/watch/api/v1/requests", {"kind": "video", "target_id": FOREIGN, "title": "<b>x</b>"})
    again = _post(kid["client"], "/watch/api/v1/requests", {"kind": "video", "target_id": FOREIGN})
    assert first.status_code == 201 and again.get_json()["notice"]["code"] == "watch.request.already_pending"
    items = kid["client"].get("/watch/api/v1/requests").get_json()["items"]
    assert [(i["title"], i["status"]) for i in items] == [("Lego Robots", "pending")]


def test_a_request_for_something_never_seen_is_refused(kid):
    resp = _post(kid["client"], "/watch/api/v1/requests", {"kind": "video", "target_id": "zzzzzzzzzzz"})
    assert resp.status_code == 404


def test_an_unapproved_event_is_recorded_and_flagged_on_the_report(kid):
    _post(kid["client"], "/watch/api/v1/events", {"video_id": FOREIGN, "event": "unapproved", "position": 3})
    conn = db.get_conn()
    try:
        assert conn.execute("SELECT event FROM yt_watch_events").fetchone()[0] == "unapproved"
        assert conn.execute("SELECT reason FROM access_log").fetchone()[0] == "yt_unapproved_play"
    finally:
        conn.close()


def test_video_status_is_catalog_only(kid, monkeypatch):
    monkeypatch.setattr(yt_api, "resolve_video", lambda *a: pytest.fail("never a lookup from the page"))
    assert kid["client"].get(f"/watch/api/v1/videos/{VID}").get_json()["playable"] is True
    assert kid["client"].get(f"/watch/api/v1/videos/{FOREIGN}").get_json()["playable"] is False


def test_video_status_says_where_the_viewer_left_it(kid):
    """So the page can update one tile instead of fetching its lists again."""
    client = kid["client"]
    _exec("UPDATE yt_videos SET duration_seconds = 600 WHERE video_id = ?", (VID,))
    _post(client, "/watch/api/v1/events", {"video_id": VID, "event": "pause", "position": 62})
    _post(client, "/watch/api/v1/favorites", {"video_id": VID, "favorite": True})

    status = client.get(f"/watch/api/v1/videos/{VID}").get_json()
    assert (status["resume_seconds"], status["watched"], status["favorite"]) == (62, False, True)

    other = client.get(f"/watch/api/v1/videos/{VID2}").get_json()
    assert (other["resume_seconds"], other["watched"], other["favorite"]) == (0, False, False)


def test_watch_page_has_its_own_csp_and_referrer_policy(kid, api_app, tmp_path):
    dist = tmp_path / "spa_dist"
    dist.mkdir(exist_ok=True)
    (dist / "watch.html").write_text("<!doctype html><title>Watch</title>")
    resp = kid["client"].get("/watch")
    assert resp.status_code == 200
    assert resp.headers["Referrer-Policy"] == "origin"
    assert "frame-src https://www.youtube-nocookie.com" in resp.headers["Content-Security-Policy"]


def test_watch_page_without_a_build_is_a_clear_503(kid):
    assert kid["client"].get("/watch").status_code == 503


def test_blocked_things_never_show_and_cannot_be_asked_for(kid, monkeypatch):
    """Owner request 2026-10-03: anything on the block list is gone from
    the kid's page, from both searches, and can't be requested."""
    client = kid["client"]
    now = db.now_iso()
    other = "UCabcdefghijklmnopqrstuv"
    monkeypatch.setattr(yt_api, "search_videos", lambda conn, query, **kw: [
        {"video_id": FOREIGN, "title": "Robots", "channel_id": other, "channel_title": "Other",
         "thumbnail_url": None, "published_at": None},
        {"video_id": VID, "title": f"Video {VID}", "channel_id": CH, "channel_title": "Blender",
         "thumbnail_url": None, "published_at": None},
    ])
    _exec("INSERT INTO settings (key, value) VALUES ('yt_api_key', ?)", ("AIza" + "k" * 35,))
    _exec("INSERT INTO yt_blocked (kind, target_id, title, created_at) VALUES ('video', ?, 'x', ?)", (VID, now))
    _exec("INSERT INTO yt_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'x', ?)", (other, now))
    assert {v["video_id"] for v in client.get("/watch/api/v1/catalog").get_json()["recent"]} == {VID2}
    assert client.get(f"/watch/api/v1/catalog/search?q={VID}").get_json()["videos"] == []
    assert client.get(f"/watch/api/v1/videos/{VID}").get_json()["playable"] is False
    assert _post(client, "/watch/api/v1/youtube-search", {"q": "robots"}).get_json()["results"] == []
    for body in ({"kind": "video", "target_id": FOREIGN}, {"kind": "channel", "target_id": other}):
        resp = _post(client, "/watch/api/v1/requests", body)
        assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "watch.request.blocked"


def test_a_kid_cancels_a_waiting_request_and_dismisses_answered_ones_but_only_their_own(kid):
    """Owner request 2026-10-03: My requests stayed for ever."""
    client = kid["client"]
    now = db.now_iso()
    sql = ("INSERT INTO yt_requests (user_id, kind, target_id, title, status, created_at) "
           "VALUES (?, 'video', ?, ?, ?, ?)")
    waiting = _exec(sql, (kid["user_id"], FOREIGN, "Waiting", "pending", now))
    answered = _exec(sql, (kid["user_id"], VID, "Answered", "approved", now))
    declined = _exec(sql, (kid["user_id"], VID2, "Declined", "declined", now))
    other_user = _exec("INSERT INTO users (username, display_name, password_hash, created_at) "
                       "VALUES ('sib', 'Sib', 'x', ?)", (now,))
    theirs = _exec(sql, (other_user, FOREIGN, "Theirs", "pending", now))
    base = "/watch/api/v1/requests"

    assert _post(client, f"{base}/{theirs}/cancel", {}).status_code == 404
    assert _post(client, f"{base}/{theirs}/dismiss", {}).status_code == 404
    assert _post(client, f"{base}/{waiting}/dismiss", {}).get_json()["error"]["code"] == "watch.request.still_waiting"
    assert _post(client, f"{base}/{answered}/cancel", {}).get_json()["error"]["code"] == "watch.request.already_answered"
    assert _post(client, f"{base}/{waiting}/cancel", {}, headers={}).status_code == 403

    assert _post(client, f"{base}/{waiting}/cancel", {}).status_code == 200
    assert _post(client, f"{base}/{answered}/dismiss", {}).status_code == 200
    assert [r["id"] for r in client.get(base).get_json()["items"]] == [declined]
    assert _post(client, f"{base}/dismiss-answered", {}).status_code == 200
    assert client.get(base).get_json()["items"] == []

    conn = db.get_conn()
    rows = {r["id"]: r["kid_dismissed"] for r in conn.execute("SELECT id, kid_dismissed FROM yt_requests")}
    conn.close()
    assert rows == {answered: 1, declined: 1, theirs: 0}, "cancelled is gone; the sibling's is untouched"


def test_a_channel_sorts_by_posted_date_either_way_with_undated_videos_last(kid):
    _exec("UPDATE yt_videos SET published_at = '2024-01-01T00:00:00Z' WHERE video_id = ?", (VID,))
    _exec("UPDATE yt_videos SET published_at = '2025-06-01T00:00:00Z' WHERE video_id = ?", (VID2,))
    _exec("INSERT INTO yt_videos (video_id, channel_id, title, is_short, embeddable, last_synced_at) "
          "VALUES ('undatedAAAA', ?, 'Undated', 0, 1, ?)", (CH, db.now_iso()))

    def ids(query=""):
        body = kid["client"].get(f"/watch/api/v1/channels/{CH}{query}").get_json()
        return [v["video_id"] for v in body["videos"]]

    assert ids() == [VID2, VID, "undatedAAAA"] == ids("?sort=newest") == ids("?sort=nonsense")
    assert ids("?sort=oldest") == [VID, VID2, "undatedAAAA"]


def test_the_description_is_fetched_once_kept_and_only_for_a_playable_video(kid, monkeypatch):
    """Owner request 2026-10-03: the description under the player."""
    client = kid["client"]
    calls = []

    def get_videos(conn, ids, **kw):
        calls.append(list(ids))
        return [{"video_id": VID, "description": "Plans at https://example.com"}]

    monkeypatch.setattr(yt_api, "get_videos", get_videos)
    url = f"/watch/api/v1/videos/{VID}/description"
    assert client.get(url).get_json() == {"video_id": VID, "description": "Plans at https://example.com"}
    assert client.get(url).get_json()["description"].startswith("Plans") and calls == [[VID]], "kept, not re-fetched"
    # Not approved for this kid: no description, and no lookup.
    assert client.get(f"/watch/api/v1/videos/{FOREIGN}/description").status_code == 404
    # Shorts aren't included for this kid, so that one isn't playable either.
    assert client.get(f"/watch/api/v1/videos/{SHORT}/description").status_code == 404

    def down(conn, ids, **kw):
        raise yt_api.QuotaExceeded("out")

    monkeypatch.setattr(yt_api, "get_videos", down)
    assert client.get(f"/watch/api/v1/videos/{VID2}/description").get_json()["description"] == ""


def test_the_home_page_sorts_videos_from_all_channels_by_date(kid):
    _exec("UPDATE yt_videos SET published_at = '2024-01-01T00:00:00Z' WHERE video_id = ?", (VID,))
    _exec("UPDATE yt_videos SET published_at = '2025-06-01T00:00:00Z' WHERE video_id = ?", (VID2,))

    def ids(query=""):
        return [v["video_id"] for v in kid["client"].get(f"/watch/api/v1/catalog{query}").get_json()["recent"]]

    assert ids() == [VID2, VID] == ids("?sort=nonsense")
    assert ids("?sort=oldest") == [VID, VID2]


@pytest.mark.parametrize("page", ["%C2%B2", "9" * 40, "-1"], ids=["superscript", "huge", "negative"])
def test_a_page_number_that_isnt_one_is_the_first_page(kid, page):
    """internal #463: `?page=²` passed str.isdigit() and int() raised, a 500."""
    response = kid["client"].get(f"/watch/api/v1/catalog/search?q=video&page={page}")

    assert response.status_code == 200


def test_the_video_lists_load_a_page_at_a_time_and_the_home_page_has_the_totals(kid, monkeypatch):
    """internal #154: every list returns one page and the next page's number."""
    from services import youtube_watch

    monkeypatch.setattr(youtube_watch, "VIDEO_PAGE", 1)
    client = kid["client"]
    _exec("UPDATE yt_videos SET published_at = '2024-01-01T00:00:00Z' WHERE video_id = ?", (VID,))
    _exec("UPDATE yt_videos SET published_at = '2025-06-01T00:00:00Z' WHERE video_id = ?", (VID2,))

    def pages(url):
        seen, page = [], 0
        while page is not None:
            body = client.get(f"/watch/api/v1/{url}page={page}").get_json()
            seen.extend(v["video_id"] for v in body["videos"])
            page = body["next_page"]
        return seen

    assert pages("catalog/videos/recent?") == [VID2, VID]
    assert pages("catalog/videos/recent?sort=oldest&") == [VID, VID2]
    assert pages(f"channels/{CH}?") == [VID2, VID]
    assert pages("catalog/search?q=video&sort=oldest&") == [VID, VID2]

    assert client.get("/watch/api/v1/catalog").get_json()["counts"] == {"recent": 2, "shorts": 0}
    assert pages("catalog/videos/shorts?") == [], "Shorts are not included for this person"

    _exec("UPDATE users SET yt_include_shorts = 1")
    _exec("UPDATE yt_channels SET include_shorts = 1")
    assert pages("catalog/videos/shorts?") == [SHORT]
    assert client.get("/watch/api/v1/catalog").get_json()["counts"] == {"recent": 2, "shorts": 1}

    assert client.get("/watch/api/v1/catalog/videos/nonsense").status_code == 404


def test_a_video_carries_on_where_it_was_left_and_starts_over_once_finished(kid):
    """internal #160. The page's own reports say where the kid is; the next
    time the video is listed it carries that position."""
    client = kid["client"]
    _exec("UPDATE yt_videos SET duration_seconds = 600 WHERE video_id = ?", (VID,))

    def event(name, position, video_id=VID):
        assert _post(client, "/watch/api/v1/events",
                     {"video_id": video_id, "event": name, "position": position}).status_code == 200

    def listed(video_id=VID):
        videos = client.get("/watch/api/v1/catalog").get_json()["recent"]
        video = next(v for v in videos if v["video_id"] == video_id)
        return video["resume_seconds"], video["watched"]

    assert listed() == (0, False)
    event("play", 3)
    assert listed() == (0, False), "a few seconds in: just start over"
    event("progress", 200.7)
    assert listed() == (200, False)
    assert client.get(f"/watch/api/v1/channels/{CH}").get_json()["videos"][0].keys() >= {"resume_seconds", "watched"}
    assert listed(VID2) == (0, False), "per video"
    event("pause", 590)
    assert listed() == (0, True), "the last few seconds count as finished"
    event("progress", 120)
    assert listed() == (120, False), "watching it again"
    event("end", None)
    assert listed() == (0, True)
    # An unapproved-play report, or a video the catalogue doesn't know, stores nothing.
    event("unapproved", 50, FOREIGN)
    event("play", 50, FOREIGN)
    conn = db.get_conn()
    assert [r[0] for r in conn.execute("SELECT video_id FROM yt_watch_progress")] == [VID]
    conn.close()


def test_favorites_and_watch_history_are_the_kids_own_and_only_what_they_may_still_play(kid):
    """internal #157."""
    client = kid["client"]
    url = "/watch/api/v1/favorites"

    def lists():
        body = client.get("/watch/api/v1/catalog").get_json()
        return [v["video_id"] for v in body["favorites"]], [v["video_id"] for v in body["history"]]

    assert lists() == ([], [])
    assert _post(client, url, {"video_id": VID, "favorite": True}).status_code == 200
    assert _post(client, url, {"video_id": VID, "favorite": True}).status_code == 200, "twice is fine"
    assert _post(client, url, {"video_id": FOREIGN, "favorite": True}).status_code == 404, "not approved"
    assert _post(client, url, {"video_id": VID}, headers={}).status_code == 403
    for video_id in (VID2, VID):
        _post(client, "/watch/api/v1/events", {"video_id": video_id, "event": "progress", "position": 30})
    _exec("UPDATE yt_watch_progress SET updated_at = '2020-01-01T00:00:00+00:00' WHERE video_id = ?", (VID2,))
    assert lists() == ([VID], [VID, VID2]), "history: most recent first"
    recent = client.get("/watch/api/v1/catalog").get_json()["recent"]
    assert {v["video_id"]: v["favorite"] for v in recent} == {VID: True, VID2: False}
    # Blocked later: it drops out of both lists, without being forgotten.
    _exec("INSERT INTO yt_blocked (kind, target_id, title, created_at) VALUES ('video', ?, 'x', ?)",
          (VID, db.now_iso()))
    assert lists() == ([], [VID2])
    _exec("DELETE FROM yt_blocked")
    assert _post(client, url, {"video_id": VID, "favorite": False}).status_code == 200
    assert lists() == ([], [VID, VID2])


def test_a_channels_banner_is_looked_up_once_and_only_ever_from_the_allowed_image_host(kid, monkeypatch):
    """internal #156."""
    client = kid["client"]
    calls = []

    def call(conn, method, params, **kw):
        calls.append(params["part"])
        return {"items": [{"brandingSettings": {"image": {
            "bannerExternalUrl": "https://yt3.googleusercontent.com/AbC_123-xyzAbC_123"}}}]}

    monkeypatch.setattr(yt_api, "call", call)
    url = f"/watch/api/v1/channels/{CH}"
    assert client.get(url).get_json()["channel"]["banner_url"] == "https://yt3.ggpht.com/AbC_123-xyzAbC_123"
    assert client.get(url).get_json()["channel"]["banner_url"].startswith("https://yt3.ggpht.com/")
    assert calls == ["brandingSettings"], "kept, not looked up again"

    for bad in ("https://evil.example/x.jpg", "https://yt3.ggpht.com/a/../../b?x=1", "javascript:alert(1)", None):
        assert yt_api._banner({"brandingSettings": {"image": {"bannerExternalUrl": bad}}}) == ""

    def down(*a, **k):
        raise yt_api.QuotaExceeded("out")

    _exec("UPDATE yt_channels SET banner_url = NULL")
    monkeypatch.setattr(yt_api, "call", down)
    body = client.get(url).get_json()
    assert body["channel"]["banner_url"] is None and len(body["videos"]) == 2, "no banner, the page still works"


def test_a_channel_approved_for_shorts_only_shows_just_its_shorts(kid):
    client = kid["client"]
    _exec("UPDATE users SET yt_include_shorts = 1")
    _exec("UPDATE yt_channels SET include_videos = 0, include_shorts = 1")
    body = client.get("/watch/api/v1/catalog").get_json()
    assert body["recent"] == [] and [v["video_id"] for v in body["shorts"]] == [SHORT]
    shorts_url = f"/watch/api/v1/channels/{CH}?list=shorts"
    assert client.get(f"/watch/api/v1/channels/{CH}").get_json()["videos"] == []
    assert [v["video_id"] for v in client.get(shorts_url).get_json()["videos"]] == [SHORT]
    status = client.get(f"/watch/api/v1/videos/{VID}").get_json()
    assert (status["playable"], status["reason"]) == (False, "yt_video_not_included")
    # The person's own Shorts option still applies: off means nothing from this channel.
    _exec("UPDATE users SET yt_include_shorts = 0")
    assert client.get(shorts_url).get_json()["videos"] == []


def test_a_channel_page_splits_videos_and_shorts_and_lists_its_favorites(kid):
    client = kid["client"]
    _exec("UPDATE users SET yt_include_shorts = 1")
    _exec("UPDATE yt_channels SET include_shorts = 1")
    url = f"/watch/api/v1/channels/{CH}"

    assert {v["video_id"] for v in client.get(url).get_json()["videos"]} == {VID, VID2}
    assert [v["video_id"] for v in client.get(f"{url}?list=shorts").get_json()["videos"]] == [SHORT]
    assert client.get(f"{url}?list=nope").status_code == 404

    _post(client, "/watch/api/v1/favorites", {"video_id": VID2, "favorite": True})
    summary = client.get(f"{url}/summary").get_json()
    assert summary["counts"] == {"videos": 2, "shorts": 1}
    assert [v["video_id"] for v in summary["favorites"]] == [VID2] and summary["favorites"][0]["favorite"] is True
    assert client.get("/watch/api/v1/channels/UCnope/summary").status_code == 404


LIVE, SOON, PAST = "liveAAAAAAA", "soonAAAAAAA", "pastAAAAAAA"


def _streams():
    for video_id, state in ((LIVE, "live"), (SOON, "upcoming"), (PAST, "ended")):
        _exec("INSERT INTO yt_videos (video_id, channel_id, channel_title, title, is_short, embeddable, live_state, "
              "live_starts_at, last_synced_at) VALUES (?, ?, 'Blender', ?, 0, 1, ?, '2026-10-15T18:00:00Z', ?)",
              (video_id, CH, f"Stream {video_id}", state, db.now_iso()))


def test_live_streams_show_nowhere_until_the_channels_switch_is_on(kid):
    """internal #171."""
    _streams()
    client = kid["client"]
    body = client.get("/watch/api/v1/catalog").get_json()
    assert body["live"] == [] and {v["video_id"] for v in body["recent"]} == {VID, VID2}
    assert client.get(f"/watch/api/v1/channels/{CH}").get_json()["live"] == []
    assert client.get(f"/watch/api/v1/videos/{LIVE}").get_json()["reason"] == "yt_live_not_included"


def test_live_now_is_on_the_home_page_and_recordings_are_with_the_videos(kid):
    _streams()
    _exec("INSERT INTO yt_live_access (channel_id, everyone) VALUES (?, 1)", (CH,))
    client = kid["client"]

    body = client.get("/watch/api/v1/catalog").get_json()
    assert [v["video_id"] for v in body["live"]] == [LIVE]
    assert body["live"][0]["live_state"] == "live" and body["live"][0]["live_starts_at"] == "2026-10-15T18:00:00Z"
    assert {v["video_id"] for v in body["recent"]} == {VID, VID2, PAST}

    channel = client.get(f"/watch/api/v1/channels/{CH}").get_json()
    assert [v["video_id"] for v in channel["live"]] == [LIVE, SOON], "on air first, then coming up"
    assert {v["video_id"] for v in channel["videos"]} == {VID, VID2, PAST}

    found = client.get("/watch/api/v1/catalog/search?q=stream").get_json()["videos"]
    assert {v["video_id"] for v in found} == {LIVE, SOON, PAST}


def test_opening_the_home_page_asks_for_a_live_check_once(kid):
    client = kid["client"]
    client.get("/watch/api/v1/catalog")
    first = _q_setting(yt_policy.LIVE_CHECK_REQUESTED_SETTING)
    assert first is not None

    _exec("UPDATE settings SET value = '2000-01-01T00:00:00Z' WHERE key = ?", (yt_policy.LIVE_CHECK_REQUESTED_SETTING,))
    _exec("INSERT INTO settings (key, value) VALUES (?, ?)", (yt_policy.LIVE_CHECKED_SETTING, db.now_iso()))
    client.get("/watch/api/v1/catalog")
    assert _q_setting(yt_policy.LIVE_CHECK_REQUESTED_SETTING) == "2000-01-01T00:00:00Z", "the last check is fresh"


def _q_setting(key):
    conn = db.get_conn()
    try:
        return db.get_setting(conn, key)
    finally:
        conn.close()


def test_a_stream_on_air_has_no_place_to_carry_on_from(kid):
    _streams()
    _exec("INSERT INTO yt_live_access (channel_id, everyone) VALUES (?, 1)", (CH,))
    client = kid["client"]
    _post(client, "/watch/api/v1/events", {"video_id": LIVE, "event": "pause", "position": 600})
    assert client.get(f"/watch/api/v1/videos/{LIVE}").get_json()["resume_seconds"] == 0


# ---- a link pasted on the Kids Check page ----

KIDS_HEADERS = {"X-OptiGate-Kids": "1"}
OTHER_CH = "UCabcdefghijklmnopqrstuv"


@pytest.fixture
def check(kid):
    import kids_page

    kids_page._CHECK_LIMITER.clear("127.0.0.1")
    _exec("INSERT INTO settings (key, value) VALUES ('yt_api_key', ?)", ("AIza" + "k" * 35,))
    return lambda site: kid["client"].post("/kids/api/v1/check", json={"site": site}, headers=KIDS_HEADERS).get_json()


def _youtube_knows(monkeypatch, looked_up: list):
    def resolve(conn, video_id):
        looked_up.append(video_id)
        conn.execute("INSERT INTO yt_videos (video_id, channel_id, channel_title, title, embeddable, last_synced_at) "
                     "VALUES (?, ?, 'Other', 'Robots', 1, ?)", (video_id, OTHER_CH, db.now_iso()))
        return conn.execute("SELECT * FROM yt_videos WHERE video_id = ?", (video_id,)).fetchone()

    monkeypatch.setattr(yt_api, "resolve_video", resolve)


def test_a_pasted_link_to_a_known_video_is_answered_without_a_lookup(check, monkeypatch):
    monkeypatch.setattr(yt_api, "resolve_video", lambda *a: pytest.fail("a known video needs no lookup"))

    approved = check(f"https://www.youtube.com/watch?v={VID}&t=30")["youtube"]
    assert approved["problem"] is None
    assert approved["video"] == {
        "video_id": VID, "title": f"Video {VID}", "channel_id": CH, "channel_title": "Blender", "thumbnail_url": None,
        "approved": True, "requested": False, "channel_approved": True, "channel_requested": False,
    }
    assert check("games.example")["youtube"] is None, "only a YouTube video link"


def test_a_pasted_link_to_a_new_video_uses_one_of_the_days_searches(kid, check, monkeypatch):
    looked_up = []
    _youtube_knows(monkeypatch, looked_up)
    _exec("UPDATE users SET yt_search_daily_limit = 1")

    first = check(f"youtu.be/{FOREIGN}")["youtube"]["video"]
    assert (first["title"], first["approved"], first["channel_approved"]) == ("Robots", False, False)
    assert check(f"https://m.youtube.com/shorts/{FOREIGN}")["youtube"]["video"]["video_id"] == FOREIGN
    assert looked_up == [FOREIGN], "looked up once, then known"

    search = kid["client"].get("/watch/api/v1/me").get_json()["search"]
    assert search["remaining_today"] == 0 and search["today"] == [], "spent, but not a search to open again"
    conn = db.get_conn()
    try:
        assert tuple(conn.execute("SELECT reason, path FROM access_log").fetchone()) == (
            "yt_link", f"/watch?v={FOREIGN}")
    finally:
        conn.close()

    refused = check("https://youtu.be/YE7VzlLtp-5")["youtube"]
    assert refused["video"] is None and refused["problem"]["code"] == "watch.link.limit"


def test_a_pasted_link_cannot_be_looked_up_without_search(check, monkeypatch):
    monkeypatch.setattr(yt_api, "resolve_video", lambda *a: pytest.fail("search is off"))
    _exec("UPDATE users SET yt_search_enabled = 0")
    assert check(f"youtu.be/{FOREIGN}")["youtube"]["problem"]["code"] == "watch.link.unavailable"


def test_a_pasted_link_to_a_blocked_or_missing_video_says_so(check, monkeypatch):
    monkeypatch.setattr(yt_api, "resolve_video", lambda *a: None)
    assert check(f"youtu.be/{FOREIGN}")["youtube"]["problem"]["code"] == "watch.link.not_found"

    _exec("INSERT INTO yt_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'Blender', ?)",
          (CH, db.now_iso()))
    assert check(f"youtu.be/{VID}")["youtube"]["problem"]["code"] == "watch.link.blocked"


def test_a_pasted_link_asks_for_the_video_or_its_channel_without_the_certificate(kid, check, monkeypatch):
    """Asking needs no certificate (owner decision 2026-10-29): only watching does."""
    _youtube_knows(monkeypatch, [])
    _exec("UPDATE devices SET bump_enabled = 0")
    check(f"youtu.be/{FOREIGN}")
    ask = lambda kind, target: kid["client"].post(  # noqa: E731
        "/kids/api/v1/youtube/requests", json={"kind": kind, "target_id": target}, headers=KIDS_HEADERS)

    assert ask("video", FOREIGN).status_code == 201
    assert ask("channel", OTHER_CH).status_code == 201
    assert ask("live", OTHER_CH).status_code == 400, "only a video or a channel"
    assert ask("video", VID).get_json()["error"]["code"] == "watch.request.already_approved"
    answer = check(f"youtu.be/{FOREIGN}")["youtube"]["video"]
    assert answer["requested"] and answer["channel_requested"]

    _exec("UPDATE users SET youtube_stage = 'kids'")
    assert check(f"youtu.be/{FOREIGN}")["youtube"] is None, "only with Curated YouTube"
    assert ask("video", FOREIGN).get_json()["error"]["code"] == "kids.youtube.off"


# ---- why a video didn't play: Restricted Mode (internal #336) ----

def _embed_row(device_id, reason, video_id=VID, *, domain="www.youtube-nocookie.com", secs_ago=30):
    _exec("INSERT INTO access_log (ts, username, domain, path, series_id, allowed, reason, device_id) "
          "VALUES (?, 'kid', ?, ?, ?, 1, ?, ?)",
          (db.iso_secs_ago(secs_ago), domain, f"/embed/{video_id}", video_id, reason, device_id))


def _restricted_pair(device_id, video_id=VID, secs_ago=30):
    """What the proxy writes for a video opened at Restricted Mode's address."""
    _embed_row(device_id, "yt_channel_approved", video_id, secs_ago=secs_ago)
    _embed_row(device_id, "yt_restricted_mode", video_id, domain="restrictmoderate.youtube.com", secs_ago=secs_ago)


def _problem(kid, video_id=VID):
    return kid["client"].get(f"/watch/api/v1/videos/{video_id}/problem")


def test_a_failed_video_is_explained_when_the_device_opened_it_through_restricted_mode(kid):
    assert _problem(kid).get_json() == {"video_id": VID, "restricted_mode": False}
    _restricted_pair(kid["device_id"])
    assert _problem(kid).get_json() == {"video_id": VID, "restricted_mode": True}
    # Any video: a repeated tap of another one writes no row of its own.
    assert _problem(kid, VID2).get_json()["restricted_mode"] is True


def test_a_later_video_at_youtubes_usual_address_ends_it(kid):
    _restricted_pair(kid["device_id"], secs_ago=60)
    _embed_row(kid["device_id"], "yt_channel_approved", VID2, secs_ago=10)
    assert _problem(kid).get_json()["restricted_mode"] is False


@pytest.mark.parametrize("reason", ["yt_bad_referer", "yt_unapproved_play"])
def test_rows_that_dont_say_which_address_was_used_leave_it_as_it_was(kid, reason):
    _restricted_pair(kid["device_id"], secs_ago=60)
    _embed_row(kid["device_id"], reason, VID2, secs_ago=10)
    assert _problem(kid).get_json()["restricted_mode"] is True


def test_restricted_mode_seen_long_ago_or_on_another_device_says_nothing(kid):
    _restricted_pair(kid["device_id"], secs_ago=youtube_watch.RESTRICTED_MODE_WINDOW_SECONDS + 60)
    other = _exec("INSERT INTO devices (mac_address, created_at) VALUES ('02:00:00:00:00:09', ?)", (db.now_iso(),))
    _restricted_pair(other)
    assert _problem(kid).get_json()["restricted_mode"] is False


def test_the_problem_check_is_for_curated_viewers_and_real_video_ids(kid):
    assert _problem(kid, "not-a-video-id-at-all").status_code == 404
    _exec("UPDATE users SET youtube_stage = NULL")
    resp = _problem(kid)
    assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "watch.not_curated"
