"""Turns the parsed command line into what the control loop runs.

With --db-path the database is prepared first (schema, the off-LAN purge, encrypting stored secrets)
and every background loop whose flag doesn't switch it off is turned on. Without it the placeholder
desired-state source raises every cycle and no loop starts.
"""
from __future__ import annotations

import argparse
import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import db
import stored_secrets
from controller_arguments import LoopbackApiUrl
from controller_options import ControllerOptions
from desired_state import db_backed_desired_state
from ipc_client import Target
from offlan_purge import OffLanJunkPurge
from optigate_rewrite import parse_block_page_ip
from reconcile import DesiredState
from technitium_client import TechnitiumClient

log = logging.getLogger("controller")

def placeholder_desired_state() -> DesiredState:
    """The source without --db-path. Raises rather than returning an empty state: that would still be
    a real generation applied to the worker."""
    raise NotImplementedError(
        "no desired-state source configured -- pass --db-path (and "
        "--gateway-ip/--gateway-mac) to use the real devices/"
        "device_bindings source, or pass a different "
        "desired-state provider to ControlLoop directly for manual testing."
    )


@dataclass(frozen=True)
class StartupPlan:
    options: ControllerOptions
    desired_state_provider: Callable[[], DesiredState]
    # The main thread's connection, for health and policy; None without --db-path.
    conn: sqlite3.Connection | None


class ControllerStartup:
    """Builds the StartupPlan for one set of parsed flags."""

    def __init__(self, args: argparse.Namespace) -> None:
        if args.db_path and (not args.gateway_ip or not args.gateway_mac):
            raise ValueError("--db-path requires --gateway-ip and --gateway-mac")
        self._args = args

    def plan(self) -> StartupPlan:
        args = self._args
        base = {
            "socket_path": args.socket,
            "heartbeat_interval": args.heartbeat_interval,
            "poll_interval": args.poll_interval,
            "worker_ready_timeout": args.worker_ready_timeout,
            "block_page_ip": parse_block_page_ip(args.dashboard_url),
            "active_scan_stale_after": args.active_scan_stale_after,
            "active_scan_limit": args.active_scan_limit,
            "mdns_lookup_limit": args.mdns_lookup_limit,
            "gateway_ip": args.gateway_ip,
            "lan_iface": args.lan_iface or None,
            "arp_stall_check_interval": None,
            "arp_stall_threshold_seconds": args.arp_stall_threshold_seconds,
            "full_duplex": args.full_duplex,
            "dns_port": args.dns_port,
            "technitium_api_port": LoopbackApiUrl(args.technitium_url).port,
            "dns_dir": args.dns_dir,
            "dashboard_url": args.dashboard_url,
        }
        if not args.db_path:
            return StartupPlan(ControllerOptions(**base), placeholder_desired_state, None)

        conn = self._open_database()
        gateway = Target(ip=args.gateway_ip, mac=args.gateway_mac)
        OffLanJunkPurge(conn).run()
        self._encrypt_stored_secrets(conn)
        options = ControllerOptions(**{**base, **self._loops(), "gateway": gateway})
        return StartupPlan(
            options,
            lambda: db_backed_desired_state(conn, gateway, full_duplex=args.full_duplex),
            conn,
        )

    def _open_database(self) -> sqlite3.Connection:
        """Every loop opens its own connection from db.DB_PATH; this one is the main thread's."""
        db.DB_PATH = Path(self._args.db_path)
        conn = db.get_conn()
        db.init_db(conn)
        return conn

    @staticmethod
    def _encrypt_stored_secrets(conn: sqlite3.Connection) -> None:
        """This image reads the encrypted form, so plain-text secrets are converted now (internal #176). The
        dashboard leaves that to this start while a controller runs, in case it is an older image."""
        encrypted = stored_secrets.encrypt_stored(conn)
        if encrypted:
            log.info("now stored encrypted in the database: %s", ", ".join(encrypted))

    def _loops(self) -> dict:
        args = self._args
        loops = {
            "discovery_interval": None if args.no_discovery else args.discovery_interval,
            "enable_rtnetlink": not args.no_rtnetlink,
            "sni_router_interval": None if args.no_sni_router_sync else args.sni_router_interval,
            "dns_policy_interval": None if args.no_dns_policy_sync else args.dns_policy_interval,
            "filter_list_interval": None if args.no_filter_list_fetch else args.filter_list_interval,
            "versions_dir": None if args.no_technitium_versions else self._versions_dir(),
            "tunnel_key_path": self._tunnel_key_path() if args.tunnel_key_path else None,
            "active_scan_interval": None if args.no_active_scan else args.active_scan_interval,
            "category_fetch_interval": None if args.no_category_fetch else args.category_fetch_interval,
            "enable_network_sweep": not args.no_network_sweep,
            "enable_yt_sync": not args.no_youtube_sync,
            "enable_integration_tasks": not args.no_integration_tasks,
            "mdns_lookup_interval": None if args.no_mdns_lookup else args.mdns_lookup_interval,
            "arp_stall_check_interval": None if args.no_arp_stall_detector else args.arp_stall_check_interval,
        }
        if not args.no_technitium_sync:
            # No start-time token check: on a new install Technitium may not have written it yet. Each
            # cycle without a usable token fails closed and records a technitium_sync event.
            loops["technitium_interval"] = args.technitium_interval
            loops["technitium_client"] = TechnitiumClient(args.technitium_url, args.technitium_token_file)
        return loops

    def _versions_dir(self) -> str | None:
        """Switches run only with the volume mounted, and only with the Technitium client: a switch is
        kept only after Technitium's API checks out."""
        versions_dir = self._args.technitium_versions_dir
        if Path(versions_dir).is_dir():
            return versions_dir
        log.warning("%s isn't mounted -- Technitium version switches are off", versions_dir)
        return None

    def _tunnel_key_path(self) -> str | None:
        key_path = Path(self._args.tunnel_key_path)
        if key_path.parent.is_dir():
            return self._args.tunnel_key_path
        log.warning("%s isn't mounted -- the tunnel key file is off", key_path.parent)
        return None
