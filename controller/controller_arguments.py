"""The controller's command line: its flags and the checks that need no database."""
from __future__ import annotations

import argparse
import urllib.parse

import dns_layout
import technitium_versions
import tunnel_key_file
from dns_layout import DEFAULT_API_PORT, DEFAULT_API_TOKEN_FILE


class LoopbackApiUrl:
    """An http://127.0.0.1:<port> URL: Technitium's API is only ever bound to loopback, and
    technitium_sync enforces its port as webServiceHttpPort."""

    def __init__(self, url: str) -> None:
        parts = urllib.parse.urlsplit(url)
        try:
            port = parts.port
        except ValueError:
            port = None
        if parts.scheme != "http" or parts.hostname != "127.0.0.1" or not port or parts.path not in ("", "/"):
            raise ValueError(f"not an http://127.0.0.1:<port> URL: {url}")
        self._port = port

    @property
    def port(self) -> int:
        return self._port


class ControllerArguments:
    """Parses and checks the flags; exits with argparse's usage error when they don't fit together."""

    def __init__(self, description: str) -> None:
        self._parser = argparse.ArgumentParser(description=description)
        self._parser.add_argument("--socket", default="/run/optigate/arp-worker.sock")
        self._parser.add_argument("--heartbeat-interval", type=float, default=2.0)
        self._parser.add_argument("--poll-interval", type=float, default=5.0)
        self._parser.add_argument(
            "--worker-ready-timeout", type=float, default=30.0,
            help="Seconds to retry connecting to --socket before giving up "
            "(controller/readiness.py, Milestone 6) -- turns the ordinary "
            "arp-worker-hasn't-created-its-socket-yet startup race into a fast "
            "in-process retry instead of a full container restart cycle.",
        )
        self._parser.add_argument(
            "--db-path",
            help="Use the real devices/device_bindings tables (Milestone 4) as the "
            "desired-state source instead of the placeholder, and enable health/"
            "policy reporting into the same database (Milestones 6/7). Requires "
            "--gateway-ip and --gateway-mac.",
        )
        self._parser.add_argument("--gateway-ip", help="Required if --db-path is set.")
        self._parser.add_argument("--gateway-mac", help="Required if --db-path is set.")
        self._parser.add_argument("--full-duplex", action="store_true")
        self._parser.add_argument(
            "--lan-iface",
            default="",
            help="The LAN interface (ARP_WORKER_IFACE). Neighbour discovery ignores every other "
            "interface, e.g. Docker bridges. Empty: no filter.",
        )
        self._parser.add_argument(
            "--discovery-interval", type=float, default=30.0,
            help="Seconds between discovery.py periodic ip-neigh-show snapshots "
            "(only runs at all if --db-path is set). See controller/discovery.py's "
            "module docstring for what this does and doesn't catch.",
        )
        self._parser.add_argument(
            "--no-discovery", action="store_true",
            help="Disable the discovery snapshot loop even when --db-path is set "
            "-- e.g. for a deployment that already runs the snapshot externally "
            "(cron, a separate process) and doesn't want it duplicated here.",
        )
        self._parser.add_argument(
            "--no-rtnetlink", action="store_true",
            help="Disable the live rtnetlink RTM_NEWNEIGH listener "
            "(controller/rtnetlink_listener.py) even when --db-path is set. "
            "Requires the pyroute2 package (controller/requirements.txt) and a "
            "Linux host -- enabled by default alongside --db-path since it has "
            "no interval of its own to tune, only a way to turn it off.",
        )
        self._parser.add_argument(
            "--sni-router-interval", type=float, default=30.0,
            help="Seconds between controller/sni_router_sync.py pushes of the "
            "current bump/splice domain list to sni-router's HAProxy instance "
            "(only runs at all if --db-path is set). See --no-sni-router-sync "
            "to disable it independently.",
        )
        self._parser.add_argument(
            "--no-sni-router-sync", action="store_true",
            help="Disable the sni-router domain-list sync loop even when --db-path "
            "is set.",
        )
        self._parser.add_argument(
            "--technitium-url", default=f"http://127.0.0.1:{DEFAULT_API_PORT}",
            help="Technitium's API, always http://127.0.0.1:<TECHNITIUM_API_PORT> "
            "(it is never bound anywhere else). controller/technitium_sync.py keeps "
            "Technitium's settings through it, and its port is the API port that "
            "sync enforces.",
        )
        self._parser.add_argument(
            "--technitium-token-file", default=DEFAULT_API_TOKEN_FILE,
            help="Technitium's API token, written by its entrypoint on the "
            "optigate_technitium_auth volume (mounted read-only). Read on first use "
            "and again after Technitium refuses it, so a rotation needs no restart.",
        )
        self._parser.add_argument(
            "--technitium-interval", type=float, default=60.0,
            help="Seconds between controller/technitium_sync.py cycles (only runs at "
            "all if --db-path is set).",
        )
        self._parser.add_argument(
            "--no-technitium-sync", action="store_true",
            help="Disable the Technitium settings sync even when --db-path is set.",
        )
        self._parser.add_argument(
            "--dns-port", type=int, default=dns_layout.DEFAULT_TECHNITIUM_DNS_PORT,
            help="The port Technitium answers DNS on (DNS_PORT); "
            "controller/technitium_sync.py keeps its listener on 0.0.0.0:<port>.",
        )
        self._parser.add_argument(
            "--dns-dir", default=dns_layout.DEFAULT_DIR,
            help="The optigate_dns volume, where controller/dns_policy.py writes policy.json for the "
            "OptiGate DNS App (Technitium).",
        )
        self._parser.add_argument(
            "--dns-policy-interval", type=float, default=10.0,
            help="Seconds between DNS policy compiles (only runs at all if --db-path is set). The file "
            "is rewritten only when the policy changed; it needs no Technitium settings.",
        )
        self._parser.add_argument(
            "--no-dns-policy-sync", action="store_true",
            help="Disable the DNS policy writer even when --db-path is set.",
        )
        self._parser.add_argument(
            "--filter-list-interval", type=float, default=86400.0,
            help="Seconds between updates of the household's filter lists (controller/filter_lists_sync.py; "
            "only runs at all if --db-path is set). They are also updated at start and within a minute of "
            "the dashboard's Update now. Needs no Technitium settings.",
        )
        self._parser.add_argument(
            "--no-filter-list-fetch", action="store_true",
            help="Disable the filter-list updates even when --db-path is set; the compiled lists stay as "
            "they are.",
        )
        self._parser.add_argument(
            "--technitium-versions-dir", default=technitium_versions.DEFAULT_DIR,
            help="The optigate_technitium_versions volume, shared with technitium-builder and Technitium's "
            "entrypoint (controller/technitium_versions.py). Version switches run only when it is mounted, "
            "--db-path is set and the Technitium settings sync is on (a switch is kept only after Technitium's "
            "API answers with the token file's token).",
        )
        self._parser.add_argument(
            "--tunnel-key-path", default=tunnel_key_file.DEFAULT_PATH,
            help="Where to write the box's private tunnel key for tunnel-manager while protection away from "
            "home is on (controller/tunnel_key_file.py), on the optigate_tunnel volume. Off when empty or "
            "when its folder isn't mounted, which it is only with tunnel-manager.",
        )
        self._parser.add_argument(
            "--no-technitium-versions", action="store_true",
            help="Disable the Technitium version list and switches even when --db-path is set; the version "
            "that runs stays as it is.",
        )
        self._parser.add_argument(
            "--active-scan-interval", type=float, default=60.0,
            help="Seconds between controller/active_scan.py rate-limited ARP-nudge "
            "cycles -- Milestone 4's 'active, rate-limited ARP scanning (only when "
            "stale or onboarding a new device)' source (only runs at all if "
            "--db-path is set). See --no-active-scan to disable it independently.",
        )
        self._parser.add_argument(
            "--category-fetch-interval", type=float, default=86400.0,
            help="Seconds between common/category_fetch.py subscription-blocklist "
            "refreshes (Phase 8) -- only runs at all if --db-path is set. It only "
            "fetches each category's own subscription_url and writes "
            "category_domains; see --no-category-fetch to disable it "
            "independently. Defaults to once a day -- category lists change far "
            "less often than ad and tracker filter lists.",
        )
        self._parser.add_argument(
            "--no-category-fetch", action="store_true",
            help="Disable the subscription-blocklist refresh loop even when "
            "--db-path is set -- categories stay whatever was last fetched (or "
            "manual-only, for a category with no subscription_url).",
        )
        self._parser.add_argument(
            "--active-scan-stale-after", type=float, default=300.0,
            help="Seconds a device_bindings row's last_seen_at must be older than "
            "before controller/active_scan.py nudges it -- distinct from "
            "dashboard.py's own HEALTH_STALE_AFTER_SECONDS (that's about "
            "interception-runtime health, this is about device freshness).",
        )
        self._parser.add_argument(
            "--active-scan-limit", type=int, default=5,
            help="Maximum number of stale bindings controller/active_scan.py nudges "
            "per cycle -- the rate limit that keeps this from becoming a scan storm "
            "on a large household LAN.",
        )
        self._parser.add_argument(
            "--no-active-scan", action="store_true",
            help="Disable the active ARP-nudge loop even when --db-path is set.",
        )
        self._parser.add_argument(
            "--no-network-sweep", action="store_true",
            help="Disable the active whole-subnet discovery sweep even when "
            "--db-path is set (controller/network_sweep.py) -- a process-level "
            "kill switch on top of the admin-facing network_sweep_enabled setting "
            "in the dashboard. Its actual interval is admin-configurable from the "
            "dashboard Settings page, not a CLI flag here, since it's meant to be "
            "changed live without a redeploy.",
        )
        self._parser.add_argument(
            "--no-youtube-sync", action="store_true",
            help="Disable the YouTube catalogue sync even when --db-path is set "
            "(controller/yt_sync.py). Its interval is the dashboard's "
            "yt_sync_interval_hours setting, not a flag here.",
        )
        self._parser.add_argument(
            "--no-integration-tasks", action="store_true",
            help="Don't start the integration folders' periodic jobs even when "
            "--db-path is set (common/integration_folders.py).",
        )
        self._parser.add_argument(
            "--mdns-lookup-interval", type=float, default=120.0,
            help="Seconds between controller/mdns_lookup.py best-effort mDNS "
            "reverse-PTR hostname lookups for devices on the 'Devices awaiting "
            "login' card (only runs at all if --db-path is set). Requires no "
            "special privilege -- see --no-mdns-lookup to "
            "disable it independently.",
        )
        self._parser.add_argument(
            "--mdns-lookup-limit", type=int, default=5,
            help="Maximum number of not-yet-resolved pending devices "
            "controller/mdns_lookup.py probes per cycle -- the rate limit that "
            "keeps this from generating a burst of mDNS traffic on a large "
            "household LAN.",
        )
        self._parser.add_argument(
            "--no-mdns-lookup", action="store_true",
            help="Disable the mDNS hostname-lookup loop even when --db-path is set.",
        )
        self._parser.add_argument(
            "--arp-stall-check-interval", type=float, default=10.0,
            help="Seconds between controller/arp_stall_detector.py per-target ARP-"
            "send-counter stall checks (only runs at all if --db-path is set). See "
            "--arp-stall-threshold-seconds for the stall threshold itself; see "
            "--no-arp-stall-detector to disable independently of the admin-facing "
            "Settings-page toggle (which the loop keeps checking live, no restart "
            "needed to pause/resume it).",
        )
        self._parser.add_argument(
            "--arp-stall-threshold-seconds", type=float, default=60.0,
            help="How long a target's sent_counters value may go unchanged, while "
            "still in the desired-poisoning set, before controller/"
            "arp_stall_detector.py opens an arp_stall_incidents row for it. ~30 "
            "poison ticks at the default 2s worker interval -- far larger than any "
            "plausible single scheduling/GC jitter, while still firing well inside "
            "the first minute of a real multi-minute incident.",
        )
        self._parser.add_argument(
            "--no-arp-stall-detector", action="store_true",
            help="Disable the ARP-poisoning stall detector even when --db-path is "
            "set -- a process-level kill switch on top of the admin-facing "
            "arp_stall_detector_enabled setting in the dashboard (see "
            "--no-network-sweep for the same two-layer on/off shape).",
        )
        self._parser.add_argument(
            "--dashboard-url",
            help="Same value as the dashboard's own DASHBOARD_URL env var, e.g. "
            "http://192.168.1.50:8787 -- if set (and its host is a plain IPv4 "
            "address), it is policy.json's block_page_ip: the OptiGate DNS App "
            "answers hard-denied names with it, so plain-HTTP requests get the "
            "friendly page on its port 80 (dashboard/block_page_server.py), and "
            "answers OptiGate's own hostname with it. Silently has no effect if "
            "unset or if the host isn't a plain IPv4 address -- not something "
            "worth failing loudly over.",
        )

    def parse(self, argv: list[str] | None) -> argparse.Namespace:
        args = self._parser.parse_args(argv)

        try:
            LoopbackApiUrl(args.technitium_url)
        except ValueError:
            self._parser.error("--technitium-url must be http://127.0.0.1:<port>: Technitium's API is loopback-only")
        if not dns_layout.is_port(args.dns_port):
            self._parser.error("--dns-port must be 1-65535")
        if args.db_path and (not args.gateway_ip or not args.gateway_mac):
            self._parser.error("--db-path requires --gateway-ip and --gateway-mac")

        return args
