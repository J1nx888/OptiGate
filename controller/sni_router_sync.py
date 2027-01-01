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
   domains at the SNI layer (a backstop against DNS-tier bypass, e.g.
   DNS-over-HTTPS, which controller/dns_rules.py's AntiDohRules only
   narrows) that must keep reaching Squid. Deliberately UNSCOPED by
   user/device/group, unlike the DNS policy's own per-client rules:
   sni-router's only job is "could this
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
   of silently bypassing Squid if the DNS-side ECH strip
   (dns_rules.EchStripRules: every name's HTTPS record, withheld by the
   OptiGate DNS App from the devices sent here) ever regresses.

Same idempotent full-reconcile shape as everywhere else in this
codebase (phase3/nftables-manager's flush-before-re-add,
controller/dns_policy.py's whole-file rewrite): every cycle recomputes the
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
import re
import sqlite3
import subprocess
from pathlib import Path
from typing import Callable

import db
import health
import matching
import system_events
from atomic_file import AtomicFile
from haproxy_admin_client import DEFAULT_ADMIN_SOCKET_PATH, HAProxyAdminClient, HAProxyAdminError, escape_cli_arg
from periodic import PeriodicTask
from portable_regex import PortableRegex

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
_RELAY_EVENT_SOURCE = "sni_router_relay"
# The site rules left out of the list, for the Health page (absent = none).
LEFT_OUT_SETTING = "sni_router_left_out_rules"
_LEFT_OUT_EVENT_SOURCE = "sni_router_rules"
# How many of them the Health page and the event name.
_LEFT_OUT_NAMED = 5

# A name may end in dots and still reach the same site.
_TRAILING_DOTS = r"\.*"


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
    happens to it once it does.

    A name's trailing dots are allowed for here alone: Python compares
    names without them, and HAProxy matches the SNI as the device sent it,
    so `youtube.com.` used to be relayed past Squid (internal #823).

    Only for patterns PortableRegex accepts: HAProxy refuses the whole list,
    every cycle and at its next start, over one it can't read (internal #823) or
    one holding a control character (internal #463)."""
    pushable = []
    for pattern in raw_patterns:
        whole_name = matching.domain_suffix_regex_body(pattern).removesuffix("$")
        pushable.append(f"(?i){whole_name}{_TRAILING_DOTS}$")
    return pushable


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
    # Atomic, so HAProxy restarting from its ACL `-f` file never reads half a list.
    AtomicFile(file_path).write_lines(desired_patterns)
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


def sync_once(
    conn: sqlite3.Connection,
    admin_socket_path: str = DEFAULT_ADMIN_SOCKET_PATH,
    config_dir: str = DEFAULT_CONFIG_DIR,
) -> int:
    """One full sync cycle. Returns the number of bump/splice domain
    patterns currently pushed to sni-router."""
    stored = _fetch_bump_or_splice_patterns(conn)
    raw_patterns = [pattern for pattern in stored if PortableRegex(pattern).is_portable()]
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
    _record_left_out(conn, [pattern for pattern in stored if pattern not in raw_patterns])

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


def _record_left_out(conn: sqlite3.Connection, patterns: list[str]) -> None:
    """Says which site rules aren't in the list: their sites are relayed past Squid's checks."""
    if not patterns:
        _record_problem(conn, LEFT_OUT_SETTING, _LEFT_OUT_EVENT_SOURCE, None, "Every site rule is in use again")
        return

    named = ", ".join(repr(pattern) for pattern in patterns[:_LEFT_OUT_NAMED])
    more = f" and {len(patterns) - _LEFT_OUT_NAMED} more" if len(patterns) > _LEFT_OUT_NAMED else ""
    _record_problem(
        conn, LEFT_OUT_SETTING, _LEFT_OUT_EVENT_SOURCE,
        f"Site rules OptiGate can't use, so their sites aren't checked: {named}{more}. Write them another way in Rules > Sites.",
        "Every site rule is in use again",
    )


def _record_relay_problem(conn: sqlite3.Connection, problem: str | None) -> None:
    _record_problem(
        conn, RELAY_PROBLEM_SETTING, _RELAY_EVENT_SOURCE, problem, "sni-router's Squid relay prerequisites are back",
    )


def _record_problem(
    conn: sqlite3.Connection, setting: str, source: str, problem: str | None, recovered: str,
) -> None:
    """Stores a problem (None = all good) in the settings row the Health
    page reads, and logs a system event only when it appears, changes or
    clears -- not every 30s."""
    previous = db.get_setting(conn, setting)
    if problem == previous:
        return
    if problem is None:
        conn.execute("DELETE FROM settings WHERE key = ?", (setting,))
        system_events.log_event(conn, source, "recovery", recovered)
    else:
        db.set_setting(conn, setting, problem)
        system_events.log_event(conn, source, "error", problem)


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
    on_error: Callable[[Exception], None] | None = None,
    on_success: Callable[[], None] | None = None,
) -> PeriodicTask:
    """Starts sync_once() running on a fixed interval, on its own
    background thread, until the returned PeriodicTask.stop() is
    called -- same shape as every other controller loop,
    including opening its own DB connection lazily on the background
    thread (sqlite3.Connection objects are only usable from the thread
    that created them).

    Reports to `interception_runtime` (health.report_sni_router_healthy()/
    report_sni_router_fail_open()) on every cycle, in addition to
    whatever on_error/on_success does -- HAProxy can't self-report to
    that table the way nftables-manager's own Go process does for its
    own nft_mode columns, so this task reports on its behalf. The
    exception is re-raised after recording health so on_error's own
    system_events reporting (see controller/background_tasks.py's LoopEvents) still
    fires too -- the two mechanisms are complementary, not alternatives.
    """
    def task(conn: sqlite3.Connection) -> None:
        try:
            sync_once(conn, admin_socket_path, config_dir)
        except Exception as exc:
            health.report_sni_router_fail_open(conn, str(exc))
            raise
        else:
            health.report_sni_router_healthy(conn)

    return PeriodicTask.with_connection(
        interval, task, thread_name="sni-router-sync", on_error=on_error, on_success=on_success
    )
