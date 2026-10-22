#!/bin/bash
# OptiGate diagnostic poller (internal #32).
#
# Samples the counters that diagnosed this project's real intermittent
# network problems -- softnet backlog drops (/proc/net/softnet_stat), NIC
# rx_missed/rx_dropped/tx_errors, load average, and `conntrack -S`
# (invalid/insert_failed/drop) -- five times a second, and appends a line
# only when something changed, so a quiet box writes almost nothing and a
# problem shows up with sub-second timing. See the internal development log 2026-09-19/20/21:
# the ad-hoc ~/poller.sh this replaces caught the NIC backlog bottleneck and
# an 8-hour overnight outage, then silently died for 13 hours because
# nothing restarted or watched it.
#
# Run by optigate-diagnostic-poller.service (Restart=always, at boot). Every
# 10 seconds it also writes a heartbeat file the dashboard reads to show
# whether it's alive on the Health page and to log a system event when it
# stops (dashboard/diagnostic_poller_status.py).
#
# Log: /var/log/optigate/diagnostic-poller.log, rotated at 50 MB, 3 old
# copies kept (~200 MB max). `tail -f` it while reproducing a problem.
#
# Also recorded (added 2026-09-25 after three live outages on a gaming PC the NIC
# counters could not explain; see the internal development log):
#   fwd=IN/ACC/DFW/DROP  packets entering the IPv4 FORWARD chain, accepted by
#                        DOCKER-USER's `ct mark 0x1` rule, passed on to
#                        DOCKER-FORWARD, and the difference (packets that hit
#                        FORWARD's default drop). Lifetime totals: take deltas.
#   link=CC/STATE/SPEED/DUPLEX  carrier_changes, operstate, speed, duplex.
#   ctn=N                conntrack entries in use.
#   rxp/rxb/txp/txb=N    interface packet and byte counters (lifetime totals; take
#                        deltas). Bytes per packet in a burst tells bulk downloads
#                        (large frames) from small-packet floods; both counters
#                        flat for seconds means the NIC is stalled.
#   bql=N, rq=N          bytes in flight in the TX queue (BQL) and qdisc requeues
#                        (updated once a second): the TX side of a stall.
#   "flows ..." lines    every 5 seconds, only when it changes: per client IP,
#                        TCP SYN_SENT-unreplied count (syn), unreplied UDP to a
#                        unicast address (udp0), and forwarded flows with
#                        mark=0 (mark0). Flows terminated on the box itself
#                        (DNS redirect, Squid) and multicast/broadcast are left
#                        out. `flows -` means nothing to report.
#   "GAP ..." lines      a sample arrived more than 2 seconds late.
#
# Host tuning check (added 2026-09-25): every 10 seconds it also writes
# $STATE_DIR/tuning, one line per setting the box depends on ("NAME EXPECTED
# ACTUAL ok|BAD"): the conntrack sysctls, backlog/RFS, redirects, route_localnet,
# the NIC's RPS mask, offloads, interrupt coalescing and EEE. The dashboard reads
# it (dashboard/host_tuning_status.py), shows it on the Health page and records
# a system_events row when a setting drifts. It exists because after a
# power-cycle on 2026-09-25 two of these settings silently were not in effect
# for hours (the internal development log, "2026-09-25 night") and nothing noticed.
#
# The sampling loop uses bash builtins only (bash 5+, for EPOCHREALTIME),
# except `conntrack -S`, `nft list table`, run once a second, and
# `conntrack -L` + awk, run every 5 seconds: this box is the one being
# diagnosed for CPU and softirq pressure, so five samples a second must
# not add dozens of process spawns a second of its own.

set -u
export TZ=UTC

LOG_DIR="${OG_DIAG_LOG_DIR:-/var/log/optigate}"
STATE_DIR="${OG_DIAG_STATE_DIR:-/var/lib/optigate/diagnostics}"
LOG="$LOG_DIR/diagnostic-poller.log"
HEARTBEAT="$STATE_DIR/heartbeat"
MAX_SIZE=$((50 * 1024 * 1024))
KEEP=3
INTERVAL=0.2
HEARTBEAT_EVERY=50 # samples, i.e. every 10 seconds
CONNTRACK_EVERY=5  # samples, i.e. once a second
FLOWS_EVERY=25     # samples, i.e. every 5 seconds
GAP_US=2000000     # a sample this late (microseconds) is logged as a GAP

mkdir -p "$LOG_DIR" "$STATE_DIR"

# Same auto-detection as nic-tuning/optigate-nic-tuning.sh: the interface
# carrying the default route.
detect_iface() {
  ip route get 1.1.1.1 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n1
}

# The readers below set REPLY instead of printing, so calling them needs
# no $(...) subshell.
read_stat() {
  if ! { read -r REPLY < "/sys/class/net/$iface/statistics/$1"; } 2>/dev/null; then
    REPLY="?"
  fi
}

# Reads `nft list table ip filter` on stdin and sets REPLY to
# "IN/ACC/DFW/DROP" (see the header), or "-" if the chains aren't there.
parse_forward_counters() {
  local line chain="" in="" acc="" dfw="" pk
  while IFS= read -r line; do
    case $line in
      *"chain "*"{"*) chain=${line#*chain }; chain=${chain%% *} ;;
    esac
    if [[ $line =~ counter\ packets\ ([0-9]+) ]]; then
      pk=${BASH_REMATCH[1]}
      case "$chain:$line" in
        FORWARD:*"jump DOCKER-USER"*) in=$pk ;;
        FORWARD:*"jump DOCKER-FORWARD"*) dfw=$pk ;;
        DOCKER-USER:*"ct mark 0x00000001"*) acc=$pk ;;
      esac
    fi
  done
  if [ -z "$in" ]; then
    REPLY="-"
  elif [ -n "$acc" ] && [ -n "$dfw" ]; then
    REPLY="$in/$acc/$dfw/$((in - acc - dfw))"
  else
    REPLY="$in/${acc:--}/${dfw:--}/-"
  fi
}

# Reads `conntrack -L` on stdin; $1 is the box's own addresses, each wrapped
# in spaces (" 127.0.0.1 192.168.1.200 "). Prints "IP:syn=N,udp0=N,mark0=N"
# for every client with something to report, or "-".
summarize_flows() {
  awk -v locals="$1" '
    {
      proto = $1; state = ""; n = 0; unrep = 0; mark = ""
      s1 = ""; s2 = ""; d1 = ""
      if (proto == "tcp") state = $4
      for (i = 1; i <= NF; i++) {
        f = $i
        if (f ~ /^src=/) { n++; if (n == 1) s1 = substr(f, 5); else if (n == 2) s2 = substr(f, 5) }
        else if (f ~ /^dst=/ && d1 == "") d1 = substr(f, 5)
        else if (f == "[UNREPLIED]") unrep = 1
        else if (f ~ /^mark=/) mark = substr(f, 6)
      }
      if (s1 == "" || index(s1, ":") > 0) next
      if (index(locals, " " s1 " ") > 0 || index(locals, " " s2 " ") > 0) next
      if (d1 ~ /^(22[4-9]|23[0-9])\./ || d1 == "255.255.255.255" || d1 ~ /\.255$/) next
      seen[s1] = 1
      if (proto == "tcp" && state == "SYN_SENT" && unrep) syn[s1]++
      else if (proto == "udp" && unrep) u0[s1]++
      if (mark == "0") m0[s1]++
    }
    END {
      out = ""
      for (c in seen) if (syn[c] + u0[c] + m0[c] > 0)
        out = out sprintf("%s:syn=%d,udp0=%d,mark0=%d ", c, syn[c], u0[c], m0[c])
      if (out == "") out = "-"
      sub(/ $/, "", out)
      print out
    }'
}

# The box's own IPv4 addresses, each followed by a space (for summarize_flows).
read_local_addrs() {
  local addr
  REPLY=" 127.0.0.1 "
  while read -r _ _ _ addr _; do
    REPLY+="${addr%%/*} "
  done < <(ip -4 -o addr show 2>/dev/null)
}

# Reads `tc -s qdisc show dev X` on stdin; sets REPLY to the root qdisc's requeue
# count, or "?".
parse_requeues() {
  local line
  REPLY="?"
  while IFS= read -r line; do
    if [[ $line =~ requeues\ ([0-9]+) ]]; then
      REPLY=${BASH_REMATCH[1]}
      return 0
    fi
  done
}

# "carrier_changes/operstate/speed/duplex", "?" for anything unreadable.
read_link() {
  local f v out=""
  for f in carrier_changes operstate speed duplex; do
    if ! { read -r v < "/sys/class/net/$iface/$f"; } 2>/dev/null; then v="?"; fi
    out+="$v/"
  done
  REPLY=${out%/}
}

# ---- host tuning check -------------------------------------------------
# The values the box depends on. Keep in step with nic-tuning/optigate-nic-tuning.sh
# and conntrack-tuning/*.conf (tests/test_diagnostic_poller.py checks the conntrack pair).
TUNING_SYSCTLS=(
  "net.netfilter.nf_conntrack_tcp_be_liberal=1"
  "net.netfilter.nf_conntrack_checksum=0"
  "net.core.netdev_max_backlog=5000"
  "net.core.rps_sock_flow_entries=32768"
  "net.ipv4.conf.all.route_localnet=1"
  "net.ipv4.conf.all.send_redirects=0"
  "net.ipv4.conf.default.send_redirects=0"
)
TUNING_ETHTOOL_EVERY=6  # heartbeats, i.e. the ethtool-based checks run every minute

# NAME EXPECTED ACTUAL -> REPLY "NAME EXPECTED ACTUAL ok|BAD".
tuning_line() {
  if [ "$2" = "$3" ]; then REPLY="$1 $2 $3 ok"; else REPLY="$1 $2 $3 BAD"; fi
}

# sysctl name -> REPLY = current value ("?" if the key does not exist, e.g. nf_conntrack not loaded).
read_sysctl() {
  local path="/proc/sys/${1//.//}"
  if ! { read -r REPLY < "$path"; } 2>/dev/null; then REPLY="?"; fi
}

# Reads one cpufreq attribute across every core -> REPLY = the common value, "mixed" if cores differ,
# "?" if the host exposes none (VM, no cpufreq driver).
read_cpufreq() {
  local f v first="" mixed=0
  for f in /sys/devices/system/cpu/cpu[0-9]*/cpufreq/"$1"; do
    { read -r v < "$f"; } 2>/dev/null || continue
    if [ -z "$first" ]; then first=$v; elif [ "$v" != "$first" ]; then mixed=1; fi
  done
  if [ -z "$first" ]; then REPLY="?"; elif [ "$mixed" = 1 ]; then REPLY="mixed"; else REPLY=$first; fi
}

# `ethtool -k` on stdin, $1 = feature name -> REPLY "on" | "off" | "?".
parse_ethtool_feature() {
  local line
  REPLY="?"
  while IFS= read -r line; do
    if [[ $line =~ ^$1:\ (on|off) ]]; then REPLY=${BASH_REMATCH[1]}; return 0; fi
  done
}

# `ethtool -c` on stdin, $1 = "rx-usecs" | "rx-frames" -> REPLY = the number or "?".
parse_ethtool_coalesce() {
  local line
  REPLY="?"
  while IFS= read -r line; do
    if [[ $line =~ ^$1:[[:space:]]+([0-9]+) ]]; then REPLY=${BASH_REMATCH[1]}; return 0; fi
  done
}

# `ethtool --show-eee` on stdin -> REPLY "disabled" | "enabled" | "?".
parse_ethtool_eee() {
  local line
  REPLY="?"
  while IFS= read -r line; do
    if [[ $line =~ EEE\ status:\ (disabled|enabled) ]]; then REPLY=${BASH_REMATCH[1]}; return 0; fi
  done
}

# Builds the whole report on stdout (first line "<epoch> <ISO time>"); $1 = interface,
# $2 = 1 to also run the ethtool-based checks (else the cached lines in $tuning_eth are reused).
tuning_report() {
  local pair key want got mask want_mask out
  printf '%s %s\n' "$EPOCHSECONDS" "${beat_iso:-unknown}"
  for pair in "${TUNING_SYSCTLS[@]}"; do
    key=${pair%%=*}; want=${pair#*=}
    read_sysctl "$key"; tuning_line "$key" "$want" "$REPLY"; echo "$REPLY"
  done
  for key in scaling_governor energy_performance_preference; do
    read_cpufreq "$key"
    if [ "$REPLY" != "?" ]; then tuning_line "cpufreq.$key" "performance" "$REPLY"; echo "$REPLY"; fi
  done
  if [ -n "${1:-}" ] && [ -r "/sys/class/net/$1/queues/rx-0/rps_cpus" ]; then
    want_mask=$(( (1 << $(nproc)) - 1 ))
    read -r mask < "/sys/class/net/$1/queues/rx-0/rps_cpus"
    mask=${mask//,/}
    tuning_line "rps_cpus" "$(printf '%x' "$want_mask")" "$(printf '%x' "$((16#${mask:-0}))")"; echo "$REPLY"
  fi
  if [ "${2:-0}" = 1 ] && [ -n "${1:-}" ] && command -v ethtool >/dev/null 2>&1; then
    tuning_eth=""
    out=$(ethtool -k "$1" 2>/dev/null)
    for key in generic-receive-offload generic-segmentation-offload tcp-segmentation-offload; do
      parse_ethtool_feature "$key" <<< "$out"; tuning_line "$key" "off" "$REPLY"; tuning_eth+="$REPLY"$'\n'
    done
    out=$(ethtool -c "$1" 2>/dev/null)
    parse_ethtool_coalesce rx-usecs <<< "$out"; tuning_line "rx-usecs" "50" "$REPLY"; tuning_eth+="$REPLY"$'\n'
    parse_ethtool_coalesce rx-frames <<< "$out"; tuning_line "rx-frames" "8" "$REPLY"; tuning_eth+="$REPLY"$'\n'
    out=$(ethtool --show-eee "$1" 2>/dev/null)
    parse_ethtool_eee <<< "$out"; tuning_line "eee" "disabled" "$REPLY"; tuning_eth+="$REPLY"$'\n'
  fi
  printf '%s' "${tuning_eth:-}"
}

# ---- device performance (internal #35) ---------------------------------------
# Every 10 seconds, next to the heartbeat: $STATE_DIR/device, the box's own
# health for the dashboard's Health page (dashboard/device_performance.py).
# Everything here is readable without privileges -- temperatures from
# hwmon, CPU/memory/uptime from /proc, disks from df, the NIC from /sys,
# memory errors (EDAC) and CPU thermal throttling from /sys. Full SMART
# data (NVMe wear, media errors) needs root, so it isn't collected.
# One tab-separated line per reading after the "<epoch> <ISO time>" header:
#   uptime   SECONDS
#   load     1MIN 5MIN 15MIN
#   cpu      CORES BUSY% SOFTIRQ%          (over the last interval; "?" at first)
#   mem      TOTAL_KB AVAILABLE_KB SWAP_TOTAL_KB SWAP_FREE_KB
#   temp     CHIP LABEL MILLI_C MAX_MILLI_C CRIT_MILLI_C ALARM(0/1)
#   disk     MOUNT SIZE_KB USED_KB AVAIL_KB
#   nic      IFACE OPERSTATE SPEED DUPLEX RX_BPS TX_BPS RX_PPS TX_PPS  ("?" rates at first)
#   throttle CORE_EVENTS PACKAGE_EVENTS    (summed over CPUs, since boot)
#   edac     CORRECTED UNCORRECTED         (only if the host has EDAC)
#   nvme     NAME STATE MODEL
# DEV_SYS/DEV_PROC point the tests at fixture trees.
DEV_SYS="${DEV_SYS:-/sys}"
DEV_PROC="${DEV_PROC:-/proc}"
dev_prev_us=0 dev_prev_total=0 dev_prev_idle=0 dev_prev_soft=0
dev_prev_rxb=0 dev_prev_txb=0 dev_prev_rxp=0 dev_prev_txp=0

# One file's first line -> REPLY ("" if unreadable).
dev_read() {
  REPLY=""
  { read -r REPLY < "$1"; } 2>/dev/null || REPLY=""
}

# Mounted local disks: "MOUNT SIZE USED AVAIL" per line (df -P, 1K blocks).
device_disks() {
  df -P -k -x tmpfs -x devtmpfs -x overlay -x squashfs -x efivarfs 2>/dev/null \
    | awk 'NR > 1 && $1 ~ /^\/dev\// { print $6 "\t" $2 "\t" $3 "\t" $4 }'
}

# $1 = interface. Writes the report on stdout and updates the dev_prev_* state.
device_report() {
  local iface=$1 now_us l1 l5 l15 key val total_kb=? avail_kb=? swap_t=? swap_f=?
  local h t base chip label cur max crit alarm f z cores busy="?" soft="?" oper
  local cpu user nice sys idle iow irq sirq steal rest tot idl dt d_mount d_size d_used d_avail
  now_us=${EPOCHREALTIME//[!0-9]/}
  printf '%s %s\n' "$EPOCHSECONDS" "${beat_iso:-unknown}"

  dev_read "$DEV_PROC/uptime"; printf 'uptime\t%s\n' "${REPLY%%.*}"
  { read -r l1 l5 l15 _ < "$DEV_PROC/loadavg"; } 2>/dev/null && printf 'load\t%s\t%s\t%s\n' "$l1" "$l5" "$l15"

  # CPU busy and softirq share since the last report (aggregate "cpu" line).
  cores=0
  while read -r cpu user nice sys idle iow irq sirq steal rest; do
    case $cpu in
      cpu) tot=$((user + nice + sys + idle + iow + irq + sirq + steal)); idl=$((idle + iow))
           if [ "$dev_prev_total" -gt 0 ] && [ $((tot - dev_prev_total)) -gt 0 ]; then
             dt=$((tot - dev_prev_total))
             busy=$(( (1000 * (dt - (idl - dev_prev_idle)) / dt) ))
             soft=$(( (1000 * (sirq - dev_prev_soft)) / dt ))
             busy="$((busy / 10)).$((busy % 10))"; soft="$((soft / 10)).$((soft % 10))"
           fi
           dev_prev_total=$tot; dev_prev_idle=$idl; dev_prev_soft=$sirq ;;
      cpu[0-9]*) cores=$((cores + 1)) ;;
      *) break ;;
    esac
  done < "$DEV_PROC/stat"
  printf 'cpu\t%s\t%s\t%s\n' "$cores" "$busy" "$soft"

  while IFS=': ' read -r key val _; do
    case $key in
      MemTotal) total_kb=$val ;; MemAvailable) avail_kb=$val ;;
      SwapTotal) swap_t=$val ;; SwapFree) swap_f=$val ;;
    esac
  done < "$DEV_PROC/meminfo"
  printf 'mem\t%s\t%s\t%s\t%s\n' "$total_kb" "$avail_kb" "$swap_t" "$swap_f"

  for h in "$DEV_SYS"/class/hwmon/hwmon*; do
    [ -r "$h/name" ] || continue
    dev_read "$h/name"; chip=$REPLY
    for t in "$h"/temp*_input; do
      [ -r "$t" ] || continue
      base=${t%_input}
      dev_read "$t"; cur=$REPLY; [ -n "$cur" ] || continue
      dev_read "${base}_label"; label=$REPLY
      dev_read "${base}_max"; max=${REPLY:-}
      dev_read "${base}_crit"; crit=${REPLY:-}
      alarm=0
      for f in "${base}_alarm" "${base}_crit_alarm"; do
        dev_read "$f"; [ "$REPLY" = 1 ] && alarm=1
      done
      printf 'temp\t%s\t%s\t%s\t%s\t%s\t%s\n' "$chip" "$label" "$cur" "$max" "$crit" "$alarm"
    done
  done

  device_disks | while IFS=$'\t' read -r d_mount d_size d_used d_avail; do
    printf 'disk\t%s\t%s\t%s\t%s\n' "$d_mount" "$d_size" "$d_used" "$d_avail"
  done

  if [ -n "$iface" ] && [ -d "$DEV_SYS/class/net/$iface" ]; then
    local n="$DEV_SYS/class/net/$iface" speed duplex rxb txb rxp txp rxbps="?" txbps="?" rxpps="?" txpps="?" us
    dev_read "$n/operstate"; oper=${REPLY:-?}
    dev_read "$n/speed"; speed=${REPLY:-?}
    dev_read "$n/duplex"; duplex=${REPLY:-?}
    dev_read "$n/statistics/rx_bytes"; rxb=${REPLY:-0}
    dev_read "$n/statistics/tx_bytes"; txb=${REPLY:-0}
    dev_read "$n/statistics/rx_packets"; rxp=${REPLY:-0}
    dev_read "$n/statistics/tx_packets"; txp=${REPLY:-0}
    us=$((now_us - dev_prev_us))
    if [ "$dev_prev_us" -gt 0 ] && [ "$us" -gt 0 ] && [ "$rxb" -ge "$dev_prev_rxb" ] && [ "$txb" -ge "$dev_prev_txb" ]; then
      rxbps=$(( (rxb - dev_prev_rxb) * 8000000 / us )); txbps=$(( (txb - dev_prev_txb) * 8000000 / us ))
      rxpps=$(( (rxp - dev_prev_rxp) * 1000000 / us )); txpps=$(( (txp - dev_prev_txp) * 1000000 / us ))
    fi
    dev_prev_rxb=$rxb dev_prev_txb=$txb dev_prev_rxp=$rxp dev_prev_txp=$txp
    printf 'nic\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$iface" "$oper" "$speed" "$duplex" "$rxbps" "$txbps" "$rxpps" "$txpps"
  fi
  dev_prev_us=$now_us

  local core_thr=0 any_thr=0
  for z in "$DEV_SYS"/devices/system/cpu/cpu[0-9]*/thermal_throttle; do
    [ -d "$z" ] || continue
    any_thr=1
    dev_read "$z/core_throttle_count"; core_thr=$((core_thr + ${REPLY:-0}))
  done
  # package_throttle_count is per package, repeated on every core: cpu0's is the package's.
  if [ "$any_thr" = 1 ]; then
    dev_read "$DEV_SYS/devices/system/cpu/cpu0/thermal_throttle/package_throttle_count"
    printf 'throttle\t%s\t%s\n' "$core_thr" "${REPLY:-0}"
  fi

  local ce=0 ue=0 any_mc=0
  for z in "$DEV_SYS"/devices/system/edac/mc/mc[0-9]*; do
    [ -r "$z/ce_count" ] || continue
    any_mc=1
    dev_read "$z/ce_count"; ce=$((ce + ${REPLY:-0}))
    dev_read "$z/ue_count"; ue=$((ue + ${REPLY:-0}))
  done
  if [ "$any_mc" = 1 ]; then printf 'edac\t%s\t%s\n' "$ce" "$ue"; fi

  for z in "$DEV_SYS"/class/nvme/nvme[0-9]*; do
    [ -d "$z" ] || continue
    dev_read "$z/state"; oper=${REPLY:-?}
    dev_read "$z/model"; label=${REPLY%"${REPLY##*[![:space:]]}"}
    printf 'nvme\t%s\t%s\t%s\n' "${z##*/}" "$oper" "$label"
  done
}

# Sourced by the tests to exercise the functions above without starting the loop.
[ "${OG_DIAG_LIB:-}" = 1 ] && return 0

# A whole file, newlines turned into "|".
read_joined() {
  local line out=""
  while IFS= read -r line || [ -n "$line" ]; do
    out+="$line|"
  done < "$1"
  REPLY=$out
}

# UTC time with milliseconds, e.g. 2026-09-24T21:05:03.412Z.
stamp() {
  local us=${EPOCHREALTIME//[!0-9]/}
  printf -v REPLY '%(%Y-%m-%dT%H:%M:%S)T.%sZ' "${us:0:-6}" "${us: -6:3}"
}

# `sleep` without a new process each time: a read that times out on a
# pipe nothing ever writes to.
exec {sleep_fd}<> <(:)
nap() {
  read -r -t "$INTERVAL" -u "$sleep_fd"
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

iface=""
last_line=""
last_flows=""
ct=""
fwd="-"
ctn="?"
rq="?"
locals_addrs=" 127.0.0.1 "
prev_us=0
tuning_eth=""
beats=0
n=0
stamp
echo "$REPLY poller started" >> "$LOG"

while true; do
  now_us=${EPOCHREALTIME//[!0-9]/}
  if [ "$prev_us" -ne 0 ] && [ $((now_us - prev_us)) -gt "$GAP_US" ]; then
    stamp
    echo "$REPLY GAP no sample for $(((now_us - prev_us) / 1000))ms" >> "$LOG"
  fi
  prev_us=$now_us
  if [ $((n % HEARTBEAT_EVERY)) -eq 0 ]; then
    # Re-detect each time: at boot the interface can come up after us.
    iface=$(detect_iface)
    # "<epoch seconds> <ISO time> <interface>", replaced atomically.
    printf -v beat_iso '%(%Y-%m-%dT%H:%M:%SZ)T' "$EPOCHSECONDS"
    printf '%s %s %s\n' "$EPOCHSECONDS" "$beat_iso" "${iface:-none}" > "$HEARTBEAT.tmp" \
      && mv -f "$HEARTBEAT.tmp" "$HEARTBEAT"
    run_eth=0; [ $((beats % TUNING_ETHTOOL_EVERY)) -eq 0 ] && run_eth=1
    tuning_report "$iface" "$run_eth" > "$STATE_DIR/tuning.tmp" 2>/dev/null       && mv -f "$STATE_DIR/tuning.tmp" "$STATE_DIR/tuning"
    device_report "$iface" > "$STATE_DIR/device.tmp" 2>/dev/null && mv -f "$STATE_DIR/device.tmp" "$STATE_DIR/device"
    beats=$((beats + 1))
    rotate
    read_local_addrs; locals_addrs=$REPLY
  fi
  if [ $((n % CONNTRACK_EVERY)) -eq 0 ]; then
    ct=$(conntrack -S 2>/dev/null)
    ct=${ct//$'\n'/|}
    fwd_out=$(nft list table ip filter 2>/dev/null)
    parse_forward_counters <<< "$fwd_out"; fwd=$REPLY
    if ! { read -r ctn < /proc/sys/net/netfilter/nf_conntrack_count; } 2>/dev/null; then ctn="?"; fi
    qdisc_out=$(tc -s qdisc show dev "$iface" 2>/dev/null)
    parse_requeues <<< "$qdisc_out"; rq=$REPLY
  fi
  if [ $((n % FLOWS_EVERY)) -eq 0 ]; then
    flows=$(conntrack -L 2>/dev/null | summarize_flows "$locals_addrs")
    if [ "$flows" != "$last_flows" ]; then
      stamp
      echo "$REPLY flows $flows" >> "$LOG"
      last_flows=$flows
    fi
  fi
  n=$((n + 1))

  read_joined /proc/net/softnet_stat; soft=$REPLY
  read -r l1 l5 l15 _ < /proc/loadavg
  read_stat rx_missed_errors; rxm=$REPLY
  read_stat rx_dropped; rxd=$REPLY
  read_stat tx_errors; txe=$REPLY
  read_link; link=$REPLY
  read_stat rx_packets; rxp=$REPLY
  read_stat rx_bytes; rxb=$REPLY
  read_stat tx_packets; txp=$REPLY
  read_stat tx_bytes; txb=$REPLY
  if ! { read -r bql < "/sys/class/net/$iface/queues/tx-0/byte_queue_limits/inflight"; } 2>/dev/null; then bql="?"; fi
  line="iface=${iface:-none} soft=$soft rxm=$rxm rxd=$rxd txe=$txe load=$l1 $l5 $l15 fwd=$fwd link=$link ctn=$ctn rxp=$rxp rxb=$rxb txp=$txp txb=$txb bql=$bql rq=$rq ct=$ct"
  if [ "$line" != "$last_line" ]; then
    stamp
    echo "$REPLY $line" >> "$LOG"
    last_line="$line"
  fi
  nap
done
