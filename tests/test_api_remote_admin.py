"""Managing OptiGate from an admin phone (internal #247,
the internal design notes): the dashboard's own protections.
These tests insert the phones themselves; a phone with no last_endpoint
counts as away from home."""
from __future__ import annotations

import json
import re
from datetime import timedelta

import pytest

import db
from api_factories import make_device
from conftest import API_ADMIN_PASSWORD, API_ADMIN_USER

LOGIN = "/api/v1/auth/login"
SAM_PHONE = "10.214.0.254"
JORDAN_PHONE = "10.214.0.253"
CHILD_PEER = "10.214.0.2"
LAN = "192.168.1.200"


def _conn_do(work):
    conn = db.get_conn()
    try:
        return work(conn)
    finally:
        conn.close()


def _q(sql, params=()):
    return _conn_do(lambda conn: [tuple(row) for row in conn.execute(sql, params)])


def _add_phone(name, address, key):
    return _conn_do(lambda conn: conn.execute(
        "INSERT INTO admin_peers (name, address, public_key, created_at) VALUES (?, ?, ?, ?)",
        (name, address, key, db.now_iso()),
    ).lastrowid)


def _remote_events():
    return _q("SELECT severity, message FROM system_events WHERE source = 'remote_admin' ORDER BY id")


class FakeSender:
    def __init__(self, configured=True):
        self._configured = configured
        self.sent: list[str] = []

    def configured(self):
        return self._configured

    def send(self, message, click=""):
        self.sent.append(message)


@pytest.fixture
def sender(monkeypatch):
    import services.remote_admin as remote_admin
    fake = FakeSender()
    monkeypatch.setattr(remote_admin.NtfySender, "from_settings", classmethod(lambda cls, conn: fake))
    monkeypatch.setattr(remote_admin, "_start_in_background", lambda work: work())
    return fake


@pytest.fixture
def phones(api_app, sender):
    """Away from home and remote admin on, with two admin phones."""
    def setup(conn):
        db.set_setting(conn, "tunnel_enabled", "1")
        db.set_setting(conn, "admin_tunnel_enabled", "1")
    _conn_do(setup)
    return {"sam": _add_phone("Sam's phone", SAM_PHONE, "a" * 43 + "="),
            "jordan": _add_phone("Jordan's phone", JORDAN_PHONE, "b" * 43 + "=")}


def _client(api_app, address):
    client = api_app.test_client()
    client.environ_base["REMOTE_ADDR"] = address
    return client


def _sign_in(client, password=API_ADMIN_PASSWORD):
    return client.post(LOGIN, json={"username": API_ADMIN_USER, "password": password})


def _signed_in(api_app, address):
    client = _client(api_app, address)
    resp = _sign_in(client)
    assert resp.status_code == 200, resp.get_json()
    return client, resp.get_json()["csrf_token"]


# ---- who may come in ----

def test_a_tunnel_address_that_is_not_an_admin_phone_is_refused_before_the_sign_in(api_app, phones):
    client = _client(api_app, CHILD_PEER)
    for resp in (_sign_in(client), client.get("/api/v1/meta")):
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "remote.refused"
    assert _q("SELECT COUNT(*) FROM admin_sessions") == [(0,)]


def test_an_admin_phone_is_refused_while_remote_admin_is_off(api_app, phones):
    _conn_do(lambda conn: db.set_setting(conn, "admin_tunnel_enabled", "0"))
    resp = _sign_in(_client(api_app, SAM_PHONE))
    assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "remote.refused"


def test_with_away_from_home_off_the_tunnel_range_is_an_ordinary_address(api_app, phones):
    """There is no tunnel to come from, and the range can't overlap the
    home network while it is on."""
    _conn_do(lambda conn: db.set_setting(conn, "tunnel_enabled", "0"))
    resp = _sign_in(_client(api_app, SAM_PHONE))
    assert resp.status_code == 200 and resp.get_json()["remote"] is False


def test_a_home_sign_in_is_not_remote_and_keeps_the_long_session(api_app, phones, sender):
    client = _client(api_app, LAN)
    body = _sign_in(client).get_json()
    assert body["remote"] is False and body["admin_phone"] is None
    assert body["idle_timeout_seconds"] == 12 * 3600
    assert _q("SELECT admin_peer_id FROM admin_sessions") == [(None,)]
    assert sender.sent == [] and _remote_events() == []


def test_the_caller_check_reads_an_ipv4_mapped_address_as_the_tunnel_address(conn):
    import services.remote_admin as remote_admin
    db.set_setting(conn, "tunnel_enabled", "1")
    db.set_setting(conn, "admin_tunnel_enabled", "1")
    conn.execute("INSERT INTO admin_peers (name, address, public_key, created_at) VALUES ('Sam', ?, 'k', 'now')",
                 (SAM_PHONE,))
    assert remote_admin.caller(conn, f"::ffff:{SAM_PHONE}").name == "Sam"
    with pytest.raises(remote_admin.RemoteRefused):
        remote_admin.caller(conn, f"::ffff:{CHILD_PEER}")
    with pytest.raises(remote_admin.RemoteRefused):
        remote_admin.caller(conn, "unknown")
    assert remote_admin.caller(conn, LAN) is None


# ---- signing in from away ----

def test_a_remote_sign_in_is_bound_to_the_phone_with_the_short_limits(api_app, phones):
    client = _client(api_app, SAM_PHONE)
    resp = _sign_in(client)
    body = resp.get_json()
    assert body["remote"] is True and body["admin_phone"] == "Sam's phone"
    assert body["idle_timeout_seconds"] == 30 * 60
    assert "Max-Age=43200" in resp.headers["Set-Cookie"]
    assert _q("SELECT admin_peer_id FROM admin_sessions") == [(phones["sam"],)]
    assert _q("SELECT last_sign_in_at IS NOT NULL FROM admin_peers WHERE id = ?", (phones["sam"],)) == [(1,)]
    session = client.get("/api/v1/auth/session").get_json()
    assert session["remote"] is True and session["admin_phone"] == "Sam's phone"


def test_a_remote_sign_in_sends_one_alert_with_no_names_and_writes_one_events_entry(api_app, phones, sender):
    _signed_in(api_app, SAM_PHONE)
    assert len(sender.sent) == 1
    assert "Sam" not in sender.sent[0] and "away from home" in sender.sent[0]
    assert _remote_events() == [("info", "Signed in on Sam's phone, away from home.")]


def test_a_failed_remote_sign_in_sends_no_alert(api_app, phones, sender):
    assert _sign_in(_client(api_app, SAM_PHONE), password="nope").status_code == 401
    assert sender.sent == [] and _remote_events() == []


def test_without_ntfy_set_up_a_remote_sign_in_says_so_in_events(api_app, phones, sender):
    sender._configured = False
    _signed_in(api_app, SAM_PHONE)
    assert sender.sent == []
    assert [severity for severity, _ in _remote_events()] == ["info", "error"]


def test_an_alert_that_is_not_delivered_says_so_in_events(api_app, phones, sender, monkeypatch):
    from ntfy_sender import NtfyError

    def fail(message, click=""):
        raise NtfyError("ntfy alert not delivered: HTTP 503")
    monkeypatch.setattr(sender, "send", fail)
    _signed_in(api_app, SAM_PHONE)
    assert _remote_events()[-1] == ("error", "The alert for one of your own phones away from home wasn't delivered.")


# ---- sessions work only where they were started ----

def test_a_home_session_cookie_is_refused_from_an_admin_phone(api_app, phones):
    home, _ = _signed_in(api_app, LAN)
    home.environ_base["REMOTE_ADDR"] = SAM_PHONE
    resp = home.get("/api/v1/meta")
    assert resp.status_code == 401 and resp.get_json()["error"]["code"] == "auth.required"


def test_one_phones_session_is_refused_from_another_phone_and_from_home(api_app, phones):
    client, _ = _signed_in(api_app, SAM_PHONE)
    assert client.get("/api/v1/meta").status_code == 200
    client.environ_base["REMOTE_ADDR"] = JORDAN_PHONE
    assert client.get("/api/v1/meta").status_code == 401
    client.environ_base["REMOTE_ADDR"] = LAN
    assert client.get("/api/v1/meta").status_code == 401


def test_a_remote_session_ends_after_thirty_idle_minutes_while_a_home_one_does_not(api_app, phones, monkeypatch):
    import admin_sessions
    remote, _ = _signed_in(api_app, SAM_PHONE)
    home, _ = _signed_in(api_app, LAN)
    real_now = admin_sessions._now
    monkeypatch.setattr(admin_sessions, "_now", lambda: real_now() + timedelta(minutes=31))
    assert remote.get("/api/v1/meta").status_code == 401
    assert home.get("/api/v1/meta").status_code == 200


def test_a_remote_session_ends_after_twelve_hours_even_if_active(api_app, phones, monkeypatch):
    import admin_sessions
    remote, _ = _signed_in(api_app, SAM_PHONE)
    real_now = admin_sessions._now
    monkeypatch.setattr(admin_sessions, "REMOTE_IDLE_TIMEOUT", timedelta(days=1))
    monkeypatch.setattr(admin_sessions, "_now", lambda: real_now() + timedelta(hours=12, minutes=1))
    assert remote.get("/api/v1/meta").status_code == 401


def test_removing_an_admin_phone_ends_its_sessions(api_app, phones):
    client, _ = _signed_in(api_app, SAM_PHONE)
    _signed_in(api_app, LAN)
    _conn_do(lambda conn: conn.execute("DELETE FROM admin_peers WHERE id = ?", (phones["sam"],)))
    assert _q("SELECT admin_peer_id FROM admin_sessions") == [(None,)]
    assert client.get("/api/v1/meta").status_code == 403  # no longer an admin phone at all


# ---- what a phone may change ----

def _api_rules(api_app):
    return [rule for rule in api_app.url_map.iter_rules() if rule.endpoint.startswith("api.")]


def _write_endpoints(api_app):
    return {rule.endpoint[len("api."):] for rule in _api_rules(api_app)
            if rule.methods - {"GET", "HEAD", "OPTIONS"}}


def test_every_write_endpoint_is_classified_exactly_once(api_app):
    from webapi import remote_policy
    writes = _write_endpoints(api_app)
    remote_ok = remote_policy.remote_ok()
    at_home = set(remote_policy.at_home_only())
    assert writes - remote_ok - at_home == set(), (
        "new write endpoint: add it to REMOTE_OK or AT_HOME_ONLY in dashboard/webapi/remote_policy.py "
        "(or in the integration folder's webapi.py)")
    assert remote_ok & at_home == set()
    assert (remote_ok | at_home) - writes == set(), "a listed endpoint no longer exists"
    assert set(remote_policy.at_home_only().values()) <= set(remote_policy.AREA_TEXT)


def _url_for(rule):
    return re.sub(r"<(?:int:)?(\w+)>", lambda m: "1" if m.group(0).startswith("<int:") else "x", rule.rule)


def _write(client, csrf, method, url):
    headers = {"X-CSRF-Token": csrf}
    if method == "DELETE":
        return client.delete(url, headers=headers)
    return getattr(client, method.lower())(url, json={}, headers=headers)


def test_each_at_home_action_is_refused_from_a_phone_and_logged_and_reaches_its_view_at_home(api_app, phones):
    from webapi import remote_policy
    remote, remote_csrf = _signed_in(api_app, SAM_PHONE)
    home, home_csrf = _signed_in(api_app, LAN)
    at_home_only = remote_policy.at_home_only()
    rules = [r for r in _api_rules(api_app) if r.endpoint[len("api."):] in at_home_only]
    assert len(rules) == len(at_home_only)
    for rule in rules:
        method = sorted(rule.methods - {"GET", "HEAD", "OPTIONS"})[0]
        url = _url_for(rule)
        resp = _write(remote, remote_csrf, method, url)
        assert resp.status_code == 403, url
        assert resp.get_json()["error"]["code"] == "remote.at_home_only", url
        at_home = _write(home, home_csrf, method, url)
        assert (at_home.get_json(silent=True) or {}).get("error", {}).get("code") != "remote.at_home_only", url
    refused = [m for _, m in _remote_events() if m.startswith("Refused from Sam's phone")]
    assert len(refused) == len(rules)
    assert any("changing the admin account" in m for m in refused)


def test_an_unclassified_write_is_refused_from_a_phone(api_app, phones, monkeypatch):
    from webapi import remote_policy
    monkeypatch.setattr(remote_policy, "REMOTE_OK", remote_policy.REMOTE_OK - {"devices_pause_all"})
    client, csrf = _signed_in(api_app, SAM_PHONE)
    resp = _write(client, csrf, "POST", "/api/v1/devices/pause-all")
    assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "remote.at_home_only"
    assert _remote_events()[-1][1].endswith("this action (devices_pause_all) works only from the home network.")


def test_a_remote_write_without_the_csrf_header_is_refused_before_the_policy(api_app, phones):
    client, _ = _signed_in(api_app, SAM_PHONE)
    resp = client.put("/api/v1/settings/admin", json={})
    assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "auth.csrf"
    assert not any(m.startswith("Refused") for _, m in _remote_events())


def test_reads_work_from_a_phone(api_app, phones):
    client, _ = _signed_in(api_app, SAM_PHONE)
    for url in ("/api/v1/meta", "/api/v1/devices", "/api/v1/events", "/api/v1/settings"):
        assert client.get(url).status_code == 200, url


def test_a_remote_change_goes_into_events_with_the_phone_and_pause_all_exempts_no_device(api_app, phones):
    """internal #76 keeps the admin's own device online during a whole-house
    pause; an admin phone's tunnel address is no device, so nothing is
    exempt."""
    device = make_device("aa:bb:cc:dd:ee:01")
    client, csrf = _signed_in(api_app, SAM_PHONE)
    notice = _write(client, csrf, "POST", "/api/v1/devices/pause-all").get_json()["notice"]
    assert notice["params"] == {"count": 1} and "followup" not in notice
    assert _q("SELECT quarantined_at IS NOT NULL FROM devices WHERE id = ?", (device,)) == [(1,)]
    assert _q("SELECT value FROM settings WHERE key = 'household_pause_exempt_device_id'") == [("",)]
    assert _remote_events()[-1] == ("info", "Paused the internet for 1 device. (from Sam's phone, away from home)")


def test_a_refused_or_failed_remote_write_logs_no_change(api_app, phones):
    client, csrf = _signed_in(api_app, SAM_PHONE)
    before = len(_remote_events())
    assert _write(client, csrf, "POST", "/api/v1/devices/999/pause").status_code == 404
    assert len(_remote_events()) == before


def test_home_writes_log_nothing_to_remote_admin(signed_in):
    signed_in.post("/api/v1/devices/pause-all", json={})
    assert _remote_events() == []


# ---- schema ----

def test_an_existing_database_gains_the_session_column(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "old.db")
    conn = db.get_conn()
    try:
        conn.execute("CREATE TABLE admin_sessions (token_hash TEXT PRIMARY KEY, csrf_token TEXT NOT NULL, "
                     "created_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, expires_at TEXT NOT NULL, "
                     "client_ip TEXT, user_agent TEXT)")
        conn.execute("INSERT INTO admin_sessions VALUES ('h', 'c', 'a', 'b', 'z', NULL, NULL)")
        db.init_db(conn)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(admin_sessions)")}
        assert "admin_peer_id" in columns
        assert conn.execute("SELECT admin_peer_id FROM admin_sessions").fetchone()[0] is None
    finally:
        conn.close()


# ---- the same phone at home (owner, 2026-11-07) ----

def _phone_at_home(peer_id, at_home=True):
    def write(conn):
        db.set_setting(conn, "local_network", "192.168.1.0/24")
        conn.execute("UPDATE admin_peers SET last_endpoint = ? WHERE id = ?",
                     ("192.168.1.50" if at_home else "203.0.113.9", peer_id))
    _conn_do(write)


def test_a_phone_at_home_signs_in_without_an_alert_and_nothing_is_greyed_out(api_app, phones, sender):
    _phone_at_home(phones["sam"])
    client, csrf = _signed_in(api_app, SAM_PHONE)
    assert client.get("/api/v1/auth/session").get_json()["remote"] is False
    assert client.get("/api/v1/meta").get_json()["remote"] is False
    assert sender.sent == []
    assert _remote_events() == [("info", "Signed in on Sam's phone, at home.")]
    resp = _write(client, csrf, "PUT", "/api/v1/settings/admin")
    assert (resp.get_json() or {}).get("error", {}).get("code") != "remote.at_home_only"
    _write(client, csrf, "POST", "/api/v1/devices/pause-all")
    assert len(_remote_events()) == 1  # changes at home aren't logged, as on the LAN


def test_a_phone_that_leaves_home_signed_in_alerts_once_and_is_held_to_the_away_rules(api_app, phones, sender):
    _phone_at_home(phones["sam"])
    client, csrf = _signed_in(api_app, SAM_PHONE)
    _phone_at_home(phones["sam"], at_home=False)
    assert client.get("/api/v1/meta").get_json()["remote"] is True
    client.get("/api/v1/meta")
    assert len(sender.sent) == 1
    assert ("info", "Sam's phone is being used away from home.") in _remote_events()
    resp = _write(client, csrf, "PUT", "/api/v1/settings/admin")
    assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "remote.at_home_only"


def test_coming_home_lifts_the_away_rules_without_signing_in_again(api_app, phones):
    client, csrf = _signed_in(api_app, SAM_PHONE)
    assert _write(client, csrf, "PUT", "/api/v1/settings/admin").status_code == 403
    _phone_at_home(phones["sam"])
    assert client.get("/api/v1/meta").get_json()["remote"] is False
    resp = _write(client, csrf, "PUT", "/api/v1/settings/admin")
    assert (resp.get_json() or {}).get("error", {}).get("code") != "remote.at_home_only"


def _phone_seen_from(peer_id, endpoint_ip, tunnel_endpoint, ddns_status=None):
    def write(conn):
        db.set_setting(conn, "local_network", "192.168.1.0/24")
        db.set_setting(conn, "tunnel_endpoint", tunnel_endpoint)
        if ddns_status is not None:
            db.set_setting(conn, "ddns_status", json.dumps(ddns_status))
        conn.execute("UPDATE admin_peers SET last_endpoint = ? WHERE id = ?", (endpoint_ip, peer_id))
    _conn_do(write)


@pytest.mark.parametrize("endpoint_ip, tunnel_endpoint, ddns_status, at_home", [
    # An ignored phone at home dials the public address and the router
    # turns it back to the box from that address (owner, 2026-11-08).
    ("203.0.113.7", "203.0.113.7:51820", None, True),
    ("203.0.113.7", "home.example.net:51820", {"name": "home.example.net", "address": "203.0.113.7"}, True),
    # Another address, or a DDNS status for another name, is away.
    ("203.0.113.9", "203.0.113.7:51820", None, False),
    ("203.0.113.7", "home.example.net:51820", {"name": "old.example.net", "address": "203.0.113.7"}, False),
    ("203.0.113.7", "home.example.net:51820", None, False),
])
def test_a_phone_looped_back_from_the_homes_public_address_is_at_home(
        api_app, phones, endpoint_ip, tunnel_endpoint, ddns_status, at_home):
    _phone_seen_from(phones["sam"], endpoint_ip, tunnel_endpoint, ddns_status)
    client, csrf = _signed_in(api_app, SAM_PHONE)
    assert client.get("/api/v1/meta").get_json()["remote"] is (not at_home)
    resp = _write(client, csrf, "PUT", "/api/v1/settings/admin")
    refused = (resp.get_json() or {}).get("error", {}).get("code") == "remote.at_home_only"
    assert refused is (not at_home)


@pytest.mark.parametrize("tunnel_endpoint, ddns_status, expected", [
    ("203.0.113.7:51820", "", "203.0.113.7"),
    ("home.example.net:51820", '{"name": "HOME.example.net", "address": "203.0.113.7"}', "203.0.113.7"),
    ("home.example.net:51820", '{"name": "home.example.net", "address": "not-an-address"}', None),
    ("home.example.net:51820", "not json", None),
    ("home.example.net:51820", '["a list"]', None),
    ("", "", None),
])
def test_the_public_address_is_read_as_tunnel_manager_reads_it(conn, tunnel_endpoint, ddns_status, expected):
    import tunnel
    db.set_setting(conn, "tunnel_endpoint", tunnel_endpoint)
    db.set_setting(conn, "ddns_status", ddns_status)
    assert tunnel.public_address(conn) == expected


def test_ddns_writes_the_status_tunnel_reads():
    import ddns
    import tunnel
    assert ddns.STATUS_SETTING == tunnel.DDNS_STATUS_SETTING


def test_a_phone_session_keeps_the_short_limits_at_home(api_app, phones, monkeypatch):
    import admin_sessions
    _phone_at_home(phones["sam"])
    client, _ = _signed_in(api_app, SAM_PHONE)
    real_now = admin_sessions._now
    monkeypatch.setattr(admin_sessions, "_now", lambda: real_now() + timedelta(minutes=31))
    assert client.get("/api/v1/meta").status_code == 401


# ---- addresses across devices and admin phones ----

KEY_A = "A" * 43 + "="
KEY_B = "B" * 43 + "="
KEY_C = "C" * 43 + "="


def _tunnel_on(conn, cidr="10.214.0.0/29"):
    db.set_setting(conn, "tunnel_enabled", "1")
    db.set_setting(conn, "tunnel_range", cidr)


def test_admin_phones_take_addresses_from_the_top_and_devices_from_the_bottom(conn):
    import tunnel
    _tunnel_on(conn)
    device = conn.execute("INSERT INTO devices (mac_address, created_at) VALUES ('aa:bb:cc:dd:ee:01', 'now')").lastrowid
    assert tunnel.create_admin_peer(conn, "Sam's phone", KEY_A)[1] == "10.214.0.6"
    assert tunnel.create_peer(conn, device, KEY_B) == "10.214.0.2"
    assert tunnel.create_admin_peer(conn, "Jordan's phone", KEY_C)[1] == "10.214.0.5"


def test_a_device_never_gets_an_admin_phones_address(conn):
    import tunnel
    _tunnel_on(conn, "10.214.0.0/29")  # the smallest range: peer addresses .2 to .6
    for letter in "ABCDE":
        tunnel.create_admin_peer(conn, f"Phone {letter}", letter * 43 + "=")
    device = conn.execute("INSERT INTO devices (mac_address, created_at) VALUES ('aa:bb:cc:dd:ee:01', 'now')").lastrowid
    with pytest.raises(tunnel.TunnelError) as refused:
        tunnel.create_peer(conn, device, "F" * 43 + "=")
    assert refused.value.code == "range_full"


def test_a_key_is_never_shared_between_a_device_and_an_admin_phone(conn):
    import tunnel
    _tunnel_on(conn)
    device = conn.execute("INSERT INTO devices (mac_address, created_at) VALUES ('aa:bb:cc:dd:ee:01', 'now')").lastrowid
    tunnel.create_peer(conn, device, KEY_A)
    with pytest.raises(tunnel.TunnelError) as refused:
        tunnel.create_admin_peer(conn, "Sam's phone", KEY_A)
    assert refused.value.code == "key_in_use"
    peer_id, _ = tunnel.create_admin_peer(conn, "Sam's phone", KEY_B)
    with pytest.raises(tunnel.TunnelError):
        tunnel.replace_key(conn, device, KEY_B)
    with pytest.raises(tunnel.TunnelError):
        tunnel.replace_admin_key(conn, peer_id, KEY_A)


def test_a_new_key_for_an_admin_phone_ends_its_sessions(conn):
    import admin_sessions
    import tunnel
    _tunnel_on(conn)
    peer_id, address = tunnel.create_admin_peer(conn, "Sam's phone", KEY_A)
    admin_sessions.create(conn, client_ip=address, user_agent="", admin_peer_id=peer_id)
    admin_sessions.create(conn, client_ip=LAN, user_agent="")
    assert tunnel.replace_admin_key(conn, peer_id, KEY_B) == address
    assert [row[0] for row in conn.execute("SELECT admin_peer_id FROM admin_sessions")] == [None]


def test_admin_phones_need_away_from_home_on(conn):
    import tunnel
    with pytest.raises(tunnel.TunnelError) as refused:
        tunnel.create_admin_peer(conn, "Sam's phone", KEY_A)
    assert refused.value.code == "off"
