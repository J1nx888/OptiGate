"""Integrations > YouTube API (the internal planning notes).
YouTube itself is never called: yt_api's operations are monkeypatched."""
from __future__ import annotations

import io
import json
from urllib.error import HTTPError, URLError

import pytest

import db
import yt_api
import yt_policy
from api_factories import make_device, make_group, make_user

KEY = "AIza" + "A" * 35
CH = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
VID = "aqz-KE-bpKQ"
BASE = "/api/v1/integrations/youtube"


@pytest.fixture(autouse=True)
def _no_dashboard_url(monkeypatch):
    monkeypatch.delenv("DASHBOARD_URL", raising=False)


def _q(sql, params=()):
    conn = db.get_conn()
    try:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _set_key():
    conn = db.get_conn()
    db.set_setting(conn, yt_policy.API_KEY_SETTING, KEY)
    conn.close()


@pytest.fixture
def fake_youtube(monkeypatch):
    monkeypatch.setattr(yt_api, "get_channel", lambda conn, **kw: {
        "channel_id": CH, "title": "Blender", "handle": "@BlenderOfficial", "thumbnail_url": None,
        "uploads_playlist_id": "UU" + CH[2:]})
    monkeypatch.setattr(yt_api, "get_videos", lambda conn, ids, **kw: [{
        "video_id": VID, "channel_id": CH, "channel_title": "Blender", "title": "Big Buck Bunny",
        "thumbnail_url": None, "published_at": None, "duration_seconds": 600, "embeddable": 1,
        "made_for_kids": None, "is_short": 0, "last_synced_at": db.now_iso()}])


def test_view_never_contains_the_key_and_reports_defaults(signed_in):
    _set_key()
    body = signed_in.get(BASE).get_json()
    assert body["api_key_set"] is True and KEY not in str(body)
    assert body["settings"] == {"quota_daily_limit": 10000, "search_quota_daily": 100,
                                "sync_interval_hours": 3, "search_retention_days": 5,
                                "channel_video_limit": 5000}
    assert body["watch_url"] == "https://optigate.home/watch"


def test_a_malformed_key_is_refused_before_any_call(signed_in, monkeypatch):
    monkeypatch.setattr(yt_api, "call", lambda *a, **k: pytest.fail("no call for a malformed key"))
    resp = signed_in.put(f"{BASE}/api-key", json={"api_key": "nope"})
    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "youtube.api_key.invalid"


def test_a_rejected_key_is_not_kept(signed_in, monkeypatch):
    def reject(*a, **k):
        raise yt_api.ApiHttpError(400, "keyInvalid")

    monkeypatch.setattr(yt_api, "call", reject)
    resp = signed_in.put(f"{BASE}/api-key", json={"api_key": KEY})
    assert resp.get_json()["error"]["code"] == "youtube.api_key.rejected"
    assert _q("SELECT value FROM settings WHERE key = 'yt_api_key'") == []


def test_a_key_that_cannot_be_encrypted_is_not_stored_readable(signed_in, monkeypatch, tmp_path):
    """internal #176: never plain text in the database as a fallback."""
    import stored_secrets
    monkeypatch.setenv("OG_SECRETS_KEY_PATH", str(tmp_path / "missing-directory" / "k.key"))
    stored_secrets._key_cache.clear()
    monkeypatch.setattr(yt_api, "call", lambda *a, **k: pytest.fail("not checked: it was never stored"))
    resp = signed_in.put(f"{BASE}/api-key", json={"api_key": KEY})
    assert resp.status_code == 500 and resp.get_json()["error"]["code"] == "youtube.api_key.cannot_store"
    assert _q("SELECT value FROM settings WHERE key = 'yt_api_key'") == []


def test_a_good_key_is_saved(signed_in, monkeypatch):
    monkeypatch.setattr(yt_api, "call", lambda *a, **k: {"items": []})
    resp = signed_in.put(f"{BASE}/api-key", json={"api_key": KEY})
    assert resp.get_json()["notice"]["code"] == "youtube.api_key.saved"


@pytest.fixture
def google(monkeypatch):
    """Google itself, one queued answer per request: a status and an error
    reason, or None when it can't be reached."""
    answers = []

    def answer(request, timeout=None):
        status, reason = answers.pop(0) or (None, None)
        if status is None:
            raise URLError("no route")
        if status == 200:
            return io.BytesIO(b'{"items": []}')
        body = json.dumps({"error": {"errors": [{"reason": reason}]}}).encode()
        raise HTTPError(request.full_url, status, "err", {}, io.BytesIO(body))

    monkeypatch.setattr(yt_api._OPENER, "open", answer)
    return answers


OK, REJECTED, UNREACHABLE = (200, None), (400, "keyInvalid"), None
NEW_KEY = "AIza" + "B" * 35


def _save_key(signed_in, key):
    body = signed_in.put(f"{BASE}/api-key", json={"api_key": key}).get_json()
    return (body.get("notice") or body["error"])["code"]


def _worked(signed_in):
    """Whether the key in use worked last time, as the page is told."""
    check = signed_in.get(BASE).get_json()["key_check"]
    return None if check is None else check["worked"]


def test_a_saved_keys_state_is_its_own(signed_in, google):
    google += [OK, UNREACHABLE, OK]
    assert _save_key(signed_in, KEY) == "youtube.api_key.saved" and _worked(signed_in) is True
    assert _save_key(signed_in, NEW_KEY) == "youtube.api_key.saved_unchecked" and _worked(signed_in) is False
    assert _save_key(signed_in, NEW_KEY) == "youtube.api_key.saved" and _worked(signed_in) is True


def test_a_rejected_key_leaves_the_earlier_ones_state(signed_in, google):
    google += [OK, REJECTED]
    _save_key(signed_in, KEY)
    assert _save_key(signed_in, NEW_KEY) == "youtube.api_key.rejected"
    body = signed_in.get(BASE).get_json()
    assert body["api_key_set"] is True and body["key_check"]["worked"] is True


def test_a_removed_keys_state_is_not_the_next_ones(signed_in, google):
    google += [OK, (403, "quotaExceeded")]
    _save_key(signed_in, KEY)
    signed_in.delete(f"{BASE}/api-key")
    assert _worked(signed_in) is None and _q("SELECT 1 FROM settings WHERE key = 'yt_key_check'") == []
    # Google said the day's quota is used up, so nothing is known about this one.
    assert _save_key(signed_in, NEW_KEY) == "youtube.api_key.saved_unchecked" and _worked(signed_in) is None


def test_an_update_with_nothing_to_look_up_says_nothing_about_the_key(signed_in, google):
    import yt_sync
    _set_key()
    conn = db.get_conn()
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    yt_sync.sync_once(conn)
    conn.close()
    assert signed_in.get(BASE).get_json()["sync"]["last_sync_at"] is not None
    assert _worked(signed_in) is None


def test_settings_are_range_checked(signed_in):
    resp = signed_in.put(f"{BASE}/settings", json={"quota_daily_limit": 10000, "search_quota_daily": 100,
                                                    "sync_interval_hours": 3, "search_retention_days": 31,
                                                    "channel_video_limit": 5000})
    error = resp.get_json()["error"]
    assert error["code"] == "youtube.settings.out_of_range" and error["field"] == "search_retention_days"


def _enable(signed_in):
    _set_key()
    assert signed_in.put(f"{BASE}/enabled", json={"enabled": True}).status_code == 200


def _embed_domain():
    return _q("SELECT mode, protected FROM domains WHERE pattern = ?", (yt_policy.EMBED_DOMAIN_PATTERN,))


PERSON = {"enabled": True, "include_shorts": False, "search_enabled": True, "search_daily_limit": 10}


def test_the_integration_is_off_by_default_and_turning_it_on_needs_a_key(signed_in):
    assert signed_in.get(BASE).get_json()["enabled"] is False
    resp = signed_in.put(f"{BASE}/enabled", json={"enabled": True})
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "youtube.enable.needs_key"
    _set_key()
    assert signed_in.put(f"{BASE}/enabled", json={"enabled": True}).get_json()["notice"]["code"] == "youtube.enable.on"
    assert signed_in.get(BASE).get_json()["enabled"] is True
    assert _embed_domain() == [], "on, but nobody is switched on yet: nothing is decrypted"


def test_a_person_cannot_be_switched_on_while_the_integration_is_off(signed_in):
    uid = make_user()
    _set_key()
    resp = signed_in.put(f"{BASE}/people/{uid}", json=PERSON)
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "youtube.disabled"
    assert _q("SELECT youtube_stage FROM users WHERE id = ?", (uid,)) == [(None,)]


def test_switching_a_person_on_creates_the_embed_domain_and_off_removes_it(signed_in):
    uid = make_user()
    _enable(signed_in)
    assert signed_in.put(f"{BASE}/people/{uid}", json=PERSON).status_code == 200
    assert _embed_domain() == [("bump", 1)]
    person = signed_in.get(BASE).get_json()["people"][0]
    assert (person["enabled"], person["search_enabled"]) == (True, True)
    assert signed_in.put(f"{BASE}/people/{uid}", json={**PERSON, "enabled": False}).status_code == 200
    assert _embed_domain() == []
    assert _q("SELECT youtube_stage, yt_search_enabled FROM users WHERE id = ?", (uid,)) == [(None, 1)]


def test_turning_the_integration_off_undoes_everything_but_keeps_choices_and_approvals(signed_in, fake_youtube):
    uid = make_user()
    _enable(signed_in)
    signed_in.put(f"{BASE}/people/{uid}", json=PERSON)
    signed_in.post(f"{BASE}/channels", json={"channel": "@BlenderOfficial", "access": {"is_global": True}})
    resp = signed_in.put(f"{BASE}/enabled", json={"enabled": False})
    assert resp.get_json()["notice"]["code"] == "youtube.enable.off"
    assert _embed_domain() == [], "no YouTube row is left in the domain list"
    assert _q("SELECT youtube_stage FROM users WHERE id = ?", (uid,)) == [("curated",)], "who was switched on is kept"
    assert _q("SELECT COUNT(*) FROM yt_channels") == [(1,)], "approvals are kept"
    signed_in.put(f"{BASE}/enabled", json={"enabled": True})
    assert _embed_domain() == [("bump", 1)], "switching back on restores it"


def test_people_list_their_devices_and_whether_each_can_play(signed_in):
    uid = make_user()
    make_device(user_id=uid)
    person = signed_in.get(BASE).get_json()["people"][0]
    assert [sorted(d) for d in person["devices"]] == [["bump_eligible", "id", "label"]]
    assert person["devices"][0]["bump_eligible"] is False


def test_bulk_remove_selected_approvals_and_all_of_them(signed_in, fake_youtube):
    _enable(signed_in)
    signed_in.post(f"{BASE}/channels", json={"channel": "@BlenderOfficial", "access": {"is_global": True}})
    signed_in.post(f"{BASE}/videos", json={"video": VID, "access": {"is_global": True}})
    empty = signed_in.post(f"{BASE}/approvals/remove", json={"channel_ids": [], "video_ids": []})
    assert empty.status_code == 400 and empty.get_json()["error"]["code"] == "youtube.approvals.none_selected"
    resp = signed_in.post(f"{BASE}/approvals/remove", json={"video_ids": [VID, "nope"]})
    assert resp.get_json()["notice"]["params"] == {"channels": 0, "videos": 1}
    assert _q("SELECT everyone FROM yt_videos WHERE video_id = ?", (VID,)) == [(0,)]
    assert _q("SELECT COUNT(*) FROM yt_channels") == [(1,)]
    signed_in.post(f"{BASE}/videos", json={"video": VID, "access": {"is_global": True}})
    resp = signed_in.post(f"{BASE}/approvals/remove", json={"all": True})
    assert resp.get_json()["notice"]["params"] == {"channels": 1, "videos": 1}
    body = signed_in.get(BASE).get_json()
    assert body["channels"] == [] and body["videos"] == []


def test_bulk_remove_refuses_a_malformed_list(signed_in):
    resp = signed_in.post(f"{BASE}/approvals/remove", json={"channel_ids": "UCx"})
    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "youtube.approvals.bad_ids"


def test_extra_searches_for_today_add_up_and_are_capped(signed_in):
    uid = make_user(display_name="Alex")
    resp = signed_in.post(f"{BASE}/people/{uid}/search-bonus", json={"extra": 5})
    notice = resp.get_json()["notice"]
    assert resp.status_code == 200 and notice["code"] == "youtube.search_bonus.added"
    assert notice["params"] == {"name": "Alex", "extra": 5, "total": 5}
    signed_in.post(f"{BASE}/people/{uid}/search-bonus", json={"extra": 3})
    person = next(p for p in signed_in.get(BASE).get_json()["people"] if p["id"] == uid)
    assert person["search_bonus_today"] == 8
    assert _q("SELECT yt_search_bonus, yt_search_bonus_day FROM users WHERE id = ?", (uid,)) == [
        (8, yt_api.quota_day())]
    # Yesterday's grant is not carried over: a new one starts from zero.
    conn = db.get_conn()
    conn.execute("UPDATE users SET yt_search_bonus_day = '2020-01-01' WHERE id = ?", (uid,))
    conn.close()
    assert next(p for p in signed_in.get(BASE).get_json()["people"] if p["id"] == uid)["search_bonus_today"] == 0
    again = signed_in.post(f"{BASE}/people/{uid}/search-bonus", json={"extra": 100}).get_json()["notice"]
    assert again["params"]["total"] == 100
    capped = signed_in.post(f"{BASE}/people/{uid}/search-bonus", json={"extra": 50}).get_json()["notice"]
    assert capped["params"] == {"name": "Alex", "extra": 0, "total": 100}
    bad = signed_in.post(f"{BASE}/people/{uid}/search-bonus", json={"extra": 101})
    assert bad.status_code == 400 and bad.get_json()["error"]["code"] == "youtube.search_bonus.out_of_range"
    assert signed_in.post(f"{BASE}/people/999/search-bonus", json={"extra": 1}).status_code == 404


def test_approve_a_channel_for_one_person_then_remove_it(signed_in, fake_youtube):
    _set_key()
    uid = make_user()
    resp = signed_in.post(f"{BASE}/channels", json={
        "channel": "https://www.youtube.com/@BlenderOfficial",
        "access": {"is_global": False, "user_ids": [uid], "group_ids": [], "device_ids": []}})
    assert resp.status_code == 201
    channel = signed_in.get(BASE).get_json()["channels"][0]
    assert channel["access"]["user_ids"] == [uid] and channel["title"] == "Blender"
    assert _q("SELECT value FROM settings WHERE key = 'yt_sync_run_now_requested_at'"), "a new channel triggers a sync"
    assert signed_in.delete(f"{BASE}/channels/{CH}").status_code == 200
    assert _q("SELECT COUNT(*) FROM yt_channel_users") == [(0,)]


def test_an_approval_needs_a_scope(signed_in, fake_youtube):
    _set_key()
    resp = signed_in.post(f"{BASE}/channels", json={
        "channel": "@BlenderOfficial", "access": {"is_global": False, "user_ids": [], "group_ids": [], "device_ids": []}})
    assert resp.get_json()["error"]["code"] == "youtube.access.required"


def test_a_lookup_failure_is_a_502_with_its_own_code(signed_in, monkeypatch):
    _set_key()

    def down(conn, **kw):
        raise yt_api.YouTubeApiError("down")

    monkeypatch.setattr(yt_api, "get_channel", down)
    resp = signed_in.post(f"{BASE}/channels", json={"channel": "@x_y_z", "access": {"is_global": True}})
    assert resp.status_code == 502 and resp.get_json()["error"]["code"] == "youtube.lookup_failed"


def test_approve_a_video_for_everyone_then_remove_keeps_the_cache_row(signed_in, fake_youtube):
    _set_key()
    signed_in.post(f"{BASE}/videos", json={"video": f"https://youtu.be/{VID}", "access": {"is_global": True}})
    assert _q("SELECT everyone FROM yt_videos WHERE video_id = ?", (VID,)) == [(1,)]
    signed_in.delete(f"{BASE}/videos/{VID}")
    assert _q("SELECT everyone FROM yt_videos WHERE video_id = ?", (VID,)) == [(0,)]


def _request(kind="video", user_id=None):
    conn = db.get_conn()
    try:
        return conn.execute(
            "INSERT INTO yt_requests (user_id, kind, target_id, title, channel_id, created_at) VALUES (?, ?, ?, 'T', ?, ?)",
            (user_id, kind, VID if kind == "video" else CH, CH, db.now_iso()),
        ).lastrowid
    finally:
        conn.close()


def test_approving_a_request_defaults_to_the_requester_and_closes_it(signed_in, fake_youtube):
    _set_key()
    uid = make_user()
    rid = _request(user_id=uid)
    resp = signed_in.post(f"{BASE}/requests/{rid}/decision", json={"action": "approve_video"})
    assert resp.status_code == 200
    assert _q("SELECT user_id FROM yt_video_users WHERE video_id = ?", (VID,)) == [(uid,)]
    assert _q("SELECT status FROM yt_requests WHERE id = ?", (rid,)) == [("approved",)]
    again = signed_in.post(f"{BASE}/requests/{rid}/decision", json={"action": "decline"})
    assert again.status_code == 409


@pytest.mark.parametrize("kind", ["channel", "video"])
def test_approving_a_request_keeps_everyone_who_already_had_it(signed_in, fake_youtube, kind):
    """internal #168: answering a request adds the requester; it never replaces."""
    _set_key()
    first = make_user("kid1", "Alex")
    second = make_user("kid2", "Sam")
    group = make_group()
    device = make_device()
    table, key, target = ("yt_channel", "channel_id", CH) if kind == "channel" else ("yt_video", "video_id", VID)
    signed_in.post(f"{BASE}/{kind}s", json={
        kind: target,
        "access": {"is_global": False, "user_ids": [first], "group_ids": [group], "device_ids": [device]},
    })

    rid = _request(kind=kind, user_id=second)
    resp = signed_in.post(f"{BASE}/requests/{rid}/decision", json={"action": f"approve_{kind}"})

    assert "youtube.approval.kept" in resp.get_data(as_text=True)
    assert _q(f"SELECT user_id FROM {table}_users WHERE {key} = ? ORDER BY user_id", (target,)) == [
        (first,), (second,)]
    assert _q(f"SELECT group_id FROM {table}_groups WHERE {key} = ?", (target,)) == [(group,)]
    assert _q(f"SELECT device_id FROM {table}_devices WHERE {key} = ?", (target,)) == [(device,)]

    # Asking again for someone who already has it changes nothing.
    rid = _request(kind=kind, user_id=second)
    resp = signed_in.post(f"{BASE}/requests/{rid}/decision", json={"action": f"approve_{kind}"})
    assert "youtube.approval.kept" in resp.get_data(as_text=True)
    assert len(_q(f"SELECT 1 FROM {table}_users WHERE {key} = ?", (target,))) == 2


def test_approving_a_request_leaves_an_everyone_approval_for_everyone(signed_in, fake_youtube):
    _set_key()
    uid = make_user()
    signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": {"is_global": True}})

    rid = _request(kind="channel", user_id=uid)
    resp = signed_in.post(f"{BASE}/requests/{rid}/decision", json={"action": "approve_channel"})

    assert "youtube.approval.still_everyone" in resp.get_data(as_text=True)
    assert _q("SELECT everyone FROM yt_channels WHERE channel_id = ?", (CH,)) == [(1,)]


def _previous(signed_in, request_id):
    requests = signed_in.get(BASE).get_json()["requests"]
    return next(r for r in requests if r["id"] == request_id)["previous"]


def test_a_request_says_when_it_was_declined_before_for_whom_and_why(signed_in):
    """internal #170."""
    alex = make_user("kid1", "Alex")
    sam = make_user("kid2", "Sam")
    assert _previous(signed_in, _request(user_id=sam)) is None

    for note in ("Too scary", ""):
        rid = _request(user_id=alex)
        signed_in.post(f"{BASE}/requests/{rid}/decision", json={"action": "decline", "note": note})

    previous = _previous(signed_in, _request(user_id=alex))
    assert previous["channel"] == []
    assert [(p["name"], p["same_requester"], p["count"], p["note"], p["automatic"]) for p in previous["item"]] == [
        ("Alex", True, 2, "Too scary", False)]
    assert previous["item"][0]["last_declined_at"].endswith("Z")

    # Someone else asking sees who it was declined for.
    other = _previous(signed_in, _request(user_id=sam))
    assert [(p["name"], p["same_requester"]) for p in other["item"]] == [("Alex", False)]


def test_a_video_request_says_when_its_channel_was_declined(signed_in):
    alex = make_user("kid1", "Alex")
    rid = _request(kind="channel", user_id=alex)
    signed_in.post(f"{BASE}/requests/{rid}/decision", json={"action": "decline", "note": "Not this channel"})

    previous = _previous(signed_in, _request(kind="video", user_id=alex))
    assert previous["item"] == []
    assert [(p["name"], p["note"]) for p in previous["channel"]] == [("Alex", "Not this channel")]


def test_declines_older_than_a_month_and_approvals_are_not_counted(signed_in, fake_youtube):
    _set_key()
    alex = make_user("kid1", "Alex")
    old = _request(user_id=alex)
    signed_in.post(f"{BASE}/requests/{old}/decision", json={"action": "decline"})
    conn = db.get_conn()
    conn.execute("UPDATE yt_requests SET decided_at = ? WHERE id = ?", (db.iso_secs_ago(31 * 24 * 60 * 60), old))
    conn.close()

    approved = _request(user_id=alex)
    signed_in.post(f"{BASE}/requests/{approved}/decision", json={"action": "approve_video"})
    signed_in.delete(f"{BASE}/videos/{VID}")

    assert _previous(signed_in, _request(user_id=alex)) is None


def test_a_decline_made_by_blocking_is_marked_as_automatic(signed_in):
    alex = make_user("kid1", "Alex")
    _request(user_id=alex)
    signed_in.post(f"{BASE}/blocked", json={"kind": "video", "target": VID})
    signed_in.delete(f"{BASE}/blocked/video/{VID}")

    previous = _previous(signed_in, _request(user_id=alex))
    assert [(p["count"], p["automatic"]) for p in previous["item"]] == [(1, True)]


def test_the_who_editor_still_replaces_the_people(signed_in, fake_youtube):
    _set_key()
    first = make_user("kid1", "Alex")
    second = make_user("kid2", "Sam")
    signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": {"is_global": False, "user_ids": [first]}})
    signed_in.put(f"{BASE}/channels/{CH}/access", json={"access": {"is_global": False, "user_ids": [second]}})
    assert _q("SELECT user_id FROM yt_channel_users WHERE channel_id = ?", (CH,)) == [(second,)]


def test_meta_counts_requests_still_waiting_for_the_sidebar_mark(signed_in):
    """Owner, 2026-10-03: a kid's request raised no alert anywhere. The
    sidebar marks Integrations -> YouTube while one is pending."""
    assert signed_in.get("/api/v1/meta").get_json()["youtube_pending_requests"] == 0
    first = _request(user_id=make_user())
    _request(kind="channel")
    # Off: the page has no Requests card, so there is nothing to point at.
    assert signed_in.get("/api/v1/meta").get_json()["youtube_pending_requests"] == 0
    _enable(signed_in)
    assert signed_in.get("/api/v1/meta").get_json()["youtube_pending_requests"] == 2
    signed_in.post(f"{BASE}/requests/{first}/decision", json={"action": "decline"})
    assert signed_in.get("/api/v1/meta").get_json()["youtube_pending_requests"] == 1


def test_declining_keeps_the_parents_note(signed_in):
    rid = _request(user_id=make_user())
    signed_in.post(f"{BASE}/requests/{rid}/decision", json={"action": "decline", "note": "Not yet"})
    assert _q("SELECT status, parent_note FROM yt_requests WHERE id = ?", (rid,)) == [("declined", "Not yet")]


def test_view_says_how_far_a_channels_older_videos_have_loaded(signed_in, monkeypatch):
    def state():
        return signed_in.get(BASE).get_json()["channels"][0]["older_videos"]

    def cursor(is_short, done):
        conn = db.get_conn()
        conn.execute("INSERT OR REPLACE INTO yt_channel_backfill (channel_id, is_short, page_token, done, updated_at) "
                     "VALUES (?, ?, 't', ?, ?)", (CH, is_short, done, db.now_iso()))
        conn.close()

    conn = db.get_conn()
    conn.execute("INSERT INTO yt_channels (channel_id, title, everyone, approved_at) VALUES (?, 'C', 1, ?)",
                 (CH, db.now_iso()))
    conn.execute("INSERT INTO yt_videos (video_id, channel_id, title, is_short, last_synced_at) "
                 "VALUES (?, ?, 't', 0, ?)", (VID, CH, db.now_iso()))
    conn.close()
    assert state() == "loading"

    cursor(0, 0)
    cursor(1, 1)
    assert state() == "loading"

    monkeypatch.setitem(yt_policy.INT_SETTINGS, yt_policy.CHANNEL_VIDEO_LIMIT_SETTING, (1, 1, 1))
    assert state() == "limit"

    cursor(0, 1)
    assert state() == "complete"


def test_usage_sums_today_by_purpose_and_has_fourteen_days(signed_in):
    conn = db.get_conn()
    conn.execute("INSERT INTO yt_api_calls (ts, quota_day, method, units, purpose, outcome) VALUES (?, ?, 'search', 1, 'search', 'ok'), (?, ?, 'videos', 3, 'sync', 'ok')",
                 (db.now_iso(), yt_api.quota_day(), db.now_iso(), yt_api.quota_day()))
    conn.close()
    body = signed_in.get(f"{BASE}/usage").get_json()
    # Searches are counted on their own allowance, not in the units.
    assert (body["units_used"], body["searches_used"], body["search_limit"]) == (3, 1, 100)
    assert body["by_purpose"]["search"] == 1 and body["by_purpose"]["sync"] == 3
    assert body["search_exhausted"] is False
    assert len(body["history"]) == 14 and body["history"][-1]["day"] == yt_api.quota_day()


def test_the_crunchyroll_page_no_longer_lists_the_youtube_domain(signed_in):
    conn = db.get_conn()
    yt_policy.ensure_embed_domain(conn)
    conn.close()
    domains = signed_in.get("/api/v1/integrations/crunchyroll").get_json()["required_domains"]
    assert all("nocookie" not in d["pattern"] for d in domains)


def test_sync_now_needs_a_key(signed_in):
    assert signed_in.post(f"{BASE}/sync").status_code == 409
    _set_key()
    assert signed_in.post(f"{BASE}/sync").get_json()["notice"]["code"] == "youtube.sync.requested"


def test_blocking_a_channel_removes_its_approvals_declines_requests_and_refuses_approving(signed_in, fake_youtube):
    """Owner request 2026-10-03: a block list. Blocking a channel also
    takes away videos of it that were approved one by one."""
    _set_key()
    access = {"is_global": True}
    signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": access})
    signed_in.post(f"{BASE}/videos", json={"video": VID, "access": access})
    rid = _request(user_id=make_user())
    resp = signed_in.post(f"{BASE}/blocked", json={"kind": "channel", "target": CH})
    assert resp.status_code == 201 and resp.get_json()["notice"]["code"] == "youtube.blocked.channel_added"
    assert _q("SELECT 1 FROM yt_channels") == []
    assert _q("SELECT everyone, approved_at FROM yt_videos WHERE video_id = ?", (VID,)) == [(0, None)]
    assert _q("SELECT status FROM yt_requests WHERE id = ?", (rid,)) == [("declined",)]
    blocked = signed_in.get(BASE).get_json()["blocked"]
    assert [(b["kind"], b["target_id"], b["title"]) for b in blocked] == [("channel", CH, "Blender")]
    for url, body in ((f"{BASE}/channels", {"channel": CH, "access": access}),
                      (f"{BASE}/videos", {"video": VID, "access": access})):
        refused = signed_in.post(url, json=body)
        assert refused.status_code == 409 and refused.get_json()["error"]["code"] == "youtube.blocked.unblock_first"
    assert signed_in.delete(f"{BASE}/blocked/channel/{CH}").status_code == 200
    assert signed_in.delete(f"{BASE}/blocked/channel/{CH}").status_code == 404
    assert signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": access}).status_code == 201


def test_blocking_a_video_works_without_youtube_and_takes_its_approval_away(signed_in, fake_youtube, monkeypatch):
    _set_key()
    signed_in.post(f"{BASE}/videos", json={"video": VID, "access": {"is_global": True}})

    def down(*a, **k):
        raise yt_api.QuotaExceeded("out")

    monkeypatch.setattr(yt_api, "get_videos", down)
    assert signed_in.post(f"{BASE}/blocked", json={"kind": "video", "target": f"https://youtu.be/{VID}"}).status_code == 201
    assert _q("SELECT everyone FROM yt_videos WHERE video_id = ?", (VID,)) == [(0,)]
    # Never seen and YouTube unreachable: still blocked, listed under its ID.
    assert signed_in.post(f"{BASE}/blocked", json={"kind": "video", "target": "dQw4w9WgXcQ"}).status_code == 201
    assert ("video", "dQw4w9WgXcQ", "dQw4w9WgXcQ") in _q("SELECT kind, target_id, title FROM yt_blocked")
    assert signed_in.post(f"{BASE}/blocked", json={"kind": "video", "target": "not a video"}).status_code == 400


def test_a_channel_is_set_to_videos_shorts_or_both(signed_in, fake_youtube):
    _set_key()
    signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": {"is_global": True}})
    assert _q("SELECT include_videos, include_shorts FROM yt_channels") == [(1, 0)]
    for content, expected in (("shorts", (0, 1)), ("both", (1, 1)), ("videos", (1, 0))):
        resp = signed_in.put(f"{BASE}/channels/{CH}/content", json={"content": content})
        assert resp.status_code == 200 and resp.get_json()["notice"]["code"] == f"youtube.channel.content_{content}"
        assert _q("SELECT include_videos, include_shorts FROM yt_channels") == [expected]
        channel = signed_in.get(BASE).get_json()["channels"][0]
        assert (channel["include_videos"], channel["include_shorts"]) == tuple(bool(v) for v in expected)
    assert signed_in.put(f"{BASE}/channels/{CH}/content", json={"content": "nothing"}).status_code == 400
    assert signed_in.put(f"{BASE}/channels/UCnope/content", json={"content": "both"}).status_code == 404


def test_a_channels_live_streams_are_off_until_a_parent_turns_them_on(signed_in, fake_youtube):
    """internal #171: approving a channel never turns its live streams on."""
    _set_key()
    signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": {"is_global": True}})
    assert _q("SELECT include_live FROM yt_channels") == [(0,)]
    assert signed_in.get(BASE).get_json()["channels"][0]["include_live"] is False

    _q("DELETE FROM settings WHERE key = ?", (yt_policy.SYNC_RUN_NOW_SETTING,))
    resp = signed_in.put(f"{BASE}/channels/{CH}/live", json={"access": {"is_global": True}})
    assert resp.status_code == 200 and resp.get_json()["notice"]["code"] == "youtube.channel.live_on"
    assert _q("SELECT include_live FROM yt_channels") == [(1,)]
    assert signed_in.get(BASE).get_json()["channels"][0]["live_access"]["is_global"] is True
    assert _q("SELECT 1 FROM settings WHERE key = ?", (yt_policy.SYNC_RUN_NOW_SETTING,)) == [(1,)], "loads them"

    resp = signed_in.put(f"{BASE}/channels/{CH}/live", json={"access": {"is_global": False}})
    assert resp.get_json()["notice"]["code"] == "youtube.channel.live_off"
    assert _q("SELECT include_live FROM yt_channels") == [(0,)]
    assert _q("SELECT COUNT(*) FROM yt_live_access") == [(0,)], "off is no row at all"
    assert signed_in.put(f"{BASE}/channels/{CH}/live", json={"include_live": True}).status_code == 400
    assert signed_in.put(f"{BASE}/channels/UCnope/live", json={"access": {"is_global": True}}).status_code == 404


def test_live_streams_can_be_on_for_one_person_and_include_live_says_on_for_someone(signed_in, fake_youtube):
    """internal #310: the catalogue sync still loads them while anyone has them."""
    _set_key()
    sam = make_user("sam")
    signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": {"is_global": True}})

    signed_in.put(f"{BASE}/channels/{CH}/live", json={"access": {"is_global": False, "user_ids": [sam]}})

    assert _q("SELECT include_live FROM yt_channels") == [(1,)]
    assert _q("SELECT user_id FROM yt_live_users") == [(sam,)]
    assert signed_in.get(BASE).get_json()["channels"][0]["live_access"]["user_ids"] == [sam]


def test_live_streams_can_be_turned_on_while_approving_and_are_kept_when_approving_again(signed_in, fake_youtube):
    _set_key()
    access = {"is_global": True}
    signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": access, "include_live": True})
    assert _q("SELECT include_live FROM yt_channels") == [(1,)]

    signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": access})
    assert _q("SELECT include_live FROM yt_channels") == [(1,)]


def test_what_a_channel_covers_can_be_chosen_while_approving_it(signed_in, fake_youtube):
    """internal #164: a Shorts-only channel must never show its regular videos,
    not even between approving it and changing the setting."""
    _set_key()
    access = {"is_global": True}

    resp = signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": access, "content": "shorts"})
    assert resp.status_code == 201
    assert _q("SELECT include_videos, include_shorts FROM yt_channels") == [(0, 1)]

    # Approving it again without a choice (to widen who it is for) keeps the setting.
    signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": access})
    assert _q("SELECT include_videos, include_shorts FROM yt_channels") == [(0, 1)]

    refused = signed_in.post(f"{BASE}/channels", json={"channel": CH, "access": access, "content": "nothing"})
    assert refused.status_code == 400


def test_a_requested_channel_can_be_approved_as_shorts_only(signed_in, fake_youtube):
    _set_key()
    rid = _request(kind="channel", user_id=make_user())

    resp = signed_in.post(f"{BASE}/requests/{rid}/decision", json={"action": "approve_channel", "content": "shorts"})

    assert resp.status_code == 200
    assert _q("SELECT include_videos, include_shorts FROM yt_channels") == [(0, 1)]
    assert _q("SELECT status FROM yt_requests WHERE id = ?", (rid,)) == [("approved",)]


def test_every_switch_change_is_on_the_events_page(signed_in):
    """internal #172: the household switch and a person's, once per real change."""
    uid = make_user("kid1", "Alex")
    _enable(signed_in)
    signed_in.put(f"{BASE}/enabled", json={"enabled": True})  # already on: nothing new
    signed_in.put(f"{BASE}/people/{uid}", json=PERSON)
    signed_in.put(f"{BASE}/people/{uid}", json={**PERSON, "search_daily_limit": 5})  # still on: nothing new
    signed_in.put(f"{BASE}/people/{uid}", json={**PERSON, "enabled": False})
    signed_in.put(f"{BASE}/enabled", json={"enabled": False})
    assert [r[0] for r in _q("SELECT message FROM system_events WHERE source = 'integrations' ORDER BY id")] == [
        "YouTube integration switched on by admin.",
        "YouTube integration switched on for kid1 by admin.",
        "YouTube integration switched off for kid1 by admin.",
        "YouTube integration switched off by admin.",
    ]
