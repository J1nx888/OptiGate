"""Admin phones, slice 2 (internal #247, the internal design notes): the
API behind the Admin phones card on Integrations > Away from home."""
from __future__ import annotations

import pytest

import db
import ntfy_sender
import stored_secrets

SETUP = {"enabled": True, "endpoint": "home.example.net", "range": "10.214.0.0/24", "not_seen_minutes": 15}
SAM_PHONE = "10.214.0.254"
LAN = "192.168.1.200"


def _conn_do(work):
    conn = db.get_conn()
    try:
        return work(conn)
    finally:
        conn.close()


def _q(sql, params=()):
    return _conn_do(lambda conn: [tuple(row) for row in conn.execute(sql, params)])


def _config_value(config, name):
    return [line.split(" = ", 1)[1] for line in config.splitlines() if line.startswith(f"{name} = ")]


@pytest.fixture(autouse=True)
def no_alerts_sent(monkeypatch):
    """A phone signing in away from home would send a real alert."""
    import services.remote_admin as remote_admin
    monkeypatch.setattr(remote_admin, "_start_in_background", lambda work: None)


@pytest.fixture
def ready(signed_in, monkeypatch):
    """Away from home on with an endpoint, alerts set up, and dashboard-tls
    on a home-network address, which DASHBOARD_URL names."""
    monkeypatch.setenv("DASHBOARD_BIND", LAN)
    monkeypatch.setenv("DASHBOARD_URL", f"http://{LAN}:8787")
    assert signed_in.put("/api/v1/away-from-home/setup", json=SETUP).status_code == 200
    _conn_do(lambda conn: stored_secrets.set_secret(conn, ntfy_sender.TOPIC_SETTING, "optigate-test-topic"))
    return signed_in


def _add(session, name="Sam's phone"):
    resp = session.post("/api/v1/admin-phones", json={"name": name})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


# ---- the switch ----

def test_the_card_says_what_is_missing_before_it_can_be_turned_on(signed_in, monkeypatch):
    monkeypatch.setenv("DASHBOARD_BIND", "127.0.0.1")
    view = signed_in.get("/api/v1/admin-phones").get_json()
    assert view["enabled"] is False and view["phones"] == [] and view["address"] is None
    assert view["ready"] == {"away_on": False, "endpoint_set": False, "alerts_set": False,
                             "dashboard_reachable": False}
    resp = signed_in.post("/api/v1/admin-phones/on", json={})
    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "admin_phones.away_off"


@pytest.mark.parametrize("missing, code", [
    ("alerts", "admin_phones.no_alerts"),
    ("bind", "admin_phones.dashboard_unreachable"),
])
def test_turning_on_needs_alerts_and_a_reachable_dashboard(ready, monkeypatch, missing, code):
    if missing == "alerts":
        _conn_do(lambda conn: stored_secrets.set_secret(conn, ntfy_sender.TOPIC_SETTING, ""))
    else:
        monkeypatch.setenv("DASHBOARD_BIND", "127.0.0.1")
    resp = ready.post("/api/v1/admin-phones/on", json={})
    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == code
    assert _q("SELECT value FROM settings WHERE key = 'admin_tunnel_enabled'") == []


def test_turning_on_and_off(ready):
    assert ready.post("/api/v1/admin-phones/on", json={}).get_json()["notice"]["code"] == "admin_phones.turned_on"
    view = ready.get("/api/v1/admin-phones").get_json()
    assert view["enabled"] is True and view["address"] == f"https://{LAN}:8787"
    assert ready.post("/api/v1/admin-phones/off", json={}).status_code == 200
    assert ready.get("/api/v1/admin-phones").get_json()["enabled"] is False


@pytest.mark.parametrize("bind, reachable", [
    ("0.0.0.0", True), ("192.168.1.200", True), ("127.0.0.1", False), ("localhost", False), ("", False),
    ("::", False), ("not-an-address", False),
])
def test_the_dashboard_is_reachable_on_the_tunnel_unless_it_listens_on_loopback(bind, reachable):
    from services.admin_phones import dashboard_reachable
    assert dashboard_reachable(bind) is reachable


def test_turning_off_signs_every_phone_out_and_keeps_the_phones(ready, api_app):
    ready.post("/api/v1/admin-phones/on", json={})
    phone_id = _add(ready)["id"]
    phone = api_app.test_client()
    phone.environ_base["REMOTE_ADDR"] = SAM_PHONE
    assert phone.post("/api/v1/auth/login", json={"username": "admin", "password": "testpass123"}).status_code == 200
    assert ready.post("/api/v1/admin-phones/off", json={}).status_code == 200
    assert _q("SELECT COUNT(*) FROM admin_sessions WHERE admin_peer_id IS NOT NULL") == [(0,)]
    assert _q("SELECT id FROM admin_peers") == [(phone_id,)]
    assert phone.get("/api/v1/meta").status_code == 403


# ---- phones ----

def test_adding_a_phone_shows_its_configuration_once_and_keeps_only_the_public_key(ready):
    issued = _add(ready)
    assert issued["notice"]["code"] == "admin_phones.qr_ready"
    # The same address every device on the home network uses (owner, 2026-11-08).
    assert issued["address"] == SAM_PHONE and issued["dashboard"] == f"https://{LAN}:8787"
    config = issued["config"]
    assert _config_value(config, "Address") == [f"{SAM_PHONE}/32"]
    assert _config_value(config, "AllowedIPs") == [f"{LAN}/32"]
    assert _config_value(config, "Endpoint") == ["home.example.net:51820"]
    # Nothing else of the phone's uses the tunnel: no DNS, no keepalive.
    assert _config_value(config, "DNS") == [] and _config_value(config, "PersistentKeepalive") == []
    assert issued["qr"].startswith("data:image/svg+xml")
    private_key = _config_value(config, "PrivateKey")[0]
    stored = _q("SELECT name, public_key FROM admin_peers")
    assert stored[0][0] == "Sam's phone" and private_key not in stored[0][1]
    assert private_key not in str(ready.get("/api/v1/admin-phones").get_json())


@pytest.mark.parametrize("dashboard_url", ["", "http://127.0.0.1:8787", "https://optigate.example.net:8787"])
def test_without_a_home_address_a_phone_opens_the_dashboard_on_the_tunnel_address(ready, monkeypatch, dashboard_url):
    monkeypatch.setenv("DASHBOARD_URL", dashboard_url)
    issued = _add(ready)
    assert issued["dashboard"] == "https://10.214.0.1:8787"
    assert _config_value(issued["config"], "AllowedIPs") == ["10.214.0.1/32"]
    assert ready.get("/api/v1/admin-phones").get_json()["address"] == "https://10.214.0.1:8787"


def test_a_phone_needs_a_short_name(ready):
    for name, code in (("   ", "admin_phones.name_required"), ("x" * 41, "admin_phones.bad_name")):
        resp = ready.post("/api/v1/admin-phones", json={"name": name})
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == code
    assert _q("SELECT COUNT(*) FROM admin_peers") == [(0,)]


def test_adding_a_phone_needs_away_from_home(signed_in):
    resp = signed_in.post("/api/v1/admin-phones", json={"name": "Sam's phone"})
    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "admin_phones.away_off"


def test_a_new_qr_code_replaces_the_key_and_keeps_the_address(ready):
    first = _add(ready)
    again = ready.post(f"/api/v1/admin-phones/{first['id']}/new-qr", json={})
    assert again.status_code == 200
    body = again.get_json()
    assert body["address"] == first["address"]
    assert _config_value(body["config"], "PrivateKey") != _config_value(first["config"], "PrivateKey")
    assert ready.post("/api/v1/admin-phones/999/new-qr", json={}).status_code == 404


def test_removing_one_phone_or_all_of_them(ready):
    sam = _add(ready)["id"]
    _add(ready, "Jordan's phone")
    notice = ready.delete(f"/api/v1/admin-phones/{sam}").get_json()["notice"]
    assert notice["params"] == {"name": "Sam's phone"}
    assert [p["name"] for p in ready.get("/api/v1/admin-phones").get_json()["phones"]] == ["Jordan's phone"]
    assert ready.delete(f"/api/v1/admin-phones/{sam}").status_code == 404
    assert ready.delete("/api/v1/admin-phones").get_json()["notice"]["params"] == {"count": 1}
    assert _q("SELECT COUNT(*) FROM admin_peers") == [(0,)]


def test_the_list_shows_whether_each_phone_is_at_home(ready):
    phone_id = _add(ready)["id"]
    _conn_do(lambda conn: (db.set_setting(conn, "local_network", "192.168.1.0/24"),
                           conn.execute("UPDATE admin_peers SET last_endpoint = '192.168.1.50' WHERE id = ?",
                                        (phone_id,))))
    assert ready.get("/api/v1/admin-phones").get_json()["phones"][0]["at_home"] is True


# ---- from the phone itself, away from home ----

def test_away_from_home_a_phone_can_remove_phones_and_turn_them_off_but_not_add_one(ready, api_app):
    ready.post("/api/v1/admin-phones/on", json={})
    _add(ready)
    jordan = _add(ready, "Jordan's phone")["id"]
    phone = api_app.test_client()
    phone.environ_base["REMOTE_ADDR"] = SAM_PHONE
    csrf = phone.post("/api/v1/auth/login", json={"username": "admin", "password": "testpass123"}).get_json()
    headers = {"X-CSRF-Token": csrf["csrf_token"]}
    assert csrf["remote"] is True
    for url in ("/api/v1/admin-phones", f"/api/v1/admin-phones/{jordan}/new-qr", "/api/v1/admin-phones/on"):
        resp = phone.post(url, json={"name": "Thief's phone"}, headers=headers)
        assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "remote.at_home_only", url
    assert phone.delete(f"/api/v1/admin-phones/{jordan}", headers=headers).status_code == 200
    assert phone.post("/api/v1/admin-phones/off", json={}, headers=headers).status_code == 200
    assert _q("SELECT value FROM settings WHERE key = 'admin_tunnel_enabled'") == [("0",)]
