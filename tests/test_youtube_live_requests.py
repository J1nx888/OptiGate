"""internal #310: kids ask for live streams from channels already approved for
them, and live streams are on per person. The test client's address is
127.0.0.1, bound to Sam's tablet; Alex has the same channel on another
device."""
from __future__ import annotations

import pytest

import db
import yt_api
import yt_policy

CH = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
LIVE, SOON, PAST = "liveAAAAAAA", "soonAAAAAAA", "pastAAAAAAA"
WATCH = "/watch/api/v1"
BASE = "/api/v1/integrations/youtube"
HEADERS = {"X-OptiGate-Watch": "1"}


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, params).lastrowid
    finally:
        conn.close()


def _q(sql, params=()):
    conn = db.get_conn()
    try:
        return [tuple(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def _person(name, mac, ip=None):
    now = db.now_iso()
    uid = _exec("INSERT INTO users (username, display_name, password_hash, youtube_stage, created_at) "
                "VALUES (?, ?, 'x', 'curated', ?)", (name.lower(), name, now))
    did = _exec("INSERT INTO devices (mac_address, user_id, bump_enabled, is_authenticated, created_at) "
                "VALUES (?, ?, 1, 1, ?)", (mac, uid, now))
    if ip:
        _exec("INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, "
              "source, active) VALUES (?, ?, ?, ?, ?, 'snapshot', 1)", (did, mac, ip, now, now))
    return uid


@pytest.fixture
def home(signed_in, monkeypatch):
    """Sam (this client) and Alex both have the channel; its live streams
    are off for both. A key is set; YouTube's API is faked per test."""
    monkeypatch.delenv("DASHBOARD_URL", raising=False)
    now = db.now_iso()
    _exec("INSERT INTO settings (key, value) VALUES ('yt_enabled', '1')")
    _exec("INSERT INTO settings (key, value) VALUES ('yt_api_key', ?)", ("AIza" + "k" * 35,))
    sam = _person("Sam", "02:00:00:00:00:01", "127.0.0.1")
    alex = _person("Alex", "02:00:00:00:00:02")
    _exec("INSERT INTO yt_channels (channel_id, title, everyone, approved_at, last_synced_at) "
          "VALUES (?, 'Space Kids', 1, ?, ?)", (CH, now, now))
    _exec("UPDATE yt_channels SET banner_url = ''")
    return {"sam": sam, "alex": alex, "admin": signed_in, "kid": signed_in.client}


def _fake_youtube(monkeypatch, calls):
    """The channel's live playlist holds one stream on air, one coming up
    and one recording."""
    def playlist(conn, playlist_id, page_token=None, *, purpose="sync"):
        calls.append(("playlist", playlist_id, purpose))
        return [LIVE, SOON, PAST], None

    def videos(conn, ids, *, purpose):
        calls.append(("videos", tuple(ids), purpose))
        states = {LIVE: "live", SOON: "upcoming", PAST: None}
        return [{"video_id": v, "channel_id": CH, "channel_title": "Space Kids", "title": f"Stream {v}",
                 "thumbnail_url": None, "published_at": "2026-10-20T10:00:00Z", "duration_seconds": None,
                 "embeddable": 1, "made_for_kids": None, "is_short": 0, "last_synced_at": db.now_iso(),
                 "live_state": states[v], "live_starts_at": "2026-10-24T19:00:00Z"} for v in ids]

    monkeypatch.setattr(yt_api, "playlist_video_ids", playlist)
    monkeypatch.setattr(yt_api, "get_videos", videos)


def _check(home):
    return home["kid"].post(f"{WATCH}/channels/{CH}/live-check", json={}, headers=HEADERS)


# ---- the kid looks ----

def test_a_channel_with_live_off_offers_a_check_that_finds_streams_on_air_and_coming_up(home, monkeypatch):
    calls = []
    _fake_youtube(monkeypatch, calls)
    channel = home["kid"].get(f"{WATCH}/channels/{CH}").get_json()["channel"]
    assert channel["live_off"] is True and channel["live_requested"] is False

    body = _check(home).get_json()

    assert [s["video_id"] for s in body["streams"]] == [LIVE, SOON], "on air first; a recording isn't listed"
    assert body["streams"][0]["approved"] is False and body["streams"][0]["requested"] is False
    assert calls == [("playlist", "UULV" + CH[2:], "resolve"), ("videos", (LIVE, SOON, PAST), "resolve")]
    assert home["kid"].get(f"{WATCH}/channels/{CH}").get_json()["live"] == [], "still not on the page"


def test_a_check_from_the_last_few_minutes_is_reused_by_anyone(home, monkeypatch):
    calls = []
    _fake_youtube(monkeypatch, calls)
    _check(home)
    _check(home)
    assert len(calls) == 2, "one look (two calls), then the stored answer"


def test_each_person_gets_a_few_checks_a_day(home, monkeypatch):
    calls = []
    _fake_youtube(monkeypatch, calls)
    old = db.iso_secs_ago(60 * 60)
    for _ in range(10):
        _exec("INSERT INTO yt_live_checks (user_id, channel_id, checked_at) VALUES (?, 'UCother', ?)",
              (home["sam"], old))

    resp = _check(home)

    assert resp.status_code == 429 and resp.get_json()["error"]["code"] == "watch.live.limit"
    assert calls == []


def test_no_check_once_most_of_the_days_quota_is_used(home, monkeypatch):
    _fake_youtube(monkeypatch, fail := [])
    monkeypatch.setattr(yt_api, "units_used", lambda conn, day=None: yt_api.daily_limit(conn))
    resp = _check(home)
    assert resp.status_code == 503 and resp.get_json()["error"]["code"] == "watch.live.unavailable"
    assert fail == []


def test_no_check_for_a_channel_that_isnt_approved_or_is_blocked(home, monkeypatch):
    _fake_youtube(monkeypatch, calls := [])
    resp = home["kid"].post(f"{WATCH}/channels/UCaaaaaaaaaaaaaaaaaaaaaa/live-check", json={}, headers=HEADERS)
    assert resp.status_code == 404

    _exec("INSERT INTO yt_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'x', ?)",
          (CH, db.now_iso()))
    assert _check(home).status_code == 404
    assert calls == []


def test_nothing_while_youtube_is_off_for_the_kid(home, monkeypatch):
    _fake_youtube(monkeypatch, calls := [])
    _exec("UPDATE users SET youtube_stage = NULL WHERE id = ?", (home["sam"],))
    assert _check(home).status_code == 403
    assert calls == []


def test_the_check_is_a_json_post_from_the_watch_page_only(home, monkeypatch):
    _fake_youtube(monkeypatch, calls := [])
    assert home["kid"].get(f"{WATCH}/channels/{CH}/live-check").status_code == 405
    assert home["kid"].post(f"{WATCH}/channels/{CH}/live-check", data="x", headers=HEADERS).status_code in (403, 415)
    assert calls == []


# ---- the kid asks ----

def _ask(home, kind, target):
    return home["kid"].post(f"{WATCH}/requests", json={"kind": kind, "target_id": target}, headers=HEADERS)


def _waiting(kind, target):
    return _q("SELECT id, live_state FROM yt_requests WHERE kind = ? AND target_id = ? AND status = 'pending'",
              (kind, target))


def test_asking_for_one_stream_keeps_that_it_was_live(home, monkeypatch):
    _fake_youtube(monkeypatch, [])
    _check(home)

    assert _ask(home, "video", LIVE).status_code == 201
    assert _ask(home, "video", SOON).status_code == 201

    assert _waiting("video", LIVE)[0][1] == "live" and _waiting("video", SOON)[0][1] == "upcoming"
    streams = _check(home).get_json()["streams"]
    assert [s["requested"] for s in streams] == [True, True]


def test_allowing_one_stream_plays_it_without_turning_live_on(home, monkeypatch):
    _fake_youtube(monkeypatch, [])
    _check(home)
    _ask(home, "video", LIVE)
    (request_id, _), = _waiting("video", LIVE)

    resp = home["admin"].post(f"{BASE}/requests/{request_id}/decision", json={"action": "approve_video"})

    assert resp.status_code == 200, resp.get_json()
    assert home["kid"].get(f"{WATCH}/videos/{LIVE}").get_json()["playable"] is True
    assert home["kid"].get(f"{WATCH}/videos/{SOON}").get_json()["reason"] == "yt_live_not_included"
    assert _q("SELECT COUNT(*) FROM yt_live_access") == [(0,)]


def test_asking_for_all_live_streams_needs_the_channel_and_is_refused_once_on(home):
    assert _ask(home, "live", "UCaaaaaaaaaaaaaaaaaaaaaa").status_code == 404, "never seen"
    _exec("INSERT INTO yt_channels (channel_id, title, everyone, approved_at) "
          "VALUES ('UCbbbbbbbbbbbbbbbbbbbbbb', 'Not Sams', 0, ?)", (db.now_iso(),))
    resp = _ask(home, "live", "UCbbbbbbbbbbbbbbbbbbbbbb")
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "watch.request.channel_first"

    assert _ask(home, "live", CH).status_code == 201
    assert home["kid"].get(f"{WATCH}/channels/{CH}").get_json()["channel"]["live_requested"] is True

    _exec("INSERT INTO yt_live_access (channel_id, everyone) VALUES (?, 1)", (CH,))
    _exec("DELETE FROM yt_requests")
    resp = _ask(home, "live", CH)
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "watch.request.already_approved"


def test_a_blocked_channels_live_streams_cant_be_asked_for(home):
    _exec("INSERT INTO yt_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'x', ?)",
          (CH, db.now_iso()))
    assert _ask(home, "live", CH).status_code == 403


def test_allowing_all_live_streams_reaches_the_asker_only_by_default(home, monkeypatch):
    _fake_youtube(monkeypatch, [])
    _check(home)
    _ask(home, "live", CH)
    (request_id, _), = _waiting("live", CH)

    resp = home["admin"].post(f"{BASE}/requests/{request_id}/decision",
                              json={"action": "approve_live", "note": "Enjoy"})

    assert resp.status_code == 200, resp.get_json()
    assert _q("SELECT user_id FROM yt_live_users") == [(home["sam"],)]
    assert _q("SELECT include_live FROM yt_channels") == [(1,)]
    assert home["kid"].get(f"{WATCH}/videos/{LIVE}").get_json()["playable"] is True
    assert _q("SELECT kind, note FROM integration_news WHERE user_id = ?", (home["sam"],)) == [("live", "Enjoy")]
    assert _q("SELECT COUNT(*) FROM integration_news WHERE user_id = ?", (home["alex"],)) == [(0,)]


def test_the_parent_can_widen_a_live_answer_to_everyone_who_has_the_channel(home):
    _ask(home, "live", CH)
    (request_id, _), = _waiting("live", CH)
    home["admin"].post(f"{BASE}/requests/{request_id}/decision",
                       json={"action": "approve_live", "access": {"is_global": True}})
    assert _q("SELECT everyone FROM yt_live_access") == [(1,)]


def test_a_stream_request_can_be_answered_with_all_live_streams(home, monkeypatch):
    _fake_youtube(monkeypatch, [])
    _check(home)
    _ask(home, "video", SOON)
    (request_id, _), = _waiting("video", SOON)
    home["admin"].post(f"{BASE}/requests/{request_id}/decision", json={"action": "approve_live"})
    assert _q("SELECT user_id FROM yt_live_users") == [(home["sam"],)]


def test_an_ordinary_video_request_cant_be_answered_with_live(home):
    _exec("INSERT INTO yt_videos (video_id, channel_id, title, is_short, embeddable, last_synced_at) "
          "VALUES ('plainVIDEO1', 'UCzzzzzzzzzzzzzzzzzzzzzz', 'Plain', 0, 1, ?)", (db.now_iso(),))
    _ask(home, "video", "plainVIDEO1")
    (request_id, _), = _waiting("video", "plainVIDEO1")
    resp = home["admin"].post(f"{BASE}/requests/{request_id}/decision", json={"action": "approve_live"})
    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "youtube.request.bad_action"


def test_live_requests_wait_at_the_top_of_the_parents_list(home, monkeypatch):
    _fake_youtube(monkeypatch, [])
    _check(home)
    _ask(home, "live", CH)
    _exec("INSERT INTO yt_videos (video_id, channel_id, title, is_short, embeddable, last_synced_at) "
          "VALUES ('plainVIDEO1', 'UCzzzzzzzzzzzzzzzzzzzzzz', 'Plain', 0, 1, ?)", (db.now_iso(),))
    _ask(home, "video", "plainVIDEO1")

    requests = home["admin"].get(BASE).get_json()["requests"]

    assert [r["kind"] for r in requests] == ["live", "video"], "the newer ordinary request comes second"


def test_an_unanswered_upcoming_stream_request_lapses_a_day_after_it_starts(home, monkeypatch):
    _fake_youtube(monkeypatch, [])
    _check(home)
    _ask(home, "video", SOON)
    _ask(home, "video", LIVE)
    _exec("UPDATE yt_requests SET live_starts_at = ?", (db.iso_secs_ago(25 * 60 * 60),))

    mine = home["kid"].get(f"{WATCH}/requests").get_json()["items"]

    by_id = {r["target_id"]: r for r in mine}
    assert (by_id[SOON]["status"], by_id[SOON]["expired"], by_id[SOON]["parent_note"]) == ("declined", True, None)
    assert by_id[LIVE]["status"] == "pending", "asked while live: its recording can still be approved"


# ---- the parent sets who ----

def test_live_on_for_one_person_shows_streams_to_them_only(home, monkeypatch):
    _fake_youtube(monkeypatch, [])
    _check(home)
    home["admin"].put(f"{BASE}/channels/{CH}/live",
                      json={"access": {"is_global": False, "user_ids": [home["alex"]]}})

    assert home["kid"].get(f"{WATCH}/channels/{CH}").get_json()["live"] == []
    assert home["kid"].get(f"{WATCH}/channels/{CH}").get_json()["channel"]["live_off"] is True

    home["admin"].put(f"{BASE}/channels/{CH}/live",
                      json={"access": {"is_global": False, "user_ids": [home["alex"], home["sam"]]}})
    assert [v["video_id"] for v in home["kid"].get(f"{WATCH}/channels/{CH}").get_json()["live"]] == [LIVE, SOON]


def test_a_persons_page_lists_their_channels_and_why_live_is_on(home):
    sam = home["sam"]
    body = home["admin"].get(f"/api/v1/users/{sam}").get_json()
    assert body["youtube_live"] == [{"channel_id": CH, "title": "Space Kids", "live": None}]
    assert body["youtube_search"] == {"on": False, "daily_limit": 10}

    resp = home["admin"].put(f"{BASE}/people/{sam}/live/{CH}", json={"on": True})
    assert resp.get_json()["notice"]["code"] == "youtube.person.live_on"
    assert home["admin"].get(f"/api/v1/users/{sam}").get_json()["youtube_live"][0]["live"] == "person"

    home["admin"].put(f"{BASE}/people/{sam}/live/{CH}", json={"on": False})
    assert _q("SELECT COUNT(*) FROM yt_live_access") == [(0,)]

    _exec("INSERT INTO yt_live_access (channel_id, everyone) VALUES (?, 1)", (CH,))
    assert home["admin"].get(f"/api/v1/users/{sam}").get_json()["youtube_live"][0]["live"] == "everyone"


def test_a_persons_page_says_nothing_about_live_while_youtube_is_off_for_them(home):
    _exec("UPDATE users SET youtube_stage = NULL WHERE id = ?", (home["alex"],))
    assert home["admin"].get(f"/api/v1/users/{home['alex']}").get_json()["youtube_live"] is None


# ---- existing installs ----

def test_a_channel_with_live_on_before_the_change_keeps_it_for_exactly_who_has_it(conn):
    now = db.now_iso()
    uid = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                       "VALUES ('sam', 'Sam', 'x', ?)", (now,)).lastrowid
    conn.execute("INSERT INTO yt_channels (channel_id, title, everyone, approved_at, include_live) "
                 "VALUES (?, 'On', 0, ?, 1)", (CH, now))
    conn.execute("INSERT INTO yt_channel_users (channel_id, user_id) VALUES (?, ?)", (CH, uid))
    conn.execute("INSERT INTO yt_channels (channel_id, title, everyone, approved_at, include_live) "
                 "VALUES ('UCbbbbbbbbbbbbbbbbbbbbbb', 'Off', 1, ?, 0)", (now,))
    conn.execute("DELETE FROM settings WHERE key = 'yt_live_access_migrated'")

    conn.execute("PRAGMA user_version = 0")  # an older database
    db.init_db(conn)

    assert [tuple(r) for r in conn.execute("SELECT channel_id, everyone FROM yt_live_access")] == [(CH, 0)]
    assert [tuple(r) for r in conn.execute("SELECT channel_id, user_id FROM yt_live_users")] == [(CH, uid)]


def test_an_older_request_table_is_rebuilt_to_take_live_requests_and_keeps_its_rows(conn):
    conn.executescript("""
        DROP TABLE yt_requests;
        CREATE TABLE yt_requests (
            id INTEGER PRIMARY KEY, user_id INTEGER, device_id INTEGER,
            kind TEXT NOT NULL CHECK (kind IN ('video', 'channel')), target_id TEXT NOT NULL,
            title TEXT NOT NULL, channel_id TEXT, channel_title TEXT, thumbnail_url TEXT,
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'declined')),
            parent_note TEXT, created_at TEXT NOT NULL, decided_at TEXT,
            kid_dismissed INTEGER NOT NULL DEFAULT 0, declined_by_block INTEGER NOT NULL DEFAULT 0);
        INSERT INTO yt_requests (id, kind, target_id, title, created_at)
            VALUES (7, 'video', 'aqz-KE-bpKQ', 'Kept', '2026-10-01T00:00:00Z');
    """)

    conn.execute("PRAGMA user_version = 0")  # an older database
    db.init_db(conn)

    assert [tuple(r) for r in conn.execute("SELECT id, title, live_state, expired FROM yt_requests")] == [
        (7, "Kept", None, 0)]
    conn.execute("INSERT INTO yt_requests (kind, target_id, title, created_at) VALUES ('live', ?, 'x', 'now')", (CH,))
    indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE tbl_name = 'yt_requests'")}
    assert {"idx_yt_requests_status", "idx_yt_requests_target"} <= indexes


def test_the_proxy_and_the_watch_page_agree_about_a_persons_live_streams(home, monkeypatch):
    """The page lists a stream exactly when the proxy would play it."""
    _fake_youtube(monkeypatch, [])
    _check(home)
    home["admin"].put(f"{BASE}/channels/{CH}/live", json={"access": {"is_global": False, "user_ids": [home["sam"]]}})
    conn = db.get_conn()
    try:
        sam_device = conn.execute("SELECT * FROM devices WHERE user_id = ?", (home["sam"],)).fetchone()
        alex_device = conn.execute("SELECT * FROM devices WHERE user_id = ?", (home["alex"],)).fetchone()
        assert yt_policy.decide_video(conn, sam_device, LIVE).allowed is True
        assert yt_policy.decide_video(conn, alex_device, LIVE).allowed is False
    finally:
        conn.close()
