#!/usr/bin/env python3
"""Keeps sni-router's HAProxy instance in sync with the `domains` table,
so it knows which SNI values must reach Squid at all (see
sni-router/haproxy.cfg.template's own comments for the full mechanism,
and the internal development log's design discussion for why this component exists --
`bump_enabled` used to route a device's ENTIRE HTTPS traffic through
Squid, tripping its own mandatory Host-header-forgery check for
ordinary domains that were never going to be bumped or splice-checked
in the first place).

Two things are kept in sync every cycle, both via HAProxy's runtime
admin API (a Unix socket, `stats socket ... level admin` in
sni-router/haproxy.cfg.template) and mirrored to the on-disk files that
back HAProxy's own config so a restart doesn't briefly fail open:

1. `bump_splice_domains.lst` -- every `domains.pattern` currently
   configured `mode='bump'` or `mode='splice'`. Deliberately scoped to
   BOTH modes, not bump-only: `proxy/sni_helper.py`'s handle_splice()
   performs a real per-user/device authorization check for splice-mode
   domains at the SNI layer (a backstop against DNS-tier bypass
   `controller/adguard_sync.py`'s own build_anti_doh_rules() docstring
   already documents) that must keep reaching Squid. Deliberately
   UNSCOPED by user/device/group, unlike adguard_sync.py's own
   per-client rule generation: sni-router's only job is "could this
   connection possibly need Squid at all," never "who's actually
   authorized for it" -- that real decision still happens entirely
   inside Squid (sni_helper.py/authz_helper.py), unchanged. Any device
   reaching a bump/splice-mode domain must reach Squid so those helpers
   get the chance to make that call, even if the specific device will
   ultimately be denied.
2. `ech_placeholders.lst` -- known TLS SNI placeholder values used by
   ECH (Encrypted Client Hello), e.g. Cloudflare's own
   "cloudflare-ech.com" (used identically across thousands of unrelated
   sites). HAProxy's own ACL treats a match here as an explicit route
   to Squid, never folded into the "no match" default -- see
   haproxy.cfg.template's own comment for why this fails closed instead
   of silently bypassing Squid if the DNS-side ECH-strip mechanism
   (adguard_sync.build_ech_strip_rules()) ever regresses.

Same idempotent full-reconcile shape as everywhere else in this
codebase (phase3/nftables-manager's flush-before-re-add,
adguard_sync.py's whole-block replace): every cycle recomputes the
complete desired state, compares it with what HAProxy holds live
(`show acl`), and when they differ replaces the whole list in one
versioned transaction (`prepare acl`/`add acl @ver`/`commit acl @ver`),
plus an atomic on-disk rewrite -- no incremental add/remove, no
assumption about what a previous cycle left behind, so a partial failure
self-heals next cycle instead of accumulating drift, and there is never a
moment with the list half-built (internal #37).

A pattern that is new to either list also closes sni-router's open
pass-through connections (_cut_passthrough_connections below). A
connection opened before the pattern was listed was relayed straight
out, and HAProxy never looks at an open connection again: a browser
kept watching Crunchyroll for four minutes after its integration was
switched back on (internal #172, production, 2026-10-10). Closing them makes
every device reconnect, and the new connection is matched against the
new list.

Also runs a proactive divergence check (_check_ech_strip_divergence
below) confirming AdGuard's live rules actually carry the ECH-strip
rule adguard_sync.build_ech_strip_rules() currently expects for each
bump-mode domain -- catching a regression at its root (the DNS-side
mechanism itself) instead of waiting to infer it later from a Squid-side
forgery-kill or, under sni-router, a silent bypass. Optional: only runs
when AdGuard credentials are actually available, since this module's
core job (the domain-list sync above) has nothing to do with AdGuard at
all.

Finally, checks the host-level prerequisites sni-router's Squid relay
depends on but can't guarantee from inside its own container
(_check_relay_prerequisites below) -- both have silently broken the
relay for real before (the internal development log, Bugs 2 and 3a), with nothing on the
Health page to show for it. This controller is host-networked, so it
reads the host's own values.
"""
from __future__ import annotations

import csv
import logging
import os
import re
import sqlite3
import subprocess
from pathlib import Path
from typing import Callable

import adguard_client
import adguard_sync
import db
import health
import matching
import system_events
from haproxy_admin_client import DEFAULT_ADMIN_SOCKET_PATH, HAProxyAdminClient, HAProxyAdminError, escape_cli_arg
from periodic import PeriodicTask

log = logging.getLogger("controller.sni_router_sync")

DEFAULT_CONFIG_DIR = "/config/sni_router"

# Known TLS SNI placeholder values ECH uses in place of the real
# (encrypted) hostname -- see this module's own docstring and
# haproxy.cfg.template's comment for the full mechanism. Cloudflare's is
# the only one confirmed live against this project's own real bump
# domains (the internal development log, 2026-09-11: Crunchyroll, Asurascans, and Webtoons
# are all Cloudflare-fronted) -- kept here as a short, explicit,
# easy-to-extend list rather than any kind of pattern-guessing, since a
# wrong guess here would be an active security hole (routing traffic
# to Squid that shouldn't be), not just a missed optimization.
KNOWN_ECH_PLACEHOLDER_PATTERNS: tuple[str, ...] = (
    r"^cloudflare\-ech\.com$",
)

# Must match sni-router/entrypoint.sh's RELAY_REPLY_MARK/RELAY_REPLY_TABLE
# (enforced by tests/test_haproxy_conf_regressions.py).
RELAY_REPLY_MARK = 0xC15
RELAY_REPLY_TABLE = 3140
ROUTE_LOCALNET_PATH = Path("/proc/sys/net/ipv4/conf/all/route_localnet")
# Where the current relay prerequisite problem is kept for the Health
# page (absent = none). Runtime status, not configuration.
RELAY_PROBLEM_SETTING = "sni_router_relay_problem"


# HAProxy's CLI command that ends every connection being relayed straight
# out. The names are haproxy.cfg.template's `backend direct_backend` and
# its `server passthrough` (tests/test_haproxy_conf_regressions.py).
CUT_PASSTHROUGH_COMMAND = "shutdown sessions server direct_backend/passthrough"
# Admin sockets whose list gained a pattern and whose pass-through
# connections have not been closed yet. Kept across cycles: once the list
# is committed the next cycle sees no difference, so a cut that failed
# would otherwise never be tried again.
_cut_pending: set[str] = set()


class SniRouterRelayError(RuntimeError):
    """A host-level prerequisite of sni-router's Squid relay is missing,
    so bump/splice-mode HTTPS from real devices is failing even though
    HAProxy itself is up and answering its admin socket."""


def _read_ip_rules() -> str | None:
    try:
        return subprocess.run(
            ["ip", "rule", "show"], capture_output=True, text=True, timeout=5, check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def _check_relay_prerequisites(
    route_localnet_path: Path = ROUTE_LOCALNET_PATH,
    read_ip_rules: Callable[[], str | None] = _read_ip_rules,
) -> None:
    """Raises SniRouterRelayError naming every missing prerequisite.
    Anything unreadable (no host network visibility, e.g. tests/dev) is
    skipped rather than reported -- that means "can't tell", not
    "broken"."""
    problems = []
    try:
        route_localnet = route_localnet_path.read_text().strip()
    except OSError:
        route_localnet = None
    if route_localnet is not None and route_localnet != "1":
        problems.append(
            "net.ipv4.conf.all.route_localnet is 0 on this host, so Squid-bound "
            "HTTPS (bump/splice domains) from real devices is dropped -- install "
            "nic-tuning/optigate-nic-tuning.sh (setup.sh does this) or run "
            "'sysctl -w net.ipv4.conf.all.route_localnet=1'"
        )
    rules = read_ip_rules()
    wanted = f"fwmark {hex(RELAY_REPLY_MARK)} lookup {RELAY_REPLY_TABLE}"
    if rules is not None and wanted not in rules:
        problems.append(
            f"sni-router's reply-path policy rule ({wanted}) is missing, so replies "
            "from Squid never reach real devices -- sni-router re-adds it within "
            "30s; if this persists, check `docker logs optigate-sni-router`"
        )
    if problems:
        raise SniRouterRelayError("; ".join(problems))


def _fetch_bump_or_splice_patterns(conn: sqlite3.Connection) -> list[str]:
    """The raw `domains.pattern` values for every domain currently
    configured mode='bump' or mode='splice' -- see this module's own
    docstring for why both modes and why deliberately unscoped by
    user/device/group."""
    rows = conn.execute(
        "SELECT pattern FROM domains WHERE mode IN ('bump', 'splice') ORDER BY id"
    ).fetchall()
    return [row["pattern"] for row in rows]


def _acl_patterns_for_domains(raw_patterns: list[str]) -> list[str]:
    """Wraps each stored `domains.pattern` in the SAME suffix-anchoring
    convention Squid's own bump/splice decision uses
    (common/matching.py's domain_suffix_regex_body()), `(?i)`-prefixed
    for HAProxy's PCRE2 ACL matching -- so a domain reaches Squid here
    under precisely the same suffix-match rules that decide what
    happens to it once it does."""
    return [f"(?i){matching.domain_suffix_regex_body(p)}" for p in raw_patterns]


def _atomic_write_lines(path: str, lines: list[str]) -> None:
    """Writes `lines` (one per line) to `path`, atomically (write to a
    temp file in the same directory, then os.replace) -- so a reader
    (HAProxy at boot, via its ACL `-f` file) never sees a half-written
    file, and a crash mid-write leaves the previous good version intact
    rather than a truncated one."""
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        for line in lines:
            f.write(line + "\n")
    os.replace(tmp_path, path)


def _live_acl_patterns(client: HAProxyAdminClient, file_path: str) -> list[str]:
    """The patterns HAProxy's running ACL holds right now, in order, from
    `show acl <file>` (one `<0xid> <pattern>` line per entry)."""
    reply = client.command(f"show acl {file_path}")
    patterns = []
    for line in reply.splitlines():
        entry_id, sep, pattern = line.partition(" ")
        if sep and entry_id.startswith("0x"):
            patterns.append(pattern)
        elif line.strip():
            raise HAProxyAdminError(f"unexpected `show acl` reply for {file_path}: {line.strip()}")
    return patterns


def _reconcile_acl_file(client: HAProxyAdminClient, file_path: str, desired_patterns: list[str]) -> None:
    """Full reconcile for one HAProxy file-backed ACL: rewrites its
    on-disk backing file atomically, then makes its LIVE runtime state
    match -- compared every cycle against what HAProxy actually holds
    (`show acl`), so drift from any cause (an HAProxy restart, a failed
    earlier push, a manual edit) self-heals on the next cycle.

    The live update is one versioned transaction (`prepare acl` -> `add
    acl @ver` per pattern -> `commit acl @ver`), which swaps the whole
    list at once (internal #37). The previous `clear acl` then one `add acl`
    per pattern, run every 30 s even with nothing changed, left a window
    in which bump/splice domains matched nothing and HAProxy relayed
    their connections straight out, bypassing Squid. Nothing is pushed
    when the live list already matches. Every pattern is escaped for
    HAProxy's CLI parser and every reply checked (internal #50)."""
    _atomic_write_lines(file_path, desired_patterns)
    live_patterns = _live_acl_patterns(client, file_path)
    if live_patterns == desired_patterns:
        return
    if set(desired_patterns) - set(live_patterns):
        # Before the commit, so a failure after it still leaves the cut owed.
        _cut_pending.add(client.socket_path)
    reply = client.command(f"prepare acl {file_path}").strip()
    match = re.fullmatch(r"New version created: (\d+)", reply)
    if match is None:
        raise HAProxyAdminError(f"HAProxy rejected `prepare acl {file_path}`: {reply}")
    version = match.group(1)
    for pattern in desired_patterns:
        client.command_ok(f"add acl @{version} {file_path} {escape_cli_arg(pattern)}")
    client.command_ok(f"commit acl @{version} {file_path}")
    log.info("sni_router_sync: %s updated (%d patterns)", file_path, len(desired_patterns))


def _cut_passthrough_connections(client: HAProxyAdminClient) -> None:
    """Closes every connection sni-router is relaying straight out, when
    a list gained a pattern since they were opened (this module's
    docstring). All of them, not only the ones to the new domain: HAProxy
    can end a server's sessions, not pick them by SNI, and a session
    shows only the address it went to, which a CDN shares between sites.
    The cost is one reconnect for SSL-Bump devices when a bump or splice
    domain is added or an integration is switched on. Connections that
    already go through Squid are left alone. Stays owed until it works."""
    if client.socket_path not in _cut_pending:
        return
    client.command_ok(CUT_PASSTHROUGH_COMMAND)
    _cut_pending.discard(client.socket_path)
    log.info("sni_router_sync: a domain was added; closed the open pass-through connections")


def _check_ech_strip_divergence(
    conn: sqlite3.Connection, adguard_url: str, adguard_username: str, adguard_password: str
) -> None:
    """For each mode='bump' domain adguard_sync.build_ech_strip_rules()
    currently says SHOULD have an active ECH-strip rule (at least one
    eligible device authorized for it), confirms that exact rule text
    is present in AdGuard's LIVE custom rules right now -- catching a
    regression at its root (the DNS-side ECH-strip mechanism itself)
    instead of waiting to infer it later from a Squid-side forgery-kill
    or, under sni-router, a silent bypass (see this module's own
    KNOWN_ECH_PLACEHOLDER_PATTERNS docstring for why that safety net
    alone isn't trusted as the sole mitigation -- it only covers
    CURRENTLY-known placeholder strings, not a future one). Reuses
    adguard_sync.build_ech_strip_rules()/adguard_client.get_custom_rules()
    directly rather than re-deriving either.

    Best-effort: any AdGuardError here is logged and skipped, never
    allowed to fail the rest of this sync cycle -- the domain-list sync
    in sync_once() is this module's real job; this check is a bonus
    safety net on top of it, not a precondition for it.
    """
    try:
        expected_rules = adguard_sync.build_ech_strip_rules(conn)
        if not expected_rules:
            return
        current_rules = set(adguard_client.get_custom_rules(adguard_url, adguard_username, adguard_password))
    except adguard_client.AdGuardError as exc:
        log.warning("sni_router_sync: couldn't check ECH-strip rule status: %s", exc)
        return

    missing = [rule for rule in expected_rules if rule not in current_rules]
    if missing:
        system_events.log_event(
            conn,
            "sni_router_ech_check",
            "error",
            f"{len(missing)} expected ECH-strip rule(s) missing from AdGuard's live "
            "rules -- a bump-mode domain may be ECH-fronted with no strip rule active",
            detail="; ".join(missing),
        )


def sync_once(
    conn: sqlite3.Connection,
    admin_socket_path: str = DEFAULT_ADMIN_SOCKET_PATH,
    config_dir: str = DEFAULT_CONFIG_DIR,
    adguard_url: str | None = None,
    adguard_username: str | None = None,
    adguard_password: str | None = None,
) -> int:
    """One full sync cycle. Returns the number of bump/splice domain
    patterns currently pushed to sni-router.

    adguard_url/adguard_username/adguard_password are optional -- when
    all three are given, also runs the ECH-strip divergence check (see
    _check_ech_strip_divergence above); when any is missing, that check
    is silently skipped. This function's core job (syncing the domain
    list to HAProxy) has nothing to do with AdGuard at all.
    """
    raw_patterns = _fetch_bump_or_splice_patterns(conn)
    client = HAProxyAdminClient(admin_socket_path)

    _reconcile_acl_file(
        client,
        file_path=f"{config_dir}/bump_splice_domains.lst",
        desired_patterns=_acl_patterns_for_domains(raw_patterns),
    )
    _reconcile_acl_file(
        client,
        file_path=f"{config_dir}/ech_placeholders.lst",
        desired_patterns=list(KNOWN_ECH_PLACEHOLDER_PATTERNS),
    )
    _cut_passthrough_connections(client)

    _capture_backend_stats(conn, client)

    if adguard_url and adguard_username and adguard_password:
        _check_ech_strip_divergence(conn, adguard_url, adguard_username, adguard_password)

    # Last, so the domain sync above still happens when this fails. Its own
    # status, not this cycle's: the domain list is in sync either way, and
    # the Health page must say it's the relay that's broken, not the list.
    try:
        _check_relay_prerequisites()
    except SniRouterRelayError as exc:
        _record_relay_problem(conn, str(exc))
    else:
        _record_relay_problem(conn, None)

    return len(raw_patterns)


def _record_relay_problem(conn: sqlite3.Connection, problem: str | None) -> None:
    """Stores the relay prerequisite problem (None = all good) in the
    RELAY_PROBLEM_SETTING row the Health page reads, and logs a system
    event only when it appears, changes or clears -- not every 30s."""
    previous = db.get_setting(conn, RELAY_PROBLEM_SETTING)
    if problem == previous:
        return
    if problem is None:
        conn.execute("DELETE FROM settings WHERE key = ?", (RELAY_PROBLEM_SETTING,))
        system_events.log_event(conn, "sni_router_relay", "recovery", "sni-router's Squid relay prerequisites are back")
    else:
        db.set_setting(conn, RELAY_PROBLEM_SETTING, problem)
        system_events.log_event(conn, "sni_router_relay", "error", problem)


def _capture_backend_stats(conn: sqlite3.Connection, client: HAProxyAdminClient) -> None:
    """Best-effort `show stat` snapshot, stored as plain `settings` rows
    (`sni_router_stat_squid_backend`/`sni_router_stat_direct_backend`)
    for the dashboard's Health page to display -- see
    dashboard/dashboard.py's own _sni_router_live_stats() docstring for
    why the dashboard reads this stored snapshot instead of connecting
    to the admin socket directly (it runs as an unprivileged user with
    no reason to have `level admin` access of its own).

    Deliberately swallows any failure (a malformed response, a
    momentarily unreachable socket) rather than letting it fail the
    rest of this sync cycle -- this is a bonus display on top of the
    real domain-list sync above, never a correctness requirement."""
    try:
        raw = client.command("show stat")
        rows = list(csv.reader(raw.splitlines()))
        if not rows or not rows[0]:
            return
        header = list(rows[0])
        header[0] = header[0].lstrip("# ")
        column = {name: i for i, name in enumerate(header)}
        pxname_i, svname_i, stot_i = column["pxname"], column["svname"], column["stot"]
        for row in rows[1:]:
            if len(row) <= max(pxname_i, svname_i, stot_i):
                continue
            if row[svname_i] != "BACKEND":
                continue
            if row[pxname_i] == "squid_backend":
                db.set_setting(conn, "sni_router_stat_squid_backend", str(int(row[stot_i] or 0)))
            elif row[pxname_i] == "direct_backend":
                db.set_setting(conn, "sni_router_stat_direct_backend", str(int(row[stot_i] or 0)))
    except (HAProxyAdminError, ValueError, KeyError, IndexError) as exc:
        log.warning("sni_router_sync: couldn't capture backend stats: %s", exc)


def run_loop(
    interval: float,
    admin_socket_path: str = DEFAULT_ADMIN_SOCKET_PATH,
    config_dir: str = DEFAULT_CONFIG_DIR,
    adguard_url: str | None = None,
    adguard_username: str | None = None,
    adguard_password: str | None = None,
    on_error: Callable[[Exception], None] | None = None,
    on_success: Callable[[], None] | None = None,
) -> PeriodicTask:
    """Starts sync_once() running on a fixed interval, on its own
    background thread, until the returned PeriodicTask.stop() is
    called -- same shape as controller/adguard_sync.py's own run_loop(),
    including opening its own DB connection lazily on the background
    thread (sqlite3.Connection objects are only usable from the thread
    that created them).

    Reports to `interception_runtime` (health.report_sni_router_healthy()/
    report_sni_router_fail_open()) on every cycle, in addition to
    whatever on_error/on_success does -- HAProxy can't self-report to
    that table the way nftables-manager's own Go process does for its
    own nft_mode columns, so this task reports on its behalf. The
    exception is re-raised after recording health so on_error's own
    system_events reporting (see controller/main.py's _events()) still
    fires too -- the two mechanisms are complementary, not alternatives.
    """
    state: dict = {}

    def task() -> None:
        conn = state.get("conn")
        if conn is None:
            conn = db.get_conn()
            db.init_db_once(conn)
            state["conn"] = conn
        try:
            sync_once(
                conn,
                admin_socket_path,
                config_dir,
                adguard_url=adguard_url,
                adguard_username=adguard_username,
                adguard_password=adguard_password,
            )
        except Exception as exc:
            health.report_sni_router_fail_open(conn, str(exc))
            raise
        else:
            health.report_sni_router_healthy(conn)

    pt = PeriodicTask(interval, task, on_error=on_error, on_success=on_success, thread_name="sni-router-sync")
    pt.start()
    return pt
