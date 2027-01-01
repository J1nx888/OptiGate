"""DNS-pinned connections' blocking (internal #134 phase 2), the dashboard side:
the device and person switches, the household's allow-list, and the
Health card's row status. The controller's side is in
tests/test_controller_policy_state.py, nftables-manager's in Go."""
from __future__ import annotations

import json

import pytest

import db
from services.dns_pinning import RowStatus

SEEDED = sorted(cidr for cidr, _ in db.DNS_PIN_EXPECTED_SEED)


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _device(mac="aa:bb:cc:00:00:01", user_id=None):
    return _exec("INSERT INTO devices (mac_address, user_id, created_at) VALUES (?, ?, ?)", (mac, user_id, db.now_iso()))


def _user(name="kid"):
    return _exec("INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
                 (name, name, db.now_iso()))


def _checking(on=True):
    conn = db.get_conn()
    try:
        db.set_setting(conn, "dns_pinning_mode", "report" if on else "off")
    finally:
        conn.close()


def _expected(client):
    return client.get("/api/v1/dns-pinning/expected").get_json()


# ---- The switches ----

def test_a_devices_switch_says_whether_it_blocks_yet(signed_in):
    device = _device()
    resp = signed_in.put(f"/api/v1/devices/{device}/dns-pinning", json={"enforce": True})
    assert resp.status_code == 200 and resp.get_json()["notice"]["code"] == "dns_pinning.enforce.on_not_checking"
    _checking()
    assert signed_in.put(f"/api/v1/devices/{device}/dns-pinning",
                         json={"enforce": True}).get_json()["notice"]["code"] == "dns_pinning.enforce.on"
    assert signed_in.get(f"/api/v1/devices/{device}").get_json()["device"]["dns_pin_enforce"] is True
    assert signed_in.put(f"/api/v1/devices/{device}/dns-pinning",
                         json={"enforce": False}).get_json()["notice"]["code"] == "dns_pinning.enforce.off"


def test_a_persons_switch_shows_on_their_page_and_their_devices(signed_in):
    user = _user()
    device = _device(user_id=user)
    assert signed_in.put(f"/api/v1/users/{user}/dns-pinning", json={"enforce": True}).status_code == 200
    page = signed_in.get(f"/api/v1/users/{user}").get_json()
    assert page["dns_pin_enforce"] is True and page["dns_pinning_checking"] is False
    device_json = signed_in.get(f"/api/v1/devices/{device}").get_json()["device"]
    assert device_json["user_dns_pin_enforce"] is True and device_json["dns_pin_enforce"] is False


@pytest.mark.parametrize("kind", ["devices", "users"])
def test_a_switch_needs_a_yes_or_no_and_an_existing_target(signed_in, kind):
    assert signed_in.put(f"/api/v1/{kind}/999/dns-pinning", json={"enforce": True}).status_code == 404
    target = _device() if kind == "devices" else _user()
    assert signed_in.put(f"/api/v1/{kind}/{target}/dns-pinning", json={}).status_code == 400


# ---- The allow-list ----

def test_the_list_starts_with_the_review_findings_once(signed_in):
    assert [e["cidr"] for e in _expected(signed_in)["entries"]] == ["23.246.0.0/18", "45.57.0.0/17", "89.106.19.0/24"]
    assert signed_in.delete("/api/v1/dns-pinning/expected?cidr=45.57.0.0/17").status_code == 200
    conn = db.get_conn()
    try:
        db.init_db(conn)
    finally:
        conn.close()
    assert "45.57.0.0/17" not in [e["cidr"] for e in _expected(signed_in)["entries"]], "a deleted seed stays deleted"


def test_adding_and_removing_an_entry(signed_in):
    resp = signed_in.post("/api/v1/dns-pinning/expected", json={"cidr": " 151.101.1.69 ", "note": "Camera cloud"})
    assert resp.status_code == 201
    assert resp.get_json()["notice"] == {"code": "dns_pinning.expected.added", "text": "151.101.1.69 is never refused now.",
                                         "params": {"cidr": "151.101.1.69"}, "level": "success"}
    entry = next(e for e in _expected(signed_in)["entries"] if e["cidr"] == "151.101.1.69")
    assert entry["note"] == "Camera cloud"
    assert signed_in.post("/api/v1/dns-pinning/expected", json={"cidr": "151.101.1.69/32"}).status_code == 409
    assert signed_in.delete("/api/v1/dns-pinning/expected?cidr=151.101.1.69/32").status_code == 200
    assert signed_in.delete("/api/v1/dns-pinning/expected?cidr=151.101.1.69").status_code == 404


@pytest.mark.parametrize("value,code", [
    ("23.246.1.0/24", "dns_pinning.expected.overlaps"),
    ("23.0.0.0/8", "dns_pinning.expected.overlaps"),
    ("151.101.1.69/24", "dns_pinning.expected.invalid"),
    ("example.com", "dns_pinning.expected.invalid"),
    ("2001:db8::/32", "dns_pinning.expected.ipv4_only"),
    ("192.168.1.0/24", "dns_pinning.expected.not_public"),
    ("8.0.0.0/7", "dns_pinning.expected.too_wide"),
])
def test_an_entry_the_check_couldnt_use_is_refused(signed_in, value, code):
    resp = signed_in.post("/api/v1/dns-pinning/expected", json={"cidr": value})
    assert resp.status_code in (400, 409) and resp.get_json()["error"]["code"] == code
    assert [e["cidr"] for e in _expected(signed_in)["entries"]] == SEEDED, "nothing was added"


# ---- The report ----

def _policy(conn, enforce):
    conn.execute("INSERT OR REPLACE INTO interception_runtime (singleton_id, desired_policy_json) VALUES (1, ?)",
                 (json.dumps({"authenticated": enforce, "pin_enforce": enforce}),))


def test_each_row_is_expected_blocked_or_recorded(conn):
    _policy(conn, ["192.168.1.20"])
    status = RowStatus(conn)
    assert status.of("192.168.1.20", "45.57.3.4") == "expected"
    assert status.of("192.168.1.20", "1.1.1.1") == "blocked"
    assert status.of("192.168.1.21", "1.1.1.1") == "recorded"
    assert status.enforced_count == 1


def test_no_policy_yet_blocks_nothing(conn):
    assert RowStatus(conn).of("192.168.1.20", "1.1.1.1") == "recorded"


def test_the_health_card_marks_rows_and_the_overview_counts_only_what_got_through(signed_in):
    conn = db.get_conn()
    try:
        db.set_setting(conn, "dns_pinning_mode", "report")
        db.set_setting(conn, "dns_pinning_status", json.dumps({"at": db.now_iso(), "learner_alive": True}))
        _policy(conn, ["192.168.1.20"])
        conn.executemany(
            "INSERT INTO dns_unpinned (device_ip, dst_ip, proto, dport, attempts, observed_at) VALUES (?, ?, 'tcp', 443, 1, ?)",
            [("192.168.1.20", "45.57.3.4", db.now_iso()), ("192.168.1.20", "1.1.1.1", db.now_iso()),
             ("192.168.1.21", "1.1.1.1", db.now_iso())])
        conn.commit()
    finally:
        conn.close()
    view = signed_in.get("/api/v1/health").get_json()
    pin = view["dns_pinning"]
    assert pin["counts"] == {"recorded": 1, "blocked": 1, "expected": 1} and pin["blocking_devices"] == 1
    assert sorted(r["status"] for r in pin["rows"]) == ["blocked", "expected", "recorded"]
    area = next(a for a in view["summary"] if a["area"] == "dns_pinning")
    assert (area["state"], area["count"]) == ("devices_found", 1)
