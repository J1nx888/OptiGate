"""The proxy's check for Twitch's player host, step B5 of internal #152:
request shapes (capture C2), the Referer gate, the stream decision, and
the Report rows, driven through authz_helper.decide() exactly as Squid's
helper loop would."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

import authz_helper
import db
import identity
import integration_switch as switch
from helper_decisions import decided_as_squid_asks
from og_integrations.twitch import proxy
from og_integrations.twitch.decision import StreamPolicy
from og_integrations.twitch.live import iso
from og_integrations.twitch.proxy import RequestKind, classify

TWITCH = "twitch"
IP = "192.168.1.200"
HOST = "player.twitch.tv:443"
WATCH = "https://optigate.home/"
CHANNEL = "1001"
EMBED = "/?autoplay=true&channel=streamer1001&height=100%25&muted=false&parent=optigate.home" \
        "&referrer=https%3A%2F%2Foptigate.home%2F%3Fchannel%3Dstreamer1001&width=100%25"


@pytest.fixture(autouse=True)
def _no_dashboard_url(monkeypatch):
    monkeypatch.delenv("DASHBOARD_URL", raising=False)


@pytest.fixture
def kid(conn):
    """Twitch on for one kid whose tablet is at IP; CHANNEL approved for
    them and live now with no labels."""
    kid = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                       "VALUES ('kid', 'Kid', 'x', ?)", (db.now_iso(),)).lastrowid
    conn.execute("INSERT INTO devices (mac_address, label, user_id, bump_enabled, created_at) "
                 "VALUES ('aa:bb:cc:dd:02:01', 'tablet', ?, 1, ?)", (kid, db.now_iso()))
    identity.record_binding(conn, "aa:bb:cc:dd:02:01", IP, source="rtnetlink")
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
        switch.set_person(conn, TWITCH, kid, True)
    conn.execute("INSERT INTO tw_channels (channel_id, login, display_name, approved_at) "
                 "VALUES (?, 'streamer1001', 'Streamer 1001', ?)", (CHANNEL, db.now_iso()))
    conn.execute("INSERT INTO tw_channel_users (channel_id, user_id) VALUES (?, ?)", (CHANNEL, kid))
    _live(conn)
    return kid


def _live(conn, *, live=True, labels=(), category=("509658", "Just Chatting"), checked=None):
    checked = checked or datetime.now(timezone.utc)
    conn.execute(
        "INSERT OR REPLACE INTO tw_live (channel_id, live, stream_id, title, category_id, category_name, labels, "
        "checked_at) VALUES (?, ?, ?, 'Today', ?, ?, ?, ?)",
        (CHANNEL, int(live), "s1" if live else None, category[0], category[1], json.dumps(list(labels)),
         iso(checked)))


def _decide(conn, path=EMBED, referer=WATCH):
    return decided_as_squid_asks(authz_helper.decide, conn, IP, HOST, path, "-", "443", referer)


def _last(conn):
    return conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()


def _rows(conn):
    return conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0]


# ---- the request shapes ----

def test_the_embed_page_as_twitchs_script_asks_for_it_is_an_embed_page():
    found = classify(EMBED)
    assert (found.kind, found.login, found.parent) == (RequestKind.EMBED_PAGE, "streamer1001", "optigate.home")
    assert classify("/?channel=streamer1001&parent=optigate.home").kind is RequestKind.EMBED_PAGE


@pytest.mark.parametrize("path", [
    "/?video=v40464143&parent=optigate.home",
    "/?collection=abc&parent=optigate.home",
    "/?channel=streamer1001&video=v40464143&parent=optigate.home",
    "/?channel=streamer1001&channel=other&parent=optigate.home",
    "/?channel=streamer1001&parent=optigate.home&parent=evil.example",
    "/?channel=streamer1001&parent=optigate.home&time=10m30s",
    "/?channel=streamer1001&parent=optigate.home&muted=true&muted=false",
    "/?channel=&parent=optigate.home",
    "/?channel=streamer1001",
    "/?parent=optigate.home",
    "/",
    "/js/embed/v1.js",
    "/embed?channel=streamer1001&parent=optigate.home",
    "//?channel=streamer1001&parent=optigate.home",
    "/?channel=streamer1001&parent=optigate.home&muted=%23&time=10m30s",
    "/?channel=streamer1001&parent=optigate.home&%23&collection=abc",
    "/%3Fchannel=streamer1001&parent=optigate.home",
])
def test_every_other_shape_is_other(path):
    assert classify(path).kind is RequestKind.OTHER


# ---- through decide() ----

def test_a_hash_in_the_address_hides_no_player_option_gh823(conn, kid):
    assert _decide(conn, EMBED + "%23") is True
    assert _decide(conn, EMBED + "%23&collection=abc") is False
    assert _last(conn)["reason"] == "tw_blocked_shape"


def test_an_approved_live_stream_from_the_watch_page_plays_and_is_logged_by_channel(conn, kid):
    assert _decide(conn) is True
    row = _last(conn)
    assert (row["allowed"], row["reason"], row["series_id"], row["series_name"]) == (
        1, "tw_channel_approved", CHANNEL, "Streamer 1001")


def test_while_twitch_is_off_for_the_person_everything_is_allowed_unlogged(conn, kid):
    """Someone else keeps it on, so the host is still decrypted."""
    sibling = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                           "VALUES ('sib', 'Sib', 'x', ?)", (db.now_iso(),)).lastrowid
    with db.transaction(conn):
        switch.set_person(conn, TWITCH, sibling, True)
        switch.set_person(conn, TWITCH, kid, False)
    assert _decide(conn, "/?video=v40464143&parent=example.com", "-") is True
    assert _rows(conn) == 0


@pytest.mark.parametrize("path", [
    "/?video=v40464143&parent=optigate.home",
    "/js/embed/v1.js",
    "/?channel=streamer1001&parent=evil.example",
    "/?channel=streamer1001&parent=optigate.home.evil.example",
])
def test_other_shapes_and_another_parent_are_refused(conn, kid, path):
    assert _decide(conn, path) is False
    assert (_last(conn)["reason"], _last(conn)["series_id"]) == ("tw_blocked_shape", None)


@pytest.mark.parametrize("referer", [
    "-", "", "https://evil.example/", "http://optigate.home/", "https://optigate.home:8787/",
    "https://optigate.home.evil.example/",
])
def test_an_embed_not_from_the_watch_page_is_refused(conn, kid, referer):
    assert _decide(conn, referer=referer) is False
    assert (_last(conn)["reason"], _last(conn)["series_id"]) == ("tw_bad_referer", CHANNEL)


def test_a_refused_embed_logs_the_referer_origin_only(conn, kid, capsys):
    _decide(conn, referer="https://evil.example/some/path?kid=1")
    err = capsys.readouterr().err
    assert "authz tw_bad_referer: device=" in err and f"channel={CHANNEL}" in err
    assert "referer=https://evil.example" in err
    assert "some/path" not in err and "kid=1" not in err


def test_a_login_that_is_no_approved_channel_is_refused(conn, kid):
    assert _decide(conn, "/?channel=someoneelse&parent=optigate.home") is False
    assert (_last(conn)["reason"], _last(conn)["series_id"]) == ("tw_not_approved", None)


def test_a_login_in_another_case_finds_the_channel(conn, kid):
    assert _decide(conn, "/?channel=Streamer1001&parent=OptiGate.Home") is True


def test_an_offline_channel_is_refused(conn, kid):
    _live(conn, live=False)
    assert (_decide(conn), _last(conn)["reason"]) == (False, "tw_not_live")


def test_stale_live_state_is_refused(conn, kid):
    _live(conn, checked=datetime.now(timezone.utc) - timedelta(minutes=10))
    assert (_decide(conn), _last(conn)["reason"]) == (False, "tw_state_unknown")


def test_a_refused_label_is_named_in_the_log(conn, kid):
    conn.execute("INSERT INTO tw_labels (label_id, name, read_at) VALUES ('MatureGame', 'Mature-rated game', ?)",
                 (db.now_iso(),))
    _live(conn, labels=("MatureGame", "NewLabel"))
    assert _decide(conn) is False
    row = _last(conn)
    assert (row["reason"], row["series_name"]) == ("tw_label_refused", "Streamer 1001 (Mature-rated game, NewLabel)")


def test_a_blocked_category_is_named_in_the_log(conn, kid):
    conn.execute("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('category', '509658', "
                 "'Just Chatting', ?)", (db.now_iso(),))
    assert _decide(conn) is False
    row = _last(conn)
    assert (row["reason"], row["series_name"]) == ("tw_category_blocked", "Streamer 1001 (Just Chatting)")


def test_a_blocked_channel_is_refused(conn, kid):
    conn.execute("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, "
                 "'Streamer 1001', ?)", (CHANNEL, db.now_iso()))
    assert (_decide(conn), _last(conn)["reason"]) == (False, "tw_blocked_by_parent")


# ---- the Report ----

def test_every_reason_the_check_writes_has_report_wording_and_none_is_approvable():
    from services import report

    written = {proxy.BAD_REFERER, proxy.BLOCKED_SHAPE, "tw_not_approved", "tw_blocked_by_parent",
               "tw_state_unknown", "tw_not_live", "tw_category_blocked", "tw_label_refused",
               "tw_channel_approved", "tw_stream_exception"}
    assert written <= set(report.ACCESS_LOG_REASON_LABELS)
    refusals = written - {"tw_channel_approved", "tw_stream_exception"}
    assert refusals == set(report.UNAPPROVABLE_REASONS) & written


# ---- past broadcasts (internal #332) ----

BROADCAST = "/?autoplay=true&height=100%25&muted=false&parent=optigate.home" \
            "&referrer=https%3A%2F%2Foptigate.home%2F&video=2915015361&width=100%25"


def _broadcast(conn, video_id="2915015361", *, approved=True, gone=False, stream_id="s0"):
    conn.execute("INSERT INTO tw_broadcasts (video_id, channel_id, stream_id, title, created_at, first_seen, "
                 "gone_since) VALUES (?, ?, ?, 'Race day', ?, ?, ?)",
                 (video_id, CHANNEL, stream_id, db.now_iso(), db.now_iso(), db.now_iso() if gone else None))
    if approved:
        conn.execute("INSERT INTO tw_broadcast_approvals (video_id, channel_id, approved_at) VALUES (?, ?, ?)",
                     (video_id, CHANNEL, db.now_iso()))


def test_a_past_broadcasts_embed_page_is_its_own_shape():
    found = classify(BROADCAST)
    assert (found.kind, found.video_id, found.parent, found.login) == (
        RequestKind.BROADCAST_PAGE, "2915015361", "optigate.home", None)
    assert classify("/?video=2915015361&parent=optigate.home").kind is RequestKind.BROADCAST_PAGE


@pytest.mark.parametrize("path", [
    "/?video=2915015361&parent=optigate.home&time=1h2m3s",
    "/?video=2915015361&video=2915015362&parent=optigate.home",
    "/?video=2915015361&channel=streamer1001&parent=optigate.home",
    "/?video=2915015361&collection=abc&parent=optigate.home",
    "/?video=2915015361",
    "/?video=&parent=optigate.home",
    "/?video=" + "1" * 21 + "&parent=optigate.home",
    "/?video=-2915015361&parent=optigate.home",
    "/?video=2915015361&parent=optigate.home&parent=evil.example",
])
def test_other_past_broadcast_shapes_are_other(path):
    assert classify(path).kind is RequestKind.OTHER


def test_an_approved_past_broadcast_plays_while_the_channel_is_offline(conn, kid):
    _live(conn, live=False)
    _broadcast(conn)
    assert _decide(conn, BROADCAST) is True
    row = _last(conn)
    assert (row["allowed"], row["reason"], row["series_id"], row["series_name"]) == (
        1, "tw_broadcast_approved", CHANNEL, "Streamer 1001: Race day")


def test_a_blocked_category_its_stream_showed_doesnt_stop_an_approved_one(conn, kid):
    _broadcast(conn)
    conn.execute("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('category', '29452', "
                 "'Virtual Casino', ?)", (db.now_iso(),))
    conn.execute("INSERT INTO tw_stream_flags (channel_id, stream_id, category_id, category_name, first_seen_at, "
                 "last_seen_at) VALUES (?, 's0', '29452', 'Virtual Casino', ?, ?)",
                 (CHANNEL, db.now_iso(), db.now_iso()))
    conn.execute("INSERT INTO tw_watch_events (ts, channel_id, event, stream_id, category_id, category_name) "
                 "VALUES (?, ?, 'play', 's0', '509658', 'Just Chatting')", (db.now_iso(), CHANNEL))
    assert _decide(conn, BROADCAST) is True
    # The Report says what was watched: the blocked category only.
    row = _last(conn)
    assert (row["reason"], row["series_name"]) == (
        "tw_broadcast_approved", "Streamer 1001: Race day (blocked category Virtual Casino)")


def test_blocked_categories_reads_the_flags_and_the_watch_log_of_its_own_stream_only(conn, kid):
    from og_integrations.twitch.broadcasts import blocked_categories
    _broadcast(conn)
    _broadcast(conn, "2915015362", stream_id=None)
    for category_id, title in (("29452", "Virtual Casino"), ("498566", "Slots")):
        conn.execute("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('category', ?, ?, ?)",
                     (category_id, title, db.now_iso()))
    conn.execute("INSERT INTO tw_watch_events (ts, channel_id, event, stream_id, category_id, category_name) "
                 "VALUES (?, ?, 'play', 's0', '498566', 'Slots')", (db.now_iso(), CHANNEL))
    conn.execute("INSERT INTO tw_stream_flags (channel_id, stream_id, category_id, category_name, first_seen_at, "
                 "last_seen_at) VALUES (?, 's9', '29452', 'Virtual Casino', ?, ?)",
                 (CHANNEL, db.now_iso(), db.now_iso()))
    assert blocked_categories(conn, "2915015361") == ["Slots"]
    assert blocked_categories(conn, "2915015362") == []
    assert blocked_categories(conn, "999") == []


@pytest.mark.parametrize(("setup", "reason", "series"), [
    (lambda conn: _broadcast(conn, approved=False), "tw_broadcast_not_approved", CHANNEL),
    (lambda conn: None, "tw_broadcast_not_approved", None),  # a highlight or upload: never stored
    (lambda conn: _broadcast(conn, gone=True), "tw_broadcast_gone", CHANNEL),
    # A restored approval the daily read hasn't looked up yet.
    (lambda conn: conn.execute("INSERT INTO tw_broadcast_approvals (video_id, channel_id, approved_at) "
                               "VALUES ('2915015361', ?, ?)", (CHANNEL, db.now_iso())), "tw_broadcast_gone", CHANNEL),
    (lambda conn: (_broadcast(conn), conn.execute("DELETE FROM tw_channel_users")), "tw_not_approved", CHANNEL),
    (lambda conn: (_broadcast(conn), conn.execute(
        "INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'x', ?)",
        (CHANNEL, db.now_iso()))), "tw_blocked_by_parent", CHANNEL),
])
def test_a_past_broadcast_is_refused_for_the_first_check_that_fails(conn, kid, setup, reason, series):
    setup(conn)
    assert _decide(conn, BROADCAST) is False
    assert (_last(conn)["reason"], _last(conn)["series_id"]) == (reason, series)


def test_a_past_broadcast_not_from_the_watch_page_is_refused(conn, kid, capsys):
    _broadcast(conn)
    assert _decide(conn, BROADCAST, "https://evil.example/x") is False
    assert _last(conn)["reason"] == "tw_bad_referer"
    assert "video=2915015361 referer=https://evil.example" in capsys.readouterr().err


def test_a_past_broadcast_for_someone_not_switched_on_is_not_managed(conn, kid):
    with db.transaction(conn):
        switch.set_person(conn, TWITCH, kid, False)
    device = conn.execute("SELECT * FROM devices").fetchone()
    found = StreamPolicy(conn, check_blocked_now=False).decide_broadcast(device, "2915015361")
    assert (found.allowed, found.reason) == (True, "tw_not_managed")
