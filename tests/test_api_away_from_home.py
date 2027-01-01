"""Protection away from home, slice 5 (internal #214, the internal design notes):
the API behind Integrations > Away from home and the device page's card."""
from __future__ import annotations

import json
import base64
import urllib.parse
from xml.etree import ElementTree

import pytest

import db
import ntfy_sender
import stored_secrets
import tunnel
from api_factories import make_device
from ddns import DdnsStatus
from home_address_status import HomeAddressStatus
from ntfy_sender import NtfyError
from tunnel_key import BoxKey

# A browser shows an SVG <img> only with the SVG namespace on its root.
SVG_ROOT = "{http://www.w3.org/2000/svg}svg"


def _svg_root(data_uri: str) -> ElementTree.Element:
    header, data = data_uri.split(",", 1)
    assert header.startswith("data:image/svg+xml")
    raw = base64.b64decode(data) if header.endswith(";base64") else urllib.parse.unquote(data).encode()
    return ElementTree.fromstring(raw)


SETUP = {
    "enabled": True, "endpoint": "home.example.net", "range": "10.214.0.0/24", "not_seen_minutes": 15,
    "asleep_minutes": 90,
}


def _conn_do(work):
    conn = db.get_conn()
    try:
        return work(conn)
    finally:
        conn.close()


def _setting(key):
    return _conn_do(lambda conn: db.get_setting(conn, key))


def _secret(key):
    return _conn_do(lambda conn: stored_secrets.get_secret(conn, key))


def _peer(device_id):
    row = _conn_do(lambda conn: conn.execute("SELECT * FROM tunnel_peers WHERE device_id = ?", (device_id,)).fetchone())
    return dict(row) if row else None


def _set_up(signed_in):
    resp = signed_in.put("/api/v1/away-from-home/setup", json=SETUP)
    assert resp.status_code == 200, resp.get_json()


def _config_value(config, name):
    return next(line.split(" = ", 1)[1] for line in config.splitlines() if line.startswith(f"{name} = "))


# ---- setup ----

def test_the_setup_is_saved_and_read_back(signed_in):
    _set_up(signed_in)

    setup = signed_in.get("/api/v1/away-from-home").get_json()["setup"]

    assert setup == {**SETUP, "endpoint": "home.example.net:51820", "default_port": 51820,
                     "key_unreadable": False}
    assert _setting(tunnel.ENABLED_SETTING) == "1"


def test_a_setup_without_the_asleep_time_keeps_it(signed_in):
    _set_up(signed_in)
    without = {key: value for key, value in SETUP.items() if key != "asleep_minutes"}

    signed_in.put("/api/v1/away-from-home/setup", json=without)

    assert signed_in.get("/api/v1/away-from-home").get_json()["setup"]["asleep_minutes"] == 90


# ---- whether the box keeps the home address right ----

_NUMBER = "203.0.113.7"
_CHECKED = "2026-12-12T12:00:00Z"


def _upkeep(signed_in):
    return signed_in.get("/api/v1/away-from-home").get_json()["ddns"]["upkeep"]


def _save_endpoint(signed_in, endpoint, enabled=True):
    resp = signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "endpoint": endpoint, "enabled": enabled})
    assert resp.status_code == 200, resp.get_json()


def _checked(own):
    _conn_do(lambda conn: HomeAddressStatus(own=own, checked_at=_CHECKED).save(conn))


def test_an_address_is_kept_only_once_it_was_seen_to_be_the_homes(signed_in):
    assert _upkeep(signed_in) is None, "no address yet"
    _save_endpoint(signed_in, _NUMBER)
    assert _upkeep(signed_in) == "waiting"

    _checked(own="")
    assert _upkeep(signed_in) == "not_kept"

    _checked(own=_NUMBER)
    assert _upkeep(signed_in) == "kept"


def test_a_new_address_has_not_been_checked(signed_in):
    _save_endpoint(signed_in, _NUMBER)
    _checked(own=_NUMBER)

    _save_endpoint(signed_in, _NUMBER)
    assert _upkeep(signed_in) == "kept", "the same address again"

    _save_endpoint(signed_in, "203.0.113.99")
    assert _upkeep(signed_in) == "waiting"


@pytest.mark.parametrize("endpoint", [_NUMBER, "home.example.net"])
def test_nothing_keeps_the_address_while_protection_is_off(signed_in, endpoint):
    signed_in.put("/api/v1/away-from-home/ddns", json={"token": "example-desec-token-0001"})
    _checked(own=_NUMBER)

    _save_endpoint(signed_in, endpoint, enabled=False)

    assert _upkeep(signed_in) == "not_kept"


def test_a_name_is_kept_with_a_token_that_works(signed_in):
    _set_up(signed_in)
    assert _upkeep(signed_in) == "not_kept", "no token"

    signed_in.put("/api/v1/away-from-home/ddns", json={"token": "example-desec-token-0001"})
    assert _upkeep(signed_in) == "waiting"

    checked = DdnsStatus().updated("home.example.net", _NUMBER, _CHECKED)
    _conn_do(checked.save)
    assert _upkeep(signed_in) == "kept"

    _conn_do(checked.checked("home.example.net", _CHECKED, "deSEC refused the token").save)
    assert _upkeep(signed_in) == "failed"


def test_the_name_is_known_while_protection_is_off(signed_in):
    _save_endpoint(signed_in, "home.example.net", enabled=False)

    assert signed_in.get("/api/v1/away-from-home").get_json()["ddns"]["name"] == "home.example.net"


def test_the_asleep_time_is_bounded(signed_in):
    resp = signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "asleep_minutes": tunnel.MIN_ASLEEP_MINUTES - 1})

    assert resp.status_code == 400 and resp.get_json()["error"]["field"] == "asleep_minutes"


def test_a_bad_address_or_range_saves_nothing(signed_in):
    resp = signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "endpoint": "not a host"})
    assert resp.status_code == 400 and resp.get_json()["error"]["field"] == "endpoint"

    resp = signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "range": "172.17.0.0/24"})
    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "away.overlaps_docker"

    assert _setting(tunnel.ENABLED_SETTING) is None


def _protect_a_device(signed_in):
    signed_in.post(f"/api/v1/devices/{make_device()}/away")


def _add_an_admin_phone(signed_in):
    _conn_do(lambda conn: tunnel.create_admin_peer(conn, "Sam's phone", "A" * 43 + "="))


# Each phone's configuration holds its address in the range and the
# endpoint: a protected device's, and an admin phone's (internal #247), which
# tunnel-manager would leave out once its address is outside the range.
PHONES = pytest.mark.parametrize("add_phone", [_protect_a_device, _add_an_admin_phone],
                                 ids=["protected device", "admin phone"])


@PHONES
def test_the_range_cant_change_while_a_phone_has_a_tunnel(signed_in, add_phone):
    _set_up(signed_in)
    add_phone(signed_in)

    resp = signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "range": "10.215.0.0/24"})

    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "away.range_in_use"
    assert _setting(tunnel.RANGE_SETTING) == "10.214.0.0/24"


@pytest.mark.parametrize("port", ["\u00b2", "0", "65536", "9" * 5000],
                         ids=["a-digit-int-refuses", "zero", "past-the-largest", "very-long"])
def test_an_endpoints_port_is_1_to_65535(signed_in, port):
    resp = signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "endpoint": f"home.example.net:{port}"})

    assert resp.status_code == 400, resp.get_json()


@PHONES
def test_the_endpoint_cant_be_cleared_while_a_phone_has_a_tunnel(signed_in, add_phone):
    _set_up(signed_in)
    add_phone(signed_in)

    resp = signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "endpoint": ""})

    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "away.endpoint_in_use"
    assert _setting(tunnel.ENDPOINT_SETTING) == "home.example.net:51820"


@PHONES
def test_a_new_endpoint_with_phones_set_up_asks_for_new_qr_codes(signed_in, add_phone):
    _set_up(signed_in)
    add_phone(signed_in)

    resp = signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "endpoint": "home.example.net:51999"})
    assert resp.status_code == 200 and resp.get_json()["notice"]["code"] == "away.setup_saved_new_qr"

    resp = signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "endpoint": "home.example.net:51999"})
    assert resp.get_json()["notice"]["code"] == "away.setup_saved"


def test_the_range_can_change_once_the_last_admin_phone_is_removed(signed_in):
    _set_up(signed_in)
    _add_an_admin_phone(signed_in)
    _conn_do(tunnel.delete_all_admin_peers)

    resp = signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "range": "10.215.0.0/24"})

    assert resp.status_code == 200, resp.get_json()
    assert _setting(tunnel.RANGE_SETTING) == "10.215.0.0/24"


def test_every_page_learns_which_protected_devices_are_not_seen(signed_in):
    _set_up(signed_in)
    devices = []
    for n in (1, 2):
        device_id = make_device(mac=f"aa:bb:cc:dd:ee:0{n}", label=f"Tablet {n}")
        assert signed_in.post(f"/api/v1/devices/{device_id}/away").status_code == 201
        devices.append(device_id)
    _conn_do(lambda conn: (conn.execute("UPDATE tunnel_peers SET status = 'not_seen' WHERE address = '10.214.0.2'"),
                           conn.commit()))

    assert signed_in.get("/api/v1/meta").get_json()["away_not_seen"] == [{"device_id": devices[0], "label": "Tablet 1"}]
    signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "enabled": False})
    assert signed_in.get("/api/v1/meta").get_json()["away_not_seen"] == []


def test_every_page_learns_which_managed_phones_stopped_checking_in(signed_in):
    device_id = make_device(label="Kid Tablet")
    _conn_do(lambda conn: (db.set_setting(conn, tunnel.ENABLED_SETTING, "1"), conn.execute(
        "INSERT INTO managed_devices (device_id, signing_key, app_version, heartbeat_at, enrolled_at, "
        "checkins_alerted_at) VALUES (?, 'key', '1', '2026-12-21T07:00:00Z', '2026-12-01T00:00:00Z', "
        "'2026-12-21T07:30:00Z')", (device_id,)), conn.commit()))

    assert signed_in.get("/api/v1/meta").get_json()["checkins_stopped"] == [
        {"device_id": device_id, "label": "Kid Tablet", "last_check_in": "2026-12-21T07:00:00Z"}
    ]

    _conn_do(lambda conn: (db.set_setting(conn, tunnel.ENABLED_SETTING, "0"), conn.commit()))
    assert signed_in.get("/api/v1/meta").get_json()["checkins_stopped"] == []


def test_a_not_seen_device_can_be_acknowledged_out_of_the_banner(signed_in):
    _set_up(signed_in)
    device_id = make_device()
    signed_in.post(f"/api/v1/devices/{device_id}/away")
    acknowledge = f"/api/v1/devices/{device_id}/away/acknowledge"

    assert signed_in.post(acknowledge).get_json()["error"]["code"] == "away.not_not_seen"
    _conn_do(lambda conn: (conn.execute("UPDATE tunnel_peers SET status = 'not_seen'"), conn.commit()))
    assert signed_in.post(acknowledge).status_code == 200

    assert signed_in.get("/api/v1/meta").get_json()["away_not_seen"] == []
    device = signed_in.get("/api/v1/away-from-home").get_json()["devices"][0]
    assert device["acknowledged_at"] is not None
    assert signed_in.post("/api/v1/devices/999/away/acknowledge").status_code == 404


@pytest.mark.parametrize("report, alerted_at, protection", [
    ({"always_on": True, "lockdown": True}, None, "on"),
    ({"always_on": True, "lockdown": False}, None, "off"),
    # Back on, though the alert that says so isn't delivered yet.
    ({"always_on": True, "lockdown": True}, "2026-12-22T18:15:00Z", "on"),
    ({"always_on": True, "lockdown": False, "bypass_since_ms": 1}, None, "bypassed"),
    (None, None, None),
], ids=["on", "off-with-no-alert", "back-with-an-open-alert", "bypassed", "never-reported"])
def test_the_list_says_what_the_phone_last_reported_not_what_was_alerted(signed_in, report, alerted_at, protection):
    _set_up(signed_in)
    device_id = make_device()
    signed_in.post(f"/api/v1/devices/{device_id}/away")
    when = "2026-12-22T18:15:00Z"

    def reported(conn):
        conn.execute("UPDATE tunnel_peers SET alerted_at = ?", (when,))
        conn.execute("INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at, heartbeat, "
                     "protection_alerted_at) VALUES (?, 'key', '1.0', ?, ?, ?)",
                     (device_id, when, json.dumps(report) if report else None, alerted_at))
        conn.commit()

    _conn_do(reported)
    device = signed_in.get("/api/v1/away-from-home").get_json()["devices"][0]
    assert (device["alerted_at"], device["protection"]) == (when, protection)
    # The phone's own page says the same.
    assert signed_in.get(f"/api/v1/devices/{device_id}").get_json()["away"]["managed"]["protection"] == protection


def test_a_phone_with_only_the_vpn_app_never_says_it_is_protected(signed_in):
    _set_up(signed_in)
    signed_in.post(f"/api/v1/devices/{make_device()}/away")

    assert signed_in.get("/api/v1/away-from-home").get_json()["devices"][0]["protection"] is None


# ---- parent alerts ----

def test_the_topic_and_token_are_stored_encrypted_and_never_sent_back(signed_in):
    resp = signed_in.put("/api/v1/away-from-home/alerts",
                         json={"server": "https://ntfy.example.net/", "topic": "household-alerts", "token": "tk_x"})
    assert resp.status_code == 200, resp.get_json()

    alerts = signed_in.get("/api/v1/away-from-home").get_json()["alerts"]

    assert alerts == {"server": "https://ntfy.example.net", "topic_set": True, "token_set": True}
    assert _setting(ntfy_sender.TOKEN_SETTING).startswith(stored_secrets.PREFIX)
    assert _secret(ntfy_sender.TOPIC_SETTING) == "household-alerts"


def test_leaving_the_topic_out_keeps_it_and_an_empty_token_clears_it(signed_in):
    signed_in.put("/api/v1/away-from-home/alerts", json={"server": "", "topic": "household-alerts", "token": "tk_x"})

    signed_in.put("/api/v1/away-from-home/alerts", json={"server": "", "token": ""})

    assert _secret(ntfy_sender.TOPIC_SETTING) == "household-alerts"
    assert _secret(ntfy_sender.TOKEN_SETTING) == ""


def test_a_bad_topic_is_refused(signed_in):
    resp = signed_in.put("/api/v1/away-from-home/alerts", json={"server": "", "topic": "has/slash"})

    assert resp.status_code == 400 and resp.get_json()["error"]["field"] == "topic"


def test_a_test_alert_reports_delivery_or_failure(signed_in, monkeypatch):
    sent = []
    monkeypatch.setattr(ntfy_sender.NtfySender, "send", lambda self, message, click="": sent.append((message, click)))

    assert signed_in.post("/api/v1/away-from-home/alerts/test").status_code == 200
    assert sent == [("OptiGate: this is a test alert.", "https://optigate.home:8787/app/integrations/away-from-home")]

    def fail(self, message, click=""):
        raise NtfyError("ntfy alert not delivered: HTTP 403")

    monkeypatch.setattr(ntfy_sender.NtfySender, "send", fail)
    resp = signed_in.post("/api/v1/away-from-home/alerts/test")
    assert resp.status_code == 502 and resp.get_json()["error"]["params"]["reason"].endswith("HTTP 403")


# ---- a device's tunnel ----

def test_turning_on_shows_a_configuration_once_and_keeps_only_the_public_key(signed_in):
    _set_up(signed_in)
    device_id = make_device()

    resp = signed_in.post(f"/api/v1/devices/{device_id}/away")

    assert resp.status_code == 201, resp.get_json()
    body = resp.get_json()
    config = body["config"]
    assert body["address"] == "10.214.0.2"
    assert _config_value(config, "Address") == "10.214.0.2/32"
    assert _config_value(config, "DNS") == "10.214.0.1"
    assert _config_value(config, "Endpoint") == "home.example.net:51820"
    assert _config_value(config, "AllowedIPs") == "0.0.0.0/0, ::/0"
    assert _svg_root(body["qr"]).tag == SVG_ROOT

    private_key = _config_value(config, "PrivateKey")
    peer = _peer(device_id)
    assert peer["public_key"] != private_key
    assert private_key not in str(peer)
    assert _conn_do(lambda conn: BoxKey(conn).public_key()) == _config_value(config, "PublicKey")


@pytest.fixture
def lost_key(signed_in, tmp_path, monkeypatch):
    """The secrets volume was swapped for another after the box made its key."""
    _set_up(signed_in)
    _conn_do(lambda conn: BoxKey(conn).ensure())
    monkeypatch.setenv("OG_SECRETS_KEY_PATH", str(tmp_path / "another-volume.key"))
    stored_secrets.ensure_key()


def test_a_box_key_that_cant_be_opened_sets_up_no_phone_and_the_page_says_so(signed_in, lost_key):
    device_id = make_device()

    refused = signed_in.post(f"/api/v1/devices/{device_id}/away")

    assert (refused.status_code, refused.get_json()["error"]["code"]) == (503, "away.key_unreadable")
    assert _peer(device_id) is None
    assert signed_in.get("/api/v1/away-from-home").get_json()["setup"]["key_unreadable"] is True


def test_a_parent_makes_a_new_box_key_when_the_old_one_cant_be_opened(signed_in, lost_key):
    made = signed_in.post("/api/v1/away-from-home/box-key")

    assert made.get_json()["notice"]["code"] == "away.key_made"
    assert signed_in.get("/api/v1/away-from-home").get_json()["setup"]["key_unreadable"] is False
    assert signed_in.post(f"/api/v1/devices/{make_device()}/away").status_code < 300


def test_a_box_key_that_works_is_never_replaced(signed_in):
    _set_up(signed_in)
    key = _conn_do(lambda conn: BoxKey(conn).ensure())

    refused = signed_in.post("/api/v1/away-from-home/box-key")

    assert (refused.status_code, refused.get_json()["error"]["code"]) == (409, "away.key_works")
    assert _conn_do(lambda conn: BoxKey(conn).private_key()) == key


def test_turning_on_needs_the_feature_and_the_public_address(signed_in):
    device_id = make_device()

    resp = signed_in.post(f"/api/v1/devices/{device_id}/away")
    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "away.off"

    signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "endpoint": ""})
    resp = signed_in.post(f"/api/v1/devices/{device_id}/away")
    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "away.no_endpoint"
    assert _peer(device_id) is None


def test_an_ignored_device_cant_be_protected(signed_in):
    _set_up(signed_in)

    resp = signed_in.post(f"/api/v1/devices/{make_device(ignored=1)}/away")

    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "away.bypass"


def test_a_new_qr_code_replaces_the_key_and_starts_the_heartbeat_again(signed_in):
    _set_up(signed_in)
    device_id = make_device()
    first = signed_in.post(f"/api/v1/devices/{device_id}/away").get_json()
    _conn_do(lambda conn: conn.execute(
        "UPDATE tunnel_peers SET status = 'connected', last_handshake_at = ?, last_endpoint = '198.51.100.7'",
        (db.now_iso(),)))
    old_key = _peer(device_id)["public_key"]

    second = signed_in.post(f"/api/v1/devices/{device_id}/away/new-qr").get_json()

    peer = _peer(device_id)
    assert second["address"] == first["address"]
    assert peer["public_key"] != old_key
    assert (peer["status"], peer["last_handshake_at"], peer["last_endpoint"]) == ("pending", None, None)


def test_turning_off_deletes_the_peer(signed_in):
    _set_up(signed_in)
    device_id = make_device()
    signed_in.post(f"/api/v1/devices/{device_id}/away")

    assert signed_in.delete(f"/api/v1/devices/{device_id}/away").status_code == 200
    assert _peer(device_id) is None
    assert signed_in.delete(f"/api/v1/devices/{device_id}/away").status_code == 404


def test_an_unknown_device_is_404(signed_in):
    _set_up(signed_in)

    assert signed_in.post("/api/v1/devices/999/away").status_code == 404


# ---- status ----

def test_the_list_and_the_device_page_show_status_and_whether_it_is_home(signed_in):
    _set_up(signed_in)
    _conn_do(lambda conn: db.set_setting(conn, "local_network", "192.168.1.0/24"))
    home = make_device(mac="aa:bb:cc:dd:ee:01", label="Alex's phone")
    away = make_device(mac="aa:bb:cc:dd:ee:02", label="Sam's tablet")
    for device_id, endpoint in ((home, "192.168.1.200"), (away, "198.51.100.7")):
        signed_in.post(f"/api/v1/devices/{device_id}/away")
        _conn_do(lambda conn, d=device_id, e=endpoint: conn.execute(
            "UPDATE tunnel_peers SET status = 'connected', last_endpoint = ? WHERE device_id = ?", (e, d)))

    rows = signed_in.get("/api/v1/away-from-home").get_json()["devices"]
    detail = signed_in.get(f"/api/v1/devices/{away}").get_json()["away"]

    assert [(r["label"], r["status"], r["at_home"]) for r in rows] == [
        ("Alex's phone", "connected", True), ("Sam's tablet", "connected", False)]
    assert [(r["alerted_at"], r["protection"]) for r in rows] == [(None, None), (None, None)]
    assert detail["enabled"] is True and detail["peer"]["at_home"] is False
    assert signed_in.get(f"/api/v1/devices/{make_device(mac='aa:bb:cc:dd:ee:03')}").get_json()["away"]["peer"] is None
