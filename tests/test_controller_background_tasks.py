"""controller/background_tasks.py: which loops start for which options, in what order, with what
arguments, and stopping them together."""
from __future__ import annotations

import logging
import types

import pytest

import active_scan
import arp_stall_detector
import background_tasks
import category_fetch
import ddns_sync
import discovery
import dns_policy
import filter_lists_sync
import gateway_keepalive
import home_address
import integration_folders
import mdns_lookup
import move_verifier
import network_sweep
import router_watch
import newcomers
import rtnetlink_listener
import sni_router_sync
import system_events
import technitium_sync
import technitium_versions
import tunnel_key_file
import tunnel_policy
import tunnel_status
import yt_sync
from background_tasks import BackgroundTasks, ControllerTasks, LoopEvents
from controller_options import ControllerOptions
from ipc_client import Target
from newcomers import Newcomers
from worker_link import ArpSendHealth
from yt_live import LiveCheck

GATEWAY = Target(ip="192.0.2.1", mac="aa:bb:cc:dd:ee:01")
CLIENT = object()

LOOPS = {
    "discovery": (discovery, "run_loop"),
    "rtnetlink_listener": (rtnetlink_listener, "run_loop"),
    "sni_router_sync": (sni_router_sync, "run_loop"),
    "technitium_sync": (technitium_sync, "run_loop"),
    "dns_policy": (dns_policy, "run_loop"),
    "filter_list_fetch": (filter_lists_sync, "run_loop"),
    "dns_version": (technitium_versions, "run_loop"),
    "tunnel_key": (tunnel_key_file.BoxKeyFile, "run_loop"),
    "tunnel_policy": (tunnel_policy.TunnelPolicy, "run_loop"),
    "tunnel_status": (tunnel_status.TunnelStatus, "run_loop"),
    "ddns": (ddns_sync.DynamicDns, "run_loop"),
    "home_address": (home_address.HomeAddress, "run_loop"),
    "newcomers": (newcomers.Newcomers, "run_loop"),
    "move_verifier": (move_verifier, "run_loop"),
    "active_scan": (active_scan, "run_loop"),
    "category_fetch": (category_fetch, "run_loop"),
    "network_sweep": (network_sweep, "run_loop"),
    "yt_sync": (yt_sync, "run_loop"),
    "yt_live": (LiveCheck, "run_loop"),
    "gateway_keepalive": (gateway_keepalive, "run_loop"),
    "router_change": (router_watch.RouterWatch, "run_loop"),
    "mdns_lookup": (mdns_lookup, "run_loop"),
    "arp_stall_detector": (arp_stall_detector, "run_loop"),
}

EVERYTHING_ON = dict(
    socket_path="/run/worker.sock",
    discovery_interval=30.0,
    enable_rtnetlink=True,
    lan_iface="eth0",
    block_page_ip="192.0.2.50",
    active_scan_interval=62.0,
    active_scan_stale_after=301.0,
    active_scan_limit=6,
    category_fetch_interval=86401.0,
    enable_network_sweep=True,
    mdns_lookup_interval=121.0,
    mdns_lookup_limit=7,
    gateway_ip="192.0.2.1",
    arp_stall_check_interval=11.0,
    arp_stall_threshold_seconds=59.0,
    gateway=GATEWAY,
    full_duplex=True,
    sni_router_interval=32.0,
    enable_yt_sync=True,
    technitium_interval=63.0,
    technitium_client=CLIENT,
    dns_port=5356,
    technitium_api_port=5380,
    dns_policy_interval=12.0,
    filter_list_interval=86402.0,
    dns_dir="/dns",
    versions_dir="/versions",
    tunnel_key_path="/tunnel/key",
    dashboard_url="http://192.0.2.50:8787",
)


class Started:
    """Records each run_loop call and each stop."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple, dict]] = []
        self.stopped: list[str] = []

    def run_loop(self, name: str):
        def run_loop(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return types.SimpleNamespace(stop=lambda: self.stopped.append(name))

        return run_loop

    def names(self) -> list[str]:
        return [name for name, _, _ in self.calls]

    def call(self, name: str) -> tuple[tuple, dict]:
        [(args, kwargs)] = [(args, kwargs) for called, args, kwargs in self.calls if called == name]
        return args, kwargs


@pytest.fixture
def started(monkeypatch):
    record = Started()
    for name, (owner, attribute) in LOOPS.items():
        monkeypatch.setattr(owner, attribute, record.run_loop(name))
    return record


def _start(options: ControllerOptions, arp_health: ArpSendHealth | None = None) -> BackgroundTasks:
    tasks = BackgroundTasks(LoopEvents(logging.getLogger("test")))
    ControllerTasks(options, arp_health or ArpSendHealth(), tasks, Newcomers()).start()
    return tasks


def test_every_loop_starts_in_order_when_everything_is_on(started):
    _start(ControllerOptions(**EVERYTHING_ON))
    assert started.names() == list(LOOPS)


def test_nothing_starts_with_the_defaults(started):
    _start(ControllerOptions("/run/worker.sock"))
    assert started.names() == []


def test_each_loop_gets_its_options(started):
    health = ArpSendHealth()
    _start(ControllerOptions(**EVERYTHING_ON), health)

    assert started.call("discovery")[0] == (30.0,)
    assert started.call("discovery")[1]["lan_iface"] == "eth0"
    assert started.call("rtnetlink_listener")[1]["lan_iface"] == "eth0"
    assert started.call("sni_router_sync")[0] == (32.0,)
    assert set(started.call("sni_router_sync")[1]) == {"on_error", "on_success"}
    assert started.call("technitium_sync")[0] == (63.0, CLIENT, 5356, 5380)
    assert started.call("technitium_sync")[1]["dns_dir"] == "/dns"
    assert started.call("dns_policy")[0] == (12.0, "/dns", "192.0.2.50")
    assert started.call("filter_list_fetch")[0] == (86402.0, "/dns")
    assert started.call("dns_version")[0] == ("/versions", CLIENT, 5356, 5380, "/dns")
    assert started.call("tunnel_key")[0] == (background_tasks.TUNNEL_KEY_INTERVAL, "/tunnel/key")
    assert started.call("tunnel_policy")[0] == (background_tasks.TUNNEL_KEY_INTERVAL,)
    assert started.call("tunnel_status")[0] == (background_tasks.TUNNEL_STATUS_INTERVAL, "http://192.0.2.50:8787")
    assert started.call("ddns")[0] == (background_tasks.DDNS_INTERVAL,)
    assert started.call("home_address")[0] == (background_tasks.HOME_ADDRESS_INTERVAL, "http://192.0.2.50:8787")
    assert started.call("move_verifier")[0] == (10.0,)
    assert started.call("active_scan")[0] == (62.0, 301.0, 6)
    assert started.call("category_fetch")[0] == (86401.0,)
    assert started.call("gateway_keepalive")[0] == ("192.0.2.1",)
    assert started.call("router_change")[0] == ("http://192.0.2.50:8787",)
    assert started.call("mdns_lookup")[0] == (121.0, 7)

    interval, threshold, desired_state, snapshot = started.call("arp_stall_detector")[0]
    assert (interval, threshold) == (11.0, 59.0)
    health.record(4, {"192.0.2.9": 12})
    assert snapshot()["consecutive_failures"] == 4
    assert callable(desired_state)


def test_the_stall_detector_builds_desired_state_with_the_gateway_and_duplex(started, monkeypatch):
    import desired_state

    seen = []
    monkeypatch.setattr(desired_state, "db_backed_desired_state", lambda conn, gateway, full_duplex: seen.append(
        (conn, gateway, full_duplex)
    ))
    _start(ControllerOptions(**EVERYTHING_ON))
    started.call("arp_stall_detector")[0][2]("the detector's connection")
    assert seen == [("the detector's connection", GATEWAY, True)]


def test_the_stall_detector_needs_the_gateway(started):
    _start(ControllerOptions(**{**EVERYTHING_ON, "gateway": None}))
    assert "arp_stall_detector" not in started.names()


def test_the_technitium_loops_need_the_client(started):
    _start(ControllerOptions(**{**EVERYTHING_ON, "technitium_client": None}))
    assert "technitium_sync" not in started.names() and "dns_version" not in started.names()


def test_every_loop_reports_through_its_own_source(started, monkeypatch):
    sources = []
    monkeypatch.setattr(system_events, "failure_recovery_callbacks", lambda source: (
        sources.append(source), (lambda exc: None, lambda: None)
    )[1])
    _start(ControllerOptions(**EVERYTHING_ON))
    assert sources == list(LOOPS)


def test_a_failure_is_logged_and_recorded(monkeypatch, caplog):
    errors = []
    successes = []
    monkeypatch.setattr(system_events, "failure_recovery_callbacks", lambda source: (
        lambda exc: errors.append((source, exc)), lambda: successes.append(source)
    ))
    on_error, on_success = LoopEvents(logging.getLogger("test")).callbacks("ddns", "DDNS update failed: %s")
    failure = OSError("no route")
    with caplog.at_level(logging.WARNING):
        on_error(failure)
    on_success()
    assert errors == [("ddns", failure)] and successes == ["ddns"]
    assert "DDNS update failed: no route" in caplog.text


def test_stop_all_stops_every_started_loop_in_start_order(started):
    tasks = _start(ControllerOptions(**EVERYTHING_ON))
    tasks.stop_all()
    assert started.stopped == list(LOOPS)
    tasks.stop_all()
    assert started.stopped == list(LOOPS)


def test_integration_folder_jobs_start_and_stop(monkeypatch):
    stopped = []
    calls = []

    def job(source):
        def run_loop(*, on_error, on_success):
            calls.append((source, on_error, on_success))
            return types.SimpleNamespace(stop=lambda: stopped.append(source))

        return types.SimpleNamespace(source=source, failure=f"{source} failed: %s", run_loop=run_loop)

    folders = types.SimpleNamespace(modules=lambda kind: [
        ("a", types.SimpleNamespace(TASKS=(job("a_one"), job("a_two")))),
        ("b", types.SimpleNamespace(TASKS=(job("b_one"),))),
    ] if kind == "controller" else [])
    monkeypatch.setattr(integration_folders, "FOLDERS", folders)

    tasks = BackgroundTasks(LoopEvents(logging.getLogger("test")))
    tasks.start_integration_folders()
    assert [source for source, _, _ in calls] == ["a_one", "a_two", "b_one"]
    assert all(callable(on_error) and callable(on_success) for _, on_error, on_success in calls)
    assert tasks.count() == 3
    tasks.stop_all()
    assert stopped == ["a_one", "a_two", "b_one"]
