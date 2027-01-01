"""The controller's background loops: which ones start, how each reports, and stopping them together.

Every loop runs on its own thread with its own DB connection (a sqlite3 connection belongs to the
thread that opened it) and reports through system_events' failure and recovery rows.
"""
from __future__ import annotations

import logging
from typing import Callable

import active_scan
import arp_stall_detector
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
import rtnetlink_listener
import sni_router_sync
import system_events
import technitium_sync
import technitium_versions
import tunnel_key_file
import tunnel_policy
import tunnel_status
import yt_sync
from controller_options import ControllerOptions
from newcomers import Newcomers
from worker_link import ArpSendHealth
from yt_live import LiveCheck

# Seconds between tunnel key file and tunnel policy syncs: as often as tunnel-manager reconciles, so a
# restored key or a changed device reaches it within one of its cycles.
TUNNEL_KEY_INTERVAL = 10.0
# Seconds between tunnel status checks (the internal design notes).
TUNNEL_STATUS_INTERVAL = 30.0
# Seconds between looks at the DDNS settings; the address itself is checked far less often.
DDNS_INTERVAL = 60.0
# Seconds between looks at the endpoint's address; it too is checked far less often.
HOME_ADDRESS_INTERVAL = 60.0
# Seconds between checks of held device moves (move_verifier.py, internal #39).
MOVE_VERIFIER_INTERVAL = 10.0

ErrorCallback = Callable[[Exception], None]
SuccessCallback = Callable[[], None]


class LoopEvents:
    """A loop's on_error/on_success: a log warning plus system_events' failure and recovery rows.
    Recoveries are tracked in process (system_events.failure_recovery_callbacks)."""

    def __init__(self, logger: logging.Logger) -> None:
        self._log = logger

    def callbacks(self, source: str, log_message: str) -> tuple[ErrorCallback, SuccessCallback]:
        event_error, event_success = system_events.failure_recovery_callbacks(source)

        def on_error(exc: Exception) -> None:
            self._log.warning(log_message, exc)
            event_error(exc)

        return on_error, event_success


class BackgroundTasks:
    """The loops started so far, stopped together, in start order, on the way out."""

    def __init__(self, events: LoopEvents) -> None:
        self._events = events
        self._started: list = []

    def start(self, source: str, log_message: str, starter: Callable[[ErrorCallback, SuccessCallback], object]) -> None:
        """starter(on_error, on_success) starts one loop and returns it."""
        on_error, on_success = self._events.callbacks(source, log_message)
        self._started.append(starter(on_error, on_success))

    def start_integration_folders(self) -> None:
        """Every integration folder's periodic jobs: its controller.py's TASKS."""
        for _, module in integration_folders.FOLDERS.modules("controller"):
            for job in module.TASKS:
                on_error, on_success = self._events.callbacks(job.source, job.failure)
                self._started.append(job.run_loop(on_error=on_error, on_success=on_success))

    def count(self) -> int:
        return len(self._started)

    def stop_all(self) -> None:
        for task in self._started:
            task.stop()
        self._started = []


class ControllerTasks:
    """Starts every loop the options turn on, in a fixed order."""

    def __init__(
        self, options: ControllerOptions, arp_health: ArpSendHealth, tasks: BackgroundTasks, newcomers: Newcomers,
    ) -> None:
        self._options = options
        self._arp_health = arp_health
        self._tasks = tasks
        self._newcomers = newcomers

    def start(self) -> None:
        self._neighbour_discovery()
        self._sni_router()
        self._dns()
        self._away_from_home()
        self._devices()
        self._content()
        self._gateway()

    def _neighbour_discovery(self) -> None:
        options = self._options
        if options.discovery_interval is not None:
            self._tasks.start("discovery", "discovery snapshot failed: %s", lambda on_error, on_success: (
                discovery.run_loop(
                    options.discovery_interval, on_error=on_error, on_success=on_success, lan_iface=options.lan_iface,
                )
            ))
        if options.enable_rtnetlink:
            # A continuous listener has no clean cycle to report a recovery on.
            self._tasks.start("rtnetlink_listener", "rtnetlink listener failed: %s", lambda on_error, _: (
                rtnetlink_listener.run_loop(on_error=on_error, lan_iface=options.lan_iface)
            ))

    def _sni_router(self) -> None:
        options = self._options
        if options.sni_router_interval is not None:
            self._tasks.start(
                "sni_router_sync", "sni-router domain sync failed: %s",
                lambda on_error, on_success: sni_router_sync.run_loop(
                    options.sni_router_interval,
                    on_error=on_error,
                    on_success=on_success,
                ),
            )

    def _dns(self) -> None:
        options = self._options
        if options.technitium_interval is not None and options.technitium_client is not None:
            self._tasks.start(
                "technitium_sync", "technitium settings sync failed: %s",
                lambda on_error, on_success: technitium_sync.run_loop(
                    options.technitium_interval,
                    options.technitium_client,
                    options.dns_port,
                    options.technitium_api_port,
                    on_error=on_error,
                    on_success=on_success,
                    dns_dir=options.dns_dir,
                ),
            )
        if options.dns_policy_interval is not None:
            self._tasks.start("dns_policy", "dns policy sync failed: %s", lambda on_error, on_success: (
                dns_policy.run_loop(
                    options.dns_policy_interval, options.dns_dir, options.block_page_ip,
                    on_error=on_error, on_success=on_success,
                )
            ))
        if options.filter_list_interval is not None:
            self._tasks.start(
                "filter_list_fetch", "filter list update failed: %s",
                lambda on_error, on_success: filter_lists_sync.run_loop(
                    options.filter_list_interval, options.dns_dir, on_error=on_error, on_success=on_success,
                ),
            )
        if options.versions_dir is not None and options.technitium_client is not None:
            self._tasks.start(
                "dns_version", "technitium version loop failed: %s",
                lambda on_error, on_success: technitium_versions.run_loop(
                    options.versions_dir,
                    options.technitium_client,
                    options.dns_port,
                    options.technitium_api_port,
                    options.dns_dir,
                    on_error=on_error,
                    on_success=on_success,
                ),
            )

    def _away_from_home(self) -> None:
        options = self._options
        if options.tunnel_key_path is None:
            return

        self._tasks.start("tunnel_key", "tunnel key file sync failed: %s", lambda on_error, on_success: (
            tunnel_key_file.BoxKeyFile.run_loop(
                TUNNEL_KEY_INTERVAL, options.tunnel_key_path, on_error=on_error, on_success=on_success,
            )
        ))
        self._tasks.start("tunnel_policy", "tunnel policy sync failed: %s", lambda on_error, on_success: (
            tunnel_policy.TunnelPolicy.run_loop(TUNNEL_KEY_INTERVAL, on_error=on_error, on_success=on_success)
        ))
        self._tasks.start("tunnel_status", "tunnel status check failed: %s", lambda on_error, on_success: (
            tunnel_status.TunnelStatus.run_loop(
                TUNNEL_STATUS_INTERVAL, options.dashboard_url, on_error=on_error, on_success=on_success,
            )
        ))
        self._tasks.start("ddns", "DDNS update failed: %s", lambda on_error, on_success: (
            ddns_sync.DynamicDns.run_loop(DDNS_INTERVAL, on_error=on_error, on_success=on_success)
        ))
        self._tasks.start("home_address", "home address check failed: %s", lambda on_error, on_success: (
            home_address.HomeAddress.run_loop(
                HOME_ADDRESS_INTERVAL, options.dashboard_url, on_error=on_error, on_success=on_success,
            )
        ))

    def _devices(self) -> None:
        options = self._options
        if options.active_scan_interval is not None:
            # These ride on the active scan's switch: all only nudge addresses with a plain UDP datagram.
            self._tasks.start("newcomers", "looking up new devices failed: %s", lambda on_error, on_success: (
                self._newcomers.run_loop(on_error=on_error, on_success=on_success)
            ))
            self._tasks.start("move_verifier", "held device-move check failed: %s", lambda on_error, on_success: (
                move_verifier.run_loop(MOVE_VERIFIER_INTERVAL, on_error=on_error, on_success=on_success)
            ))
            self._tasks.start("active_scan", "active ARP scan failed: %s", lambda on_error, on_success: (
                active_scan.run_loop(
                    options.active_scan_interval,
                    options.active_scan_stale_after,
                    options.active_scan_limit,
                    on_error=on_error,
                    on_success=on_success,
                )
            ))
        if options.category_fetch_interval is not None:
            self._tasks.start(
                "category_fetch", "category subscription fetch failed: %s",
                lambda on_error, on_success: category_fetch.run_loop(
                    options.category_fetch_interval, on_error=on_error, on_success=on_success,
                ),
            )
        if options.enable_network_sweep:
            self._tasks.start("network_sweep", "active network sweep failed: %s", lambda on_error, on_success: (
                network_sweep.run_loop(on_error=on_error, on_success=on_success)
            ))

    def _content(self) -> None:
        options = self._options
        if options.enable_yt_sync:
            self._tasks.start("yt_sync", "YouTube catalogue sync failed: %s", lambda on_error, on_success: (
                yt_sync.run_loop(on_error=on_error, on_success=on_success)
            ))
            self._tasks.start("yt_live", "YouTube live check failed: %s", lambda on_error, on_success: (
                LiveCheck.run_loop(on_error=on_error, on_success=on_success)
            ))
        if options.enable_integration_tasks:
            self._tasks.start_integration_folders()

    def _gateway(self) -> None:
        options = self._options
        if options.gateway_ip:
            # Nothing else keeps the kernel's neighbour entry for the gateway resolved, and losing it
            # breaks forwarding for every authenticated device at once (2026-09-17).
            self._tasks.start("gateway_keepalive", "gateway keepalive nudge failed: %s", lambda on_error, on_success: (
                gateway_keepalive.run_loop(options.gateway_ip, on_error=on_error, on_success=on_success)
            ))
            self._tasks.start("router_change", "router check failed: %s", lambda on_error, on_success: (
                router_watch.RouterWatch.run_loop(options.dashboard_url, on_error=on_error, on_success=on_success)
            ))
        if options.mdns_lookup_interval is not None:
            self._tasks.start("mdns_lookup", "mDNS hostname lookup failed: %s", lambda on_error, on_success: (
                mdns_lookup.run_loop(
                    options.mdns_lookup_interval, options.mdns_lookup_limit, on_error=on_error, on_success=on_success,
                )
            ))
        if options.arp_stall_check_interval is not None and options.gateway is not None:
            self._arp_stall_detector()

    def _arp_stall_detector(self) -> None:
        """Builds desired state with the detector's own connection on its own thread: the main loop's
        provider holds the main thread's connection (a thread-affinity bug once shipped and caught live)."""
        from desired_state import db_backed_desired_state

        options = self._options
        self._tasks.start("arp_stall_detector", "ARP stall check failed: %s", lambda on_error, on_success: (
            arp_stall_detector.run_loop(
                options.arp_stall_check_interval,
                options.arp_stall_threshold_seconds,
                lambda conn: db_backed_desired_state(conn, options.gateway, full_duplex=options.full_duplex),
                self._arp_health.snapshot,
                on_error=on_error,
                on_success=on_success,
            )
        ))
