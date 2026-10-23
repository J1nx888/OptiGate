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

def test_list_shape_and_counts(signed_in):
    alex = make_user("kid1", "Alex")
    make_user("kid2", "Sam")
    mine = make_domain(r"mine\.example")
    make_domain(r"global\.example", is_global=1)
    make_domain(r"infra\.example", is_global=1, protected=1)  # not counted
    _exec("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (alex, mine))
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'One')", (alex,))
    body = signed_in.get("/api/v1/users").get_json()
    assert body["cert_banner_dismissed"] is False
    assert body["items"][0] == {"id": alex, "username": "kid1", "display_name": "Alex", "paused_at": None,
                                "domain_count": 2, "show_count": 1}
    assert [u["username"] for u in body["items"]] == ["kid1", "kid2"]
    assert body["items"][1]["domain_count"] == 1


def test_dismissing_the_banner(signed_in):
    resp = signed_in.post("/api/v1/users/cert-banner/dismiss")
    assert _code(resp) == "users.cert_banner.dismissed"
    assert signed_in.get("/api/v1/users").get_json()["cert_banner_dismissed"] is True


# ---- create ----

def test_create_user(signed_in):
    resp = signed_in.post("/api/v1/users", json={"username": "kid9", "display_name": "", "password": "pw"})
    assert resp.status_code == 201
    assert resp.get_json()["notice"] == {"code": "users.add.done", "text": "Added user kid9.",
                                         "params": {"username": "kid9"}, "level": "success"}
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


# ---- delete / bulk ----

def test_delete_and_bulk_delete(signed_in):
    a, b, c = make_user("a"), make_user("b"), make_user("c")
    assert _code(signed_in.delete(f"/api/v1/users/{a}")) == "users.delete.done"
    resp = signed_in.post("/api/v1/users/bulk-delete", json={"ids": [b, c]})
    assert resp.get_json()["notice"]["params"] == {"count": 2}
    assert _one("SELECT COUNT(*) c FROM users")["c"] == 0


def test_deleting_a_user_keeps_their_devices_unassigned(signed_in):
    alex = make_user("kid1")
    device = make_device(user_id=alex)
    signed_in.delete(f"/api/v1/users/{alex}")
    row = _one("SELECT user_id FROM devices WHERE id = ?", (device,))
    assert row is not None and row["user_id"] is None


@pytest.mark.parametrize("path", ["bulk-delete", "bulk-pause", "bulk-resume"])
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
    assert resp.headers["Content-Disposition"] == "attachment; filename=users.csv"
    lines = resp.get_data(as_text=True).splitlines()
    assert lines[0] == "Username,Display name,Sites assigned,Shows approved"
    assert lines[1] == "kid1,'=HYPERLINK(1),0,0"  # internal #114


# ---- detail ----

def test_unknown_user_is_404(signed_in):
    resp = signed_in.get("/api/v1/users/999")
    assert resp.status_code == 404 and _code(resp) == "users.not_found"
    for method, path in [("put", "/password"), ("post", "/pause"), ("post", "/resume"), ("post", "/shows")]:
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
    make_domain(r"global\.example", is_global=1, note="Shared")
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'Mine')", (alex,))
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G1', 'Mine')", (sam,))
    _exec("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'G2', 'Sams')", (sam,))

    body = signed_in.get(f"/api/v1/users/{alex}").get_json()
    assert set(body) == {"user", "active_schedules", "schedules", "schedule_gaps", "active_override",
                         "override_schedules", "pause", "devices", "global_domains", "shows",
                         "other_approved_shows", "blocked_categories"}
    assert body["user"] == {"id": alex, "username": "kid1", "display_name": "Alex", "paused_at": None}
    by_name = {s["name"]: s for s in body["schedules"]}
    assert set(by_name) == {"Everyone time", "School"}
    assert by_name["Everyone time"]["via"] == [{"kind": "everyone"}]
    assert by_name["School"]["via"] == [{"kind": "assigned"}, {"kind": "device", "device_name": "iPad"}]
    assert by_name["School"]["windows"] == [{"days": ["mon", "tue", "wed", "thu", "fri"],
                                             "start_time": "08:00", "end_time": "15:00"}]
    assert by_name["School"]["lockout_all"] is True and isinstance(by_name["School"]["on_now"], bool)
    assert [s["name"] for s in body["override_schedules"]] == ["Everyone time", "School"]
    assert body["pause"] == {"pausable_device_count": 1, "paused_device_count": 0}
    assert [d["ignored"] for d in body["devices"]] == [False, True]  # labelled first, then by MAC
    assert body["global_domains"] == [{"pattern": r"global\.example", "pattern_display": "global.example",
                                       "is_regex": False, "mode": "splice", "note": "Shared"}]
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


def test_assigned_domains_paginate(signed_in):
    alex = make_user("kid1")
    for i in range(30):
        _exec("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (alex, make_domain(rf"d{i:02}\.example")))
    body = signed_in.get(f"/api/v1/users/{alex}/domains?page=2&per_page=25").get_json()
    assert len(body["items"]) == 5 and body["items"][0]["pattern_display"] == "d25.example"
    assert body["page"]["page"] == 2 and body["page"]["total"] == 30
    clamped = signed_in.get(f"/api/v1/users/{alex}/domains?page=99&per_page=7").get_json()
    assert clamped["page"]["per_page"] == 50 and clamped["page"]["page"] == 1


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
    assert ISO.match(detail["user"]["paused_at"]) and detail["pause"]["paused_device_count"] == 1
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
    assert api_client.post("/api/v1/users/cert-banner/dismiss", json={}).status_code == 401


def test_users_writes_need_the_csrf_token(signed_in):
    alex = make_user("kid1")
    client = signed_in.client
    assert client.post("/api/v1/users", json={"username": "x", "password": "y"}).status_code == 403
    assert client.delete(f"/api/v1/users/{alex}").status_code == 403
    assert client.put(f"/api/v1/users/{alex}/password", json={"password": "y"}).status_code == 403
    assert client.post("/api/v1/users/cert-banner/dismiss", json={}).status_code == 403
    assert _one("SELECT COUNT(*) c FROM users")["c"] == 1
