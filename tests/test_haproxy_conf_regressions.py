"""Regression tests for sni-router/haproxy.cfg.template's own
text/structure -- HAProxy's own ACL/TPROXY semantics aren't something a
pure Python unit test can catch, so these tests check the rendered
config directly instead, same style test_squid_conf_regressions.py
already uses for proxy/squid.conf.template.

Covers the load-bearing design decisions from this feature's own Phase
0 live-verification pass and the 2026-09-21+ Bug 3b redesign (see
the internal development log): client-IP spoofing (not PROXY protocol) to Squid, a
`transparent` frontend bind (needed for set-dst/set-dst-port to actually
recover SO_ORIGINAL_DST), an AF_UNIX (not TCP) admin socket restricted
to root, and entrypoint.sh's narrowly-scoped relay rules.
"""
from __future__ import annotations

import re
from pathlib import Path

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "sni-router" / "haproxy.cfg.template"
ENTRYPOINT_PATH = Path(__file__).resolve().parent.parent / "sni-router" / "entrypoint.sh"


def _text() -> str:
    return TEMPLATE_PATH.read_text()


def _entrypoint_text() -> str:
    return ENTRYPOINT_PATH.read_text()


def test_frontend_binds_port_3130_transparent():
    # nftables redirects bump_v4's tcp/443 here -- and `transparent` is
    # what makes set-dst/set-dst-port below actually perform
    # SO_ORIGINAL_DST recovery instead of returning this frontend's own
    # bind address (confirmed live 2026-09-19, see the internal development log).
    assert re.search(r"^\s*bind\s+:3130\s+transparent\s*$", _text(), re.MULTILINE)


def test_inspects_for_a_full_tls_clienthello_before_routing():
    text = _text()
    assert re.search(r"^\s*tcp-request\s+inspect-delay\s+\d+s\s*$", text, re.MULTILINE)
    assert "req.ssl_hello_type 1" in text


def test_recovers_original_destination_in_the_frontend():
    """Shared by both backends as of the Bug 3b redesign (2026-09-21+) --
    squid_backend now reads this too, not just direct_backend -- see
    test_squid_backend_uses_dynamic_destination_not_a_fixed_address."""
    text = _text()
    assert re.search(r"^\s*tcp-request content set-dst dst\s*$", text, re.MULTILINE)
    assert re.search(r"^\s*tcp-request content set-dst-port dst_port\s*$", text, re.MULTILINE)


def test_domain_and_ech_acls_are_file_backed_case_insensitive_regex():
    text = _text()
    assert re.search(
        r"acl\s+is_bump_or_splice_domain\s+req\.ssl_sni,lower\s+-m\s+reg\s+"
        r"-f\s+/config/sni_router/bump_splice_domains\.lst",
        text,
    )
    assert re.search(
        r"acl\s+is_ech_placeholder\s+req\.ssl_sni,lower\s+-m\s+reg\s+"
        r"-f\s+/config/sni_router/ech_placeholders\.lst",
        text,
    )


def test_both_acls_route_to_squid_backend():
    match = re.search(r"^\s*use_backend\s+squid_backend\s+if\s+(.+)$", _text(), re.MULTILINE)
    assert match, "expected a use_backend line routing to squid_backend"
    condition = match.group(1)
    assert "is_bump_or_splice_domain" in condition
    assert "is_ech_placeholder" in condition


def test_default_backend_is_direct_passthrough():
    assert re.search(r"^\s*default_backend\s+direct_backend\s*$", _text(), re.MULTILINE)


def test_squid_backend_uses_dynamic_destination_not_a_fixed_address():
    """Confirmed live on the smoke-test VM, 2026-09-21 (Bug 3b): a fixed
    `server squid 127.0.0.1:3140 ...` here made Squid's own client-side
    code build an internal "fake CONNECT" request addressed to that
    literal address for every intercepted ssl-bump connection, since
    that really was the only destination this backend ever conveyed --
    tripping Squid's own `deny CONNECT !SSL_ports` safety rule (wrong
    port) before ssl_bump/authz_check ever ran, and, if that check were
    ever loosened instead, making Squid try to fulfill the fake CONNECT
    by connecting back to itself and leaking file descriptors. The fix:
    this backend now uses the same dynamic "0.0.0.0:0" placeholder
    direct_backend already does (filled in per-connection by the
    frontend's own set-dst/set-dst-port), so HAProxy's outbound
    connection targets the TRUE destination and a dedicated `nft`
    redirect (see sni-router/entrypoint.sh) hands it to Squid's
    `intercept`-mode https_port instead, which recovers that true
    destination via SO_ORIGINAL_DST -- see haproxy.cfg.template's own
    squid_backend comment for the full mechanism."""
    text = _text()
    match = re.search(r"^\s*server\s+squid\s+(\S+)\s+", text, re.MULTILINE)
    assert match, "expected a 'server squid ...' line in squid_backend"
    assert match.group(1) == "0.0.0.0:0", "squid_backend's server address must stay the dynamic placeholder"
    assert "send-proxy" not in text
    assert "require-proxy-header" not in text


def test_squid_backend_spoofs_the_client_ip():
    """`usesrc clientip` keeps Squid's %>a-based device-identity
    resolution working, and the spoofed (non-local) source address it
    produces is exactly what entrypoint.sh's `nft` redirect matches on.
    No port range: confirmed live that HAProxy 2.6 ignores
    `source <addr>:<low>-<high>` together with `usesrc clientip`."""
    assert re.search(
        r"^\s*server\s+squid\s+0\.0\.0\.0:0\s+source\s+0\.0\.0\.0\s+usesrc\s+clientip\s*$",
        _text(), re.MULTILINE,
    )


def test_direct_backend_does_not_spoof():
    """entrypoint.sh redirects every locally-generated tcp/443 packet with
    a NON-local source to Squid -- if direct_backend ever spoofed too,
    its traffic would be pulled into Squid, recreating the original
    forgery-check bug this service exists to fix."""
    match = re.search(r"^backend direct_backend\n(.*?)(?=^\S|\Z)", _text(), re.MULTILINE | re.DOTALL)
    assert match, "expected a direct_backend section"
    assert "usesrc" not in match.group(1)


# ==========================================================
# sni-router/entrypoint.sh's Squid relay (the internal development log, Bug 3b redesign)
# ==========================================================

def _shell_var(name: str) -> str:
    match = re.search(rf"^{name}=(\S+)$", _entrypoint_text(), re.MULTILINE)
    assert match, f"expected {name}=... in entrypoint.sh"
    return match.group(1)


def test_relay_redirects_only_spoofed_source_https_to_squid():
    text = _entrypoint_text()
    assert _shell_var("SQUID_INTERCEPT_ADDR") == "127.0.0.1:3140"
    assert re.search(
        r"^\s*fib saddr type != local tcp dport 443 dnat to \$\{SQUID_INTERCEPT_ADDR\}\s*$",
        text, re.MULTILINE,
    )
    # Ruled out live: a mark isn't visible to a nat-hook chain for
    # locally-generated traffic, and HAProxy ignores a source port range.
    assert "tcp sport" not in text
    for line in re.findall(r"^.*dnat to.*$", text, re.MULTILINE):
        assert "mark" not in line, line
    # Confirmed live: bookworm's nft 1.0.6 rejects `priority dstnat` on an
    # output hook, which would crash-loop this `set -eu` script at boot.
    assert "priority dstnat" not in text


def test_nft_heredoc_has_no_shell_substitutions_besides_variables():
    """The relay's nft heredoc is unquoted so ${VAR}s expand -- a backtick
    or $( in it runs as a command (seen live: `dstnat: not found`)."""
    body = re.search(r"<<NFTEOF\n(.*?)\nNFTEOF", _entrypoint_text(), re.DOTALL)
    assert body, "expected the relay nft heredoc"
    assert "`" not in body.group(1)
    assert "$(" not in body.group(1)


def test_reply_mark_is_only_set_on_reply_packets_of_relay_connections():
    """Setting the reply-path mark on the forward packet too makes the
    kernel route the real internet destination as local -- confirmed
    live (`Network unreachable`)."""
    text = _entrypoint_text()
    mark_sets = re.findall(r"^.*meta mark set \$\{RELAY_REPLY_MARK\}.*$", text, re.MULTILINE)
    assert len(mark_sets) == 2, "expected one output-hook and one prerouting-hook reply-mark rule"
    for line in mark_sets:
        assert "ct direction reply ct mark ${RELAY_CT_MARK}" in line


def test_no_local_route_outside_the_relay_policy_table():
    """A `local <LAN CIDR> dev lo` route in the main/local tables makes
    every LAN address look like this box itself and breaks its traffic
    to the real router and other devices -- the flaw found live in the
    first version of this redesign. The only local route this script
    adds must live in its own policy table, gated by the reply mark."""
    text = _entrypoint_text()
    adds = re.findall(r"^\s*ip route (?:add|replace) local .*$", text, re.MULTILINE)
    assert adds, "expected the reply-path route"
    for line in adds:
        assert 'table "$RELAY_REPLY_TABLE"' in line, line
    assert "LOCAL_NETWORK" not in text
    assert re.search(r'ip rule add fwmark "\$RELAY_REPLY_MARK" lookup "\$RELAY_REPLY_TABLE"', text)


def test_relay_routing_is_reasserted_for_the_containers_lifetime():
    """A systemd-networkd restart wipes the policy rule/route (confirmed
    live: Ubuntu's unattended-upgrades did it mid-session, the internal development log
    Bug 3a) -- a one-shot setup at boot isn't enough."""
    assert re.search(
        r"^\( set \+e; while sleep 30; do ensure_relay_routing; done \) &$",
        _entrypoint_text(), re.MULTILINE,
    )


def test_relay_mark_and_table_match_the_controller_health_check():
    import sni_router_sync

    assert int(_shell_var("RELAY_REPLY_MARK"), 16) == sni_router_sync.RELAY_REPLY_MARK
    assert int(_shell_var("RELAY_REPLY_TABLE")) == sni_router_sync.RELAY_REPLY_TABLE


def test_route_localnet_warning_checks_the_all_scope():
    """Confirmed live: all=1,lo=0 works and all=0,lo=1 does not."""
    assert "/proc/sys/net/ipv4/conf/all/route_localnet" in _entrypoint_text()


def test_direct_backend_server_is_the_dynamic_placeholder_address():
    # "0.0.0.0:0" is deliberate -- filled in per-connection by
    # set-dst/set-dst-port above, not a literal address to configure.
    assert re.search(r"^\s*server\s+passthrough\s+0\.0\.0\.0:0\s*$", _text(), re.MULTILINE)


def test_admin_socket_is_unix_not_tcp_and_restricted_to_root():
    text = _text()
    match = re.search(r"^\s*stats socket\s+(\S+)\s+mode\s+(\S+)\s+level\s+(\S+)\s*$", text, re.MULTILINE)
    assert match, "expected a 'stats socket ... mode ... level ...' line"
    path, mode, level = match.groups()
    assert path.startswith("/run/sni-router/"), "must be a filesystem (AF_UNIX) path on its own volume, not host:port"
    assert not re.match(r"^\d+\.\d+\.\d+\.\d+:\d+$", path), "must not be a TCP address"
    assert mode == "600", "root-only -- see the internal development log's design discussion for why this isn't loosened"
    assert level == "admin"


def test_static_template_never_configures_the_stats_page_itself():
    """The stats page (and its credential) are assembled at boot by
    sni-router/entrypoint.sh from the HAPROXY_STATS_BIND env var plus a
    separately-written stats-auth.cfg file -- deliberately NOT baked
    into this checked-in template, so a dashboard-triggered credential
    write never touches (or risks corrupting) the routing config here."""
    text = _text()
    assert "stats enable" not in text
    assert "stats auth" not in text
    assert "sni_router_stats" not in text


def test_stats_frontend_authenticates_via_a_userlist_not_a_bare_stats_auth_line():
    """Confirmed live in production 2026-09-20: a bare `stats auth
    user:pass` line written into stats-auth.cfg (loaded as a second -f
    argument) doesn't work at all -- HAProxy doesn't carry a frontend's
    section context across a file boundary, and re-declaring the SAME
    frontend name a second time to "continue" it is a hard duplicate-
    name error, not a continuation. Either way, a fatal config-parse
    error that crash-looped the whole service the first time a real
    credential was ever written. The fix: entrypoint.sh's own appended
    stats frontend authenticates via an ACL referencing a `userlist` by
    name (dashboard/sni_router_config_sync.py writes that userlist into
    the separate stats-auth.cfg file) -- a userlist is an independently
    named section type, so it can't collide with the frontend declared
    in the other file the way a same-named frontend does."""
    text = _entrypoint_text()
    assert "acl sni_router_stats_authenticated http_auth(sni_router_stats_users)" in text
    assert "http-request auth realm sni_router_stats unless sni_router_stats_authenticated" in text
    # The bare, broken form must never come back.
    assert "stats auth " not in text


def test_stats_auth_bootstrap_declares_a_userlist_not_a_truly_empty_file():
    """Confirmed live in production 2026-09-20: since haproxy.cfg.template's
    stats frontend references `sni_router_stats_users` via http_auth(),
    a stats-auth.cfg with NO userlist declared at all (the original
    bootstrap's truly-empty file, from before a password was ever set)
    is a fatal "unable to find userlist" config-parse error -- confirmed
    live to fail the exact same way a bare `stats auth` line did. The
    fix bootstraps a userlist declaration with zero users instead,
    which parses fine and, confirmed live, makes http_auth() always
    fail (no user can ever match) -- the stats page requires auth it's
    impossible to satisfy until a real password is set, rather than
    refusing to boot at all."""
    text = _entrypoint_text()
    assert "printf 'userlist sni_router_stats_users\\n' > \"$STATS_AUTH\"" in text


def test_entrypoint_drops_lan_packets_addressed_to_loopback():
    """internal #57: the relay needs route_localnet=1, which disables the
    kernel's drop of 127.0.0.0/8 traffic arriving from the network. The
    relay table must restore it for every interface except lo, before
    NAT, or every 127.0.0.1-only service is reachable from the LAN."""
    text = ENTRYPOINT_PATH.read_text(encoding="utf-8")
    assert "chain localnet_guard" in text
    assert re.search(r"type filter hook prerouting priority -300;", text)
    assert 'iif != "lo" ip daddr 127.0.0.0/8 counter drop' in text


def test_entrypoint_applies_a_changed_stats_login_by_graceful_reload():
    """internal #132: a watcher checks the new stats-auth.cfg with `haproxy -c`
    and only then sends SIGUSR2 to the master (the exec'd shell's PID),
    recording the outcome for the dashboard."""
    text = _entrypoint_text()
    watcher = text[text.index("HAPROXY_MASTER_PID=$$"):text.index('exec haproxy -W')]
    assert 'kill -USR2 "$HAPROXY_MASTER_PID"' in watcher
    assert watcher.index("haproxy -c -q") < watcher.index("kill -USR2")
    assert "write_stats_status applied" in watcher and "write_stats_status rejected" in watcher
    assert 'exec haproxy -W -f "$HAPROXY_CFG" -f "$STATS_AUTH"' in text


def test_entrypoint_never_lets_a_bad_stats_login_stop_haproxy_starting():
    text = _entrypoint_text()
    startup = text[text.index('if ! check_output=$(haproxy -c'):text.index("HAPROXY_MASTER_PID=$$")]
    assert 'mv -f "$STATS_AUTH" "$STATS_AUTH.rejected"' in startup
    assert "/tmp/empty-stats-auth.cfg" in startup


def test_the_controllers_cut_command_names_the_passthrough_server():
    """controller/sni_router_sync.py closes open pass-through connections
    by backend and server name (internal #172): renaming either here would turn
    that into a command HAProxy rejects."""
    import sys
    sys.path.insert(0, str(TEMPLATE_PATH.parent.parent / "controller"))
    import sni_router_sync

    assert sni_router_sync.CUT_PASSTHROUGH_COMMAND == "shutdown sessions server direct_backend/passthrough"
    assert re.search(r"^backend direct_backend\s*$", _text(), re.MULTILINE)
    assert re.search(r"^\s*server\s+passthrough\s", _text(), re.MULTILINE)
