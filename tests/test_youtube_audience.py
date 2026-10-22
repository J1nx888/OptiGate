"""Kids taking things off their own Watch page, and the admin page's list
of approvals nobody has any more (dashboard/services/youtube_audience.py,
the Watch API's /removed routes, the admin API's `unwatched`)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import db
from services import youtube_audience

CH, CH2 = "UC_x5XG1OV2P6uZZ5FSM9Ttw", "UCaaaaaaaaaaaaaaaaaaaaaa"
VID, DIRECT = "aqz-KE-bpKQ", "YE7VzlLtp-4"
HEADERS = {"X-OptiGate-Watch": "1"}
BASE = "/api/v1/integrations/youtube"
NOW = datetime(2026, 10, 3, 12, 0, tzinfo=timezone.utc)


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, params).lastrowid
    finally:
        conn.close()


def _rows(sql, params=()):
    conn = db.get_conn()
    try:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _user(name, *, on=True):
    return _exec("INSERT INTO users (username, display_name, password_hash, youtube_stage, created_at) "
                 "VALUES (?, ?, 'x', ?, ?)", (name.lower(), name, "curated" if on else None, db.now_iso()))


@pytest.fixture
def kid(api_app, monkeypatch):
    """A switched-on kid at the test client's address, one channel approved
    for everyone, one video approved for the kid alone."""
    monkeypatch.delenv("DASHBOARD_URL", raising=False)
    now = db.now_iso()
    _exec("INSERT INTO settings (key, value) VALUES ('yt_enabled', '1')")
    uid = _user("Kid")
    did = _exec("INSERT INTO devices (mac_address, user_id, bump_enabled, is_authenticated, created_at) "
                "VALUES ('02:00:00:00:00:01', ?, 1, 1, ?)", (uid, now))
    _exec("INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, active) "
          "VALUES (?, '02:00:00:00:00:01', '127.0.0.1', ?, ?, 'snapshot', 1)", (did, now, now))
    _exec("INSERT INTO yt_channels (channel_id, title, everyone, approved_at) VALUES (?, 'Blender', 1, ?)", (CH, now))
    _exec("INSERT INTO yt_videos (video_id, channel_id, channel_title, title, is_short, embeddable, last_synced_at) "
          "VALUES (?, ?, 'Blender', 'Bunny', 0, 1, ?)", (VID, CH, now))
    _exec("INSERT INTO yt_videos (video_id, channel_id, channel_title, title, is_short, embeddable, approved_at, "
          "last_synced_at) VALUES (?, 'UCother', 'Other', 'Volcanoes', 0, 1, ?, ?)", (DIRECT, now, now))
    _exec("INSERT INTO yt_video_users (video_id, user_id) VALUES (?, ?)", (DIRECT, uid))
    return {"user_id": uid, "client": api_app.test_client()}


def _remove(kid, kind, target_id, path="/watch/api/v1/removed"):
    return kid["client"].post(path, json={"kind": kind, "target_id": target_id}, headers=HEADERS)


def _catalog(kid):
    return kid["client"].get("/watch/api/v1/catalog").get_json()


# ---- the kid's side ----

def test_removing_a_channel_takes_it_and_its_videos_off_the_page_and_it_can_be_put_back(kid):
    assert [c["channel_id"] for c in _catalog(kid)["channels"]] == [CH]
    resp = _remove(kid, "channel", CH)
    assert resp.status_code == 200 and resp.get_json()["notice"]["code"] == "watch.removed.done"
    body = _catalog(kid)
    assert body["channels"] == []
    assert [v["video_id"] for v in body["recent"]] == [DIRECT], "only the directly approved video is left"
    assert [c["channel_id"] for c in body["removed"]["channels"]] == [CH]
    assert kid["client"].get(f"/watch/api/v1/channels/{CH}").status_code == 404
    assert kid["client"].get("/watch/api/v1/catalog/search?q=Bunny").get_json()["videos"] == []

    resp = _remove(kid, "channel", CH, "/watch/api/v1/removed/restore")
    assert resp.get_json()["notice"]["code"] == "watch.removed.restored"
    body = _catalog(kid)
    assert [c["channel_id"] for c in body["channels"]] == [CH] and body["removed"]["channels"] == []


def test_removing_a_directly_approved_video(kid):
    assert [v["video_id"] for v in _catalog(kid)["approved_videos"]] == [DIRECT]
    assert _remove(kid, "video", DIRECT).status_code == 200
    body = _catalog(kid)
    assert body["approved_videos"] == []
    assert [v["video_id"] for v in body["removed"]["videos"]] == [DIRECT]


def test_only_something_approved_for_the_kid_can_be_removed(kid):
    resp = _remove(kid, "channel", CH2)
    assert resp.status_code == 404 and resp.get_json()["error"]["code"] == "watch.removed.not_yours"
    assert _remove(kid, "video", "dQw4w9WgXcQ").status_code == 404, "a video from no channel of theirs"
    assert _rows("SELECT COUNT(*) FROM yt_user_removed") == [(0,)]


def test_a_kid_hides_one_video_inside_a_channel_and_puts_it_back(kid, signed_in):
    """internal #155. The channel stays; just that video leaves the kid's page,
    is listed under Removed, and is forgotten if the channel's approval goes."""
    client = kid["client"]
    assert _remove(kid, "video", VID).status_code == 200
    body = _catalog(kid)
    assert [v["video_id"] for v in body["recent"]] == [DIRECT], "only the one-off video is left"
    assert [c["channel_id"] for c in body["channels"]] == [CH]
    assert client.get(f"/watch/api/v1/channels/{CH}").get_json()["videos"] == []
    assert [v["video_id"] for v in body["removed"]["videos"]] == [VID]
    # Still approved: hiding only tidies the kid's own page.
    assert client.get(f"/watch/api/v1/videos/{VID}").get_json()["playable"] is True
    # It doesn't make the channel look unwatched to the parent.
    assert signed_in.get(BASE).get_json()["unwatched"] == []
    assert _remove(kid, "video", VID, "/watch/api/v1/removed/restore").status_code == 200
    assert VID in [v["video_id"] for v in _catalog(kid)["recent"]]
    assert _remove(kid, "video", VID).status_code == 200
    signed_in.delete(f"{BASE}/channels/{CH}")
    youtube_audience.reconcile(db.get_conn())
    assert _rows("SELECT COUNT(*) FROM yt_user_removed") == [(0,)]


def test_removal_needs_the_watch_header_and_changes_nothing_for_the_approval(kid):
    resp = kid["client"].post("/watch/api/v1/removed", json={"kind": "channel", "target_id": CH})
    assert resp.status_code == 403
    _remove(kid, "channel", CH)
    assert _rows("SELECT everyone FROM yt_channels WHERE channel_id = ?", (CH,)) == [(1,)]


def test_one_kids_removal_does_not_touch_anothers_page(kid):
    other = _user("Sam")
    _remove(kid, "channel", CH)
    conn = db.get_conn()
    assert youtube_audience.removed_ids(conn, other, "channel") == set()
    assert youtube_audience.removed_ids(conn, kid["user_id"], "channel") == {CH}
    conn.close()


# ---- the admin's list ----

def _unwatched(now=NOW):
    conn = db.get_conn()
    try:
        return youtube_audience.unwatched(conn, now)
    finally:
        conn.close()


def test_an_approval_is_listed_once_everyone_it_is_for_has_removed_it(kid):
    sam = _user("Sam")
    assert _unwatched() == []
    _remove(kid, "channel", CH)
    assert _unwatched() == [], "Sam still has it"
    conn = db.get_conn()
    conn.execute("INSERT INTO yt_user_removed (user_id, kind, target_id, created_at) VALUES (?, 'channel', ?, ?)",
                 (sam, CH, db.now_iso()))
    conn.close()
    (item,) = _unwatched()
    assert (item["kind"], item["target_id"], item["title"]) == ("channel", CH, "Blender")
    assert item["removed_by"] == ["Kid", "Sam"] and item["reminder"] is False and item["days"] == 0
    _remove(kid, "channel", CH, "/watch/api/v1/removed/restore")
    assert _unwatched() == []


def test_an_approval_for_nobody_who_is_switched_on_is_listed(kid):
    _exec("UPDATE users SET youtube_stage = NULL WHERE id = ?", (kid["user_id"],))
    items = {(i["kind"], i["target_id"]): i for i in _unwatched()}
    assert set(items) == {("channel", CH), ("video", DIRECT)}
    assert items[("video", DIRECT)]["removed_by"] == []
    assert items[("video", DIRECT)]["channel_title"] == "Other"


def test_a_device_approval_counts_through_the_person_who_owns_the_device(kid):
    now = db.now_iso()
    _exec("INSERT INTO yt_channels (channel_id, title, everyone, approved_at) VALUES (?, 'Device only', 0, ?)", (CH2, now))
    assert [i["target_id"] for i in _unwatched()] == [CH2]
    (device_id,) = _rows("SELECT id FROM devices")[0]
    _exec("INSERT INTO yt_channel_devices (channel_id, device_id) VALUES (?, ?)", (CH2, device_id))
    assert _unwatched() == []


def test_nothing_is_tracked_while_the_household_switch_is_off(kid):
    _exec("UPDATE settings SET value = '0' WHERE key = 'yt_enabled'")
    _exec("UPDATE users SET youtube_stage = NULL")
    assert _unwatched() == []
    assert _rows("SELECT COUNT(*) FROM yt_unwatched") == [(0,)]


def test_keep_hides_the_row_for_thirty_days_then_it_is_raised_again(kid, signed_in):
    _remove(kid, "video", DIRECT)
    assert [i["target_id"] for i in _unwatched()] == [DIRECT]
    _exec("UPDATE yt_unwatched SET since = '2026-10-03T12:00:00Z'")
    conn = db.get_conn()
    youtube_audience.keep(conn, "video", DIRECT, NOW)
    conn.close()
    assert _unwatched(NOW + timedelta(days=29)) == []
    (item,) = _unwatched(NOW + timedelta(days=30))
    assert item["reminder"] is True and item["days"] == 30
    # Kept again: another thirty days from then.
    conn = db.get_conn()
    youtube_audience.keep(conn, "video", DIRECT, NOW + timedelta(days=30))
    conn.close()
    assert _unwatched(NOW + timedelta(days=45)) == []
    assert _unwatched(NOW + timedelta(days=60))[0]["days"] == 60


def test_since_restarts_when_someone_has_it_again(kid):
    _remove(kid, "video", DIRECT)
    _unwatched(NOW)
    _remove(kid, "video", DIRECT, "/watch/api/v1/removed/restore")
    assert _rows("SELECT COUNT(*) FROM yt_unwatched") == [(0,)]
    _remove(kid, "video", DIRECT)
    assert _rows("SELECT kept_at FROM yt_unwatched") == [(None,)], "a fresh row, not the old one"


def test_removing_the_approval_clears_the_kids_removal_too(kid, signed_in):
    _remove(kid, "channel", CH)
    assert [i["target_id"] for i in signed_in.get(BASE).get_json()["unwatched"]] == [CH]
    resp = signed_in.post(f"{BASE}/approvals/remove", json={"channel_ids": [CH]})
    assert resp.status_code == 200
    assert signed_in.get(BASE).get_json()["unwatched"] == []
    assert _rows("SELECT COUNT(*) FROM yt_user_removed") == [(0,)]
    assert _rows("SELECT COUNT(*) FROM yt_unwatched") == [(0,)]


def test_the_admin_api_keeps_a_row(kid, signed_in):
    _remove(kid, "video", DIRECT)
    resp = signed_in.post(f"{BASE}/unwatched/keep", json={"kind": "video", "target_id": DIRECT})
    assert resp.status_code == 200 and resp.get_json()["notice"]["code"] == "youtube.unwatched.kept"
    assert signed_in.get(BASE).get_json()["unwatched"] == []
    gone = signed_in.post(f"{BASE}/unwatched/keep", json={"kind": "video", "target_id": "nope"})
    assert gone.status_code == 404 and gone.get_json()["error"]["code"] == "youtube.unwatched.not_found"


def test_a_reconcile_with_nothing_to_change_never_takes_the_write_lock(kid):
    """internal #166: the admin page reconciles on every load."""
    conn = db.get_conn()
    try:
        youtube_audience.reconcile(conn)
        statements: list[str] = []
        conn.set_trace_callback(statements.append)
        youtube_audience.reconcile(conn)
        conn.set_trace_callback(None)
    finally:
        conn.close()

    assert statements, "the reconcile still reads"
    assert not [s for s in statements if not s.lstrip().upper().startswith("SELECT")]
