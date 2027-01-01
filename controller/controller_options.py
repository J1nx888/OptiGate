"""What one controller run starts: the worker socket, its timings and every background loop.

controller_startup.py builds these from the command line. A loop whose interval is None (or whose
enable flag is False) doesn't run; each loop opens its own DB connection on its own thread.
"""
from __future__ import annotations

from dataclasses import dataclass

import dns_layout
from dns_layout import DEFAULT_API_PORT
from ipc_client import Target
from technitium_client import TechnitiumClient


@dataclass(frozen=True)
class ControllerOptions:
    socket_path: str
    heartbeat_interval: float = 2.0
    poll_interval: float = 5.0
    # How long to wait for arp-worker's socket; raises after.
    worker_ready_timeout: float = 30.0

    # Neighbour discovery: the ip-neigh snapshot and the live rtnetlink listener, both limited to lan_iface.
    discovery_interval: float | None = None
    enable_rtnetlink: bool = False
    lan_iface: str | None = None

    # Hard-denied names answer with this address (dashboard/block_page_server.py) when it is plain IPv4.
    block_page_ip: str | None = None

    # The rate-limited ARP nudge of stale bindings; the held device-move check rides on its switch.
    active_scan_interval: float | None = None
    active_scan_stale_after: float = 300.0
    active_scan_limit: int = 5
    category_fetch_interval: float | None = None
    # Its interval is a dashboard setting, read live.
    enable_network_sweep: bool = False
    mdns_lookup_interval: float | None = None
    mdns_lookup_limit: int = 5

    # Keeps the kernel's own neighbour entry for the gateway resolved (gateway_keepalive.py).
    gateway_ip: str | None = None
    # The stall detector computes desired state itself, so it needs the gateway and full_duplex too.
    arp_stall_check_interval: float | None = 10.0
    arp_stall_threshold_seconds: float = 60.0
    gateway: Target | None = None
    full_duplex: bool = False

    sni_router_interval: float | None = None
    # Its interval is the dashboard's yt_sync_interval_hours setting.
    enable_yt_sync: bool = False
    enable_integration_tasks: bool = False

    # Technitium: the settings sync and the version switches need the client; the policy writer and
    # the filter-list updates only write files in dns_dir.
    technitium_interval: float | None = None
    technitium_client: TechnitiumClient | None = None
    dns_port: int = dns_layout.DEFAULT_TECHNITIUM_DNS_PORT
    technitium_api_port: int = DEFAULT_API_PORT
    dns_policy_interval: float | None = None
    filter_list_interval: float | None = None
    dns_dir: str = dns_layout.DEFAULT_DIR
    versions_dir: str | None = None

    # Away from home (internal #214): the key file, tunnel policy, tunnel status and DDNS all start with it.
    tunnel_key_path: str | None = None
    dashboard_url: str | None = None

    def __post_init__(self) -> None:
        if self.heartbeat_interval <= 0 or self.poll_interval <= 0:
            raise ValueError("the heartbeat and poll intervals must be positive")
