#!/bin/sh
set -eu

CONFIG_DIR=/config/sni_router
mkdir -p "$CONFIG_DIR"
# Root's alone: until internal #823 the dashboard wrote the stats page's login here,
# a hash of the admin password.
chown 0:0 "$CONFIG_DIR"
rm -f "$CONFIG_DIR"/stats-auth.cfg "$CONFIG_DIR"/stats-auth.cfg.* "$CONFIG_DIR"/stats-auth.status

DOMAIN_LIST="$CONFIG_DIR/bump_splice_domains.lst"
ECH_LIST="$CONFIG_DIR/ech_placeholders.lst"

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
# Technitium's API port (docker-compose.yml passes TECHNITIUM_API_PORT):
# localnet_guard below drops LAN packets addressed to it.
TECHNITIUM_API_PORT="${TECHNITIUM_API_PORT:-5380}"
case "$TECHNITIUM_API_PORT" in
  ''|*[!0-9]*) echo "sni-router: TECHNITIUM_API_PORT must be a port number" >&2; exit 1 ;;
esac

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
# (Squid's 3128/3140, Technitium's API, the dashboard app, HAProxy
# stats) reachable from any LAN host that sends to 127.x directly. The
# relay's own traffic to 127.0.0.1 always arrives on lo, and nftables'
# redirects rewrite to the box's LAN address, not 127.x, so dropping
# 127.0.0.0/8 on every other interface restores the kernel's usual guard
# without touching either. Priority -300 (raw): before conntrack and NAT.
# Its second rule drops LAN packets addressed to this box on Technitium's
# API port: the API must stay OptiGate-only even if Technitium ever listens
# beyond 127.0.0.1 (docs/server/technitium.md). `fib daddr type local`
# leaves forwarded traffic to that port on other hosts alone.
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
        iif != "lo" fib daddr type local tcp dport ${TECHNITIUM_API_PORT} counter drop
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
# Render haproxy.cfg: the static template, then the stats page
# ==========================================================
# The page's password is its own, new at every start, and only root in this
# container can read it: docker compose exec sni-router cat /etc/haproxy/stats-password
# It was the admin password until internal #823, which made the page a place to
# guess that one without any limit, over plain HTTP.
STATS_USER=optigate
STATS_PASSWORD_FILE=/etc/haproxy/stats-password
STATS_PASSWORD_LENGTH=32
umask 077
tr -dc 'A-Za-z0-9' < /dev/urandom | head -c "$STATS_PASSWORD_LENGTH" > "$STATS_PASSWORD_FILE"

HAPROXY_CFG=/etc/haproxy/haproxy.cfg
rm -f "$HAPROXY_CFG"
cp /etc/haproxy/haproxy.cfg.template "$HAPROXY_CFG"
cat >> "$HAPROXY_CFG" <<EOF

userlist sni_router_stats_users
    user $STATS_USER insecure-password $(cat "$STATS_PASSWORD_FILE")

# Escape hatch only -- see dashboard's own link and disclosure text
# (mirrors the dashboard's own DASHBOARD_BIND pattern exactly, including its
# default). Loopback-only by default; the routine-use metrics this page
# would show are already surfaced directly on the dashboard's own Health
# page instead, so opening this is for deep debugging only.
frontend sni_router_stats
    mode http
    bind ${HAPROXY_STATS_BIND:-127.0.0.1}:8404
    stats enable
    stats uri /haproxy-stats
    stats refresh 30s
    acl sni_router_stats_authenticated http_auth(sni_router_stats_users)
    http-request auth realm sni_router_stats unless sni_router_stats_authenticated
EOF

exec haproxy -W -f "$HAPROXY_CFG"
