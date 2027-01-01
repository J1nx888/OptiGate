"""Protection away from home, slice 1 (internal #214, the internal design notes):
tunnel_peers, the tunnel range, and the readers that resolve a tunnel
address -- device_identity.resolve_device(), the proxy helpers' LAN check,
dns_rules.EligibleDevices -- plus backups.

While `tunnel_enabled` is off, nothing here may change any reader."""
from __future__ import annotations

import base64

import pytest

import backup
import db
import dns_rules
import identity
import matching
import sni_helper
import tunnel
from device_identity import resolve_device
from helper_decisions import decided
from services.result import ServiceError
from services.settings_cards import NetworkCard

LAN = "192.168.1.0/24"
LAN_IP = "192.168.1.21"


def _key(n: int) -> str:
    return base64.b64encode(bytes([n]) * 32).decode()


def _device(conn, mac="aa:bb:cc:dd:ee:01", **columns):
    names = ["mac_address", "created_at", *columns]
    values = [mac, db.now_iso(), *columns.values()]
    return conn.execute(
        f"INSERT INTO devices ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})", values
    ).lastrowid


def _on(conn, tunnel_range=None):
    db.set_setting(conn, "local_network", LAN)
    db.set_setting(conn, tunnel.ENABLED_SETTING, "1")
    if tunnel_range:
        db.set_setting(conn, tunnel.RANGE_SETTING, tunnel_range)


def _peer(conn, mac="aa:bb:cc:dd:ee:01", key=1, **columns):
    device_id = _device(conn, mac, **columns)
    return device_id, tunnel.create_peer(conn, device_id, _key(key))


# ---- the range ----

def test_the_default_range_is_used_while_the_setting_is_absent(conn):
    _on(conn)
    assert str(tunnel.configured_range(conn)) == tunnel.DEFAULT_RANGE


def test_nothing_is_in_range_while_the_feature_is_off(conn):
    db.set_setting(conn, tunnel.RANGE_SETTING, "10.214.0.0/24")
    assert tunnel.configured_range(conn) is None
    assert not tunnel.in_range(conn, "10.214.0.2")


def test_a_damaged_range_setting_counts_as_off(conn):
    _on(conn, "nonsense")
    assert tunnel.configured_range(conn) is None
    assert not tunnel.in_range(conn, "10.214.0.2")


@pytest.mark.parametrize("raw, code", [
    ("10.214.0.1/24", "bad_range"),        # host bits set
    ("not a network", "bad_range"),
    ("fd00::/64", "ipv6"),
    ("10.0.0.0/8", "bad_size"),
    ("10.214.0.0/30", "bad_size"),
    ("8.8.8.0/24", "not_private"),
    ("172.20.0.0/24", "overlaps_docker"),
    ("192.168.1.128/25", "overlaps_lan"),
    ("192.168.0.0/16", "overlaps_lan"),
])
def test_parse_range_refuses(raw, code):
    with pytest.raises(tunnel.TunnelError) as caught:
        tunnel.parse_range(raw, f"10.9.9.0/24 {LAN}")
    assert caught.value.code == code


def test_parse_range_accepts_a_disjoint_private_network():
    assert tunnel.parse_range(" 10.214.0.0/24 ", LAN) == "10.214.0.0/24"


def test_the_network_settings_refuse_a_lan_that_overlaps_the_range(conn):
    _on(conn)
    with pytest.raises(ServiceError) as caught:
        NetworkCard(conn).update(local_network=f"{LAN} 10.214.0.0/16", sweep_enabled=True,
                                 interval_minutes=60, arp_stall_detector=True, snat=False)
    assert caught.value.code == "settings.network.overlaps_tunnel"
    assert db.get_setting(conn, "local_network") == LAN


def test_the_network_settings_ignore_the_range_while_the_feature_is_off(conn):
    NetworkCard(conn).update(local_network="10.214.0.0/16", sweep_enabled=True,
                             interval_minutes=60, arp_stall_detector=True, snat=False)
    assert db.get_setting(conn, "local_network") == "10.214.0.0/16"


# ---- peers ----

def test_create_peer_skips_the_box_address_and_takes_the_next_free_one(conn):
    _on(conn)
    _, first = _peer(conn, "aa:bb:cc:dd:ee:01", 1)
    _, second = _peer(conn, "aa:bb:cc:dd:ee:02", 2)
    assert (first, second) == ("10.214.0.2", "10.214.0.3")
    row = conn.execute("SELECT * FROM tunnel_peers WHERE address = ?", (first,)).fetchone()
    assert row["public_key"] == _key(1) and row["status"] == "pending"


def test_create_peer_reuses_a_freed_address(conn):
    _on(conn)
    device_id, address = _peer(conn, "aa:bb:cc:dd:ee:01", 1)
    _peer(conn, "aa:bb:cc:dd:ee:02", 2)
    conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
    assert _peer(conn, "aa:bb:cc:dd:ee:03", 3)[1] == address


def test_create_peer_refuses_when_the_range_is_full(conn):
    _on(conn, "10.214.0.0/29")  # hosts .1-.6; .1 is the box
    for n in range(5):
        _peer(conn, f"aa:bb:cc:dd:ee:{n:02x}", n + 1)
    with pytest.raises(tunnel.TunnelError) as caught:
        _peer(conn, "aa:bb:cc:dd:ee:ff", 9)
    assert caught.value.code == "range_full"


@pytest.mark.parametrize("make, code", [
    (lambda conn: _device(conn, ignored=1), "bypass"),
    (lambda conn: _device(conn, group_id=conn.execute(
        "INSERT INTO groups (name, ignored, created_at) VALUES ('TVs', 1, ?)", (db.now_iso(),)).lastrowid), "bypass"),
    (lambda conn: 999, "no_device"),
])
def test_create_peer_refuses_an_ignored_or_missing_device(conn, make, code):
    _on(conn)
    with pytest.raises(tunnel.TunnelError) as caught:
        tunnel.create_peer(conn, make(conn), _key(1))
    assert caught.value.code == code
    assert conn.execute("SELECT COUNT(*) FROM tunnel_peers").fetchone()[0] == 0


def test_create_peer_refuses_a_second_peer_a_reused_key_or_a_bad_key(conn):
    _on(conn)
    device_id, _ = _peer(conn, "aa:bb:cc:dd:ee:01", 1)
    other = _device(conn, "aa:bb:cc:dd:ee:02")
    for target, key, code in ((device_id, _key(2), "exists"), (other, _key(1), "key_in_use"),
                              (other, "abc", "bad_key"), (other, _key(1)[:-1] + "!", "bad_key")):
        with pytest.raises(tunnel.TunnelError) as caught:
            tunnel.create_peer(conn, target, key)
        assert caught.value.code == code


def test_create_peer_refuses_while_the_feature_is_off(conn):
    with pytest.raises(tunnel.TunnelError) as caught:
        tunnel.create_peer(conn, _device(conn), _key(1))
    assert caught.value.code == "off"


def test_deleting_the_device_deletes_its_peer(conn):
    _on(conn)
    device_id, _ = _peer(conn)
    conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
    assert conn.execute("SELECT COUNT(*) FROM tunnel_peers").fetchone()[0] == 0


# ---- identity ----

def test_a_tunnel_address_resolves_to_its_peers_device(conn):
    _on(conn)
    device_id, address = _peer(conn)
    assert resolve_device(conn, address)["id"] == device_id


def test_a_device_has_its_peers_address_only_while_the_feature_is_on(conn):
    _on(conn)
    device_id, address = _peer(conn)
    other = _device(conn, "aa:bb:cc:dd:ee:02")
    assert tunnel.address_for_device(conn, device_id) == address
    assert tunnel.address_for_device(conn, other) is None

    db.set_setting(conn, tunnel.ENABLED_SETTING, "0")
    assert tunnel.address_for_device(conn, device_id) is None


def test_a_tunnel_address_with_no_peer_resolves_to_nothing(conn):
    _on(conn)
    _peer(conn)
    assert resolve_device(conn, "10.214.0.77") is None


def test_a_stray_binding_never_lends_its_device_to_a_tunnel_address(conn):
    """Even a binding that got in (written before the feature was on, with
    the LAN check off) doesn't resolve once the range is the peers'."""
    db.set_setting(conn, "local_network", "")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:09", "10.214.0.2", source="rtnetlink")
    assert resolve_device(conn, "10.214.0.2") is not None
    _on(conn)
    db.set_setting(conn, "local_network", "")
    assert resolve_device(conn, "10.214.0.2") is None


def test_lan_addresses_resolve_as_before_with_the_feature_on(conn):
    _on(conn)
    identity.record_binding(conn, "aa:bb:cc:dd:ee:09", LAN_IP, source="rtnetlink")
    assert resolve_device(conn, LAN_IP)["mac_address"] == "aa:bb:cc:dd:ee:09"


def test_discovery_never_records_a_tunnel_address_even_with_the_lan_check_off(conn):
    _on(conn)
    db.set_setting(conn, "local_network", "")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:09", "10.214.0.2", source="rtnetlink")
    assert conn.execute("SELECT COUNT(*) FROM device_bindings").fetchone()[0] == 0


def test_the_lan_check_accepts_the_range_only_when_asked_and_on(conn):
    db.set_setting(conn, "local_network", LAN)
    assert not matching.ip_in_configured_lan(conn, "10.214.0.2", tunnel=True)
    _on(conn)
    assert matching.ip_in_configured_lan(conn, "10.214.0.2", tunnel=True)
    assert not matching.ip_in_configured_lan(conn, "10.214.0.2")
    assert not matching.ip_in_configured_lan(conn, "10.215.0.2", tunnel=True)
    assert matching.ip_in_configured_lan(conn, LAN_IP, tunnel=True)


def test_the_sni_helper_treats_a_peer_as_its_device(conn):
    _on(conn)
    _, address = _peer(conn)
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) VALUES ('example\\.com', 'splice', 'generic', 1, ?)",
        (db.now_iso(),),
    )
    assert decided(sni_helper.handle_splice, conn, address, "example.com") is True
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["reason"] == "global_domain" and row["ip_address"] == address


def test_the_sni_helper_refuses_a_tunnel_address_while_the_feature_is_off(conn):
    _on(conn)
    _, address = _peer(conn)
    db.set_setting(conn, tunnel.ENABLED_SETTING, "0")
    assert decided(sni_helper.handle_splice, conn, address, "example.com") is False
    assert conn.execute("SELECT reason FROM access_log").fetchone()["reason"] == "outside_lan"


# ---- DNS rules ----

def test_eligible_devices_list_a_peer_by_the_same_rules_as_its_binding(conn):
    _on(conn)
    device_id, address = _peer(conn)
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", LAN_IP, source="rtnetlink")
    devices = dns_rules.EligibleDevices.load(conn)
    assert devices.ips() == ["10.214.0.2", LAN_IP]
    assert {row["id"] for row in devices} == {device_id}


def test_eligible_devices_leave_peers_out_while_the_feature_is_off(conn):
    _on(conn)
    _peer(conn)
    db.set_setting(conn, tunnel.ENABLED_SETTING, "0")
    assert dns_rules.EligibleDevices.load(conn).ips() == []


def test_eligible_devices_drop_a_binding_inside_the_range(conn):
    db.set_setting(conn, "local_network", "")
    identity.record_binding(conn, "aa:bb:cc:dd:ee:09", "10.214.0.9", source="rtnetlink")
    _on(conn)
    assert dns_rules.EligibleDevices.load(conn).ips() == []


def test_eligible_devices_leave_out_a_peer_whose_device_became_ignored(conn):
    _on(conn)
    device_id, _ = _peer(conn)
    conn.execute("UPDATE devices SET ignored = 1 WHERE id = ?", (device_id,))
    assert dns_rules.EligibleDevices.load(conn).ips() == []


# ---- backups (format 13) ----

def test_backups_carry_peers_without_the_heartbeat(conn):
    _on(conn)
    device_id, address = _peer(conn)
    conn.execute("UPDATE tunnel_peers SET last_handshake_at = 'x', rx_bytes = 5, rx_changed_at = 'x', "
                 "status = 'connected', status_changed_at = 'x'")
    data = backup.export_config(conn)
    assert data["tunnel_peers"] == [{
        "id": 1, "device_id": device_id, "address": address, "public_key": _key(1),
        "created_at": data["tunnel_peers"][0]["created_at"],
    }]
    assert data["settings"][tunnel.ENABLED_SETTING] == "1"

    conn.execute("DELETE FROM devices")
    backup.restore_config(conn, data)

    row = conn.execute("SELECT * FROM tunnel_peers").fetchone()
    assert (row["device_id"], row["address"], row["public_key"]) == (device_id, address, _key(1))
    assert (row["status"], row["rx_bytes"], row["last_handshake_at"]) == ("pending", 0, None)


def test_an_older_backup_keeps_this_boxs_peers_by_mac(conn):
    _on(conn)
    _, address = _peer(conn, "aa:bb:cc:dd:ee:01", 1)
    data = backup.export_config(conn)
    data["format_version"] = 12
    del data["tunnel_peers"]
    data["devices"][0]["id"] = 41  # the backup's id for the same device differs

    backup.restore_config(conn, data)

    row = conn.execute("SELECT * FROM tunnel_peers").fetchone()
    assert (row["device_id"], row["address"], row["public_key"]) == (41, address, _key(1))


def test_an_older_backup_drops_a_peer_whose_device_it_doesnt_have(conn):
    _on(conn)
    data = backup.export_config(conn)
    data["format_version"] = 12
    del data["tunnel_peers"]
    _peer(conn)

    backup.restore_config(conn, data)

    assert conn.execute("SELECT COUNT(*) FROM tunnel_peers").fetchone()[0] == 0


@pytest.mark.parametrize("raw", ["10.0.0.0/8", "198.18.0.0/16", "10.214.0.0/30"], ids=["too-big", "benchmark", "too-small"])
def test_a_stored_range_tunnel_manager_refuses_counts_as_off(conn, raw):
    """internal #463: a restored range was read as on here while tunnel-manager
    read the feature as off; 10.0.0.0/8 made every LAN address a tunnel one."""
    _on(conn, raw)
    assert tunnel.configured_range(conn) is None
    assert not tunnel.in_range(conn, "10.0.0.5")


def test_parse_range_refuses_a_range_only_python_calls_private():
    with pytest.raises(tunnel.TunnelError) as caught:
        tunnel.parse_range("198.18.0.0/24", LAN)
    assert caught.value.code == "not_private"
