"""Kid search for Twitch channels (internal #152 step B9; design "Search"):
search.py through the Watch page's routes, against a fake Twitch."""
from __future__ import annotations

import json
import time

import pytest

import db
import integration_switch as switch
import stored_secrets
from services import report

from og_integrations.twitch import config, helix, search
from og_integrations.twitch.tests.fake_twitch import CLIENT_ID, SECRET, FakeTwitch

TWITCH = "twitch"
API = "/watch/api/v1/twitch"
HEADERS = {"X-OptiGate-Watch": "1"}
FINE, OFFLINE_LABELLED, LIVE_LABELLED, ALLOWED_LABEL, BLOCKED_GAME_CH, BLOCKED, MINE, NO_CATEGORY = (
    "2001", "2002", "2003", "2004", "2005", "2006", "2007", "2008")
GAME, BLOCKED_GAME = "509658", "29452"

# Twitch's search answer: (id, login, live, game_id), and each channel's
# labels in the extra call.
RESULTS = [
    (FINE, "finechannel", True, GAME),
    (OFFLINE_LABELLED, "quietone", False, ""),
    (LIVE_LABELLED, "edgyone", True, GAME),
    (ALLOWED_LABEL, "gamerone", True, GAME),
    (BLOCKED_GAME_CH, "horrorone", True, BLOCKED_GAME),
    (BLOCKED, "blockedone", False, ""),
    (MINE, "mychannel", False, ""),
    (NO_CATEGORY, "nocatone", True, ""),
]
LABELS = {OFFLINE_LABELLED: ["ProfanityVulgarity"], LIVE_LABELLED: ["ProfanityVulgarity"],
          ALLOWED_LABEL: ["MatureGame"]}


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, params).lastrowid
    finally:
        conn.close()


def _rows(sql, params=()):
    conn = db.get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def _search_answer(query):
    return {"data": [
        {"id": cid, "broadcaster_login": login, "display_name": login.title(), "is_live": live, "game_id": game,
         "game_name": "", "title": "a stream title search must not show",
         "thumbnail_url": f"https://static-cdn.jtvnw.net/jtv_user_pictures/{cid}.png"}
        for cid, login, live, game in RESULTS
    ]}


def _channels_answer(query):
    return {"data": [
        {"broadcaster_id": cid, "game_id": next(g for c, _, _, g in RESULTS if c == cid),
         "content_classification_labels": LABELS.get(cid, [])}
        for cid in query.get("broadcaster_id", [])
    ]}


def _users_answer(query):
    return {"data": [
        {"id": cid, "login": login, "description": f"  All about\n{login}.  ",
         "offline_image_url": f"https://static-cdn.jtvnw.net/jtv_user_pictures/{cid}-channel_offline_image.png"}
        for cid, login, _, _ in RESULTS if cid in query.get("id", [])
    ]}


@pytest.fixture
def twitch(monkeypatch):
    fake = FakeTwitch()
    monkeypatch.setattr(helix._OPENER, "open", fake.open)
    fake.route("search/channels", _search_answer)
    fake.route("channels", _channels_answer)
    fake.route("users", _users_answer)
    return fake


@pytest.fixture
def kid(api_app, twitch, monkeypatch):
    """Twitch on for one kid with one tablet, search switched on with a cap
    of 3; they may watch MatureGame. One channel approved for them, one
    blocked, one category blocked."""
    monkeypatch.delenv("DASHBOARD_URL", raising=False)
    now = db.now_iso()
    uid = _exec("INSERT INTO users (username, display_name, password_hash, created_at) "
                "VALUES ('kid', 'Kid', 'x', ?)", (now,))
    did = _exec("INSERT INTO devices (mac_address, user_id, bump_enabled, is_authenticated, created_at) "
                "VALUES ('02:00:00:00:00:01', ?, 1, 1, ?)", (uid, now))
    _exec("INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, "
          "source, active) VALUES (?, '02:00:00:00:00:01', '127.0.0.1', ?, ?, 'snapshot', 1)", (did, now, now))
    conn = db.get_conn()
    try:
        with db.transaction(conn):
            switch.set_enabled(conn, TWITCH, True)
            switch.set_person(conn, TWITCH, uid, True)
        db.set_setting(conn, config.CLIENT_ID_SETTING, CLIENT_ID)
        stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, SECRET)
    finally:
        conn.close()
    _exec("INSERT INTO tw_people (user_id, search_enabled, search_cap) VALUES (?, 1, 3)", (uid,))
    _exec("INSERT INTO tw_user_labels (user_id, label_id) VALUES (?, 'MatureGame')", (uid,))
    _exec("INSERT INTO tw_channels (channel_id, login, display_name, approved_at) VALUES (?, 'mychannel', "
          "'Mychannel', ?)", (MINE, now))
    _exec("INSERT INTO tw_channel_users (channel_id, user_id) VALUES (?, ?)", (MINE, uid))
    _exec("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'Blockedone', ?)",
          (BLOCKED, now))
    _exec("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('category', ?, 'Horror', ?)",
          (BLOCKED_GAME, now))
    return {"user_id": uid, "device_id": did, "client": api_app.test_client()}


def _search(kid, q="one"):
    return kid["client"].post(API + "/search", json={"q": q}, headers=HEADERS)


def _ask(kid, channel_id, **extra):
    return kid["client"].post(API + "/requests", json={"kind": "channel", "channel_id": channel_id, **extra},
                              headers=HEADERS)


def _code(resp):
    return resp.get_json()["error"]["code"]


# ---- switched on per person ----

def test_search_is_off_until_a_parent_switches_it_on(kid, twitch):
    _exec("DELETE FROM tw_people")
    state = kid["client"].get(API + "/search").get_json()["search"]
    assert state["enabled"] is False and state["reason"] == "disabled"
    resp = _search(kid)
    assert resp.status_code == 403 and _code(resp) == "twitch.search.disabled"
    assert twitch.calls("search/channels") == []


def test_nothing_for_a_device_twitch_isnt_on_for(kid, twitch):
    _exec("DELETE FROM integration_people")
    for resp in (kid["client"].get(API + "/search"), _search(kid)):
        assert resp.status_code == 403 and _code(resp) == "twitch.watch.not_on"
    assert twitch.calls("search/channels") == []


def test_an_empty_search_is_refused(kid, twitch):
    resp = _search(kid, "   ")
    assert resp.status_code == 400 and _code(resp) == "validation.required"
    assert twitch.calls("search/channels") == []


# ---- what a result shows ----

def test_a_result_shows_name_picture_about_and_banner_only(kid):
    body = _search(kid).get_json()
    fine = next(r for r in body["results"] if r["channel_id"] == FINE)
    assert fine == {
        "channel_id": FINE, "login": "finechannel", "display_name": "Finechannel",
        "picture_url": f"https://static-cdn.jtvnw.net/jtv_user_pictures/{FINE}.png",
        "no_category": False, "approved": False, "asked": None,
        "about": "All about finechannel.",
        "banner_url": f"https://static-cdn.jtvnw.net/jtv_user_pictures/{FINE}-channel_offline_image.png",
    }
    assert "a stream title search must not show" not in json.dumps(body)


def test_the_about_text_and_banners_are_read_in_one_call_for_the_shown_results(kid, twitch):
    shown = [r["channel_id"] for r in _search(kid).get_json()["results"]]
    [call] = twitch.calls("users")
    # Only what is shown: a left-out channel's text isn't fetched.
    assert call["id"] == shown


def test_a_long_about_text_is_cut_and_a_banner_from_elsewhere_isnt_shown(kid, twitch):
    twitch.route("users", lambda q: {"data": [
        {"id": FINE, "description": "x" * 400, "offline_image_url": "https://evil.example/banner.png"},
        {"id": MINE, "description": "", "offline_image_url": ""},
    ]})
    results = {r["channel_id"]: r for r in _search(kid).get_json()["results"]}
    assert results[FINE]["about"] == "x" * search.ABOUT_LEN and results[FINE]["banner_url"] is None
    assert results[MINE]["about"] is None and results[MINE]["banner_url"] is None
    # A channel the call didn't answer for is still shown, without them.
    assert results[NO_CATEGORY]["about"] is None


def test_results_are_shown_without_the_about_text_when_its_call_fails(kid, twitch):
    twitch.route("users", lambda q: (500, {"message": "boom"}, None))
    resp = _search(kid)
    assert resp.status_code == 200
    assert {(r["about"], r["banner_url"]) for r in resp.get_json()["results"]} == {(None, None)}


def test_left_out_blocked_channels_and_live_ones_the_person_mustnt_see(kid):
    shown = [r["channel_id"] for r in _search(kid).get_json()["results"]]
    assert shown == [FINE, OFFLINE_LABELLED, ALLOWED_LABEL, MINE, NO_CATEGORY]
    # LIVE_LABELLED: live with a label the kid is refused. BLOCKED_GAME_CH:
    # live in a blocked category. BLOCKED: on the block list. An offline
    # channel's labels don't leave it out; an allowed label doesn't.


def test_a_standing_label_exception_lets_the_channel_through(kid):
    # A channel approved for nobody yet keeps its exceptions (admin page).
    _exec("INSERT INTO tw_channels (channel_id, login, display_name, approved_at) VALUES (?, 'edgyone', 'Edgyone', ?)",
          (LIVE_LABELLED, db.now_iso()))
    _exec("INSERT INTO tw_label_exceptions (user_id, channel_id, label_id, created_at) "
          "VALUES (?, ?, 'ProfanityVulgarity', ?)", (kid["user_id"], LIVE_LABELLED, db.now_iso()))
    assert LIVE_LABELLED in [r["channel_id"] for r in _search(kid).get_json()["results"]]


def test_no_category_and_approved_are_marked(kid):
    results = {r["channel_id"]: r for r in _search(kid).get_json()["results"]}
    assert results[NO_CATEGORY]["no_category"] is True
    assert results[OFFLINE_LABELLED]["no_category"] is False, "offline: no stream, no note"
    assert results[MINE]["approved"] is True


def test_the_labels_are_read_in_one_call_for_the_page(kid, twitch):
    _search(kid)
    calls = twitch.calls("channels")
    assert len(calls) == 1 and sorted(calls[0]["broadcaster_id"]) == sorted(c for c, *_ in RESULTS)
    assert twitch.calls("search/channels")[0] == {"query": ["one"], "first": [str(search.RESULTS)]}


def test_a_channel_the_label_call_didnt_answer_for_is_left_out(kid, twitch):
    twitch.route("channels", lambda q: {"data": [d for d in _channels_answer(q)["data"]
                                                 if d["broadcaster_id"] != FINE]})
    assert FINE not in [r["channel_id"] for r in _search(kid).get_json()["results"]]


def test_no_results_when_the_label_call_fails(kid, twitch):
    twitch.route("channels", lambda q: (500, {"message": "boom"}, None))
    resp = _search(kid)
    assert resp.status_code == 503 and _code(resp) == "twitch.search.unreachable"
    assert _rows("SELECT * FROM tw_searches") == [] and _rows("SELECT * FROM tw_search_items") == []


# ---- the cap and the household guard ----

def test_the_daily_cap_and_more_today(kid, twitch):
    for q in ("one", "two", "three"):
        assert _search(kid, q).status_code == 200
    resp = _search(kid, "four")
    assert resp.status_code == 429 and _code(resp) == "twitch.search.daily_limit"
    assert len(twitch.calls("search/channels")) == 3
    state = kid["client"].get(API + "/search").get_json()["search"]
    assert state == {"enabled": True, "cap": 3, "bonus_today": 0, "used_today": 3, "remaining_today": 0,
                     "reason": "daily_limit", "today": ["three", "two", "one"]}
    conn = db.get_conn()
    try:
        from og_integrations.twitch import admin
        admin.add_search_bonus(conn, kid["user_id"], 2)
    finally:
        conn.close()
    body = _search(kid, "four").get_json()
    assert body["search"]["remaining_today"] == 1 and body["search"]["bonus_today"] == 2


def test_todays_searches_are_listed_and_running_one_again_costs_nothing(kid, twitch):
    for q in ("one", "two", "three"):
        _search(kid, q)
    # Again, in any letter case, even with the cap used up: Twitch is asked
    # again (who is live may have changed), the cap isn't.
    resp = _search(kid, "  ONE ")
    assert resp.status_code == 200 and resp.get_json()["results"]
    assert len(twitch.calls("search/channels")) == 4
    state = resp.get_json()["search"]
    assert (state["used_today"], state["remaining_today"]) == (3, 0)
    assert state["today"] == ["ONE", "three", "two"]
    # The parent's page counts the same way.
    conn = db.get_conn()
    try:
        from og_integrations.twitch import admin
        [person] = [p for p in admin.view(conn)["people"] if p["id"] == kid["user_id"]]
    finally:
        conn.close()
    assert person["searches_today"] == 3


def test_yesterdays_searches_are_not_listed_or_counted(kid):
    _exec("INSERT INTO tw_searches (ts, user_id, query) VALUES (?, ?, 'old')",
          (db.iso_secs_ago(2 * 86400), kid["user_id"]))
    state = kid["client"].get(API + "/search").get_json()["search"]
    assert (state["today"], state["used_today"]) == ([], 0)


def test_only_the_newest_searches_are_listed(kid):
    _exec("UPDATE tw_people SET search_cap = NULL")
    for n in range(search.TODAY_SHOWN + 2):
        _exec("INSERT INTO tw_searches (ts, user_id, query) VALUES (?, ?, ?)",
              (db.now_iso(), kid["user_id"], f"q{n}"))
    state = kid["client"].get(API + "/search").get_json()["search"]
    assert len(state["today"]) == search.TODAY_SHOWN and state["today"][0] == f"q{search.TODAY_SHOWN + 1}"
    assert state["used_today"] == search.TODAY_SHOWN + 2


def test_no_cap(kid):
    _exec("UPDATE tw_people SET search_cap = NULL")
    for n in range(5):
        body = _search(kid, f"search {n}").get_json()
    assert body["search"]["cap"] is None and body["search"]["remaining_today"] is None
    assert body["search"]["used_today"] == 5


def test_the_household_guard_applies_to_no_cap_too(kid, twitch):
    _exec("UPDATE tw_people SET search_cap = NULL")
    for _ in range(search.PER_MINUTE):
        _exec("INSERT INTO tw_searches (ts, user_id, query) VALUES (?, NULL, 'x')", (db.now_iso(),))
    resp = _search(kid)
    assert resp.status_code == 429 and _code(resp) == "twitch.search.busy"
    assert twitch.calls("search/channels") == []


def test_searching_waits_while_twitchs_bucket_is_low(kid, twitch):
    conn = db.get_conn()
    try:
        helix.RateLimit(800, search.RESERVE - 1, int(time.time()) + 30).save(conn)
    finally:
        conn.close()
    resp = _search(kid)
    assert resp.status_code == 429 and _code(resp) == "twitch.search.busy"
    assert twitch.calls("search/channels") == []


# ---- the log ----

def test_every_search_is_logged_and_on_the_report(kid):
    _search(kid, "  minecraft   builds ")
    assert [(r["user_id"], r["device_id"], r["query"], r["result_count"])
            for r in _rows("SELECT * FROM tw_searches")] == [(kid["user_id"], kid["device_id"], "minecraft builds", 5)]
    logged = _rows("SELECT domain, path, reason, allowed FROM access_log WHERE reason = 'tw_search'")
    assert logged == [{"domain": "www.twitch.tv", "path": "/search?term=minecraft%20builds", "reason": "tw_search",
                       "allowed": 1}]
    assert report.ACCESS_LOG_REASON_LABELS["tw_search"] == "searched Twitch from the Watch page"


def test_each_different_search_is_its_own_row_on_the_report_gh823(kid):
    for words in ("one", "two", "one"):
        _search(kid, words)
    paths = [r["path"] for r in _rows("SELECT path FROM access_log WHERE reason = 'tw_search' ORDER BY id")]
    assert paths == ["/search?term=one", "/search?term=two"]


def test_the_api_calls_are_logged_as_search(kid):
    _search(kid)
    assert {(r["method"], r["purpose"], r["user_id"]) for r in _rows("SELECT * FROM tw_api_calls")} >= {
        ("search/channels", "search", kid["user_id"]), ("channels", "search", kid["user_id"])}


# ---- asking for a channel ----

def test_asking_for_a_channel_search_showed(kid):
    _search(kid)
    resp = _ask(kid, FINE, title="Something else", thumbnail_url="https://evil.example/x.png")
    assert resp.status_code == 201
    [row] = _rows("SELECT kind, target_id, title, channel_title, thumbnail_url, login, user_id, status "
                  "FROM tw_requests")
    assert row == {"kind": "channel", "target_id": FINE, "title": "Finechannel", "channel_title": "Finechannel",
                   "thumbnail_url": f"https://static-cdn.jtvnw.net/jtv_user_pictures/{FINE}.png",
                   "login": "finechannel", "user_id": kid["user_id"], "status": "pending"}
    assert next(r for r in _search(kid).get_json()["results"] if r["channel_id"] == FINE)["asked"] == "pending"
    listed = kid["client"].get(API + "/requests").get_json()["items"]
    assert [(r["kind"], r["title"]) for r in listed] == [("channel", "Finechannel")]


def test_a_channel_search_never_showed_cant_be_asked_for(kid):
    resp = _ask(kid, "9999")
    assert resp.status_code == 404 and _code(resp) == "watch.request.unknown"


@pytest.mark.parametrize("channel_id, status, code", [
    (BLOCKED, 403, "watch.request.blocked"),
    (MINE, 409, "watch.request.already_approved"),
])
def test_a_blocked_or_approved_channel_isnt_asked_for(kid, channel_id, status, code):
    _exec("INSERT INTO tw_search_items (channel_id, login, display_name, last_seen_at) VALUES (?, 'x', 'X', ?)",
          (channel_id, db.now_iso()))
    resp = _ask(kid, channel_id)
    assert resp.status_code == status and _code(resp) == code


def test_no_channel_requests_with_search_off(kid):
    _search(kid)
    _exec("UPDATE tw_people SET search_enabled = 0")
    resp = _ask(kid, FINE)
    assert resp.status_code == 403 and _code(resp) == "twitch.search.disabled"


def test_what_search_showed_is_kept_30_days(kid):
    _exec("INSERT INTO tw_search_items (channel_id, login, display_name, last_seen_at) "
          "VALUES ('42', 'old', 'Old', '2020-01-01T00:00:00Z')")
    _search(kid)
    ids = {r["channel_id"] for r in _rows("SELECT channel_id FROM tw_search_items")}
    assert "42" not in ids and FINE in ids
