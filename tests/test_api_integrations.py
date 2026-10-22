"""The Crunchyroll integration API (spa/steps/13-page-integrations.md)."""
from __future__ import annotations

import db
from api_factories import make_domain, make_user

CR_URL = "https://www.crunchyroll.com/series/GYE5K0XVR/ace-attorney"


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        conn.execute(sql, params)
    finally:
        conn.close()


def _rows():
    conn = db.get_conn()
    try:
        return [tuple(r) for r in conn.execute(
            "SELECT user_id, series_id, series_name FROM user_shows ORDER BY user_id, series_id")]
    finally:
        conn.close()


def _approve(signed_in, **body):
    return signed_in.post("/api/v1/integrations/crunchyroll/approvals", json=body)


def _error(resp):
    assert resp.status_code == 400, resp.get_json()
    return resp.get_json()["error"]


def test_view_groups_by_series_and_sorts_users_case_insensitively(signed_in):
    zed, amy = make_user("kid1", "zed"), make_user("kid2", "Amy")
    for uid in (zed, amy):
        _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'one piece')", (uid,))
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G2', 'Ace')", (zed,))
    make_domain(r"crunchyroll\.com", is_global=1, protected=1, note="Main site")
    make_domain(r"not-required\.example", is_global=1)
    body = signed_in.get("/api/v1/integrations/crunchyroll").get_json()
    assert body["series"] == [
        {"series_id": "G2", "series_name": "Ace", "users": [{"id": zed, "name": "zed"}]},
        {"series_id": "G1", "series_name": "one piece",
         "users": [{"id": amy, "name": "Amy"}, {"id": zed, "name": "zed"}]},
    ]
    assert body["known_series"] == [{"series_id": "G2", "series_name": "Ace"},
                                    {"series_id": "G1", "series_name": "one piece"}]
    assert body["enabled"] is False  # a fresh install
    assert body["has_stash"] is False
    assert body["users"] == [
        {"id": amy, "display_name": "Amy", "enabled": False, "shows": 1,
         "devices_decrypted": [], "devices_blocked": []},
        {"id": zed, "display_name": "zed", "enabled": False, "shows": 2,
         "devices_decrypted": [], "devices_blocked": []},
    ]
    assert [d["pattern_display"] for d in body["required_domains"]] == ["crunchyroll.com"]
    required = body["required_domains"][0]
    assert required["is_regex"] is False and required["note"] == "Main site" and isinstance(required["id"], int)


def test_no_users_is_checked_before_a_bad_url(signed_in):
    error = _error(_approve(signed_in, user_ids=[], url="https://example.com/nope"))
    assert error["code"] == "integrations.crunchyroll.no_users" and error["field"] == "user_ids"


def test_approve_by_url_for_several_users_drops_unknown_ones(signed_in):
    a, b = make_user("kid1"), make_user("kid2")
    resp = _approve(signed_in, user_ids=[a, b, 9999], url=CR_URL, name="Ace Attorney")
    assert resp.status_code == 201
    assert resp.get_json()["notice"] == {"code": "integrations.crunchyroll.approved",
                                         "text": "Approved Ace Attorney for 2 user(s).",
                                         "params": {"name": "Ace Attorney", "count": 2}, "level": "success"}
    assert _rows() == [(a, "GYE5K0XVR", "Ace Attorney"), (b, "GYE5K0XVR", "Ace Attorney")]


def test_all_unknown_users(signed_in):
    assert _error(_approve(signed_in, user_ids=[9998, 9999], url=CR_URL, name="X"))["code"] == \
        "integrations.crunchyroll.users_gone"


def test_bad_url_and_unknown_pick_use_the_users_page_errors(signed_in):
    a = make_user("kid1")
    assert _error(_approve(signed_in, user_ids=[a], url="https://example.com/x"))["code"] == "shows.bad_url"
    assert _error(_approve(signed_in, user_ids=[a], existing_series_id="GNOPE"))["code"] == "shows.not_on_record"


def test_picked_show_wins_and_an_existing_approval_just_refreshes_the_name(signed_in):
    a, b = make_user("kid1"), make_user("kid2")
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'Old name')", (a,))
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'New name')", (b,))
    resp = _approve(signed_in, user_ids=[a], existing_series_id="G1", url=CR_URL)
    assert resp.status_code == 201
    names = {row[2] for row in _rows() if row[0] == a}
    assert len(names) == 1 and names <= {"Old name", "New name"}
    assert all(row[1] == "G1" for row in _rows())  # the URL was ignored


def test_remove_one_and_remove_all(signed_in):
    a, b = make_user("kid1"), make_user("kid2")
    for uid in (a, b):
        _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'One')", (uid,))
    resp = signed_in.delete(f"/api/v1/integrations/crunchyroll/shows/G1/users/{a}")
    assert resp.get_json()["notice"]["code"] == "integrations.crunchyroll.removed_from_user"
    assert _rows() == [(b, "G1", "One")]
    resp = signed_in.delete("/api/v1/integrations/crunchyroll/shows/G1")
    assert resp.get_json()["notice"]["params"] == {"count": 1}
    assert _rows() == []
    error = _error(signed_in.delete("/api/v1/integrations/crunchyroll/shows/G1"))
    assert error["code"] == "integrations.crunchyroll.not_approved"


def test_integrations_need_session_and_csrf(api_client):
    assert api_client.get("/api/v1/integrations/crunchyroll").status_code == 401


def test_integrations_writes_need_the_csrf_token(signed_in):
    client = signed_in.client
    assert client.post("/api/v1/integrations/crunchyroll/approvals", json={"user_ids": []}).status_code == 403
    assert client.delete("/api/v1/integrations/crunchyroll/shows/G1").status_code == 403


# ---- the list of integrations (internal #172) ----

def test_overview_lists_every_integration_with_its_state(signed_in):
    watcher = make_user("kid1", "Alex")
    make_user("kid2", "Sam")
    body = signed_in.get("/api/v1/integrations").get_json()
    assert body == {"integrations": [
        {"key": "youtube", "name": "YouTube", "content_type": "video", "enabled": False,
         "people_on": 0, "admin_path": "integrations/youtube"},
        {"key": "crunchyroll", "name": "Crunchyroll", "content_type": "streaming", "enabled": False,
         "people_on": 0, "admin_path": "integrations/crunchyroll"},
    ]}

    _exec("INSERT INTO settings (key, value) VALUES ('yt_enabled', '1')")
    _exec("UPDATE users SET youtube_stage = 'curated'")
    _exec("UPDATE settings SET value = '1' WHERE key = 'crunchyroll_enabled'")
    _exec("INSERT INTO integration_people (integration, user_id) VALUES ('crunchyroll', ?)", (watcher,))
    state = {i["key"]: (i["enabled"], i["people_on"])
             for i in signed_in.get("/api/v1/integrations").get_json()["integrations"]}
    assert state == {"youtube": (True, 2), "crunchyroll": (True, 1)}


def test_overview_needs_a_signed_in_admin(api_client):
    assert api_client.get("/api/v1/integrations").status_code == 401


# ---- switching Crunchyroll on and off (internal #172) ----

def _switch(signed_in, enabled, key="crunchyroll"):
    return signed_in.put(f"/api/v1/integrations/{key}/enabled", json={"enabled": enabled})


def _person(signed_in, user_id, enabled, key="crunchyroll"):
    return signed_in.put(f"/api/v1/integrations/{key}/people/{user_id}", json={"enabled": enabled})


def _count(sql, params=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


def _events():
    conn = db.get_conn()
    try:
        return [r["message"] for r in conn.execute(
            "SELECT message FROM system_events WHERE source = 'integrations' ORDER BY id")]
    finally:
        conn.close()


def test_switching_on_creates_the_rows_and_off_removes_them_keeping_approvals(signed_in):
    kid = make_user("kid1", "Alex")
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'Show')", (kid,))

    resp = _switch(signed_in, True)
    assert resp.status_code == 200, resp.get_json()
    notice = resp.get_json()["notice"]
    assert notice["code"] == "integrations.switch.on" and notice["params"] == {"name": "Crunchyroll"}
    assert notice["followup"]["code"].startswith("adguard.apply.")
    view = signed_in.get("/api/v1/integrations/crunchyroll").get_json()
    assert view["enabled"] is True
    assert "crunchyroll.com" in [d["pattern_display"] for d in view["required_domains"]]
    assert _count("SELECT COUNT(*) FROM domains WHERE protected = 1") > 20

    notice = _switch(signed_in, False).get_json()["notice"]
    assert notice["code"] == "integrations.switch.off"
    assert _count("SELECT COUNT(*) FROM domains") == 0
    assert _count("SELECT COUNT(*) FROM user_shows") == 1
    assert _count("SELECT COUNT(*) FROM integration_stash") == 1
    assert signed_in.get("/api/v1/integrations/crunchyroll").get_json()["required_domains"] == []

    assert _events() == [
        "Crunchyroll integration switched on by admin.",
        "Crunchyroll integration switched off by admin.",
    ]
    _switch(signed_in, False)  # no change, no new event
    assert len(_events()) == 2


def test_a_persons_switch_needs_the_household_switch_and_is_recorded(signed_in):
    kid = make_user("kid1", "Alex")
    refused = _person(signed_in, kid, True)
    assert refused.status_code == 409
    assert refused.get_json()["error"]["code"] == "integrations.disabled"
    assert refused.get_json()["error"]["params"] == {"name": "Crunchyroll"}

    _switch(signed_in, True)
    notice = _person(signed_in, kid, True).get_json()["notice"]
    assert notice["code"] == "integrations.person.on"
    assert notice["params"] == {"name": "Crunchyroll", "who": "Alex"}
    users = signed_in.get("/api/v1/integrations/crunchyroll").get_json()["users"]
    assert [(u["id"], u["enabled"]) for u in users] == [(kid, True)]
    assert _person(signed_in, kid, False).get_json()["notice"]["code"] == "integrations.person.off"
    assert _count("SELECT COUNT(*) FROM integration_people") == 0
    assert _events()[1:] == [
        "Crunchyroll integration switched on for kid1 by admin.",
        "Crunchyroll integration switched off for kid1 by admin.",
    ]
    assert _person(signed_in, 9999, True).status_code == 404


def test_only_integrations_with_rows_to_manage_are_switched_here(signed_in):
    for key in ("no-such-thing",):
        resp = _switch(signed_in, True, key=key)
        assert resp.status_code == 404 and resp.get_json()["error"]["code"] == "integrations.not_found"
    # YouTube keeps its own route and rules (it needs an API key first).
    resp = _switch(signed_in, True, key="youtube")
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "youtube.enable.needs_key"
    assert _person(signed_in, make_user(), True, key="no-such-thing").status_code == 404


def test_approving_a_show_for_someone_switches_them_on(signed_in):
    kid, other = make_user("kid1", "Alex"), make_user("kid2", "Sam")
    _switch(signed_in, True)
    assert _approve(signed_in, user_ids=[kid], url=CR_URL, name="Ace").status_code == 201
    assert _count("SELECT COUNT(*) FROM integration_people WHERE user_id = ?", (kid,)) == 1
    assert _count("SELECT COUNT(*) FROM integration_people WHERE user_id = ?", (other,)) == 0


def test_the_switch_routes_need_a_signed_in_admin(api_client):
    assert api_client.put("/api/v1/integrations/crunchyroll/enabled", json={"enabled": True}).status_code == 401
    assert api_client.put("/api/v1/integrations/crunchyroll/people/1", json={"enabled": True}).status_code == 401


# ---- what the confirmation popups and the sidebar read (internal #172, step 3) ----

def test_view_lists_each_persons_devices_by_whether_crunchyroll_is_decrypted_or_blocked(signed_in):
    from api_factories import make_device
    kid = make_user("kid1", "Alex")
    tablet = make_device("aa:bb:cc:dd:ee:01", "Tablet", user_id=kid)
    _exec("UPDATE devices SET bump_enabled = 1 WHERE id = ?", (tablet,))
    make_device("aa:bb:cc:dd:ee:02", "Console", user_id=kid)
    make_device("aa:bb:cc:dd:ee:03", None, user_id=kid, is_authenticated=0)  # not signed in: no SSL-Bump either
    make_device("aa:bb:cc:dd:ee:04", "Ignored", user_id=kid, ignored=1)  # not filtered at all
    make_device("aa:bb:cc:dd:ee:05", "Shared TV")  # nobody's
    body = signed_in.get("/api/v1/integrations/crunchyroll").get_json()
    person = body["users"][0]
    assert person["devices_decrypted"] == ["Tablet"]
    assert person["devices_blocked"] == ["aa:bb:cc:dd:ee:03", "Console"]
    # The household totals count the shared device too.
    assert body["devices_decrypted"] == 1
    assert body["devices_blocked"] == ["aa:bb:cc:dd:ee:03", "Console", "Shared TV"]


def test_view_says_whether_settings_are_waiting_in_the_stash(signed_in):
    _switch(signed_in, True)
    _switch(signed_in, False)
    assert signed_in.get("/api/v1/integrations/crunchyroll").get_json()["has_stash"] is True


def test_meta_says_which_integrations_are_on(signed_in):
    assert signed_in.get("/api/v1/meta").get_json()["integrations"] == {"youtube": False, "crunchyroll": False}
    _switch(signed_in, True)
    assert signed_in.get("/api/v1/meta").get_json()["integrations"] == {"youtube": False, "crunchyroll": True}


def test_meta_sends_every_integrations_admin_links(signed_in):
    """The admin interface draws one link component from these (internal #228)."""
    links = signed_in.get("/api/v1/meta").get_json()["admin_links"]
    assert links["crunchyroll"] == {"show": "https://www.crunchyroll.com/series/{id}"}
    assert links["youtube"]["channel"] == "https://www.youtube.com/channel/{id}"
