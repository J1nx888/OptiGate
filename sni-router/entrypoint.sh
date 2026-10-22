#!/bin/sh
set -eu

CONFIG_DIR=/config/sni_router
mkdir -p "$CONFIG_DIR"
# Its own volume (internal #82) starts out root-owned; the dashboard, running as
# the unprivileged `proxy` user (uid 13), writes stats-auth.cfg here.
chown 13:13 "$CONFIG_DIR"

DOMAIN_LIST="$CONFIG_DIR/bump_splice_domains.lst"
ECH_LIST="$CONFIG_DIR/ech_placeholders.lst"
STATS_AUTH="$CONFIG_DIR/stats-auth.cfg"

# Bootstrap the pattern files if this is a fresh volume. An empty
# bump/splice list is a safe, correct starting state -- direct_backend is
# the "no match" default anyway, and controller/sni_router_sync.py
# populates the real list within one cycle of starting. The ECH
# placeholder list ships with the one currently-known value so the safety
# net (see haproxy.cfg.template's own comment) is live from the very
# first boot, even before controller's first sync cycle completes.
[ -f "$DOMAIN_LIST" ] || : > "$DOMAIN_LIST"
if [ ! -f "$ECH_LIST" ]; then
  echo '^cloudflare-ech\.com$' > "$ECH_LIST"
fi

# Bootstrap a stats-auth file with an empty (zero-user) userlist if the
# dashboard has never set a password yet (see
# dashboard/sni_router_config_sync.py) -- haproxy needs SOME file at
# this path to start (it's loaded as a second -f below), and it needs
# to declare the `sni_router_stats_users` userlist by name at minimum:
# haproxy.cfg.template's own stats frontend references it via
# `http_auth(sni_router_stats_users)`, and confirmed live that a
# TRULY empty file (no userlist declared at all) is a fatal
# "unable to find userlist" config-parse error, not a harmless no-op.
# A userlist with zero `user` lines parses fine and, confirmed live,
# makes http_auth() always fail (no user can ever match), so the stats
# page correctly requires auth it's impossible to satisfy until a real
# password is set -- fails closed (no access at all) rather than the
# original design's fail-open (unauthenticated access) for this
# narrow first-boot window. Both are safe either way given
# HAPROXY_STATS_BIND's own loopback-only default, but failing closed
# is the better default on its own merits.
[ -f "$STATS_AUTH" ] || printf 'userlist sni_router_stats_users\n' > "$STATS_AUTH"
# Holds the admin password in plaintext once the dashboard writes it, so
# owner-only; also repairs a file an earlier version left 0644 (internal #67).
chmod 600 "$STATS_AUTH"

# ==========================================================
# Squid relay: redirect squid_backend's own outbound connections to
# Squid's intercept-mode https_port, and route Squid's replies back here.
# ==========================================================
# See haproxy.cfg.template's squid_backend comment and the internal development log's Bug
# 3b writeup (2026-09-21+) for the full history. squid_backend connects
# to the TRUE destination with `usesrc clientip`; the rules below catch
# exactly those connections and hand them to Squid, which recovers the
# true destination via SO_ORIGINAL_DST. Everything here is scoped so it
# can never touch any other traffic on the box:
#
# - Forward direction: matched by `fib saddr type != local` -- a
#   locally-generated packet whose source is NOT one of this box's own
#   addresses can only come from an IP_TRANSPARENT socket spoofing a
#   client, i.e. squid_backend. direct_backend and every other process
#   on the box send from a real local address and never match. (Two
#   earlier discriminators were ruled out live on the smoke-test VM: a
#   packet mark is never visible to a `nat`-hook chain for locally-
#   generated traffic on this platform, and HAProxy 2.6's `usesrc
#   clientip` ignores a `source <addr>:<low>-<high>` port range --
#   relays were seen leaving from ports 34745/43863.)
# - Reply direction: Squid's reply is addressed to the spoofed client
#   IP, which isn't configured on this box, so normal routing would send
#   it out onto the LAN. Only reply packets of conntrack-marked relay
#   connections get RELAY_REPLY_MARK, and only that mark is routed as
#   local via its own policy table. A route covering the whole LAN range
#   instead (tried first) makes every LAN address look local and breaks
#   the box's own traffic to its router and other devices.
#
# Host prerequisite, NOT settable from inside this container (/proc/sys
# is read-only here even with NET_ADMIN): net.ipv4.conf.all.
# route_localnet=1. The DNAT'd forward packet (spoofed LAN source ->
# 127.0.0.1) is dropped as martian without it -- confirmed live with a
# clean A/B. nic-tuning/optigate-nic-tuning.sh (installed by setup.sh)
# sets it at every boot; controller/sni_router_sync.py reports it on
# the Health page if it's ever missing.
SQUID_INTERCEPT_ADDR=127.0.0.1:3140
# Distinctive values, not the small numbers (1, 2, 100, 101...) other
# policy-routing setups on a host commonly use -- nftables-manager's own
# DOCKER-USER rule already uses ct mark 0x1, for example. Kept in sync
# with controller/sni_router_sync.py's own copies by
# tests/test_haproxy_conf_regressions.py.
RELAY_CT_MARK=0xc14
RELAY_REPLY_MARK=0xc15
RELAY_REPLY_TABLE=3140

# `table X` + `delete table X` + the full definition in one `nft -f`
# transaction: an atomic replace (create-if-missing makes the delete
# safe on first boot), so there's never a window with no relay rules.
# Mark chains run at `mangle + 10` so they act AFTER any other
# CONNMARK-restore rule on the box (common in multi-WAN setups, and left
# behind by this service's own pre-2026-09-21 design until a reboot),
# which would otherwise overwrite the reply mark with the conntrack mark.
# localnet_guard (internal #57): the relay needs route_localnet=1, which also
# turns off the kernel's drop of packets addressed to 127.0.0.0/8 arriving
# from the network -- making every 127.0.0.1-only service on the box
# (Squid's 3128/3140, AdGuard's admin API, the dashboard app, HAProxy
# stats) reachable from any LAN host that sends to 127.x directly. The
# relay's own traffic to 127.0.0.1 always arrives on lo, and nftables'
# redirects rewrite to the box's LAN address, not 127.x, so dropping
# 127.0.0.0/8 on every other interface restores the kernel's usual guard
# without touching either. Priority -300 (raw): before conntrack and NAT.
#
# The nat chain's priority is numeric (-100), not the `dstnat` name:
# Debian bookworm's nft 1.0.6 rejects the name on an output hook, which
# is fatal under `set -eu`. No comments inside the heredoc below: it's
# unquoted (for the variables), so backticks there run as commands.
apply_relay_nft() {
  nft -f - <<NFTEOF
table ip optigate_sni_relay
delete table ip optigate_sni_relay
table ip optigate_sni_relay {
    chain relay_mark_out {
        type route hook output priority mangle + 10;
        ct direction original fib saddr type != local tcp dport 443 ct mark set ${RELAY_CT_MARK}
        ct direction reply ct mark ${RELAY_CT_MARK} meta mark set ${RELAY_REPLY_MARK}
    }
    chain relay_mark_in {
        type filter hook prerouting priority mangle + 10;
        iif "lo" ct direction reply ct mark ${RELAY_CT_MARK} meta mark set ${RELAY_REPLY_MARK}
    }
    chain relay_nat {
        type nat hook output priority -100;
        fib saddr type != local tcp dport 443 dnat to ${SQUID_INTERCEPT_ADDR}
    }
    chain localnet_guard {
        type filter hook prerouting priority -300;
        iif != "lo" ip daddr 127.0.0.0/8 counter drop
    }
}
NFTEOF
}

# Re-asserts everything above; prints what it had to repair. The policy
# rule and route live in the host's routing tables, which a
# systemd-networkd restart wipes (confirmed live 2026-09-21: Ubuntu's
# own unattended-upgrades restarted networkd mid-session and silently
# broke the relay until this container restarted -- the internal development log, Bug 3a),
# so this runs at boot and then every 30s for the container's lifetime.
ensure_relay_routing() {
  if ! nft list table ip optigate_sni_relay >/dev/null 2>&1; then
    apply_relay_nft
    echo "sni-router: relay nft table was missing -- re-applied" >&2
  fi
  if ! ip rule show | grep -q "fwmark ${RELAY_REPLY_MARK} lookup ${RELAY_REPLY_TABLE}"; then
    ip rule add fwmark "$RELAY_REPLY_MARK" lookup "$RELAY_REPLY_TABLE"
    echo "sni-router: relay policy rule was missing -- re-added" >&2
  fi
  # `ip route show table N` prints 0.0.0.0/0 as "default".
  if ! ip route show table "$RELAY_REPLY_TABLE" | grep -q "^local default dev lo"; then
    ip route replace local 0.0.0.0/0 dev lo table "$RELAY_REPLY_TABLE"
    echo "sni-router: relay reply route was missing -- re-added" >&2
  fi
}

# The pre-2026-09-21 design's own policy rule/route (fwmark 0x2 ->
# table 100, "everything is local") is still present on a box that ran
# it and hasn't rebooted since. Remove exactly what it created -- not a
# flush of table 100, which other software on the host could be using.
if ip rule show | grep -q "fwmark 0x2 lookup 100"; then
  while ip rule show | grep -q "fwmark 0x2 lookup 100"; do
    ip rule del fwmark 0x2 lookup 100
  done
  ip route del local 0.0.0.0/0 dev lo table 100 2>/dev/null || true
  echo "sni-router: removed the pre-2026-09-21 relay's leftover policy rule/route" >&2
fi

apply_relay_nft
ip rule show | grep -q "fwmark ${RELAY_REPLY_MARK} lookup ${RELAY_REPLY_TABLE}" \
  || ip rule add fwmark "$RELAY_REPLY_MARK" lookup "$RELAY_REPLY_TABLE"
ip route replace local 0.0.0.0/0 dev lo table "$RELAY_REPLY_TABLE"

# Specifically `all`: confirmed live that all=1,lo=0 works and
# all=0,lo=1 does not.
if [ "$(cat /proc/sys/net/ipv4/conf/all/route_localnet 2>/dev/null || echo 0)" != 1 ]; then
  echo "sni-router: WARNING: net.ipv4.conf.all.route_localnet is 0 on this host --" \
       "Squid-bound HTTPS (bump/splice domains) from real devices will fail." \
       "Install nic-tuning/optigate-nic-tuning.sh (setup.sh does this) or run" \
       "'sysctl -w net.ipv4.conf.all.route_localnet=1'." >&2
fi

# A separate process, so it keeps running after the exec below replaces
# this shell with haproxy. `set +e`: one failed re-assert (e.g. a
# transient netlink error) must not end the loop.
( set +e; while sleep 30; do ensure_relay_routing; done ) &

# ==========================================================
# Render haproxy.cfg -- static template + the one dynamic value
# (HAPROXY_STATS_BIND) appended as its own frontend, same convention
# proxy/entrypoint.sh uses for its own conditional deny_info line rather
# than templating placeholders into the checked-in file.
# ==========================================================
cp /etc/haproxy/haproxy.cfg.template /etc/haproxy/haproxy.cfg
cat >> /etc/haproxy/haproxy.cfg <<EOF

# Escape hatch only -- see dashboard's own link and disclosure text
# (mirrors AdGuard's own ADGUARD_WEB_BIND pattern exactly, including its
# default). Loopback-only by default; the routine-use metrics this page
# would show are already surfaced directly on the dashboard's own Health
# page instead, so opening this is for deep debugging only.
frontend sni_router_stats
    mode http
    bind ${HAPROXY_STATS_BIND:-127.0.0.1}:8404
    stats enable
    stats uri /haproxy-stats
    stats refresh 30s
    # The actual credential lives in a userlist in \$STATS_AUTH (a
    # separate file, second -f below) -- referenced here by name only.
    # Confirmed live 2026-09-20 in production that a bare stats-auth
    # line in that second file does NOT work: HAProxy does not carry a
    # frontend section's context across a file boundary, and re-declaring
    # the SAME frontend a second time to continue it is a hard
    # duplicate-name error, not a continuation -- either way, a fatal
    # config-parse error that crash-looped this whole service the first
    # time a real (non-empty) credential was ever written. A userlist is
    # a different, independently-named section type, so declaring one in
    # the second file doesn't collide with anything here, and
    # http_auth() can reference it by name regardless of which -f file
    # actually declared it -- confirmed live via a real running instance
    # (401 with no/wrong credentials, 200 with the right ones) before
    # this fix shipped.
    acl sni_router_stats_authenticated http_auth(sni_router_stats_users)
    http-request auth realm sni_router_stats unless sni_router_stats_authenticated
EOF

# ==========================================================
# Stats-page login: checked at start, applied live when it changes (internal #132)
# ==========================================================
# The dashboard rewrites $STATS_AUTH when the admin password changes
# (dashboard/sni_router_config_sync.py). A watcher below notices within
# about 2 s, checks the new file with `haproxy -c`, and gracefully reloads
# HAProxy -- SIGUSR2 to the master (-W): a new worker takes over the
# listeners and the old one finishes its in-flight connections. A file
# HAProxy rejects is never loaded; the previous login stays in force.
# Each outcome goes to $STATS_STATUS as one line,
# "<applied|rejected> <sha256 of $STATS_AUTH> <UTC time> [detail]",
# which the dashboard reads to tell the admin (Settings message, Health
# page). No secrets in it: the file holds only a bcrypt hash, and this
# only its checksum.
STATS_STATUS="$CONFIG_DIR/stats-auth.status"
HAPROXY_CFG=/etc/haproxy/haproxy.cfg

stats_auth_sum() {
  sha256sum "$STATS_AUTH" 2>/dev/null | cut -d' ' -f1
}

write_stats_status() {  # <applied|rejected> <sha256> [detail]
  printf '%s %s %s %s\n' "$1" "$2" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${3:-}" > "$STATS_STATUS.tmp"
  chmod 644 "$STATS_STATUS.tmp"
  mv -f "$STATS_STATUS.tmp" "$STATS_STATUS"
}

# A stats login HAProxy can't parse must never keep the routing itself
# from starting -- that would take every bump-enabled device's HTTPS down
# over an optional debugging page. Only when the config parses with an
# empty userlist in its place (so the stats file really is the problem)
# is it set aside, and the stats page starts with no login at all (fails
# closed) until the admin password is saved again.
if ! check_output=$(haproxy -c -q -f "$HAPROXY_CFG" -f "$STATS_AUTH" 2>&1); then
  printf 'userlist sni_router_stats_users\n' > /tmp/empty-stats-auth.cfg
  if haproxy -c -q -f "$HAPROXY_CFG" -f /tmp/empty-stats-auth.cfg >/dev/null 2>&1; then
    echo "sni-router: WARNING: HAProxy rejected $STATS_AUTH; starting with no stats-page login." \
         "It was moved to $STATS_AUTH.rejected. HAProxy said:" >&2
    printf '%s\n' "$check_output" >&2
    mv -f "$STATS_AUTH" "$STATS_AUTH.rejected"
    cp /tmp/empty-stats-auth.cfg "$STATS_AUTH"
    # The dashboard's own file (it reads it back for the Health page).
    chown 13:13 "$STATS_AUTH"
    chmod 600 "$STATS_AUTH"
    # Recorded against the stand-in now in force, so the Health page
    # keeps saying the saved login isn't applied until it's saved again.
    write_stats_status rejected "$(stats_auth_sum)" "rejected at startup; set aside as stats-auth.cfg.rejected"
  fi
  rm -f /tmp/empty-stats-auth.cfg
fi
[ -f "$STATS_STATUS" ] && [ "$(cut -d' ' -f2 "$STATS_STATUS")" = "$(stats_auth_sum)" ] \
  || write_stats_status applied "$(stats_auth_sum)"

# `$$` is this shell's PID, which the exec below hands to the HAProxy
# master -- so this is the process to signal, whatever PID 1 is.
HAPROXY_MASTER_PID=$$
(
  set +e
  last_sum=$(stats_auth_sum)
  while sleep 2; do
    current_sum=$(stats_auth_sum)
    [ -n "$current_sum" ] && [ "$current_sum" != "$last_sum" ] || continue
    last_sum=$current_sum
    if check_output=$(haproxy -c -q -f "$HAPROXY_CFG" -f "$STATS_AUTH" 2>&1); then
      kill -USR2 "$HAPROXY_MASTER_PID"
      write_stats_status applied "$current_sum"
      echo "sni-router: stats-page login changed -- reloaded HAProxy to apply it" >&2
    else
      write_stats_status rejected "$current_sum" "HAProxy rejected the file; the previous login still applies"
      echo "sni-router: WARNING: HAProxy rejected the new $STATS_AUTH; keeping the previous login. HAProxy said:" >&2
      printf '%s\n' "$check_output" >&2
    fi
  done
) &

# Credentials live in their own file, loaded as a second -f, so a
# dashboard-triggered credential write (dashboard/sni_router_config_sync.py)
# never touches (or risks corrupting) the routing config above.
exec haproxy -W -f "$HAPROXY_CFG" -f "$STATS_AUTH"
