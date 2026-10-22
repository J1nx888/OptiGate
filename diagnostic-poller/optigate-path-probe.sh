#!/bin/bash
# OptiGate path probe.
#
# Every 2 seconds this box pings the LAN gateway and a public address, and
# every 10 seconds opens a TCP connection to a public host and to Roblox, and
# logs what it saw. It runs from the box's own network stack (the box's own
# IP and MAC, out of the same NIC the intercepted traffic uses), so during an
# outage the log shows whether the box itself could still reach the gateway
# and the internet, and how long that took, second by second. It does not go
# through the interception forwarding path; it answers "is the box's own
# connectivity alive right now" when someone reports a drop.
#
# Written 2026-09-25 (the internal development log, "2026-09-25 evening"): the outages left no
# trace in any counter, and every diagnosis had to start from a person saying
# "it's down right now".
#
# Log: /var/log/optigate/path-probe.log, rotated at 20 MB, 3 old copies kept.
# Only trouble is logged per cycle (a failed probe, or a slow one); a healthy
# box writes one "SUM" line a minute:
#   2026-09-25T21:10:03.123Z SUM cycles=30 gw=0/30 avg=2.4 max=8.1 net=0/30 avg=14.2 max=22.0 tcp=0/6 max=48
#   2026-09-25T21:10:15.441Z BAD gw=LOSS net=15.2 tcp=FAIL rbx=51
# gw/net are ping round trips in ms ("LOSS" = no reply in 1s), tcp/rbx are
# TCP connect times in ms ("FAIL" = no connection in 2s). "0/30" = failed/total.
#
# Run by optigate-path-probe.service (Restart=always, at boot). Only ping,
# `getent` and bash's /dev/tcp are used: read-only, nothing is changed.

set -u
export TZ=UTC

LOG_DIR="${OG_PROBE_LOG_DIR:-/var/log/optigate}"
LOG="$LOG_DIR/path-probe.log"
MAX_SIZE=$((20 * 1024 * 1024))
KEEP=3
INTERVAL=2          # seconds between cycles
TCP_EVERY=5         # cycles, i.e. every 10 seconds
SUMMARY_EVERY=30    # cycles, i.e. once a minute
GW_SLOW_TENTHS=400  # a gateway ping slower than 40 ms is logged as BAD
NET_SLOW_TENTHS=1500 # a public ping slower than 150 ms is logged as BAD
TCP_SLOW_MS=800     # a TCP connect slower than 800 ms is logged as BAD
PUBLIC_PING="${OG_PROBE_PING_HOST:-1.1.1.1}"
PUBLIC_TCP="${OG_PROBE_TCP_HOST:-1.1.1.1}"
ROBLOX_HOST="${OG_PROBE_ROBLOX_HOST:-www.roblox.com}"

mkdir -p "$LOG_DIR"

# ping output on stdin -> REPLY = round trip in ms ("2.13"), or "LOSS".
parse_ping_ms() {
  local line
  REPLY="LOSS"
  while IFS= read -r line; do
    if [[ $line =~ time=([0-9]+(\.[0-9]+)?)\ *ms ]]; then
      REPLY=${BASH_REMATCH[1]}
      return 0
    fi
  done
}

# "2.13" -> 21 (tenths of a millisecond); anything else ("LOSS") -> -1.
to_tenths() {
  local v=$1 int frac
  if [[ $v =~ ^[0-9]+(\.[0-9]+)?$ ]]; then
    int=${v%%.*}
    if [[ $v == *.* ]]; then frac=${v#*.}; frac=${frac:0:1}; else frac=0; fi
    REPLY=$((10#$int * 10 + 10#$frac))
  else
    REPLY=-1
  fi
}

# 84 -> "8.4"
fmt_tenths() {
  REPLY="$(($1 / 10)).$(($1 % 10))"
}

# Ping $1 once: REPLY = ms or "LOSS".
ping_ms() {
  local out
  out=$(ping -n -c 1 -W 1 "$1" 2>/dev/null)
  parse_ping_ms <<< "$out"
}

# TCP connect to $1:$2: REPLY = ms or "FAIL".
tcp_ms() {
  local t0=${EPOCHREALTIME//[!0-9]/} t1
  if timeout 2 bash -c "exec 3<>/dev/tcp/$1/$2" 2>/dev/null; then
    t1=${EPOCHREALTIME//[!0-9]/}
    REPLY=$(((t1 - t0) / 1000))
  else
    REPLY="FAIL"
  fi
}

stamp() {
  local us=${EPOCHREALTIME//[!0-9]/}
  printf -v REPLY '%(%Y-%m-%dT%H:%M:%S)T.%sZ' "${us:0:-6}" "${us: -6:3}"
}

rotate() {
  local size
  size=$(stat -c%s "$LOG" 2>/dev/null || echo 0)
  if [ "$size" -gt "$MAX_SIZE" ]; then
    for i in $(seq $((KEEP - 1)) -1 1); do
      [ -f "$LOG.$i" ] && mv -f "$LOG.$i" "$LOG.$((i + 1))"
    done
    mv -f "$LOG" "$LOG.1"
  fi
}

# Sourced by the tests to exercise the functions above without starting the loop.
[ "${OG_PROBE_LIB:-}" = 1 ] && return 0

gateway=""
rbx_ip=""
n=0
# per-minute totals (ping times in tenths of a ms)
gw_fail=0; gw_sum=0; gw_max=0; gw_ok=0
net_fail=0; net_sum=0; net_max=0; net_ok=0
tcp_fail=0; tcp_total=0; tcp_max=0
cycles=0
last_tcp="-"; last_rbx="-"

stamp
echo "$REPLY path probe started (ping $PUBLIC_PING, tcp $PUBLIC_TCP:443 and $ROBLOX_HOST:443, every ${INTERVAL}s)" >> "$LOG"

while true; do
  if [ $((n % SUMMARY_EVERY)) -eq 0 ]; then
    # Re-read the gateway and re-resolve Roblox each minute.
    gateway=$(ip route show default 2>/dev/null | awk '{print $3; exit}')
    rbx_ip=$(getent ahostsv4 "$ROBLOX_HOST" 2>/dev/null | awk 'NR==1{print $1}')
    rotate
  fi

  bad=0
  ping_ms "${gateway:-127.0.0.1}"; gw=$REPLY
  to_tenths "$gw"; gw_t=$REPLY
  if [ "$gw_t" -lt 0 ]; then gw_fail=$((gw_fail + 1)); bad=1
  else
    gw_ok=$((gw_ok + 1)); gw_sum=$((gw_sum + gw_t))
    [ "$gw_t" -gt "$gw_max" ] && gw_max=$gw_t
    [ "$gw_t" -gt "$GW_SLOW_TENTHS" ] && bad=1
  fi

  ping_ms "$PUBLIC_PING"; net=$REPLY
  to_tenths "$net"; net_t=$REPLY
  if [ "$net_t" -lt 0 ]; then net_fail=$((net_fail + 1)); bad=1
  else
    net_ok=$((net_ok + 1)); net_sum=$((net_sum + net_t))
    [ "$net_t" -gt "$net_max" ] && net_max=$net_t
    [ "$net_t" -gt "$NET_SLOW_TENTHS" ] && bad=1
  fi

  tcp_part=""
  if [ $((n % TCP_EVERY)) -eq 0 ]; then
    tcp_ms "$PUBLIC_TCP" 443; last_tcp=$REPLY
    if [ -n "$rbx_ip" ]; then tcp_ms "$rbx_ip" 443; last_rbx=$REPLY; else last_rbx="NODNS"; fi
    tcp_total=$((tcp_total + 1))
    for v in "$last_tcp" "$last_rbx"; do
      if [ "$v" = "FAIL" ]; then tcp_fail=$((tcp_fail + 1)); bad=1
      elif [[ $v =~ ^[0-9]+$ ]]; then
        [ "$v" -gt "$tcp_max" ] && tcp_max=$v
        [ "$v" -gt "$TCP_SLOW_MS" ] && bad=1
      fi
    done
    tcp_part=" tcp=$last_tcp rbx=$last_rbx"
  fi

  cycles=$((cycles + 1))
  if [ "$bad" = 1 ]; then
    stamp
    echo "$REPLY BAD gw=$gw net=$net$tcp_part" >> "$LOG"
  fi

  n=$((n + 1))
  if [ $((n % SUMMARY_EVERY)) -eq 0 ]; then
    gw_avg=0; [ "$gw_ok" -gt 0 ] && gw_avg=$((gw_sum / gw_ok))
    net_avg=0; [ "$net_ok" -gt 0 ] && net_avg=$((net_sum / net_ok))
    fmt_tenths "$gw_avg"; a=$REPLY; fmt_tenths "$gw_max"; b=$REPLY
    fmt_tenths "$net_avg"; c=$REPLY; fmt_tenths "$net_max"; d=$REPLY
    stamp
    echo "$REPLY SUM cycles=$cycles gw=$gw_fail/$cycles avg=$a max=$b net=$net_fail/$cycles avg=$c max=$d tcp=$tcp_fail/$((tcp_total * 2)) max=$tcp_max" >> "$LOG"
    gw_fail=0; gw_sum=0; gw_max=0; gw_ok=0
    net_fail=0; net_sum=0; net_max=0; net_ok=0
    tcp_fail=0; tcp_total=0; tcp_max=0; cycles=0
  fi
  sleep "$INTERVAL"
done
