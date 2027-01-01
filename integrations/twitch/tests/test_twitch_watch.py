"""The Watch page's Twitch section, step B8a of internal #152: its API
(watch.py, kids.py), OptiGate's copy of the embed script
(player_script.py), the watch log's new columns (migrate.py) and the
block page's words for a refused player. The test client's address is
127.0.0.1, bound here to a kid's tablet."""
from __future__ import annotations

import html
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import db
import integration_switch as switch
from og_integrations.twitch import admin, migrate, player_script
from og_integrations.twitch.player_script import PlayerScript, ScriptError

TWITCH = "twitch"
API = "/watch/api/v1/twitch"
HEADERS = {"X-OptiGate-Watch": "1"}
CHANNEL, OFFLINE, LABELLED, SOMEONE_ELSES = "1001", "1002", "1003", "1004"
GAME, BLOCKED_GAME = "509658", "29452"
SCRIPT = b'!function(){e.Twitch={Player:class{getChannel(){return this._s.channelName}}}}();'


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, params).lastrowid
    finally:
        conn.close()


def _channel(channel_id, name, *, user_id=None):
    _exec("INSERT INTO tw_channels (channel_id, login, display_name, picture_url, approved_at) "
          "VALUES (?, ?, ?, ?, ?)",
          (channel_id, name.lower(), name, f"https://static-cdn.jtvnw.net/{channel_id}.png", db.now_iso()))
    if user_id is not None:
        _exec("INSERT INTO tw_channel_users (channel_id, user_id) VALUES (?, ?)", (channel_id, user_id))


def _live(channel_id, *, live=True, stream_id="s1", category=(GAME, "Just Chatting"), labels=(), checked=None):
    _exec("INSERT OR REPLACE INTO tw_live (channel_id, live, stream_id, started_at, title, category_id, "
          "category_name, labels, checked_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
          (channel_id, int(live), stream_id if live else None, db.now_iso() if live else None,
           f"Stream {stream_id}" if live else None, category[0] if category else None,
           category[1] if category else None, json.dumps(list(labels)), checked or db.now_iso()))


@pytest.fixture
def kid(api_app, monkeypatch):
    """Twitch on for one kid with one tablet. Three channels approved for
    them: one live and fine, one offline, one live with a label they
    aren't allowed; a fourth approved for someone else."""
    monkeypatch.delenv("DASHBOARD_URL", raising=False)
    now = db.now_iso()
    uid = _exec("INSERT INTO users (username, display_name, password_hash, created_at) "
                "VALUES ('kid', 'Kid', 'x', ?)", (now,))
    other = _exec("INSERT INTO users (username, display_name, password_hash, created_at) "
                  "VALUES ('sib', 'Sib', 'x', ?)", (now,))
    did = _exec("INSERT INTO devices (mac_address, user_id, bump_enabled, is_authenticated, created_at) "
                "VALUES ('02:00:00:00:00:01', ?, 1, 1, ?)", (uid, now))
    _exec("INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, "
          "source, active) VALUES (?, '02:00:00:00:00:01', '127.0.0.1', ?, ?, 'snapshot', 1)", (did, now, now))
    conn = db.get_conn()
    try:
        with db.transaction(conn):
            switch.set_enabled(conn, TWITCH, True)
            switch.set_person(conn, TWITCH, uid, True)
        conn.execute("INSERT INTO tw_labels (label_id, name, read_at) VALUES ('MatureGame', 'Mature-rated game', ?)",
                     (now,))
    finally:
        conn.close()
    _channel(CHANNEL, "Zed", user_id=uid)
    _channel(OFFLINE, "Amy", user_id=uid)
    _channel(LABELLED, "Bo", user_id=uid)
    _channel(SOMEONE_ELSES, "Cy", user_id=other)
    _live(CHANNEL)
    _live(OFFLINE, live=False)
    _live(LABELLED, stream_id="s3", labels=("MatureGame",))
    _live(SOMEONE_ELSES, stream_id="s4")
    return {"user_id": uid, "device_id": did, "client": api_app.test_client()}


def _get(kid, path):
    return kid["client"].get(API + path)


def _post(kid, path, body=None, headers=HEADERS):
    return kid["client"].post(API + path, json=body or {}, headers=headers)


def _code(resp):
    return resp.get_json()["error"]["code"]


# ---- who gets the section ----

def test_me_reports_the_section_beside_youtube(kid):
    me = kid["client"].get("/watch/api/v1/me").get_json()
    assert me["integrations"]["twitch"] == {"available": True, "reason": None, "blocked_by": None}
    _exec("DELETE FROM integration_people")
    me = kid["client"].get("/watch/api/v1/me").get_json()
    assert me["integrations"]["twitch"]["reason"] == "not_curated"


def test_the_kids_dashboard_tile_opens_the_twitch_tab(kid):
    from services.kid_home import KidDevice, ServiceTiles
    conn = db.get_conn()
    try:
        tiles = ServiceTiles(conn, KidDevice.at(conn, "127.0.0.1")).to_json()
    finally:
        conn.close()
    assert [(t["key"], t["url"], t["external"]) for t in tiles if t["key"] == TWITCH] == [
        (TWITCH, "/watch#twitch", False)]


@pytest.mark.parametrize("change, code", [
    ("DELETE FROM integration_people", "twitch.watch.not_on"),
    ("UPDATE settings SET value = '0' WHERE key = 'twitch_enabled'", "twitch.watch.not_on"),
    ("UPDATE devices SET bump_enabled = 0", "watch.needs_bump"),
])
def test_nothing_for_a_device_twitch_isnt_on_for(kid, change, code):
    _exec(change)
    for path in ("/channels", f"/channels/{CHANNEL}", "/requests"):
        resp = _get(kid, path)
        assert resp.status_code == 403 and _code(resp) == code


def test_nothing_while_a_category_blocks_twitch_for_the_kid(kid):
    cid = _exec("INSERT INTO categories (name, is_global, created_at) VALUES ('Streaming', 0, ?)", (db.now_iso(),))
    _exec("INSERT INTO category_domains (category_id, pattern, source, created_at) "
          "VALUES (?, 'www\\.twitch\\.tv', 'manual', ?)", (cid, db.now_iso()))
    _exec("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (cid, kid["user_id"]))
    resp = _get(kid, "/channels")
    assert resp.status_code == 403 and _code(resp) == "twitch.watch.blocked_now"
    me = kid["client"].get("/watch/api/v1/me").get_json()
    assert me["integrations"]["twitch"]["blocked_by"] == {"kind": "category", "name": "Streaming"}


# ---- the channels ----

def test_channels_lists_the_kids_own_playable_first(kid):
    body = _get(kid, "/channels").get_json()
    assert body["poll_seconds"] == 60
    assert [c["display_name"] for c in body["channels"]] == ["Zed", "Bo", "Amy"], "Cy is someone else's"
    zed, bo, amy = body["channels"]
    assert zed == {
        "channel_id": CHANNEL, "login": "zed", "display_name": "Zed",
        "picture_url": "https://static-cdn.jtvnw.net/1001.png", "live": True, "title": "Stream s1",
        "category_name": "Just Chatting", "no_category": False, "playable": True, "reason": None,
        "labels": [], "category": None, "can_ask": False, "asked": None,
    }
    assert (bo["playable"], bo["reason"], bo["labels"], bo["can_ask"]) == (
        False, "tw_label_refused", ["Mature-rated game"], True)
    assert (amy["live"], amy["reason"], amy["title"], amy["can_ask"]) == (False, "tw_not_live", None, False)


def test_a_channel_the_poll_hasnt_checked_lately_is_unknown(kid):
    old = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _live(CHANNEL, checked=old)
    zed = _get(kid, f"/channels/{CHANNEL}").get_json()
    assert (zed["live"], zed["playable"], zed["reason"]) == (None, False, "tw_state_unknown")


def test_a_stream_with_no_category_plays_with_the_note(kid):
    _live(CHANNEL, category=None)
    zed = _get(kid, f"/channels/{CHANNEL}").get_json()
    assert zed["playable"] and zed["no_category"] and zed["category_name"] is None


def test_the_poll_turns_to_a_deny_when_the_stream_changes(kid):
    assert _get(kid, f"/channels/{CHANNEL}").get_json()["playable"] is True
    _exec("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('category', ?, 'Shooters', ?)",
          (BLOCKED_GAME, db.now_iso()))
    _live(CHANNEL, category=(BLOCKED_GAME, "Shooters"), labels=("MatureGame",))
    zed = _get(kid, f"/channels/{CHANNEL}").get_json()
    assert (zed["playable"], zed["reason"], zed["category"]) == (False, "tw_category_blocked", "Shooters")
    assert zed["labels"] == ["Mature-rated game"], "everything a parent would have to lift"
    assert zed["can_ask"] is True


def test_the_poll_says_nothing_about_a_channel_that_isnt_the_kids(kid):
    for channel_id in (SOMEONE_ELSES, "999", "zed", "1' OR 1=1"):
        resp = _get(kid, f"/channels/{channel_id}")
        assert resp.status_code == 404 and _code(resp) == "twitch.watch.not_approved"
        assert resp.get_json()["error"]["params"] == {}


def test_a_blocked_channel_is_said_so_and_cant_be_asked_for(kid):
    _exec("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'Zed', ?)",
          (CHANNEL, db.now_iso()))
    zed = _get(kid, f"/channels/{CHANNEL}").get_json()
    assert (zed["playable"], zed["reason"], zed["live"], zed["can_ask"]) == (
        False, "tw_blocked_by_parent", True, False)
    resp = _post(kid, "/requests", {"kind": "stream", "channel_id": CHANNEL})
    assert resp.status_code == 403 and _code(resp) == "watch.request.blocked"


# ---- asking for one stream ----

def test_asking_for_a_refused_stream_copies_what_refused_it(kid):
    resp = _post(kid, "/requests", {"kind": "stream", "channel_id": LABELLED})
    assert resp.status_code == 201 and resp.get_json()["notice"]["code"] == "watch.request.sent"
    row = dict(db.get_conn().execute("SELECT * FROM tw_requests").fetchone())
    assert (row["kind"], row["target_id"], row["title"], row["channel_id"], row["channel_title"], row["login"]) == (
        "stream", "s3", "Stream s3", LABELLED, "Bo", "bo")
    assert (json.loads(row["labels"]), row["category_id"], row["user_id"]) == (["MatureGame"], None, kid["user_id"])

    assert _get(kid, f"/channels/{LABELLED}").get_json()["asked"] == "pending"
    again = _post(kid, "/requests", {"kind": "stream", "channel_id": LABELLED})
    assert again.get_json()["notice"]["code"] == "watch.request.already_pending"
    items = _get(kid, "/requests").get_json()["items"]
    assert [(i["kind"], i["channel_title"], i["labels"], i["status"]) for i in items] == [
        ("stream", "Bo", ["Mature-rated game"], "pending")]


def test_the_kids_dashboard_counts_the_kids_waiting_requests(kid):
    from services.kid_home import KidDevice, KidRequests
    _post(kid, "/requests", {"kind": "stream", "channel_id": LABELLED})
    conn = db.get_conn()
    try:
        # Someone else's request and an answered one aren't counted.
        conn.execute("INSERT INTO tw_requests (user_id, kind, target_id, title, created_at) "
                     "SELECT id, 'channel', '9', 'X', ? FROM users WHERE username = 'sib'", (db.now_iso(),))
        conn.execute("INSERT INTO tw_requests (user_id, kind, target_id, title, status, created_at) "
                     "VALUES (?, 'channel', '8', 'Y', 'declined', ?)", (kid["user_id"], db.now_iso()))
        conn.commit()
        waiting = KidRequests(conn, KidDevice.at(conn, "127.0.0.1"), "127.0.0.1").to_json()["integration_waiting"]
        assert waiting == {"twitch": 1}
        with db.transaction(conn):
            switch.set_person(conn, TWITCH, kid["user_id"], False)
        assert "integration_waiting" not in KidRequests(conn, KidDevice.at(conn, "127.0.0.1"), "127.0.0.1").to_json()
    finally:
        conn.close()


def test_a_parent_allowing_the_stream_lets_it_play(kid):
    _post(kid, "/requests", {"kind": "stream", "channel_id": LABELLED})
    conn = db.get_conn()
    try:
        request_id = conn.execute("SELECT id FROM tw_requests").fetchone()[0]
        admin.decide_request(conn, request_id, "allow_stream")
    finally:
        conn.close()
    bo = _get(kid, f"/channels/{LABELLED}").get_json()
    assert (bo["playable"], bo["asked"]) == (True, "approved")
    _live(LABELLED, stream_id="s5", labels=("MatureGame",))
    assert _get(kid, f"/channels/{LABELLED}").get_json()["playable"] is False, "the next stream is refused again"


def test_a_category_request_names_the_labels_too(kid):
    _exec("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('category', ?, 'Shooters', ?)",
          (BLOCKED_GAME, db.now_iso()))
    _live(LABELLED, stream_id="s3", category=(BLOCKED_GAME, "Shooters"), labels=("MatureGame",))
    _post(kid, "/requests", {"kind": "stream", "channel_id": LABELLED})
    row = db.get_conn().execute("SELECT labels, category_id, category_name FROM tw_requests").fetchone()
    assert (json.loads(row[0]), row[1], row[2]) == (["MatureGame"], BLOCKED_GAME, "Shooters")


@pytest.mark.parametrize("channel_id, status, code", [
    (CHANNEL, 409, "watch.request.already_approved"),
    (OFFLINE, 409, "twitch.watch.cannot_ask"),
    (SOMEONE_ELSES, 404, "twitch.watch.not_approved"),
])
def test_nothing_to_ask_for(kid, channel_id, status, code):
    resp = _post(kid, "/requests", {"kind": "stream", "channel_id": channel_id})
    assert resp.status_code == status and _code(resp) == code
    assert db.get_conn().execute("SELECT COUNT(*) FROM tw_requests").fetchone()[0] == 0


def test_a_channel_request_needs_search(kid):
    """Channels are asked for from search (B9, test_twitch_search.py),
    which is off by default."""
    resp = _post(kid, "/requests", {"kind": "channel", "channel_id": SOMEONE_ELSES})
    assert resp.status_code == 403 and _code(resp) == "twitch.search.disabled"
    assert _post(kid, "/requests", {"kind": "video", "channel_id": CHANNEL}).status_code == 400


def test_a_kid_clears_only_their_own_requests(kid):
    _post(kid, "/requests", {"kind": "stream", "channel_id": LABELLED})
    request_id = db.get_conn().execute("SELECT id FROM tw_requests").fetchone()[0]
    _exec("UPDATE tw_requests SET user_id = (SELECT id FROM users WHERE username = 'sib')")
    resp = _post(kid, f"/requests/{request_id}/cancel")
    assert resp.status_code == 404 and _code(resp) == "watch.request.not_found"
    _exec("UPDATE tw_requests SET user_id = ?", (kid["user_id"],))
    assert _post(kid, f"/requests/{request_id}/cancel").status_code == 200
    assert _get(kid, "/requests").get_json()["items"] == []


def test_writes_need_the_watch_header(kid):
    resp = _post(kid, "/requests", {"kind": "stream", "channel_id": LABELLED}, headers={})
    assert resp.status_code == 403 and _code(resp) == "watch.bad_request"


# ---- the watch log ----

def test_events_are_logged_with_the_stream_and_category(kid):
    assert _post(kid, "/events", {"channel_id": CHANNEL, "event": "play", "position": 12.5}).status_code == 200
    row = db.get_conn().execute("SELECT * FROM tw_watch_events").fetchone()
    assert (row["channel_id"], row["event"], row["position_seconds"], row["stream_id"], row["category_id"],
            row["category_name"], row["user_id"]) == (CHANNEL, "play", 12.5, "s1", GAME, "Just Chatting",
                                                      kid["user_id"])


def test_another_channel_in_the_player_goes_on_the_report(kid):
    resp = _post(kid, "/events", {"channel_id": CHANNEL, "event": "unapproved", "shown": "raidtarget"})
    assert resp.status_code == 200
    log = db.get_conn().execute("SELECT * FROM access_log").fetchone()
    assert (log["reason"], log["domain"], log["path"], log["series_id"], log["user_id"]) == (
        "tw_unapproved_play", "player.twitch.tv", "/?channel=raidtarget", "raidtarget", kid["user_id"])


@pytest.mark.parametrize("body", [
    {"channel_id": SOMEONE_ELSES, "event": "play"},
    {"channel_id": "zed", "event": "play"},
    {"channel_id": CHANNEL, "event": "seek"},
    {"channel_id": CHANNEL, "event": "unapproved", "shown": "https://evil.example/"},
])
def test_events_for_anything_else_are_refused(kid, body):
    assert _post(kid, "/events", body).status_code == 400
    assert db.get_conn().execute("SELECT COUNT(*) FROM tw_watch_events").fetchone()[0] == 0


def test_the_watch_log_and_requests_gain_their_columns_on_an_older_database(tmp_path):
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE tw_watch_events (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, device_id INTEGER, "
                 "user_id INTEGER, channel_id TEXT NOT NULL, event TEXT NOT NULL, position_seconds REAL)")
    conn.execute("CREATE TABLE tw_requests (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, target_id TEXT NOT NULL, "
                 "title TEXT NOT NULL)")
    migrate.migrate(conn)
    migrate.migrate(conn)
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(tw_watch_events)")]
    assert columns[-4:] == ["stream_id", "category_id", "category_name", "video_id"]
    assert "login" in [row["name"] for row in conn.execute("PRAGMA table_info(tw_requests)")]


def test_an_older_broadcast_table_gains_the_description(tmp_path):
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE tw_watch_events (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, channel_id TEXT NOT NULL, "
                 "event TEXT NOT NULL)")
    conn.execute("CREATE TABLE tw_requests (id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN "
                 "('channel', 'stream', 'broadcast')), target_id TEXT NOT NULL, title TEXT NOT NULL)")
    conn.execute("CREATE TABLE tw_broadcasts (video_id TEXT PRIMARY KEY, title TEXT NOT NULL)")
    migrate.migrate(conn)
    migrate.migrate(conn)
    assert [row["name"] for row in conn.execute("PRAGMA table_info(tw_broadcasts)")][-1] == "description"


def test_an_older_request_table_is_rebuilt_to_take_broadcast_requests(tmp_path):
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE tw_watch_events (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, channel_id TEXT NOT NULL, "
                 "event TEXT NOT NULL)")
    conn.execute("CREATE TABLE tw_requests (id INTEGER PRIMARY KEY, user_id INTEGER, device_id INTEGER, "
                 "kind TEXT NOT NULL CHECK (kind IN ('channel', 'stream')), target_id TEXT NOT NULL, "
                 "title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', parent_note TEXT, "
                 "created_at TEXT NOT NULL)")
    conn.execute("INSERT INTO tw_requests (id, user_id, kind, target_id, title, status, parent_note, created_at) "
                 "VALUES (7, 3, 'stream', 's1', 'Castle', 'declined', 'Not now', '2026-11-01T10:00:00Z')")
    migrate.migrate(conn)
    migrate.migrate(conn)
    row = conn.execute("SELECT * FROM tw_requests").fetchone()
    assert (row["id"], row["user_id"], row["kind"], row["title"], row["status"], row["parent_note"],
            row["kid_dismissed"]) == (7, 3, "stream", "Castle", "declined", "Not now", 0)
    conn.execute("INSERT INTO tw_requests (kind, target_id, title, created_at) VALUES ('broadcast', '201', 'x', 'now')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO tw_requests (kind, target_id, title, created_at) VALUES ('clip', '1', 'x', 'now')")
    assert [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'tw_requests%'")] == [
        "tw_requests"]


# ---- the embed script ----

class _Fetch:
    def __init__(self, body=SCRIPT):
        self.body = body
        self.calls = 0

    def __call__(self, url):
        assert url == "https://player.twitch.tv/js/embed/v1.js"
        self.calls += 1
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


def _age(conn, hours):
    at = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("UPDATE tw_assets SET fetched_at = ?", (at,))


def test_the_script_is_fetched_once_and_served_unchanged(conn):
    fetch = _Fetch()
    assert PlayerScript(conn, fetch).body() == SCRIPT
    assert PlayerScript(conn, fetch).body() == SCRIPT
    assert fetch.calls == 1


def test_a_changed_script_is_logged(conn):
    PlayerScript(conn, _Fetch()).body()
    _age(conn, 21)
    PlayerScript(conn, _Fetch(SCRIPT + b"//v2")).body()
    events = [r["message"] for r in conn.execute("SELECT message FROM system_events")]
    assert len(events) == 1 and events[0].startswith("Twitch's embed script changed")
    _age(conn, 21)
    PlayerScript(conn, _Fetch(SCRIPT + b"//v2")).body()
    assert conn.execute("SELECT COUNT(*) FROM system_events").fetchone()[0] == 1, "unchanged: not logged"


def test_a_failed_refresh_keeps_the_copy_for_a_day_only(conn):
    PlayerScript(conn, _Fetch()).body()
    _age(conn, 21)
    assert PlayerScript(conn, _Fetch(OSError("unreachable"))).body() == SCRIPT
    _age(conn, 25)
    assert PlayerScript(conn, _Fetch(OSError("unreachable"))).body() is None, "Twitch's terms: 24 hours"


def test_a_script_that_isnt_the_player_is_refused(conn):
    with pytest.raises(ScriptError):
        PlayerScript(conn, _Fetch(b"alert('not the player')")).refresh()
    assert PlayerScript(conn, _Fetch(b"alert('not the player')")).body() is None


def test_the_route_serves_the_copy_to_anyone(kid, monkeypatch):
    monkeypatch.setattr(player_script, "_fetch", _Fetch())
    _exec("DELETE FROM integration_people")
    resp = _get(kid, "/player.js")
    assert resp.status_code == 200 and resp.data == SCRIPT
    assert resp.headers["Content-Type"].startswith("text/javascript")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"


def test_the_route_fetches_nothing_while_twitch_is_off(kid, monkeypatch):
    """internal #463: off, the script was still fetched from Twitch and stored."""
    def fetch_nothing(*args, **kwargs):
        raise AssertionError("fetched while Twitch is off")

    monkeypatch.setattr(player_script, "_fetch", fetch_nothing)
    conn = db.get_conn()
    try:
        with db.transaction(conn):
            switch.set_enabled(conn, TWITCH, False)
    finally:
        conn.close()

    assert _get(kid, "/player.js").status_code == 404
    conn = db.get_conn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM tw_assets").fetchone()[0] == 0
    finally:
        conn.close()


def test_the_route_says_so_when_there_is_no_copy(kid, monkeypatch):
    monkeypatch.setattr(player_script, "_fetch", _Fetch(OSError("unreachable")))
    resp = _get(kid, "/player.js")
    assert resp.status_code == 503 and resp.headers["Cache-Control"] == "no-store"


# ---- the block page ----

@pytest.mark.parametrize("reason, words", [
    ("tw_bad_referer", "This stream didn't start properly."),
    ("tw_label_refused", "This stream can't play right now."),
])
def test_the_block_page_words_a_refused_player(kid, reason, words):
    _exec("INSERT INTO access_log (ts, user_id, username, domain, path, allowed, reason, ip_address) "
          "VALUES (?, ?, 'kid', 'player.twitch.tv', '/', 0, ?, '127.0.0.1')", (db.now_iso(), kid["user_id"], reason))
    body = html.unescape(kid["client"].get("/blocked").get_data(as_text=True))
    assert words in body and "Watch page" in body
    assert "Request approval" not in body and "isn't approved" not in body


# ---- past broadcasts (internal #332 step 4) ----

def _broadcast(video_id, channel_id=CHANNEL, *, days=1, approved=False, **extra):
    row = {"video_id": video_id, "channel_id": channel_id, "title": f"Race {video_id}",
           "created_at": (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "duration_s": 3723, "first_seen": db.now_iso(),
           "thumbnail_url": f"https://static-cdn.jtvnw.net/cf_vods/x/{video_id}/thumb-%{{width}}x%{{height}}.jpg",
           **extra}
    _exec(f"INSERT INTO tw_broadcasts ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
    if approved:
        _exec("INSERT INTO tw_broadcast_approvals (video_id, channel_id, approved_at) VALUES (?, ?, ?)",
              (video_id, channel_id, db.now_iso()))


def test_a_channels_past_broadcasts_newest_first_approved_or_not(kid):
    _broadcast("201", days=3, approved=True)
    _broadcast("202", days=1)
    _broadcast("203", days=2, approved=True)
    _exec("INSERT INTO tw_broadcast_wont_play (video_id, user_id, reported_at) VALUES ('203', ?, ?)",
          (kid["user_id"], db.now_iso()))
    _broadcast("204", days=0, gone_since=db.now_iso())
    _broadcast("401", OFFLINE, approved=True)
    found = _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"]
    assert [(b["video_id"], b["approved"], b["playable"], b["reason"]) for b in found] == [
        ("202", False, False, "tw_broadcast_not_approved"), ("201", True, True, None)]
    assert found[1]["thumbnail_url"] == "https://static-cdn.jtvnw.net/cf_vods/x/201/thumb-320x180.jpg"
    assert (found[1]["title"], found[1]["duration_s"]) == ("Race 201", 3723)
    assert (found[1]["description"], found[1]["categories"]) == (None, [])


def test_each_broadcast_shows_its_description_and_what_its_stream_played(kid):
    _broadcast("201", stream_id="s9", description="World 1 any%")
    for category_id, name, minutes in (("2", "Chess", 5), ("1", "Minecraft", 1)):
        at = (datetime.now(timezone.utc) - timedelta(days=2, minutes=-minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
        _exec("INSERT INTO tw_stream_categories (stream_id, channel_id, category_id, category_name, first_seen_at, "
              "last_seen_at) VALUES ('s9', ?, ?, ?, ?, ?)", (CHANNEL, category_id, name, at, at))
    (found,) = _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"]
    assert (found["description"], found["categories"]) == ("World 1 any%", ["Minecraft", "Chess"])
    polled = _get(kid, "/broadcasts/201").get_json()
    assert (polled["description"], polled["categories"]) == ("World 1 any%", ["Minecraft", "Chess"])


def test_a_blocked_channels_approved_broadcast_is_listed_but_cant_play(kid):
    _broadcast("201", approved=True)
    _exec("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'Zed', ?)",
          (CHANNEL, db.now_iso()))
    (found,) = _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"]
    assert (found["approved"], found["playable"], found["reason"]) == (True, False, "tw_blocked_by_parent")


def test_nothing_about_another_childs_channel_or_its_broadcasts(kid):
    _broadcast("401", SOMEONE_ELSES, approved=True)
    for path in (f"/channels/{SOMEONE_ELSES}/broadcasts", "/channels/zed/broadcasts"):
        resp = _get(kid, path)
        assert resp.status_code == 404 and _code(resp) == "twitch.watch.not_approved"
    for video_id in ("401", "999", "v401"):
        resp = _get(kid, f"/broadcasts/{video_id}")
        assert resp.status_code == 404 and _code(resp) == "twitch.watch.broadcast_unknown"
        assert _post(kid, f"/broadcasts/{video_id}/wont-play").status_code == 404


def test_one_broadcasts_decision_follows_its_approval(kid):
    _broadcast("201", approved=True)
    assert _get(kid, "/broadcasts/201").get_json()["playable"] is True
    _exec("DELETE FROM tw_broadcast_approvals")
    found = _get(kid, "/broadcasts/201").get_json()
    assert (found["playable"], found["reason"], found["approved"]) == (False, "tw_broadcast_not_approved", False)


def test_a_broadcast_that_wont_play_is_hidden_until_approved_again(kid):
    _broadcast("201", approved=True)
    assert _post(kid, "/broadcasts/201/wont-play").status_code == 200
    assert _post(kid, "/broadcasts/201/wont-play").status_code == 200
    assert _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"] == []
    conn = db.get_conn()
    events = conn.execute("SELECT message FROM system_events WHERE message LIKE '%wouldn''t play%'").fetchall()
    assert len(events) == 1 and "Zed" in events[0]["message"]
    from og_integrations.twitch import broadcast_admin
    broadcast_admin.approve(conn, ["201"], confirm_blocked=False)
    assert [b["video_id"] for b in _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"]] == ["201"]


def test_one_childs_report_hides_nothing_from_another_gh823(kid):
    _broadcast("201", approved=True)
    sibling = db.get_conn().execute("SELECT id FROM users WHERE username = 'sib'").fetchone()[0]
    _exec("INSERT INTO tw_broadcast_wont_play (video_id, user_id, reported_at) VALUES ('201', ?, ?)",
          (sibling, db.now_iso()))
    before = _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"]
    assert [b["video_id"] for b in before] == ["201"]

    assert _post(kid, "/broadcasts/201/wont-play").status_code == 200
    assert _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"] == []
    assert db.get_conn().execute("SELECT COUNT(*) FROM tw_broadcast_wont_play").fetchone()[0] == 2


def test_only_a_playable_broadcast_can_be_reported(kid):
    _broadcast("202")
    resp = _post(kid, "/broadcasts/202/wont-play")
    assert resp.status_code == 409 and _code(resp) == "twitch.watch.broadcast_refused"
    assert db.get_conn().execute("SELECT * FROM tw_broadcast_wont_play").fetchall() == []


def test_broadcast_events_are_logged_without_the_live_stream(kid):
    _broadcast("201", approved=True)
    body = {"channel_id": CHANNEL, "video_id": "201", "event": "play", "position": 60}
    assert _post(kid, "/events", body).status_code == 200
    row = db.get_conn().execute("SELECT * FROM tw_watch_events").fetchone()
    assert (row["video_id"], row["stream_id"], row["category_id"], row["position_seconds"]) == (
        "201", None, None, 60)


def test_another_broadcast_in_the_player_goes_on_the_report(kid):
    _broadcast("201", approved=True)
    body = {"channel_id": CHANNEL, "video_id": "201", "event": "unapproved", "shown": "777"}
    assert _post(kid, "/events", body).status_code == 200
    log = db.get_conn().execute("SELECT * FROM access_log").fetchone()
    assert (log["reason"], log["path"], log["series_id"]) == ("tw_unapproved_play", "/?video=777", "777")


@pytest.mark.parametrize("body", [
    {"channel_id": CHANNEL, "video_id": "999", "event": "play"},
    {"channel_id": OFFLINE, "video_id": "201", "event": "play"},
    {"channel_id": CHANNEL, "video_id": "201", "event": "unapproved", "shown": "raidtarget"},
])
def test_broadcast_events_for_anything_else_are_refused(kid, body):
    _broadcast("201", approved=True)
    assert _post(kid, "/events", body).status_code == 400
    assert db.get_conn().execute("SELECT COUNT(*) FROM tw_watch_events").fetchone()[0] == 0


# ---- asking for a past broadcast (internal #332 step 5) ----

def _ask(kid, video_id):
    return _post(kid, "/requests", {"kind": "broadcast", "video_id": video_id})


def test_a_child_asks_for_a_broadcast_and_the_parent_sees_what_was_in_it(kid):
    _broadcast("202", stream_id="s9")
    _exec("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('category', ?, 'Slots', ?)",
          (BLOCKED_GAME, db.now_iso()))
    _exec("INSERT INTO tw_watch_events (ts, channel_id, event, stream_id, category_id, category_name) "
          "VALUES (?, ?, 'play', 's9', ?, 'Slots')", (db.now_iso(), CHANNEL, BLOCKED_GAME))
    (row,) = _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"]
    assert (row["can_ask"], row["asked"]) == (True, None)
    resp = _ask(kid, "202")
    assert resp.status_code == 201 and resp.get_json()["notice"]["code"] == "watch.request.sent"
    assert _ask(kid, "202").get_json()["notice"]["code"] == "watch.request.already_pending"
    (row,) = _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"]
    assert row["asked"] == "pending"
    (mine,) = _get(kid, "/requests").get_json()["items"]
    assert (mine["kind"], mine["target_id"], mine["title"], mine["channel_title"], mine["category_name"]) == (
        "broadcast", "202", "Race 202", "Zed", "Slots")

    conn = db.get_conn()
    (asked,) = admin.view(conn)["requests"]
    assert (asked["kind"], asked["login"], asked["category_name"]) == ("broadcast", "zed", "Slots")
    assert asked["broadcast"]["url"] == "https://www.twitch.tv/videos/202"
    assert asked["broadcast"]["categories"] == [{"id": BLOCKED_GAME, "name": "Slots", "blocked": True}]
    assert admin.pending_request_count(conn) == 1


def test_the_parent_approves_a_broadcast_request_after_confirming_the_blocked_category(kid):
    _broadcast("202", stream_id="s9")
    _exec("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('category', ?, 'Slots', ?)",
          (BLOCKED_GAME, db.now_iso()))
    _exec("INSERT INTO tw_watch_events (ts, channel_id, event, stream_id, category_id, category_name) "
          "VALUES (?, ?, 'play', 's9', ?, 'Slots')", (db.now_iso(), CHANNEL, BLOCKED_GAME))
    _ask(kid, "202")
    conn = db.get_conn()
    request_id = conn.execute("SELECT id FROM tw_requests").fetchone()[0]
    from services.result import ServiceError
    with pytest.raises(ServiceError) as refused:
        admin.decide_request(conn, request_id, "approve_broadcast", note="Just this once")
    assert refused.value.code == "twitch.broadcasts.confirm_blocked"
    assert conn.execute("SELECT status FROM tw_requests").fetchone()[0] == "pending"
    notice = admin.decide_request(conn, request_id, "approve_broadcast", note="Just this once", confirm_blocked=True)
    assert notice.code == "twitch.broadcasts.approved"
    (mine,) = _get(kid, "/requests").get_json()["items"]
    assert (mine["status"], mine["parent_note"]) == ("approved", "Just this once")
    (row,) = _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"]
    assert (row["playable"], row["can_ask"], row["asked"]) == (True, False, "approved")


def test_a_broadcast_request_approval_and_its_note_are_saved_together(kid, monkeypatch):
    _broadcast("202")
    _ask(kid, "202")
    conn = db.get_conn()
    request_id = conn.execute("SELECT id FROM tw_requests").fetchone()[0]
    from og_integrations.twitch import broadcast_admin

    def fail(*_args):
        raise RuntimeError("disk full")
    monkeypatch.setattr(broadcast_admin.curated_requests, "answer", fail)
    with pytest.raises(RuntimeError):
        admin.decide_request(conn, request_id, "approve_broadcast", note="Just this once")
    assert conn.execute("SELECT COUNT(*) FROM tw_broadcast_approvals").fetchone()[0] == 0
    assert conn.execute("SELECT status FROM tw_requests").fetchone()[0] == "pending"


def test_approving_from_the_parents_lists_answers_waiting_requests(kid):
    _broadcast("202")
    _ask(kid, "202")
    from og_integrations.twitch import broadcast_admin
    broadcast_admin.approve(db.get_conn(), ["202"])
    (mine,) = _get(kid, "/requests").get_json()["items"]
    assert mine["status"] == "approved"


def test_a_declined_broadcast_request_can_be_asked_again(kid):
    _broadcast("202")
    _ask(kid, "202")
    conn = db.get_conn()
    admin.decide_request(conn, conn.execute("SELECT id FROM tw_requests").fetchone()[0], "decline")
    (row,) = _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"]
    assert (row["can_ask"], row["asked"]) == (True, "declined")
    assert _ask(kid, "202").status_code == 201


def test_only_an_unapproved_broadcast_on_the_childs_list_can_be_asked_for(kid):
    _broadcast("201", approved=True)
    _broadcast("202")
    _broadcast("203", gone_since=db.now_iso(), approved=True)
    _broadcast("401", SOMEONE_ELSES)
    resp = _ask(kid, "201")
    assert resp.status_code == 409 and _code(resp) == "watch.request.already_approved"
    resp = _ask(kid, "203")
    assert resp.status_code == 409 and _code(resp) == "twitch.watch.cannot_ask_broadcast"
    for video_id in ("401", "999", "x"):
        resp = _ask(kid, video_id)
        assert resp.status_code == 404 and _code(resp) == "twitch.watch.broadcast_unknown"
    _exec("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'Zed', ?)",
          (CHANNEL, db.now_iso()))
    resp = _ask(kid, "202")
    assert resp.status_code == 403 and _code(resp) == "watch.request.blocked"
    assert db.get_conn().execute("SELECT COUNT(*) FROM tw_requests").fetchone()[0] == 0


def test_a_stream_request_cant_be_answered_as_a_broadcast(kid):
    _broadcast("202")
    _ask(kid, "202")
    conn = db.get_conn()
    from services.result import ServiceError
    with pytest.raises(ServiceError) as refused:
        admin.decide_request(conn, conn.execute("SELECT id FROM tw_requests").fetchone()[0], "allow_stream")
    assert refused.value.code == "twitch.request.bad_action"


# ---- asking for several past broadcasts (internal #332 step 8) ----

def _ask_several(kid, video_ids):
    return _post(kid, "/requests/broadcasts", {"video_ids": video_ids})


def _batch(conn):
    return conn.execute("SELECT batch_id FROM tw_requests WHERE batch_id IS NOT NULL").fetchone()[0]


def _statuses(conn):
    return {r["target_id"]: (r["status"], r["parent_note"]) for r in conn.execute("SELECT * FROM tw_requests")}


def test_a_child_asks_for_several_broadcasts_as_one_request(kid):
    for video_id in ("201", "202", "203"):
        _broadcast(video_id)
    _broadcast("204", approved=True)
    _ask(kid, "203")
    resp = _ask_several(kid, ["201", "202", "202", "203", "204"])
    assert resp.status_code == 201
    assert resp.get_json()["notice"] == {**resp.get_json()["notice"], "code": "twitch.watch.asked_several",
                                         "params": {"count": 2}}
    conn = db.get_conn()
    rows = conn.execute("SELECT target_id, batch_id FROM tw_requests ORDER BY target_id").fetchall()
    batch = _batch(conn)
    assert [(r["target_id"], r["batch_id"]) for r in rows] == [("201", batch), ("202", batch), ("203", None)]
    assert len(batch) == 16
    assert {r["target_id"]: r["batch_id"] for r in admin.view(conn)["requests"]} == {
        "201": batch, "202": batch, "203": None}
    found = _get(kid, f"/channels/{CHANNEL}/broadcasts").get_json()["broadcasts"]
    assert {b["video_id"]: b["asked"] for b in found} == {"201": "pending", "202": "pending", "203": "pending",
                                                          "204": None}
    assert len(_get(kid, "/requests").get_json()["items"]) == 3


def test_one_left_to_ask_for_is_a_single_request(kid):
    _broadcast("201")
    _broadcast("202", approved=True)
    resp = _ask_several(kid, ["201", "202"])
    assert resp.get_json()["notice"]["code"] == "watch.request.sent"
    assert db.get_conn().execute("SELECT batch_id FROM tw_requests").fetchone()[0] is None


def test_what_cant_be_asked_for_together(kid):
    for video_id in [str(300 + n) for n in range(11)]:
        _broadcast(video_id)
    _broadcast("202", approved=True)
    _broadcast("401", OFFLINE)
    _broadcast("501", SOMEONE_ELSES)
    for ids, status, code in (([], 400, "twitch.watch.batch_size"),
                              ([str(300 + n) for n in range(11)], 400, "validation.too_many"),
                              (["300", "401"], 400, "twitch.watch.batch_channels"),
                              (["300", "501"], 404, "twitch.watch.broadcast_unknown"),
                              (["202"], 409, "twitch.watch.cannot_ask_broadcast")):
        resp = _ask_several(kid, ids)
        assert (resp.status_code, _code(resp)) == (status, code), ids
    assert db.get_conn().execute("SELECT COUNT(*) FROM tw_requests").fetchone()[0] == 0


def test_several_over_the_waiting_cap_records_none(kid):
    for n in range(19):
        _exec("INSERT INTO tw_requests (user_id, kind, target_id, title, created_at) VALUES (?, 'stream', ?, 'x', ?)",
              (kid["user_id"], f"old{n}", db.now_iso()))
    _broadcast("201")
    _broadcast("202")
    resp = _ask_several(kid, ["201", "202"])
    assert (resp.status_code, _code(resp)) == (429, "watch.request.limit_reached")
    assert db.get_conn().execute("SELECT COUNT(*) FROM tw_requests WHERE kind = 'broadcast'").fetchone()[0] == 0


def test_the_parent_approves_the_ticked_and_declines_the_rest_with_one_note(kid):
    from og_integrations.twitch import broadcast_admin
    for video_id in ("201", "202", "203"):
        _broadcast(video_id)
    _ask_several(kid, ["201", "202", "203"])
    conn = db.get_conn()
    notice = broadcast_admin.decide_batch(conn, _batch(conn), ["201", "203"], note="Two is plenty")
    assert (notice.code, notice.params, notice.followup.code, notice.followup.params) == (
        "twitch.broadcasts.approved", {"count": 2}, "twitch.request.batch_rest_declined", {"count": 1})
    assert _statuses(conn) == {"201": ("approved", "Two is plenty"), "202": ("declined", "Two is plenty"),
                               "203": ("approved", "Two is plenty")}
    assert {r[0] for r in conn.execute("SELECT video_id FROM tw_broadcast_approvals")} == {"201", "203"}
    from services.result import ServiceError
    with pytest.raises(ServiceError) as refused:
        broadcast_admin.decide_batch(conn, _batch(conn), [])
    assert refused.value.code == "twitch.request.already_decided"


def test_the_parent_declines_a_whole_request(kid):
    from og_integrations.twitch import broadcast_admin
    _broadcast("201")
    _broadcast("202")
    _ask_several(kid, ["201", "202"])
    conn = db.get_conn()
    notice = broadcast_admin.decide_batch(conn, _batch(conn), [], note="Not today")
    assert (notice.code, notice.params) == ("twitch.request.batch_declined", {"count": 2})
    assert _statuses(conn) == {"201": ("declined", "Not today"), "202": ("declined", "Not today")}
    assert conn.execute("SELECT COUNT(*) FROM tw_broadcast_approvals").fetchone()[0] == 0


def test_a_grouped_approval_confirms_a_blocked_category_and_refuses_a_gone_broadcast(kid):
    from og_integrations.twitch import broadcast_admin
    from services.result import ServiceError
    _broadcast("201", stream_id="s9")
    _broadcast("202")
    _broadcast("203")
    _exec("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('category', ?, 'Slots', ?)",
          (BLOCKED_GAME, db.now_iso()))
    _exec("INSERT INTO tw_stream_categories (stream_id, channel_id, category_id, category_name, first_seen_at, "
          "last_seen_at) VALUES ('s9', ?, ?, 'Slots', ?, ?)", (CHANNEL, BLOCKED_GAME, db.now_iso(), db.now_iso()))
    _ask_several(kid, ["201", "202", "203"])
    _exec("UPDATE tw_broadcasts SET gone_since = ? WHERE video_id = '203'", (db.now_iso(),))
    conn = db.get_conn()
    batch = _batch(conn)
    for ids, code in ((["201", "202"], "twitch.broadcasts.confirm_blocked"),
                      (["202", "203"], "twitch.request.batch_gone"),
                      (["202", "999"], "twitch.request.batch_not_asked")):
        with pytest.raises(ServiceError) as refused:
            broadcast_admin.decide_batch(conn, batch, ids)
        assert refused.value.code == code
    assert {status for status, _ in _statuses(conn).values()} == {"pending"}
    broadcast_admin.decide_batch(conn, batch, ["201", "202"], confirm_blocked=True)
    assert _statuses(conn) == {"201": ("approved", None), "202": ("approved", None), "203": ("declined", None)}
    for unknown in ("0123456789abcdef", "x"):
        with pytest.raises(ServiceError) as refused:
            broadcast_admin.decide_batch(conn, unknown, [])
        assert refused.value.code == "twitch.request.not_found"


def test_a_grouped_answer_is_saved_all_or_nothing(kid, monkeypatch):
    from og_integrations.twitch import broadcast_admin
    _broadcast("201")
    _broadcast("202")
    _ask_several(kid, ["201", "202"])
    conn = db.get_conn()
    real = broadcast_admin.curated_requests.answer

    def fail(conn, spec, request_id, status, note=""):
        if status == "declined":
            raise RuntimeError("disk full")
        real(conn, spec, request_id, status, note)
    monkeypatch.setattr(broadcast_admin.curated_requests, "answer", fail)
    with pytest.raises(RuntimeError):
        broadcast_admin.decide_batch(conn, _batch(conn), ["201"])
    assert conn.execute("SELECT COUNT(*) FROM tw_broadcast_approvals").fetchone()[0] == 0
    assert {status for status, _ in _statuses(conn).values()} == {"pending"}


def test_the_parents_grouped_answer_route(kid, signed_in):
    _broadcast("201")
    _broadcast("202")
    _ask_several(kid, ["201", "202"])
    batch = _batch(db.get_conn())
    base = "/api/v1/integrations/twitch/requests/batches"
    assert signed_in.post(f"{base}/{batch}/decision", json={"video_ids": [201]}).status_code == 400
    resp = signed_in.post(f"{base}/{batch}/decision", json={"video_ids": ["202"], "note": "One"})
    assert resp.status_code == 200 and resp.get_json()["notice"]["code"] == "twitch.broadcasts.approved"
    assert _statuses(db.get_conn()) == {"201": ("declined", "One"), "202": ("approved", "One")}


def test_an_older_request_table_gains_the_batch(tmp_path):
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE tw_watch_events (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, channel_id TEXT NOT NULL, "
                 "event TEXT NOT NULL)")
    conn.execute("CREATE TABLE tw_requests (id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN "
                 "('channel', 'stream', 'broadcast')), target_id TEXT NOT NULL, title TEXT NOT NULL)")
    migrate.migrate(conn)
    migrate.migrate(conn)
    assert "batch_id" in [row["name"] for row in conn.execute("PRAGMA table_info(tw_requests)")]
