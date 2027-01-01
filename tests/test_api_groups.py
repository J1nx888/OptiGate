"""The device groups API (the internal planning notes section 4)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import db
from api_factories import make_device, make_group, make_schedule, make_user

EVERY_DAY = "mon,tue,wed,thu,fri,sat,sun"
# Two windows, since one ends a minute before midnight.
ALWAYS = ((EVERY_DAY, "00:00", "23:59"), (EVERY_DAY, "23:00", "01:00"))


def _q(sql, params=()):
    conn = db.get_conn()
    try:
        return [tuple(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        conn.execute(sql, params)
    finally:
        conn.close()


def _err(resp, status=400):
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()["error"]


def test_add_and_delete(signed_in):
    assert _err(signed_in.post("/api/v1/groups", json={"name": " "}))["code"] == "groups.name.required"
    assert _err(signed_in.post("/api/v1/groups", json={"name": "x" * 101}))["code"] == "groups.name.too_long"
    resp = signed_in.post("/api/v1/groups", json={"name": " TVs "})
    assert resp.status_code == 201 and resp.get_json()["notice"]["params"] == {"name": "TVs"}
    error = _err(signed_in.post("/api/v1/groups", json={"name": "TVs"}), 409)
    assert error["code"] == "groups.add.duplicate" and error["field"] == "name"
    group = _q("SELECT id FROM groups")[0][0]
    tv = make_device("aa:bb:cc:dd:ee:01", group_id=group)
    assert signed_in.delete(f"/api/v1/groups/{group}").get_json()["notice"]["code"] == "groups.delete.done"
    assert _q("SELECT group_id FROM devices WHERE id = ?", (tv,)) == [(None,)]  # becomes unassigned
    assert _err(signed_in.delete(f"/api/v1/groups/{group}"), 404)["code"] == "groups.not_found"


def test_detail(signed_in):
    tvs = make_group("TVs", bypass_login=1)
    a = make_device("aa:bb:cc:dd:ee:01", label="Living room", group_id=tvs)
    b = make_device("aa:bb:cc:dd:ee:02", group_id=tvs, ignored=1)
    make_device("aa:bb:cc:dd:ee:03")
    _exec("UPDATE devices SET quarantined_at = '2026-10-01T00:00:00Z', bypass_login = 1 WHERE id = ?", (a,))
    school = make_schedule("School")
    _exec("INSERT INTO schedule_groups (schedule_id, group_id) VALUES (?, ?)", (school, tvs))
    make_schedule("Mine", user_ids=[make_user("kid1")])
    body = signed_in.get(f"/api/v1/groups/{tvs}").get_json()
    assert body["group"] == {"id": tvs, "name": "TVs", "ignored": False, "bypass_login": True}
    # The ignored member can't be paused.
    assert body["pause"] == {"by": "device", "since": "2026-10-01T00:00:00Z", "device_count": 1, "paused_count": 1}
    assert [(m["id"], m["ignored"], m["bypass_login"], m["pause"] is not None) for m in body["members"]] == [
        (a, False, True, True), (b, True, False, False)]  # by label, else MAC
    assert [d["label"] for d in body["addable_devices"]] == ["aa:bb:cc:dd:ee:03"]
    assert [s["name"] for s in body["override_schedules"]] == ["School"]
    assert body["active_override"] is None
    assert _err(signed_in.get("/api/v1/groups/999"), 404)["code"] == "groups.not_found"


def test_active_override_is_shown(signed_in):
    tvs = make_group("TVs")
    school = make_schedule("School", is_global=1)
    until = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _exec("INSERT INTO schedule_overrides (schedule_id, group_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
          (school, tvs, until, db.now_iso()))
    body = signed_in.get(f"/api/v1/groups/{tvs}").get_json()
    assert body["active_override"]["schedule_name"] == "School" and body["active_override"]["expires_at"] == until


def test_detail_says_which_schedule_is_on_and_which_devices_are_online(signed_in):
    tvs = make_group("TVs")
    lounge = make_device("aa:bb:cc:dd:ee:01", label="Lounge", group_id=tvs)
    make_device("aa:bb:cc:dd:ee:02", label="Old", group_id=tvs)
    _exec("INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source) "
          "VALUES (?, 'aa:bb:cc:dd:ee:01', '192.168.1.200', ?, ?, 'rtnetlink')", (lounge, db.now_iso(), db.now_iso()))
    make_schedule("Always", windows=ALWAYS, is_global=1)
    make_schedule("Lounge only", windows=ALWAYS, device_ids=[lounge])

    body = signed_in.get(f"/api/v1/groups/{tvs}").get_json()

    assert [(s["name"], s["device"] and s["device"]["name"]) for s in body["on_now"]] == [
        ("Always", None), ("Lounge only", "Lounge")]
    assert [(m["label"], m["online"]) for m in body["members"]] == [("Lounge", True), ("Old", False)]


def test_add_devices_authenticates_and_requires_a_selection(signed_in):
    alex = make_user("kid1")
    tvs = make_group("TVs")
    d = make_device("aa:bb:cc:dd:ee:01", user_id=alex, is_authenticated=0)
    notice = signed_in.post(f"/api/v1/groups/{tvs}/devices", json={"device_ids": [d]}).get_json()["notice"]
    assert notice["code"] == "groups.add_devices.done" and notice["params"] == {"count": 1, "group": "TVs"}
    assert _q("SELECT user_id, group_id, is_authenticated FROM devices") == [(None, tvs, 1)]
    assert _err(signed_in.post(f"/api/v1/groups/{tvs}/devices", json={"device_ids": []}))["code"] == \
        "common.no_selection"
    assert _err(signed_in.post("/api/v1/groups/999/devices", json={"device_ids": [d]}), 404)["code"] == \
        "groups.not_found"


def test_remove_device(signed_in):
    tvs = make_group("TVs")
    d = make_device("aa:bb:cc:dd:ee:01", label="TV", group_id=tvs)
    notice = signed_in.delete(f"/api/v1/groups/{tvs}/devices/{d}").get_json()["notice"]
    assert notice["params"] == {"name": "TV"}
    assert _q("SELECT group_id FROM devices") == [(None,)]
    assert _err(signed_in.delete(f"/api/v1/groups/{tvs}/devices/{d}"), 404)["code"] == \
        "groups.remove_device.not_member"


def test_skip_login_and_ignore_mode_toggles(signed_in):
    tvs = make_group("TVs")
    d = make_device("aa:bb:cc:dd:ee:01", group_id=tvs)
    assert signed_in.put(f"/api/v1/groups/{tvs}/bypass-login", json={"enabled": True}).get_json()["notice"][
        "code"] == "groups.bypass.on"
    assert signed_in.put(f"/api/v1/groups/{tvs}/ignored", json={"enabled": True}).get_json()["notice"][
        "code"] == "groups.ignored.on"
    assert _q("SELECT bypass_login, ignored FROM groups") == [(1, 1)]
    assert _q("SELECT bypass_login, ignored FROM devices WHERE id = ?", (d,)) == [(0, 0)]  # additive
    assert signed_in.put(f"/api/v1/groups/{tvs}/bypass-login", json={"enabled": False}).get_json()["notice"][
        "code"] == "groups.bypass.off"
    assert _err(signed_in.put("/api/v1/groups/999/bypass-login", json={"enabled": True}), 404)["code"] == \
        "groups.not_found"
    assert _err(signed_in.put("/api/v1/groups/999/ignored", json={"enabled": True}), 404)["code"] == \
        "groups.not_found"


def test_pause_is_refused_in_ignore_mode_and_skips_ignored_members(signed_in):
    tvs = make_group("TVs")
    a = make_device("aa:bb:cc:dd:ee:01", group_id=tvs)
    make_device("aa:bb:cc:dd:ee:02", group_id=tvs, ignored=1)
    notice = signed_in.post(f"/api/v1/groups/{tvs}/pause", json={}).get_json()["notice"]
    assert notice["code"] == "groups.pause.done" and notice["params"] == {"count": 1}
    assert signed_in.post(f"/api/v1/groups/{tvs}/resume", json={}).get_json()["notice"]["params"] == {"count": 1}
    _exec("UPDATE groups SET ignored = 1")
    notice = signed_in.post(f"/api/v1/groups/{tvs}/pause", json={}).get_json()["notice"]
    assert notice["code"] == "groups.pause.ignored" and notice["level"] == "error"
    assert _q("SELECT quarantined_at FROM devices WHERE id = ?", (a,)) == [(None,)]


def test_groups_need_a_session(api_client):
    assert api_client.get("/api/v1/groups/1").status_code == 401


def test_detail_names_the_categories_blocked_for_the_group_and_why(signed_in):
    """internal #256: the group page's Categories card."""
    tvs = make_group("TVs")
    make_device("aa:bb:cc:dd:ee:01", label="Lounge", group_id=tvs)
    conn = db.get_conn()
    try:
        games = conn.execute("INSERT INTO categories (name, is_global, created_at) VALUES ('Games', 0, ?)",
                             (db.now_iso(),)).lastrowid
    finally:
        conn.close()
    _exec("INSERT INTO category_groups (category_id, group_id) VALUES (?, ?)", (games, tvs))
    evenings = make_schedule("Evenings")
    _exec("INSERT INTO schedule_groups (schedule_id, group_id) VALUES (?, ?)", (evenings, tvs))
    _exec("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (evenings, games))
    body = signed_in.get(f"/api/v1/groups/{tvs}").get_json()
    assert [s["name"] for s in body["schedules"]] == ["Evenings"]
    assert [(r["category"]["name"], r["schedule_id"], r["via"]) for r in body["blocked_categories"]] == [
        ("Games", None, [{"kind": "assigned"}]), ("Games", evenings, [{"kind": "assigned"}])]
