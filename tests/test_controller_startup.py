"""controller/controller_startup.py and controller_arguments.py: what main() hands the control loop for
a set of flags, with and without a database."""
from __future__ import annotations

import pytest

import db
import offlan_purge
import stored_secrets
from controller_arguments import ControllerArguments, LoopbackApiUrl
from controller_startup import ControllerStartup, placeholder_desired_state

GATEWAY_FLAGS = ("--gateway-ip=192.0.2.1", "--gateway-mac=aa:bb:cc:dd:ee:01")

# Every loop main() turns on by default with a database.
DB_LOOPS = {
    "discovery_interval": 30.0,
    "enable_rtnetlink": True,
    "sni_router_interval": 30.0,
    "technitium_interval": 60.0,
    "dns_policy_interval": 10.0,
    "filter_list_interval": 86400.0,
    "active_scan_interval": 60.0,
    "category_fetch_interval": 86400.0,
    "enable_network_sweep": True,
    "enable_yt_sync": True,
    "enable_integration_tasks": True,
    "mdns_lookup_interval": 120.0,
    "arp_stall_check_interval": 10.0,
}
SWITCHES = {
    "discovery_interval": "--no-discovery",
    "enable_rtnetlink": "--no-rtnetlink",
    "sni_router_interval": "--no-sni-router-sync",
    "technitium_interval": "--no-technitium-sync",
    "dns_policy_interval": "--no-dns-policy-sync",
    "filter_list_interval": "--no-filter-list-fetch",
    "active_scan_interval": "--no-active-scan",
    "category_fetch_interval": "--no-category-fetch",
    "enable_network_sweep": "--no-network-sweep",
    "enable_yt_sync": "--no-youtube-sync",
    "enable_integration_tasks": "--no-integration-tasks",
    "mdns_lookup_interval": "--no-mdns-lookup",
    "arp_stall_check_interval": "--no-arp-stall-detector",
}


def _plan(*flags: str):
    return ControllerStartup(ControllerArguments("test").parse(list(flags))).plan()


def _db_plan(*flags: str):
    plan = _plan(f"--db-path={db.DB_PATH}", *GATEWAY_FLAGS, *flags)
    plan.conn.close()
    return plan


def test_without_a_database_nothing_runs_but_the_reconcile_loop():
    plan = _plan("--socket=/run/test.sock", "--heartbeat-interval=1.5", "--poll-interval=4")
    options = plan.options
    assert plan.conn is None and plan.desired_state_provider is placeholder_desired_state
    assert (options.socket_path, options.heartbeat_interval, options.poll_interval) == ("/run/test.sock", 1.5, 4.0)
    assert all(not getattr(options, name) for name in DB_LOOPS)
    assert options.gateway is None and options.technitium_client is None
    with pytest.raises(NotImplementedError):
        plan.desired_state_provider()


def test_with_a_database_every_loop_is_on(conn):
    options = _db_plan().options
    assert {name: getattr(options, name) for name in DB_LOOPS} == DB_LOOPS
    assert (options.gateway.ip, options.gateway.mac) == ("192.0.2.1", "aa:bb:cc:dd:ee:01")


@pytest.mark.parametrize("name", list(SWITCHES))
def test_each_switch_turns_only_its_loop_off(conn, name):
    options = _db_plan(SWITCHES[name]).options
    assert not getattr(options, name)
    assert all(getattr(options, other) == value for other, value in DB_LOOPS.items() if other != name)


def test_the_flags_reach_the_options(conn):
    options = _db_plan(
        "--lan-iface=eth1", "--full-duplex", "--active-scan-stale-after=120", "--active-scan-limit=9",
        "--mdns-lookup-limit=3", "--arp-stall-threshold-seconds=45", "--dashboard-url=http://192.0.2.50:8787",
        "--worker-ready-timeout=12", "--discovery-interval=31",
    ).options
    assert options.lan_iface == "eth1" and options.full_duplex is True
    assert (options.active_scan_stale_after, options.active_scan_limit, options.mdns_lookup_limit) == (120.0, 9, 3)
    assert options.arp_stall_threshold_seconds == 45.0
    assert options.block_page_ip == "192.0.2.50" and options.dashboard_url == "http://192.0.2.50:8787"
    assert options.worker_ready_timeout == 12.0
    assert options.discovery_interval == 31.0 and options.gateway_ip == "192.0.2.1"


def test_an_empty_lan_iface_is_no_filter():
    assert _plan("--lan-iface=").options.lan_iface is None


@pytest.mark.parametrize("flags, full_duplex", [((), False), (("--full-duplex",), True)])
def test_the_desired_state_comes_from_the_database(conn, flags, full_duplex):
    plan = _plan(f"--db-path={db.DB_PATH}", *GATEWAY_FLAGS, *flags)
    try:
        desired = plan.desired_state_provider()
    finally:
        plan.conn.close()
    assert desired.gateway.ip == "192.0.2.1" and desired.targets == ()
    assert desired.full_duplex is full_duplex


def test_the_database_is_cleaned_and_secrets_encrypted_at_start(conn, monkeypatch):
    calls = []
    monkeypatch.setattr(offlan_purge.OffLanJunkPurge, "run", lambda self: calls.append("purge") or 0)
    monkeypatch.setattr(stored_secrets, "encrypt_stored", lambda c: calls.append("encrypt") or [])
    _db_plan()
    assert calls == ["purge", "encrypt"]


def test_the_tunnel_key_file_runs_only_with_its_folder_mounted(conn, tmp_path):
    mounted = tmp_path / "tunnel"
    mounted.mkdir()
    assert _db_plan(f"--tunnel-key-path={mounted / 'key'}").options.tunnel_key_path == str(mounted / "key")
    assert _db_plan(f"--tunnel-key-path={tmp_path / 'absent' / 'key'}").options.tunnel_key_path is None
    assert _db_plan("--tunnel-key-path=").options.tunnel_key_path is None


@pytest.mark.parametrize("url", [
    "https://127.0.0.1:5380", "http://192.0.2.10:5380", "http://127.0.0.1", "http://127.0.0.1:5380/api",
    "http://127.0.0.1:notaport",
])
def test_the_technitium_api_must_be_plain_loopback(url):
    with pytest.raises(ValueError):
        LoopbackApiUrl(url)


def test_the_technitium_api_port_is_read_from_its_url():
    assert LoopbackApiUrl("http://127.0.0.1:5381/").port == 5381
    assert _plan("--technitium-url=http://127.0.0.1:5381").options.technitium_api_port == 5381


def test_a_database_needs_the_gateway(conn):
    with pytest.raises(SystemExit) as excinfo:
        ControllerArguments("test").parse([f"--db-path={db.DB_PATH}", "--gateway-ip=192.0.2.1"])
    assert excinfo.value.code == 2
