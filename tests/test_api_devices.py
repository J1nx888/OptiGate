"""The Devices API (the internal planning notes section 4). These
rules decide who gets filtered at all; several were written after real
lock-outs."""
from __future__ import annotations

import io

import pytest

import db
import oui_lookup
from api_factories import make_device, make_domain, make_group, make_schedule, make_user
from policy_class import PolicyClass, classify_device

MAC = "aa:bb:cc:dd:ee:01"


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


def _binding(mac, ip, last_seen="2026-10-01T10:00:00Z", device_id=None, active=1, hostname=None):
    _exec("INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
          "active, hostname) VALUES (?, ?, ?, ?, ?, 'rtnetlink', ?, ?)",
          (device_id, mac, ip, last_seen, last_seen, active, hostname))


def _device(device_id):
    conn = db.get_conn()
    try:
        return dict(conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone())
    finally:
        conn.close()


def _list(signed_in, query=""):
    return signed_in.get(f"/api/v1/devices{query}").get_json()


# ---- add / import ----

def test_add_trusts_a_typed_mac_and_normalizes_it(signed_in):
    resp = signed_in.post("/api/v1/devices", json={"mac_address": "AA-BB-CC-DD-EE-01", "label": " TV ",
                                                   "assignment": ""})
    assert resp.status_code == 201 and resp.get_json()["notice"]["params"] == {"mac": MAC}
    (row,) = _q("SELECT mac_address, label, is_authenticated, ignored FROM devices")
    assert row == (MAC, "TV", 1, 0)  # schema default: an admin-typed MAC is trusted
    assert _err(signed_in.post("/api/v1/devices", json={"mac_address": MAC}), 409)["code"] == "devices.add.duplicate"
    error = _err(signed_in.post("/api/v1/devices", json={"mac_address": "nope"}))
    assert error["code"] == "devices.mac.invalid" and error["field"] == "mac_address"


@pytest.mark.parametrize("assignment, expected", [
    ("ignored", (None, None, 1)), ("user:{u}", ("u", None, 0)), ("group:{g}", (None, "g", 0)), ("bogus", (None, None, 0)),
])
def test_add_with_an_assignment(signed_in, assignment, expected):
    u, g = make_user("kid1"), make_group("TVs")
    signed_in.post("/api/v1/devices", json={"mac_address": MAC, "assignment": assignment.format(u=u, g=g)})
    want = tuple({"u": u, "g": g}.get(v, v) if isinstance(v, str) else v for v in expected)
    assert _q("SELECT user_id, group_id, ignored FROM devices") == [want]


def test_add_relinks_a_deleted_devices_bindings(signed_in):
    """internal #40."""
    _binding(MAC, "192.168.1.200")
    signed_in.post("/api/v1/devices", json={"mac_address": MAC})
    assert _q("SELECT device_id IS NOT NULL FROM device_bindings") == [(1,)]


def _import(signed_in, text, name="devices.csv"):
    data = {"csv_file": (io.BytesIO(text if isinstance(text, bytes) else text.encode("utf-8")), name)}
    return signed_in.post("/api/v1/devices/import", data=data, content_type="multipart/form-data")


def test_import_names_duplicates_and_bad_cells(signed_in):
    make_device(MAC)
    text = "﻿mac_address,label\n" + f"{MAC},Old\naa:bb:cc:dd:ee:02,New\nnot-a-mac,x\n\n"
    notice = _import(signed_in, text).get_json()["notice"]
    assert notice["code"] == "devices.import.done" and notice["params"] == {"count": 1}
    assert notice["followup"] == {"code": "devices.import.duplicates", "text": f" Already known ({MAC}).",
                                  "params": {"names": MAC}, "level": "success",
                                  "followup": {"code": "devices.import.invalid",
                                               "text": " No valid MAC address (not-a-mac).",
                                               "params": {"names": "not-a-mac"}, "level": "success"}}
    assert _q("SELECT label, is_authenticated FROM devices WHERE mac_address = 'aa:bb:cc:dd:ee:02'") == [("New", 1)]


def test_import_without_header_and_its_refusals(signed_in):
    assert _import(signed_in, f"{MAC}\n").get_json()["notice"]["params"] == {"count": 1}
    assert _import(signed_in, f"{MAC}\n").get_json()["notice"]["level"] == "error"  # nothing new
    assert _err(_import(signed_in, "\n \n"))["code"] == "devices.import.empty"
    assert _err(_import(signed_in, b"\xff\xfe\x00bad"))["code"] == "devices.import.not_text"
    assert _err(_import(signed_in, "a" * 1_000_001))["code"] == "devices.import.too_large"
    resp = signed_in.post("/api/v1/devices/import", data={}, content_type="multipart/form-data")
    assert _err(resp)["code"] == "devices.import.no_file"


def test_preview_lists_are_capped():
    from services.devices import preview_list
    assert preview_list([str(i) for i in range(12)]) == "0, 1, 2, 3, 4, 5, 6, 7, 8, 9, and 2 more"


# ---- the list ----

def test_list_shape_status_inputs_and_search_by_ip(signed_in):
    alex = make_user("kid1", "Alex")
    tvs = make_group("TVs", ignored=1)
    a = make_device(MAC, label="iPad", user_id=alex)
    b = make_device("aa:bb:cc:dd:ee:02", group_id=tvs)
    _binding(MAC, "192.168.1.200", hostname="ipad.local", device_id=a)
    body = _list(signed_in)
    rows = {d["id"]: d for d in body["items"]}
    assert rows[a]["assignment"] == {"kind": "user", "id": alex, "label": "Alex"}
    assert rows[a]["current_ip"] == "192.168.1.200" and rows[a]["current_hostname"] == "ipad.local"
    assert rows[a]["network_last_seen"] == "2026-10-01T10:00:00Z" and rows[a]["binding_source"] == "rtnetlink"
    assert rows[b]["group_ignored"] is True and rows[b]["effective_ignored"] is True and rows[b]["ignored"] is False
    assert body["groups"] == [{"id": tvs, "name": "TVs", "ignored": True, "bypass_login": False, "device_count": 1,
                               "site_count": 0, "pause": {"by": None, "since": None, "device_count": 1, "paused_count": 0}}]
    assert [o["kind"] for o in body["assignment_options"]] == ["none", "ignored", "user", "group"]
    assert [d["id"] for d in _list(signed_in, "?q=192.168.1.2")["items"]] == [a]
    assert [d["id"] for d in _list(signed_in, "?q=TVs")["items"]] == [b]


def test_the_list_is_in_name_order_with_nameless_devices_last(signed_in):
    nameless = make_device("aa:bb:cc:dd:ee:01")
    printer = make_device("aa:bb:cc:dd:ee:02", label="printer")
    laptop = make_device("aa:bb:cc:dd:ee:03", label="Laptop")
    assert [d["id"] for d in _list(signed_in)["items"]] == [laptop, printer, nameless]


def test_a_device_is_found_by_its_maker_and_its_network_name(signed_in, monkeypatch):
    monkeypatch.setattr(oui_lookup, "vendor_for_mac", lambda mac: "Samsung 100%" if mac == MAC else None)
    phone = make_device(MAC)
    tablet = make_device("aa:bb:cc:dd:ee:02")
    _binding("aa:bb:cc:dd:ee:02", "192.168.1.200", hostname="tablet.local", device_id=tablet)
    assert [d["id"] for d in _list(signed_in, "?q=samsung")["items"]] == [phone]
    assert [d["id"] for d in _list(signed_in, "?q=tablet.loc")["items"]] == [tablet]
    # What was typed is text, not a pattern.
    assert _list(signed_in, "?q=s_msung")["items"] == []


def test_the_list_can_show_one_persons_the_groups_or_no_ones_devices(signed_in):
    ava, ben = make_user("ava", "Ava"), make_user("ben", "Ben")
    phone = make_device("aa:bb:cc:dd:ee:01", label="Phone", user_id=ava)
    tablet = make_device("aa:bb:cc:dd:ee:02", label="Tablet", user_id=ben)
    tv = make_device("aa:bb:cc:dd:ee:03", label="TV", group_id=make_group("TVs"))
    printer = make_device("aa:bb:cc:dd:ee:04", label="Printer", ignored=1)

    def shown(query):
        return [d["id"] for d in _list(signed_in, query)["items"]]

    assert shown(f"?owner=user:{ava}") == [phone]
    assert shown(f"?owner=user:{ben}&q=phone") == []
    assert shown("?owner=groups") == [tv]
    assert shown("?owner=none") == [printer]
    assert shown("?owner=user:x") == shown("?owner=") == [phone, printer, tablet, tv]


def test_a_device_is_online_from_the_network_or_from_the_apps_check_in(signed_in):
    at_home, away, gone = (make_device(f"aa:bb:cc:dd:ee:0{n}") for n in (1, 2, 3))
    now = db.now_iso()
    _binding("aa:bb:cc:dd:ee:01", "192.168.1.200", last_seen=now, device_id=at_home)
    _binding("aa:bb:cc:dd:ee:03", "192.168.1.201", device_id=gone)
    _exec("INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at, heartbeat_at) "
          "VALUES (?, 'key', '1.0', ?, ?)", (away, now, now))
    rows = {d["id"]: d for d in _list(signed_in)["items"]}
    assert [rows[d]["online"] for d in (at_home, away, gone)] == [True, True, False]
    assert [rows[d]["has_app"] for d in (at_home, away, gone)] == [False, True, False]
    assert rows[gone]["last_seen_at"] == "2026-10-01T10:00:00Z"
    assert signed_in.get(f"/api/v1/devices/{away}").get_json()["device"]["online"] is True


def test_each_group_says_how_many_devices_and_sites_it_has_and_how_many_are_paused(signed_in):
    tvs = make_group("TVs")
    make_group("Empty")
    paused = make_device("aa:bb:cc:dd:ee:01", group_id=tvs)
    signed_in.post(f"/api/v1/devices/{paused}/pause", json={})
    make_device("aa:bb:cc:dd:ee:02", group_id=tvs)
    make_device("aa:bb:cc:dd:ee:03", group_id=tvs, ignored=1)
    _exec("INSERT INTO group_domains (group_id, domain_id) VALUES (?, ?)", (tvs, make_domain()))
    empty, group = _list(signed_in)["groups"]
    assert (group["device_count"], group["site_count"]) == (3, 1)
    # The one that isn't filtered can't be paused with the others.
    assert group["pause"] == {"by": None, "since": None, "device_count": 2, "paused_count": 1}
    assert (empty["device_count"], empty["pause"]) == (
        0, {"by": None, "since": None, "device_count": 0, "paused_count": 0})


def test_the_whole_house_lets_a_new_device_online_and_leaves_it_no_ones(signed_in):
    d = make_device(MAC, is_authenticated=0)
    signed_in.post(f"/api/v1/devices/{d}/bypass-login", json={})
    after = _device(d)
    assert classify_device(after) is PolicyClass.AUTHENTICATED
    assert (after["user_id"], after["group_id"], after["ignored"]) == (None, None, 0)
    assert _list(signed_in)["pending"] == []


def test_pending_list_is_independent_of_search_and_page_and_counts_logins(signed_in):
    pending = make_device(MAC, is_authenticated=0)
    make_device("aa:bb:cc:dd:ee:02")
    _exec("INSERT INTO system_events (ts, source, severity, message, detail) VALUES (?, 'captive_portal_login', "
          "'info', 'failed', ?)", ("2026-10-01T09:00:00Z", MAC))
    body = _list(signed_in, "?q=zzz-no-match&per_page=25&page=3")
    assert body["items"] == []
    (p,) = body["pending"]
    assert p["id"] == pending and p["pending"] is True
    assert p["login_attempts"] == {"count": 1, "last_attempt": "2026-10-01T09:00:00Z"}


def test_a_dismissed_device_comes_back_after_newer_activity(signed_in):
    d = make_device(MAC, is_authenticated=0)
    signed_in.post(f"/api/v1/devices/{d}/dismiss-pending", json={})
    assert _list(signed_in)["pending"] == []
    _binding(MAC, "192.168.1.200", last_seen="2999-01-01T00:00:00Z")
    assert [p["id"] for p in _list(signed_in)["pending"]] == [d]
    assert _device(d)["is_authenticated"] == 0  # dismiss grants nothing


def test_off_lan_only_devices_are_hidden(signed_in):
    _exec("INSERT OR REPLACE INTO settings (key, value) VALUES ('local_network', '192.168.1.0/24')")
    docker = make_device(MAC)
    lan = make_device("aa:bb:cc:dd:ee:02")
    _binding(MAC, "172.17.0.5", device_id=docker)
    _binding("aa:bb:cc:dd:ee:02", "192.168.1.200", device_id=lan)
    assert [d["id"] for d in _list(signed_in)["items"]] == [lan]


# ---- detail / update ----

def test_detail_and_404(signed_in):
    tvs = make_group("TVs")
    d = make_device(MAC, group_id=tvs)
    body = signed_in.get(f"/api/v1/devices/{d}").get_json()
    assert body["device"]["mac_address"] == MAC and body["assignment"] == f"group:{tvs}"
    assert any(o["id"] == f"group:{tvs}" for o in body["assignment_options"])
    assert _err(signed_in.get("/api/v1/devices/999"), 404)["code"] == "devices.not_found"
    assert _err(signed_in.patch("/api/v1/devices/999", json={}), 404)["code"] == "devices.not_found"


def test_detail_says_which_schedule_is_on_for_the_device(signed_in):
    tablet = make_device(MAC, user_id=make_user("ava", "Ava"))
    every_day = "mon,tue,wed,thu,fri,sat,sun"
    make_schedule("Tablet rest", windows=((every_day, "00:00", "23:59"), (every_day, "23:00", "01:00")),
                  device_ids=[tablet])
    make_schedule("Not its own", windows=((every_day, "00:00", "23:59"),),
                  device_ids=[make_device("aa:bb:cc:dd:ee:09")])

    assert [s["name"] for s in signed_in.get(f"/api/v1/devices/{tablet}").get_json()["on_now"]] == ["Tablet rest"]


def _patch(signed_in, d, **body):
    return signed_in.patch(f"/api/v1/devices/{d}", json={"label": "", "assignment": "", "bump_enabled": False,
                                                          "bypass_login": False, **body})


def test_bypass_only_skips_the_login(signed_in):
    """Owner, 2026-10-02: Bypass never turns on Ignore."""
    d = make_device(MAC)
    _patch(signed_in, d, bypass_login=True)
    assert (_device(d)["bypass_login"], _device(d)["ignored"]) == (1, 0)
    _patch(signed_in, d, bypass_login=True, assignment="ignored")  # Ignore is its own choice
    assert _device(d)["ignored"] == 1
    alex = make_user("kid1")
    e = make_device("aa:bb:cc:dd:ee:02")
    _patch(signed_in, e, bypass_login=True, assignment=f"user:{alex}")
    assert (_device(e)["ignored"], _device(e)["user_id"]) == (0, alex)


def test_assigning_authenticates_and_nothing_clears_it(signed_in):
    tvs = make_group("TVs")
    d = make_device(MAC, is_authenticated=0)
    _patch(signed_in, d, assignment="ignored")
    assert _device(d)["is_authenticated"] == 0
    _patch(signed_in, d, assignment=f"group:{tvs}", label=" Living room ", bump_enabled=True)
    row = _device(d)
    assert (row["is_authenticated"], row["group_id"], row["label"], row["bump_enabled"]) == (1, tvs, "Living room", 1)
    _patch(signed_in, d, assignment="")
    assert _device(d)["is_authenticated"] == 1


def test_bypass_quick_action_never_ignores_and_keeps_an_existing_assignment(signed_in):
    alex = make_user("kid1")
    a = make_device(MAC, is_authenticated=0)
    b = make_device("aa:bb:cc:dd:ee:02", user_id=alex, is_authenticated=0)
    for d in (a, b):
        notice = signed_in.post(f"/api/v1/devices/{d}/bypass-login", json={}).get_json()["notice"]
        assert notice["code"] == "devices.bypass.done"
    assert (_device(a)["ignored"], _device(b)["ignored"], _device(b)["user_id"]) == (0, 0, alex)
    assert (_device(a)["bypass_login"], _device(b)["bypass_login"]) == (1, 1)


# ---- pausing ----

def test_pause_is_refused_for_ignored_and_ignore_mode_group_devices(signed_in):
    """internal #77."""
    tvs = make_group("TVs", ignored=1)
    for d in (make_device(MAC, ignored=1), make_device("aa:bb:cc:dd:ee:02", group_id=tvs)):
        notice = signed_in.post(f"/api/v1/devices/{d}/pause", json={}).get_json()["notice"]
        assert notice["code"] == "devices.pause.ignored" and notice["level"] == "error"
    assert _q("SELECT COUNT(*) FROM devices WHERE quarantined_at IS NOT NULL") == [(0,)]
    d = make_device("aa:bb:cc:dd:ee:03")
    assert signed_in.post(f"/api/v1/devices/{d}/pause", json={}).get_json()["notice"]["code"] == "devices.pause.done"
    assert _device(d)["quarantined_at"] is not None
    signed_in.post(f"/api/v1/devices/{d}/resume", json={})
    assert _device(d)["quarantined_at"] is None


def test_pause_all_keeps_the_admins_own_device_and_excludes_ignored(signed_in):
    """internal #42 (household flag) and internal #76 (the requester stays online)."""
    own = make_device(MAC)
    other = make_device("aa:bb:cc:dd:ee:02")
    ignored = make_device("aa:bb:cc:dd:ee:03", ignored=1)
    _binding(MAC, "127.0.0.1", device_id=own)  # the test client's address
    notice = signed_in.post("/api/v1/devices/pause-all", json={}).get_json()["notice"]
    assert notice["params"] == {"count": 1} and notice["followup"]["code"] == "devices.pause_all.exempt"
    assert _device(other)["quarantined_at"] and not _device(own)["quarantined_at"]
    assert not _device(ignored)["quarantined_at"]
    assert _list(signed_in)["household_paused_at"]
    alex = make_user("kid1")
    _exec("UPDATE users SET paused_at = '2026-10-01T00:00:00Z' WHERE id = ?", (alex,))
    notice = signed_in.post("/api/v1/devices/resume-all", json={}).get_json()["notice"]
    assert notice["params"] == {"count": 1}
    assert _q("SELECT paused_at FROM users") == [(None,)]
    assert _list(signed_in)["household_paused_at"] is None


@pytest.mark.parametrize("client_ip", ["10.214.0.5", "::ffff:10.214.0.5"], ids=["plain", "mapped"])
def test_pause_all_keeps_an_admin_phone_at_home_on_the_tunnel_online(signed_in, client_ip):
    """internal #463: the phone called from its tunnel address, which no device is
    bound to, so its own device was paused with the rest."""
    from services import devices

    phone = make_device(MAC)
    other = make_device("aa:bb:cc:dd:ee:02")
    _binding(MAC, "192.168.1.200", device_id=phone)
    _exec("INSERT INTO admin_peers (name, address, public_key, created_at, last_endpoint) "
          "VALUES ('Phone', '10.214.0.5', 'key', ?, '192.168.1.200')", (db.now_iso(),))
    conn = db.get_conn()
    try:
        notice = devices.pause_all(conn, client_ip)
    finally:
        conn.close()

    assert notice.followup is not None
    assert not _device(phone)["quarantined_at"] and _device(other)["quarantined_at"]


def test_pause_all_without_a_known_requester_has_no_followup(signed_in):
    make_device(MAC)
    notice = signed_in.post("/api/v1/devices/pause-all", json={}).get_json()["notice"]
    assert notice["params"] == {"count": 1} and "followup" not in notice


def test_spoof_quarantine_clear_logs_a_recovery(signed_in):
    _exec("INSERT INTO spoof_quarantine (ipv4_address, mac_address, detected_at, last_seen_at) "
          "VALUES ('192.168.1.200', ?, '2026-10-01T00:00:00Z', '2026-10-01T00:01:00Z')", (MAC,))
    assert _list(signed_in)["spoof_quarantine"][0]["ipv4_address"] == "192.168.1.200"
    notice = signed_in.delete("/api/v1/spoof-quarantine/192.168.1.200").get_json()["notice"]
    assert notice["code"] == "devices.spoof.cleared" and notice["params"] == {"ip": "192.168.1.200"}
    assert _q("SELECT source, severity FROM system_events WHERE source = 'mac_spoof'") == [("mac_spoof", "recovery")]
    assert _err(signed_in.delete("/api/v1/spoof-quarantine/192.168.1.200"), 404)["code"] == "devices.spoof.not_found"
    assert _err(signed_in.delete("/api/v1/spoof-quarantine/not-an-ip"), 404)["code"] == "devices.spoof.not_found"


# ---- bulk ----

def test_bulk_assign_group_authenticates_and_clears_user_and_ignore(signed_in):
    alex = make_user("kid1")
    tvs = make_group("TVs")
    a = make_device(MAC, user_id=alex, is_authenticated=0)
    b = make_device("aa:bb:cc:dd:ee:02", ignored=1)
    notice = signed_in.post("/api/v1/devices/bulk-assign-group", json={"ids": [a, b], "group_id": tvs}) \
        .get_json()["notice"]
    assert notice["params"] == {"count": 2, "group": "TVs"}
    assert _q("SELECT user_id, group_id, ignored, is_authenticated FROM devices ORDER BY id") == [
        (None, tvs, 0, 1), (None, tvs, 0, 1)]
    assert _err(signed_in.post("/api/v1/devices/bulk-assign-group", json={"ids": [a]}))["code"] == \
        "devices.bulk_group.no_group"
    assert _err(signed_in.post("/api/v1/devices/bulk-assign-group", json={"ids": [a], "group_id": 999}), 404)[
        "code"] == "groups.not_found"
    assert _err(signed_in.post("/api/v1/devices/bulk-assign-group", json={"ids": [], "group_id": tvs}))["code"] == \
        "common.no_selection"


def test_a_device_on_the_tunnel_cannot_be_left_unfiltered(signed_in):
    """internal #823: the tunnel carries only filtered devices, so each of these cut the phone's internet."""
    tvs, unfiltered = make_group("TVs"), make_group("Printers", ignored=1)
    phone = make_device(MAC, label="Spare phone", group_id=tvs)
    laptop = make_device("aa:bb:cc:dd:ee:02")
    _exec("INSERT INTO tunnel_peers (device_id, address, public_key, created_at) "
          "VALUES (?, '10.214.0.2', 'key', '2026-10-01T00:00:00Z')", (phone,))

    for refused in (
        signed_in.patch(f"/api/v1/devices/{phone}", json={"assignment": "ignored"}),
        signed_in.patch(f"/api/v1/devices/{phone}", json={"assignment": f"group:{unfiltered}"}),
        signed_in.post("/api/v1/devices/bulk-ignore", json={"ids": [laptop, phone], "ignored": True}),
        signed_in.post("/api/v1/devices/bulk-assign-group", json={"ids": [laptop, phone], "group_id": unfiltered}),
        signed_in.put(f"/api/v1/groups/{tvs}/ignored", json={"enabled": True}),
    ):
        error = _err(refused, 409)
        assert (error["code"], error["params"]) == ("devices.unfiltered.tunnel", {"names": "Spare phone"})
    assert _q("SELECT group_id, ignored FROM devices ORDER BY id") == [(tvs, 0), (None, 0)]
    assert _q("SELECT ignored FROM groups WHERE id = ?", (tvs,)) == [(0,)]

    # Its other settings still save, and a device that isn't on the tunnel is free to go unfiltered.
    assert signed_in.patch(f"/api/v1/devices/{phone}", json={"label": "Phone"}).status_code == 200
    assert signed_in.patch(f"/api/v1/devices/{laptop}", json={"assignment": "ignored"}).status_code == 200


def test_bulk_ignore_clears_assignments_and_unignore_leaves_unassigned(signed_in):
    alex = make_user("kid1")
    a = make_device(MAC, user_id=alex)
    signed_in.post("/api/v1/devices/bulk-ignore", json={"ids": [a], "ignored": True})
    assert _q("SELECT ignored, user_id FROM devices") == [(1, None)]
    notice = signed_in.post("/api/v1/devices/bulk-ignore", json={"ids": [a], "ignored": False}).get_json()["notice"]
    assert notice["code"] == "devices.bulk_ignore.off"
    assert _q("SELECT ignored, user_id, group_id FROM devices") == [(0, None, None)]


def test_bulk_pause_resume_delete(signed_in):
    tvs = make_group("TVs", ignored=1)
    a = make_device(MAC)
    b = make_device("aa:bb:cc:dd:ee:02", ignored=1)
    c = make_device("aa:bb:cc:dd:ee:03", group_id=tvs)
    assert signed_in.post("/api/v1/devices/bulk-pause", json={"ids": [a, b, c]}).get_json()["notice"]["params"] == \
        {"count": 1}
    assert signed_in.post("/api/v1/devices/bulk-resume", json={"ids": [a, b, c]}).get_json()["notice"]["params"] == \
        {"count": 1}
    assert signed_in.post("/api/v1/devices/bulk-delete", json={"ids": [a, b]}).get_json()["notice"]["params"] == \
        {"count": 2}
    assert _q("SELECT id FROM devices") == [(c,)]
    for path in ("bulk-pause", "bulk-resume", "bulk-delete", "bulk-ignore"):
        assert _err(signed_in.post(f"/api/v1/devices/{path}", json={"ids": []}))["code"] == "common.no_selection"


def test_delete_one(signed_in):
    d = make_device(MAC)
    assert signed_in.delete(f"/api/v1/devices/{d}").get_json()["notice"]["code"] == "devices.delete.done"
    assert _err(signed_in.delete(f"/api/v1/devices/{d}"), 404)["code"] == "devices.not_found"


def test_csv_uses_binding_last_seen_and_is_formula_safe(signed_in):
    """internal #114."""
    make_device(MAC, label="=cmd", ignored=1)
    _binding(MAC, "192.168.1.200", last_seen="2026-10-01T10:00:00Z")
    lines = signed_in.get("/api/v1/devices/export.csv").get_data(as_text=True).splitlines()
    assert lines == ["MAC address,Label,Whose it is,Not filtered,Single pages and shows,"
                     "Goes online without signing in,Paused,Last seen",
                     f"{MAC},'=cmd,,yes,no,no,no,2026-10-01T10:00:00Z"]


def test_devices_need_a_session(api_client):
    assert api_client.get("/api/v1/devices").status_code == 401


def test_devices_need_csrf(api_client, signed_in):
    assert signed_in.client.post("/api/v1/devices", json={"mac_address": MAC}).status_code == 403
    assert _q("SELECT COUNT(*) FROM devices") == [(0,)]


def test_pending_rules(signed_in):
    """Ignored, bypassing and group-ignored devices are never pending;
    login attempts never leak between MACs."""
    tvs = make_group("TVs", ignored=1)
    skip = make_group("Skip", bypass_login=1)
    make_device("aa:bb:cc:dd:ee:09")
    make_device("aa:bb:cc:dd:ee:02", is_authenticated=0, ignored=1)
    make_device("aa:bb:cc:dd:ee:03", is_authenticated=0, group_id=tvs)
    make_device("aa:bb:cc:dd:ee:04", is_authenticated=0, group_id=skip)
    bypassed = make_device("aa:bb:cc:dd:ee:05", is_authenticated=0)
    signed_in.post(f"/api/v1/devices/{bypassed}/bypass-login", json={})
    pending = make_device(MAC, is_authenticated=0)
    other = make_device("aa:bb:cc:dd:ee:06", is_authenticated=0)
    _exec("INSERT INTO system_events (ts, source, severity, message, detail) VALUES "
          "('2026-10-01T09:00:00Z', 'captive_portal_login', 'info', 'failed', ?)", (MAC,))
    body = _list(signed_in)
    assert sorted(p["id"] for p in body["pending"]) == [pending, other]
    attempts = {p["id"]: p["login_attempts"] for p in body["pending"]}
    assert attempts[pending]["count"] == 1 and attempts[other] is None
    assert {d["id"] for d in body["items"] if d["pending"]} == {pending, other}


def test_dismiss_edge_cases(signed_in):
    d = make_device(MAC, is_authenticated=0)
    _binding(MAC, "192.168.1.200", last_seen="2000-01-01T00:00:00Z")  # older than the dismissal
    signed_in.post(f"/api/v1/devices/{d}/dismiss-pending", json={})
    body = _list(signed_in)
    assert body["pending"] == []
    assert [x["id"] for x in body["items"]] == [d] and body["items"][0]["pending"] is True  # roster unchanged
    _exec("INSERT INTO system_events (ts, source, severity, message, detail) VALUES "
          "('2999-01-01T00:00:00Z', 'captive_portal_login', 'info', 'failed', ?)", (MAC,))
    assert [p["id"] for p in _list(signed_in)["pending"]] == [d]  # a newer login attempt


def test_bulk_assign_keeps_bump_and_bypass(signed_in):
    tvs = make_group("TVs")
    d = make_device(MAC)
    _exec("UPDATE devices SET bump_enabled = 1, bypass_login = 1, label = 'TV' WHERE id = ?", (d,))
    signed_in.post("/api/v1/devices/bulk-assign-group", json={"ids": [d], "group_id": tvs})
    assert _q("SELECT bump_enabled, bypass_login, label FROM devices") == [(1, 1, "TV")]


def test_roster_pagination(signed_in):
    for i in range(30):
        make_device(f"aa:bb:cc:dd:{i // 10:02x}:{i % 10:02x}")
    body = _list(signed_in, "?per_page=25&page=2")
    assert body["page"]["total"] == 30 and len(body["items"]) == 5
    assert _list(signed_in, "?per_page=999")["page"]["per_page"] == 50
    assert _list(signed_in, "?per_page=25&page=9")["page"]["page"] == 2


def test_import_a_malformed_first_row_counts_as_the_header(signed_in):
    notice = _import(signed_in, f"garbage,x\n{MAC},TV\n").get_json()["notice"]
    assert notice["params"] == {"count": 1} and "followup" not in notice
    assert _q("SELECT user_id, group_id, ignored FROM devices") == [(None, None, 0)]  # plain Unassigned


def test_deleting_a_device_removes_its_domain_grants(signed_in):
    from api_factories import make_domain
    d = make_device(MAC)
    dom = make_domain()
    _exec("INSERT INTO device_domains (device_id, domain_id) VALUES (?, ?)", (d, dom))
    signed_in.delete(f"/api/v1/devices/{d}")
    assert _q("SELECT COUNT(*) FROM device_domains") == [(0,)]


def test_detail_names_the_categories_blocked_for_the_device_and_why(signed_in):
    """internal #256: the device page's Categories card."""
    alex = make_user("kid1", "Alex")
    d = make_device(MAC, user_id=alex)
    conn = db.get_conn()
    try:
        games = conn.execute("INSERT INTO categories (name, is_global, created_at) VALUES ('Games', 1, ?)",
                             (db.now_iso(),)).lastrowid
    finally:
        conn.close()
    school = make_schedule("School", user_ids=[alex])
    body = signed_in.get(f"/api/v1/devices/{d}").get_json()
    assert [(s["id"], s["via"]) for s in body["schedules"]] == [(school, [{"kind": "person", "person_name": "Alex"}])]
    assert [(r["category"]["id"], r["via"]) for r in body["blocked_categories"]] == [(games, [{"kind": "everyone"}])]


def test_a_change_writes_only_what_it_names(signed_in):
    """internal #771: a rename from an old page put back the owner and the switches it had loaded."""
    ava = make_user("ava", "Ava")
    d = make_device(MAC, label="Tablet", user_id=ava, is_authenticated=0)
    assert signed_in.patch(f"/api/v1/devices/{d}",
                           json={"bypass_login": True, "bump_enabled": True}).status_code == 200
    keep = ("user_id", "group_id", "ignored", "bump_enabled", "bypass_login", "is_authenticated")
    before = {column: _device(d)[column] for column in keep}

    assert signed_in.patch(f"/api/v1/devices/{d}", json={"label": "Ava's tablet"}).status_code == 200
    assert _device(d)["label"] == "Ava's tablet"
    assert {column: _device(d)[column] for column in keep} == before

    assert signed_in.patch(f"/api/v1/devices/{d}", json={"assignment": f"group:{make_group('TVs')}"}).status_code == 200
    row = _device(d)
    assert (row["user_id"], row["is_authenticated"], row["label"], row["bypass_login"]) == (None, 1, "Ava's tablet", 1)

    assert signed_in.patch(f"/api/v1/devices/{d}", json={"label": ""}).status_code == 200
    assert _device(d)["label"] is None


@pytest.mark.parametrize("assignment", ["user:999", "group:999"])
def test_a_child_or_group_deleted_meanwhile_is_a_stale_selection(signed_in, assignment):
    device = make_device()
    changed = signed_in.patch(f"/api/v1/devices/{device}", json={"assignment": assignment})
    added = signed_in.post("/api/v1/devices", json={"mac_address": "02:00:00:00:00:77", "assignment": assignment})

    for answer in (changed, added):
        assert (answer.status_code, answer.get_json()["error"]["code"]) == (409, "common.stale_selection")
