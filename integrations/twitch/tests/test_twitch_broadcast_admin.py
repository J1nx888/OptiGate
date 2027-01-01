"""Integrations > Twitch, past broadcasts, step 2 of internal #332: one
channel's list and the bulk list of those waiting, asking Twitch on the
spot, approving and removing approvals in bulk, and the blocked-category
warning. Twitch is faked by fake_twitch.py."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from services.result import ServiceError

import db
import integration_switch as switch
import stored_secrets
from fake_twitch import CLIENT_ID, SECRET, FakeTwitch
from og_integrations.twitch import admin, broadcast_admin, config, helix
from og_integrations.twitch.live import iso

TWITCH = "twitch"
CHANNEL = "1001"
OTHER = "1002"
NOW = datetime.now(timezone.utc).replace(microsecond=0)


@pytest.fixture
def twitch(conn, monkeypatch):
    fake = FakeTwitch()
    monkeypatch.setattr(helix._OPENER, "open", fake.open)
    return fake


def _channel(conn, channel_id, name):
    conn.execute("INSERT INTO tw_channels (channel_id, login, display_name, everyone, approved_at, refreshed_at) "
                 "VALUES (?, ?, ?, 1, ?, ?)", (channel_id, name.lower(), name, iso(NOW), iso(NOW)))


@pytest.fixture
def kid(conn):
    """Twitch set up and on, two approved channels, each with past
    broadcasts read."""
    kid = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                       "VALUES ('kid', 'Kid', 'x', ?)", (db.now_iso(),)).lastrowid
    db.set_setting(conn, config.CLIENT_ID_SETTING, CLIENT_ID)
    stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, SECRET)
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
        switch.set_person(conn, TWITCH, kid, True)
    _channel(conn, CHANNEL, "Streamer")
    _channel(conn, OTHER, "Another")
    for video_id, channel_id, days in (("201", CHANNEL, 1), ("202", CHANNEL, 10), ("203", CHANNEL, 40),
                                       ("301", OTHER, 2)):
        _broadcast(conn, video_id, channel_id, days)
    return kid


def _broadcast(conn, video_id, channel_id=CHANNEL, days=1, **extra):
    row = {"video_id": video_id, "channel_id": channel_id, "stream_id": f"s{video_id}", "title": f"Stream {video_id}",
           "created_at": iso(NOW - timedelta(days=days)), "duration_s": 3723,
           "thumbnail_url": f"https://static-cdn.jtvnw.net/cf_vods/x/{video_id}/thumb-%{{width}}x%{{height}}.jpg",
           "first_seen": iso(NOW), **extra}
    conn.execute(f"INSERT INTO tw_broadcasts ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                 tuple(row.values()))


def _video(video_id, channel_id=CHANNEL, days=1):
    return {"id": video_id, "stream_id": f"s{video_id}", "user_id": channel_id, "title": f"Stream {video_id}",
            "created_at": iso(NOW - timedelta(days=days)), "duration": "1h", "type": "archive",
            "thumbnail_url": "https://static-cdn.jtvnw.net/x.jpg"}


def _approved(conn):
    return {r["video_id"]: r["approved_by"] for r in conn.execute("SELECT * FROM tw_broadcast_approvals")}


def _ids(answer):
    return [b["video_id"] for b in answer["broadcasts"]]


def _code(call):
    with pytest.raises(ServiceError) as raised:
        call()
    return raised.value


def _events(conn):
    return [r[0] for r in conn.execute("SELECT message FROM system_events WHERE source = 'integrations' ORDER BY id")]


def _flag(conn, stream_id, category=("509658", "Just Chatting"), labels='["Gambling"]', channel_id=CHANNEL):
    conn.execute("INSERT INTO tw_stream_flags (channel_id, stream_id, labels, category_id, category_name, "
                 "first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (channel_id, stream_id, labels, *category, iso(NOW), iso(NOW)))


def _block_category(conn, category_id, title):
    conn.execute("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('category', ?, ?, ?)",
                 (category_id, title, iso(NOW)))


# ---- the lists ----

def test_a_channels_list_is_newest_first_approved_or_not(conn, kid):
    conn.execute("INSERT INTO tw_broadcast_approvals (video_id, channel_id, approved_at, approved_by) "
                 "VALUES ('202', ?, ?, 'parent')", (CHANNEL, iso(NOW)))
    answer = broadcast_admin.channel_broadcasts(conn, CHANNEL)
    assert _ids(answer) == ["201", "202", "203"]
    first, second = answer["broadcasts"][:2]
    assert (first["approved"], second["approved"], second["approved_by"]) == (False, True, "parent")
    assert first["thumbnail_url"] == "https://static-cdn.jtvnw.net/cf_vods/x/201/thumb-320x180.jpg"
    assert first["url"] == "https://www.twitch.tv/videos/201"
    assert (first["channel_title"], first["duration_s"], first["wont_play"]) == ("Streamer", 3723, False)
    assert (first["category_known"], first["categories"], first["labels"]) == (False, [], [])
    assert answer["read_at"] is None


def test_gone_broadcasts_are_not_listed_and_a_channel_must_be_approved(conn, kid):
    conn.execute("UPDATE tw_broadcasts SET gone_since = ? WHERE video_id = '201'", (iso(NOW),))
    assert _ids(broadcast_admin.channel_broadcasts(conn, CHANNEL)) == ["202", "203"]
    assert _code(lambda: broadcast_admin.channel_broadcasts(conn, "9999")).code == "twitch.channel.gone"


def test_the_waiting_list_spans_channels_and_filters_by_channel_and_age(conn, kid):
    conn.execute("INSERT INTO tw_broadcast_approvals (video_id, channel_id, approved_at) VALUES ('201', ?, ?)",
                 (CHANNEL, iso(NOW)))
    assert _ids(broadcast_admin.waiting(conn)) == ["301", "202", "203"]
    assert _ids(broadcast_admin.waiting(conn, days=30)) == ["301", "202"]
    assert _ids(broadcast_admin.waiting(conn, days=7)) == ["301"]
    assert _ids(broadcast_admin.waiting(conn, channel_id=CHANNEL)) == ["202", "203"]
    answer = broadcast_admin.waiting(conn)
    assert answer["channels"] == [{"channel_id": OTHER, "display_name": "Another"},
                                  {"channel_id": CHANNEL, "display_name": "Streamer"}]
    assert _code(lambda: broadcast_admin.waiting(conn, days=3)).code == "twitch.broadcasts.bad_age"


def test_read_at_is_the_least_recently_read_channel(conn, kid):
    assert broadcast_admin.waiting(conn)["read_at"] is None
    conn.execute("INSERT INTO tw_broadcast_reads (channel_id, read_at) VALUES (?, '2026-11-01T10:00:00Z'), "
                 "(?, '2026-11-02T10:00:00Z')", (CHANNEL, OTHER))
    assert broadcast_admin.waiting(conn)["read_at"] == "2026-11-01T10:00:00Z"
    assert broadcast_admin.channel_broadcasts(conn, OTHER)["read_at"] == "2026-11-02T10:00:00Z"


# ---- what OptiGate knows of a broadcast's stream ----

def test_the_streams_flags_and_watched_category_are_shown_and_a_blocked_one_marked(conn, kid):
    _block_category(conn, "29452", "Virtual Casino")
    _flag(conn, "s201", category=("29452", "Virtual Casino"))
    conn.execute("INSERT INTO tw_watch_events (ts, user_id, channel_id, event, stream_id, category_id, category_name) "
                 "VALUES (?, ?, ?, 'play', 's201', '509658', 'Just Chatting'), "
                 "(?, ?, ?, 'progress', 's202', '509658', 'Just Chatting')",
                 (iso(NOW), kid, CHANNEL, iso(NOW), kid, CHANNEL))
    rows = {b["video_id"]: b for b in broadcast_admin.channel_broadcasts(conn, CHANNEL)["broadcasts"]}
    assert rows["201"]["categories"] == [{"id": "509658", "name": "Just Chatting", "blocked": False},
                                         {"id": "29452", "name": "Virtual Casino", "blocked": True}]
    assert (rows["201"]["labels"], rows["201"]["category_known"]) == (["Gambling"], True)
    assert rows["202"]["categories"] == [{"id": "509658", "name": "Just Chatting", "blocked": False}]
    assert rows["203"]["category_known"] is False


# ---- approving and removing ----

def test_approving_in_bulk_is_for_the_channels_audience_and_logged(conn, kid):
    notice = broadcast_admin.approve(conn, ["201", "301", "201"])
    assert notice.code == "twitch.broadcasts.approved" and notice.params == {"count": 2}
    assert _approved(conn) == {"201": "the admin", "301": "the admin"}
    assert conn.execute("SELECT channel_id FROM tw_broadcast_approvals WHERE video_id = '301'").fetchone()[0] == OTHER
    assert _events(conn)[-1] == "2 Twitch past broadcast(s) of Another, Streamer approved by the admin."
    assert _ids(broadcast_admin.waiting(conn)) == ["202", "203"]


def test_approving_again_clears_wouldnt_play(conn, kid):
    conn.execute("INSERT INTO tw_broadcast_wont_play (video_id, user_id, reported_at) VALUES ('201', ?, ?)",
                 (kid, iso(NOW)))
    assert broadcast_admin.channel_broadcasts(conn, CHANNEL)["broadcasts"][0]["wont_play"] is True
    broadcast_admin.approve(conn, ["201"])
    broadcast_admin.approve(conn, ["201"])
    assert conn.execute("SELECT * FROM tw_broadcast_wont_play").fetchall() == []
    assert list(_approved(conn)) == ["201"]


def test_a_blocked_category_must_be_confirmed_and_is_named(conn, kid):
    _block_category(conn, "29452", "Virtual Casino")
    _flag(conn, "s202", category=("29452", None))
    raised = _code(lambda: broadcast_admin.approve(conn, ["201", "202"]))
    assert (raised.code, raised.status) == ("twitch.broadcasts.confirm_blocked", 409)
    assert raised.params == {"count": 1, "titles": "Stream 202"}
    assert _approved(conn) == {}
    broadcast_admin.approve(conn, ["201", "202"], confirm_blocked=True)
    assert set(_approved(conn)) == {"201", "202"}
    assert _events(conn)[-1] == ("2 Twitch past broadcast(s) of Streamer approved by the admin, 1 despite the blocked "
                                 "category Virtual Casino.")


def test_broadcasts_no_longer_offered_are_skipped(conn, kid):
    conn.execute("UPDATE tw_broadcasts SET gone_since = ? WHERE video_id = '202'", (iso(NOW),))
    notice = broadcast_admin.approve(conn, ["201", "202", "999"])
    assert notice.params == {"count": 1} and notice.followup.params == {"count": 2}
    assert _code(lambda: broadcast_admin.approve(conn, ["202"])).code == "twitch.broadcasts.gone"


@pytest.mark.parametrize("ids", [[], ["v201"], ["1" * 21], ["1"] * (broadcast_admin.MAX_DECISION + 1)])
def test_a_selection_must_be_broadcast_ids(conn, kid, ids):
    assert _code(lambda: broadcast_admin.approve(conn, ids)).code == "twitch.broadcasts.bad_selection"
    assert _code(lambda: broadcast_admin.remove_approval(conn, ids)).code == "twitch.broadcasts.bad_selection"


def test_removing_approvals_in_bulk(conn, kid):
    broadcast_admin.approve(conn, ["201", "202", "301"])
    notice = broadcast_admin.remove_approval(conn, ["201", "301", "203"])
    assert notice.params == {"count": 2} and list(_approved(conn)) == ["202"]
    assert _events(conn)[-1] == "Approval of 2 Twitch past broadcast(s) removed by the admin."


def test_the_page_counts_a_channels_approved_broadcasts_that_twitch_still_has(conn, kid):
    broadcast_admin.approve(conn, ["201", "202", "301"])
    conn.execute("UPDATE tw_broadcasts SET gone_since = ? WHERE video_id = '202'", (iso(NOW),))
    counts = {c["channel_id"]: c["approved_broadcasts"] for c in admin.view(conn)["channels"]}
    assert counts == {CHANNEL: 1, OTHER: 1}


def test_approvals_go_with_their_channel(conn, kid):
    broadcast_admin.approve(conn, ["201", "301"])
    conn.execute("DELETE FROM tw_channels WHERE channel_id = ?", (CHANNEL,))
    assert list(_approved(conn)) == ["301"]


# ---- asking Twitch on the spot ----

def test_opening_a_channels_panel_asks_twitch_for_that_channel(conn, twitch, kid):
    twitch.route("videos", lambda q: {"data": [_video("204", days=0), _video("201")], "pagination": {}})
    assert broadcast_admin.refresh(conn, CHANNEL).code == "twitch.broadcasts.refreshed"
    assert twitch.calls("videos") == [{"user_id": [CHANNEL], "type": ["archive"], "first": ["100"]}]
    assert [tuple(r) for r in conn.execute("SELECT method, purpose FROM tw_api_calls")][-1] == ("videos", "approval")
    assert _ids(broadcast_admin.channel_broadcasts(conn, CHANNEL))[0] == "204"


def test_refresh_now_asks_for_every_approved_channel(conn, twitch, kid):
    twitch.route("videos", lambda q: {"data": [], "pagination": {}})
    broadcast_admin.refresh(conn)
    assert sorted(c["user_id"][0] for c in twitch.calls("videos")) == [CHANNEL, OTHER]


def test_a_twitch_failure_while_refreshing_says_so(conn, twitch, kid):
    twitch.answer(500, {"status": 500, "message": "oops"})
    assert _code(lambda: broadcast_admin.refresh(conn, CHANNEL)).code == "twitch.unreachable"
    assert _code(lambda: broadcast_admin.refresh(conn, "9999")).code == "twitch.channel.gone"


# ---- the API ----

def test_the_api(signed_in, monkeypatch):
    fake = FakeTwitch()
    monkeypatch.setattr(helix._OPENER, "open", fake.open)
    conn = db.get_conn()
    db.set_setting(conn, config.CLIENT_ID_SETTING, CLIENT_ID)
    stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, SECRET)
    _channel(conn, CHANNEL, "Streamer")
    _broadcast(conn, "201")
    _broadcast(conn, "202", days=10)
    conn.commit()
    base = "/api/v1/integrations/twitch"
    resp = signed_in.get(f"{base}/channels/{CHANNEL}/broadcasts")
    assert resp.status_code == 200 and _ids(resp.get_json()) == ["201", "202"]
    assert _ids(signed_in.get(f"{base}/broadcasts?days=7").get_json()) == ["201"]
    assert _ids(signed_in.get(f"{base}/broadcasts?days=all").get_json()) == ["201", "202"]
    assert _ids(signed_in.get(f"{base}/broadcasts?days=%C2%B2").get_json()) == ["201", "202"]
    assert signed_in.get(f"{base}/broadcasts?days=3").status_code == 400
    resp = signed_in.post(f"{base}/broadcasts/approvals", json={"video_ids": ["201"]})
    assert resp.status_code == 200 and resp.get_json()["notice"]["code"] == "twitch.broadcasts.approved"
    assert signed_in.post(f"{base}/broadcasts/approvals", json={"video_ids": [201]}).status_code == 400
    assert _ids(signed_in.get(f"{base}/broadcasts").get_json()) == ["202"]
    resp = signed_in.post(f"{base}/broadcasts/approvals/remove", json={"video_ids": ["201"]})
    assert resp.get_json()["notice"]["params"] == {"count": 1}
    fake.route("videos", lambda q: {"data": [], "pagination": {}})
    resp = signed_in.post(f"{base}/broadcasts/refresh", json={"channel_id": CHANNEL})
    assert resp.status_code == 200
