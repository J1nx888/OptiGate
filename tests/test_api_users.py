"""The Users API (the internal planning notes section 4)."""
from __future__ import annotations

import re

import pytest

import db
from api_factories import make_device, make_domain, make_schedule, make_user

ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, params)
    finally:
        conn.close()


def _one(sql, params=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def _code(resp):
    body = resp.get_json()
    return body["error"]["code"] if "error" in body else body["notice"]["code"]


# ---- list ----

def test_the_list_is_homes_cards_with_their_devices(signed_in):
    make_user("kid1", "Chloe")
    ava = make_user("kid2", "Ava")
    make_device(user_id=ava)

    body = signed_in.get("/api/v1/users").get_json()

    [card, chloes] = signed_in.get("/api/v1/home").get_json()["children"]
    assert body == {"items": [{**card, "device_count": 1, "online_count": 0},
                              {**chloes, "device_count": 0, "online_count": 0}]}
    assert (card["name"], chloes["name"]) == ("Ava", "Chloe")


# ---- create ----

def test_create_user(signed_in):
    resp = signed_in.post("/api/v1/users", json={"username": "kid9", "display_name": "", "password": "pw"})
    assert resp.status_code == 201
    assert resp.get_json()["notice"] == {"code": "users.add.done", "text": "Added kid9.",
                                         "params": {"name": "kid9"}, "level": "success"}
    row = _one("SELECT display_name, password_hash FROM users WHERE username = 'kid9'")
    assert row["display_name"] == "kid9"  # blank display name falls back to the username
    assert row["password_hash"] and row["password_hash"] != "pw"


def test_duplicate_username_is_case_insensitive(signed_in):
    make_user("Alex")
    resp = signed_in.post("/api/v1/users", json={"username": "alex", "password": "pw"})
    assert resp.status_code == 409
    error = resp.get_json()["error"]
    assert error["code"] == "users.add.duplicate" and error["field"] == "username"
    assert error["params"] == {"username": "alex"}


@pytest.mark.parametrize("username", ["has space", "semi;colon", "ümlaut"])
def test_invalid_username(signed_in, username):
    resp = signed_in.post("/api/v1/users", json={"username": username, "password": "pw"})
    assert resp.status_code == 400 and _code(resp) == "users.add.invalid_username"


def test_missing_password(signed_in):
    resp = signed_in.post("/api/v1/users", json={"username": "kid5", "password": ""})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "users.add.required"
    assert resp.get_json()["error"]["field"] == "password"


# ---- delete, and pausing several ----

def test_delete(signed_in):
    ava, _ben = make_user("ava"), make_user("ben")
    assert _code(signed_in.delete(f"/api/v1/users/{ava}")) == "users.delete.done"
    assert _one("SELECT username FROM users")["username"] == "ben"


def test_deleting_a_user_keeps_their_devices_unassigned(signed_in):
    alex = make_user("kid1")
    device = make_device(user_id=alex)
    signed_in.delete(f"/api/v1/users/{alex}")
    row = _one("SELECT user_id FROM devices WHERE id = ?", (device,))
    assert row is not None and row["user_id"] is None


@pytest.mark.parametrize("path", ["bulk-pause", "bulk-resume"])
def test_bulk_actions_need_a_selection(signed_in, path):
    resp = signed_in.post(f"/api/v1/users/{path}", json={"ids": []})
    assert resp.status_code == 400 and _code(resp) == "common.no_selection"


def test_bulk_pause_and_resume_skip_ignored_devices(signed_in):
    alex = make_user("kid1")
    make_device("aa:bb:cc:dd:ee:01", user_id=alex)
    make_device("aa:bb:cc:dd:ee:02", user_id=alex, ignored=1)
    resp = signed_in.post("/api/v1/users/bulk-pause", json={"ids": [alex]})
    assert resp.get_json()["notice"]["text"] == "Paused 1 device."
    assert ISO.match(_one("SELECT paused_at FROM users WHERE id = ?", (alex,))["paused_at"])  # internal #42
    assert _one("SELECT COUNT(*) c FROM devices WHERE quarantined_at IS NOT NULL")["c"] == 1
    resp = signed_in.post("/api/v1/users/bulk-resume", json={"ids": [alex]})
    assert resp.get_json()["notice"] == {"code": "users.bulk_resume.done", "text": "Resumed 1 device.",
                                         "params": {"count": 1}, "level": "success"}
    assert _one("SELECT paused_at FROM users WHERE id = ?", (alex,))["paused_at"] is None


# ---- CSV ----

def test_csv_export_guards_formulas(signed_in):
    make_user("kid1", "=HYPERLINK(1)")
    resp = signed_in.get("/api/v1/users/export.csv")
    assert resp.mimetype == "text/csv"
    assert resp.headers["Content-Disposition"] == "attachment; filename=children.csv"
    lines = resp.get_data(as_text=True).splitlines()
    assert lines[0] == "Sign-in name,Name,Sites assigned,Shows approved"
    assert lines[1] == "kid1,'=HYPERLINK(1),0,0"  # internal #114


def test_the_csv_counts_the_sites_and_shows_each_child_has(signed_in):
    ava = make_user("ava", "Ava")
    make_user("ben", "Ben")
    mine = make_domain(r"mine\.example")
    make_domain(r"global\.example", is_global=1)
    make_domain(r"infra\.example", is_global=1, protected=1)  # not counted
    _exec("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (ava, mine))
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'One')", (ava,))

    lines = signed_in.get("/api/v1/users/export.csv").get_data(as_text=True).splitlines()

    assert lines[1:] == ["ava,Ava,2,1", "ben,Ben,1,0"]


# ---- detail ----

def test_unknown_user_is_404(signed_in):
    resp = signed_in.get("/api/v1/users/999")
    assert resp.status_code == 404 and _code(resp) == "users.not_found"
    for method, path in [("put", "/password"), ("post", "/pause"), ("post", "/resume"), ("post", "/shows"),
                         ("put", "/safesearch")]:
        resp = getattr(signed_in, method)(f"/api/v1/users/999{path}", json={"password": "x", "url": ""})
        assert resp.status_code == 404, path
    assert signed_in.get("/api/v1/users/999/domains").status_code == 404


def test_detail_shape(signed_in):
    alex = make_user("kid1", "Alex")
    sam = make_user("kid2", "Sam")
    ipad = make_device("aa:bb:cc:dd:ee:01", label="iPad", user_id=alex)
    make_device("aa:bb:cc:dd:ee:02", user_id=alex, ignored=1)
    make_schedule("Everyone time", is_global=1)
    make_schedule("School", user_ids=[alex], device_ids=[ipad], lockout_all=1)
    make_schedule("Not Alex's", user_ids=[sam])
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'Mine')", (alex,))
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'Mine')", (sam,))
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G2', 'Sams')", (sam,))

    body = signed_in.get(f"/api/v1/users/{alex}").get_json()
    assert set(body) == {"user", "active_schedules", "schedules", "schedule_gaps", "active_override",
                         "override_schedules", "devices", "youtube_search",
                         "shows", "other_approved_shows", "safesearch", "blocked_categories", "youtube_live", "holiday",
                         "dns_pin_enforce", "dns_pinning_checking", "now"}
    assert body["youtube_live"] is None and body["youtube_search"] is None, "YouTube isn't on for Alex"
    assert body["user"] == {"id": alex, "username": "kid1", "display_name": "Alex"}
    assert body["holiday"] is None
    by_name = {s["name"]: s for s in body["schedules"]}
    assert set(by_name) == {"Everyone time", "School"}
    assert by_name["Everyone time"]["via"] == [{"kind": "everyone"}]
    assert by_name["School"]["via"] == [{"kind": "assigned"}, {"kind": "device", "device_name": "iPad"}]
    assert by_name["School"]["windows"] == [{"days": ["mon", "tue", "wed", "thu", "fri"],
                                             "start_time": "08:00", "end_time": "15:00"}]
    assert by_name["School"]["lockout_all"] is True and isinstance(by_name["School"]["on_now"], bool)
    assert [s["name"] for s in body["override_schedules"]] == ["Everyone time", "School"]
    assert body["now"]["pause"] == {"by": None, "since": None, "device_count": 1, "paused_count": 0}
    assert [d["ignored"] for d in body["devices"]] == [False, True]  # labelled first, then by MAC
    assert body["shows"] == [{"series_id": "G1", "series_name": "Mine"}]
    assert body["other_approved_shows"] == [{"series_id": "G2", "series_name": "Sams"}]
    assert body["active_override"] is None
    assert "password_hash" not in str(body)


def test_an_always_on_schedule_is_active_and_on_now(signed_in):
    alex = make_user("kid1")
    make_schedule("Always", user_ids=[alex], lockout_all=1,
                  windows=[("mon,tue,wed,thu,fri,sat,sun", "00:00", "00:00")])
    body = signed_in.get(f"/api/v1/users/{alex}").get_json()
    assert body["active_schedules"] == [{"id": body["schedules"][0]["id"], "name": "Always", "lockout_all": True}]
    assert body["schedules"][0]["on_now"] is True
    assert body["schedule_gaps"] == []


def test_detail_gaps_are_iso(signed_in):
    alex = make_user("kid1")
    make_schedule("School", user_ids=[alex])  # weekday daytime only: the rest is a gap
    gaps = signed_in.get(f"/api/v1/users/{alex}").get_json()["schedule_gaps"]
    assert gaps[0]["kind"] == "user" and gaps[0]["id"] == alex
    assert gaps[0]["gaps"] and all(ISO.match(g["start"]) and ISO.match(g["end"]) for g in gaps[0]["gaps"])


def test_detail_shows_an_active_override(signed_in):
    alex = make_user("kid1")
    school = make_schedule("School", user_ids=[alex])
    _exec("INSERT INTO schedule_overrides (schedule_id, user_id, created_at, expires_at) VALUES (?,?,?,?)",
          (school, alex, db.now_iso(), "2999-01-01T00:00:00Z"))
    override = signed_in.get(f"/api/v1/users/{alex}").get_json()["active_override"]
    assert override["schedule_name"] == "School" and override["expires_at"] == "2999-01-01T00:00:00Z"


# ---- password / pause ----

def test_password(signed_in):
    alex = make_user("kid1")
    before = _one("SELECT password_hash FROM users WHERE id = ?", (alex,))["password_hash"]
    resp = signed_in.put(f"/api/v1/users/{alex}/password", json={"password": ""})
    assert resp.status_code == 400 and _code(resp) == "users.password.required"
    assert _code(signed_in.put(f"/api/v1/users/{alex}/password", json={"password": "new pw"})) == "users.password.done"
    assert _one("SELECT password_hash FROM users WHERE id = ?", (alex,))["password_hash"] != before


def test_pause_and_resume_one_user(signed_in):
    alex, sam = make_user("kid1"), make_user("kid2")
    make_device("aa:bb:cc:dd:ee:01", user_id=alex)
    sams = make_device("aa:bb:cc:dd:ee:02", user_id=sam)
    resp = signed_in.post(f"/api/v1/users/{alex}/pause")
    assert resp.get_json()["notice"]["text"] == "Paused the internet for 1 device."
    assert _one("SELECT quarantined_at FROM devices WHERE id = ?", (sams,))["quarantined_at"] is None
    detail = signed_in.get(f"/api/v1/users/{alex}").get_json()
    pause = detail["now"]["pause"]
    assert ISO.match(pause["since"]) and (pause["by"], pause["paused_count"]) == ("person", 1)
    _exec("UPDATE devices SET quarantined_at = ? WHERE id = ?", (db.now_iso(), sams))
    assert _code(signed_in.post(f"/api/v1/users/{alex}/resume")) == "users.resume.done"
    assert _one("SELECT quarantined_at FROM devices WHERE id = ?", (sams,))["quarantined_at"] is not None


# ---- shows ----

def test_existing_show_wins_over_a_url(signed_in):
    alex, sam = make_user("kid1"), make_user("kid2")
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'GKNOWN', 'Known')", (sam,))
    resp = signed_in.post(f"/api/v1/users/{alex}/shows", json={
        "existing_series_id": "GKNOWN", "url": "https://www.crunchyroll.com/series/GOTHER/other"})
    assert resp.status_code == 201 and resp.get_json()["notice"]["params"] == {"name": "Known"}


def test_unknown_existing_show(signed_in):
    alex = make_user("kid1")
    resp = signed_in.post(f"/api/v1/users/{alex}/shows", json={"existing_series_id": "GNOPE"})
    assert resp.status_code == 400 and resp.get_json()["error"]["field"] == "existing_series_id"
    assert _code(resp) == "shows.not_on_record"


def test_bad_url_keeps_the_legacy_example(signed_in):
    alex = make_user("kid1")
    resp = signed_in.post(f"/api/v1/users/{alex}/shows", json={"url": "https://example.com/x"})
    error = resp.get_json()["error"]
    assert error["code"] == "shows.bad_url" and error["field"] == "url"
    assert "https://www.crunchyroll.com/series/GYE5K0XVR/ace-attorney" in error["text"]


def test_show_name_falls_back_to_crunchyroll_then_the_slug(signed_in, monkeypatch):
    import cr_api
    alex = make_user("kid1")
    url = "https://www.crunchyroll.com/series/gye5k0xvr/ace-attorney"
    monkeypatch.setattr(cr_api, "series_title", lambda series_id, timeout=5.0: "From CR")
    assert signed_in.post(f"/api/v1/users/{alex}/shows", json={"url": url}).get_json()["notice"]["text"] == \
        "Approved From CR."
    monkeypatch.setattr(cr_api, "series_title", lambda series_id, timeout=5.0: None)
    signed_in.post(f"/api/v1/users/{alex}/shows", json={"url": url})
    assert _one("SELECT series_id, series_name FROM user_shows")[:] == ("GYE5K0XVR", "Ace Attorney")
    def boom(*_args, **_kwargs):
        raise AssertionError("a name override must not look the title up")
    monkeypatch.setattr(cr_api, "series_title", boom)
    resp = signed_in.post(f"/api/v1/users/{alex}/shows", json={"url": url, "name": "  Mine  "})
    assert resp.get_json()["notice"]["params"] == {"name": "Mine"}


def test_remove_show(signed_in):
    alex = make_user("kid1")
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'GYE5K0XVR', 'Ace')", (alex,))
    assert _code(signed_in.delete(f"/api/v1/users/{alex}/shows/GYE5K0XVR")) == "shows.remove.done"
    assert _one("SELECT COUNT(*) c FROM user_shows")["c"] == 0


# ---- auth ----

def test_users_api_needs_a_session(api_client):
    assert api_client.get("/api/v1/users").status_code == 401
    assert api_client.get("/api/v1/users/export.csv").status_code == 401


def test_users_writes_need_the_csrf_token(signed_in):
    alex = make_user("kid1")
    client = signed_in.client
    assert client.post("/api/v1/users", json={"username": "x", "password": "y"}).status_code == 403
    assert client.delete(f"/api/v1/users/{alex}").status_code == 403
    assert client.put(f"/api/v1/users/{alex}/password", json={"password": "y"}).status_code == 403
    assert client.put(f"/api/v1/users/{alex}/safesearch", json={"safesearch": "on"}).status_code == 403
    assert _one("SELECT COUNT(*) c FROM users")["c"] == 1


# ---- SafeSearch ----

def test_safesearch_override_round_trip(signed_in):
    alex = make_user("kid1")
    assert signed_in.get(f"/api/v1/users/{alex}").get_json()["safesearch"] == {
        "choice": "inherit", "household_enabled": False}

    notice = signed_in.put(f"/api/v1/users/{alex}/safesearch", json={"safesearch": "on"}).get_json()["notice"]
    assert notice["code"] == "users.safesearch.saved"
    assert notice["followup"]["code"].endswith(".apply.not_running")  # no controller in the test app
    assert _one("SELECT safesearch FROM users WHERE id = ?", (alex,))["safesearch"] == "on"
    assert signed_in.get(f"/api/v1/users/{alex}").get_json()["safesearch"]["choice"] == "on"

    assert _code(signed_in.put(f"/api/v1/users/{alex}/safesearch", json={"safesearch": "inherit"})) == \
        "users.safesearch.saved"
    assert _one("SELECT safesearch FROM users WHERE id = ?", (alex,))["safesearch"] is None


def test_safesearch_refuses_anything_but_inherit_on_or_off(signed_in):
    alex = make_user("kid1")
    resp = signed_in.put(f"/api/v1/users/{alex}/safesearch", json={"safesearch": "sometimes"})

    assert resp.status_code == 400
    assert (resp.get_json()["error"]["code"], resp.get_json()["error"]["field"]) == ("users.safesearch.bad_value", "safesearch")
    assert _one("SELECT safesearch FROM users WHERE id = ?", (alex,))["safesearch"] is None


def test_the_detail_says_which_way_inherit_goes(signed_in):
    alex = make_user("kid1")
    _exec("INSERT INTO settings (key, value) VALUES ('safesearch_enabled', '1') "
          "ON CONFLICT(key) DO UPDATE SET value = excluded.value")

    assert signed_in.get(f"/api/v1/users/{alex}").get_json()["safesearch"] == {
        "choice": "inherit", "household_enabled": True}
