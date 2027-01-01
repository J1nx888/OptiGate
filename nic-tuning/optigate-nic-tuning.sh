#!/usr/bin/env bash
# OptiGate: best-effort NIC RX-steering + interrupt-coalescing tuning.
#
# Written 2026-09-12 after a real production sustained-upload failure was
# traced to a single-queue consumer NIC (Realtek RTL8168h/8111h, driver
# r8169) with every hardware interrupt pinned to one CPU core -- confirmed
# live via /proc/interrupts (100% of ~1.3M interrupts on one core),
# /proc/net/softnet_stat (drops recorded only on that same core), and a
# genuine nonzero `ethtool -S <iface> rx_missed` counter. See the internal development log's
# "Item 3 revisited" entry for the full diagnosis. OptiGate's interception
# mode does real kernel packet forwarding for every intercepted device's
# traffic, so a cheap single-queue NIC bottlenecking one core under
# sustained load is a real risk on hardware like this, not a hypothetical.
#
# This does the eight things numbered below (there is no 5 or 8: those
# were dropped, and the other numbers kept because comments further down
# refer to them), all standard, safe, reversible Linux tuning -- none
# change which traffic is forwarded where:
#   1. RPS (Receive Packet Steering): spreads RX packet *processing*
#      across every CPU core in software. The hardware interrupt itself
#      still lands on whichever core the NIC/IRQ affinity picked -- RPS
#      operates one layer up, in the softirq handler -- so this helps even
#      on hardware where the interrupt itself can never be redistributed
#      (confirmed on the box above: `ethtool -l` reports "Operation not
#      supported" for multi-queue/RSS, but RPS doesn't need that).
#   2. Interrupt coalescing: batches multiple received frames per hardware
#      interrupt instead of firing one interrupt per frame (the box above
#      shipped configured at rx-usecs=0/rx-frames=1, i.e. no batching at
#      all), cutting per-packet interrupt/context-switch overhead on
#      whichever core does end up handling them.
#   3. GRO/GSO/TSO disabled -- added 2026-09-17 after a real, live-diagnosed
#      production incident: this same RTL8168h's RX ring is hardware-capped
#      at 256 descriptors (`ethtool -g`'s own "Pre-set maximums", already at
#      max -- no headroom to increase), and OptiGate's interception design
#      funnels EVERY intercepted device's traffic through this one NIC/ring
#      (unlike a router with separate WAN/LAN ports). A burst of many
#      small packets across many DIFFERENT flows at once (confirmed live:
#      speedtest.net's "ping every candidate server" phase) pays GRO's
#      per-flow coalescing bookkeeping on every packet for no benefit (GRO
#      only helps when there's something to merge WITHIN one flow), which
#      was enough extra per-packet cost on this already-ring-constrained
#      box to let the ring overflow mid-burst -- confirmed via a live
#      `ethtool -S` `rx_missed` counter that grew exactly when a real
#      "stuck at Connecting" incident happened, and then stayed completely
#      flat across three consecutive successful tests once these were
#      turned off. GSO/TSO (transmit-side segmentation) are turned off
#      alongside GRO for the same reason from the other direction: this
#      box must retransmit every byte it receives straight back out to the
#      device (the ARP-spoofed "bump in the wire" design hairpins both
#      directions through the same interface), so segmentation overhead on
#      the way back out competes for the same constrained CPU/ring
#      resources right when the RX side most needs to be serviced promptly.
#   4. EEE (Energy Efficient Ethernet) disabled -- also added 2026-09-17,
#      same incident: this chip's PHY drops into a low-power idle state
#      during quiet gaps between bursts, and reliably waking back up in
#      time for a new burst is a well-documented weakness on this exact
#      chip family. Confirmed live: toggling the interface's promiscuous
#      mode (which forces a PHY renegotiation as a side effect) reliably,
#      instantly unstuck a hung connection with no other change -- turning
#      EEE off addresses the same root mechanism proactively rather than
#      needing that renegotiation kick after the fact. On its own EEE-off
#      only partially resolved the incident (throughput was still poor in
#      2 of 3 follow-up tests) -- the GRO/GSO/TSO change above is what
#      actually closed the gap; EEE-off is kept as a real, independently-
#      confirmed contributing fix, not a redundant one.
#   6. route_localnet enabled -- added 2026-09-21 for sni-router (HAProxy
#      SNI-based routing in front of Squid). sni-router's squid_backend
#      connects to the true destination with the real client's LAN IP
#      spoofed as its source (`usesrc clientip`), and sni-router's own nft
#      rule DNATs that connection to Squid's intercept port at
#      127.0.0.1:3140 (see sni-router/entrypoint.sh) -- a packet with a
#      real, non-loopback source and a loopback destination. With the
#      kernel's default of 0 that packet is silently dropped as martian:
#      confirmed live in production 2026-09-20/21, where a real device got
#      `ERR_CONNECTION_CLOSED` while tests dialed from the box's own IP
#      worked. It is specifically the `all` scope that matters (A/B-tested
#      on the smoke-test VM 2026-09-24: all=1,lo=0 works, all=0,lo=1 does
#      not); `lo` is set too, harmlessly. It IS a loosening on its own:
#      it disables the kernel's drop of LAN packets addressed to
#      127.0.0.0/8, exposing every 127.0.0.1-only service to the LAN.
#      sni-router's `localnet_guard` nft chain restores that drop for
#      every interface except lo (internal #57).
#   7. netdev_max_backlog raised + RFS (Receive Flow Steering) configured --
#      added 2026-09-20 after real production drops (`/proc/net/softnet_stat`
#      dropped counter, plus a genuine `rx_dropped` climbing on `ethtool -S`)
#      were caught live, load-correlated with real multi-device gaming
#      traffic (confirmed: zero drops once the household's own usage
#      stopped for the night). With the RX ring already hardware-capped at
#      256 descriptors (item 3 above -- no headroom left there), the next
#      layer up is RPS's own per-CPU backlog queue (item 1): once a packet
#      clears the ring, it waits in this queue for its steered CPU to
#      actually process it, and that queue was still sitting at the kernel
#      stock default (`net.core.netdev_max_backlog = 1000`) -- never
#      touched by this script before now. Raised to 5000, a standard,
#      widely-used value for a busy multi-flow appliance (not a guess),
#      giving the CPUs real headroom to absorb a burst (a live-observed
#      spike, 90 seconds of intermittent drops during real concurrent-
#      device play) without dropping, rather than trying to widen the ring
#      itself, which literally cannot go any higher. Alongside it, RFS is
#      configured (previously entirely unset -- `rps_sock_flow_entries`
#      was 0): RPS alone only picks *a* CPU per-packet by flow hash, RFS
#      additionally tracks which CPU each flow's own userspace socket is
#      actually being read from and steers that flow's packets there,
#      cutting cache-line bouncing between the RPS-picked CPU and whichever
#      one the relaying/forwarding process actually runs on -- meaningful
#      on this box specifically because every intercepted device's full
#      duplex traffic is hairpinned back out through the same interface
#      (see item 3), so the same flow's packets are re-processed on the
#      way back out too. `rps_sock_flow_entries` set to 32768 (a standard
#      starting value per upstream kernel documentation, generous for a
#      household LAN's real concurrent-flow count), divided evenly across
#      however many RX queues this NIC actually has (this box has exactly
#      one -- confirmed single-queue hardware, see item 1 -- so it gets the
#      full 32768; the division only matters if this ever runs on
#      different, multi-queue hardware).
#
#   9. conntrack sysctls re-applied here (tcp_be_liberal=1, checksum=0) --
#      added 2026-09-25 after a real incident: the same two settings are in
#      /etc/sysctl.d/99-optigate-conntrack.conf, but after that evening's
#      power-cycle they were NOT in effect (be_liberal=0, checksum=1) even
#      though the file was intact and every other setting had applied:
#      systemd-sysctl ran before the nf_conntrack module was loaded, so
#      those two keys did not exist yet and were silently skipped. Result:
#      conntrack `invalid` climbed to ~94/s (it had been ~10,800 in total the
#      whole afternoon), and downloads started and then slowly choked (the
#      original 2026-09-19/20 bug). Applying them here, after modprobe, is the
#      second line of defence; loading the module early via
#      /etc/modules-load.d/ (conntrack-tuning/modules-load/) is the first.
#
#  10. CPU frequency policy pinned to performance (governor and energy-
#      performance preference) on every core -- added 2026-09-26 at the
#      owner's direction: the box is a fixed-function forwarder that must not
#      trade latency for power, and intel_pstate defaults to governor
#      "powersave" with EPP "balance_performance". Not shown to be the cause
#      of any drop (the cores already sat near max frequency at idle); it
#      removes frequency ramp as a variable. Costs a little idle power/heat.
#
# Deliberately auto-detects the interface every time (via the default
# route) rather than hardcoding one -- interface names vary across
# hardware/distros, and this same unit should keep working if the host is
# ever moved to different NIC hardware or the interface is renamed.
#
# Best-effort throughout: never treats an unsupported knob on a given NIC
# as fatal. A NIC with real multi-queue/RSS support gets RPS applied too
# (harmless -- it's a no-op in practice when hardware already spreads
# interrupts) rather than being special-cased out. Likewise GRO/GSO/TSO/EEE
# are attempted unconditionally -- a NIC that doesn't support one of these
# offloads/features at all just fails that one `ethtool` call harmlessly,
# same as the interrupt-coalescing call below already does.
set -u

log() { echo "[optigate-nic-tuning] $*"; }

# Conntrack sysctls (item 9 in the header notes just above `set -u`). Applied
# first and independent of the interface, so they land even if no default
# route exists yet. See conntrack-tuning/99-optigate-conntrack.conf for what
# each does. They exist only once the nf_conntrack module is loaded, which
# the boot-time sysctl step can beat -- see the note below. This unit can't
# load it itself (no CAP_SYS_MODULE since internal #34): /etc/modules-load.d/
# optigate-nf_conntrack.conf loads it at boot and setup.sh at install time.
apply_conntrack_sysctls() {
  local key val
  for pair in "net.netfilter.nf_conntrack_tcp_be_liberal=1" "net.netfilter.nf_conntrack_checksum=0"; do
    key=${pair%%=*}; val=${pair#*=}
    if sysctl -w "$pair" >/dev/null 2>&1; then
      log "$key -> $val"
    else
      log "could not set $key (needs root, or nf_conntrack isn't loaded) -- skipping."
    fi
  done
}
apply_conntrack_sysctls

# CPU frequency policy (item 10 in the header notes): governor and, where the
# driver exposes it, the energy-performance preference, on every core.
apply_cpu_performance() {
  local cpu changed=0 failed=0
  for cpu in /sys/devices/system/cpu/cpu[0-9]*/cpufreq; do
    [ -d "$cpu" ] || continue
    for pair in "scaling_governor=performance" "energy_performance_preference=performance"; do
      [ -e "$cpu/${pair%%=*}" ] || continue
      if echo "${pair#*=}" > "$cpu/${pair%%=*}" 2>/dev/null; then changed=$((changed + 1)); else failed=$((failed + 1)); fi
    done
  done
  if [ "$failed" -gt 0 ]; then
    log "cpufreq: $failed setting(s) could not be written (needs root) -- skipping those."
  elif [ "$changed" -gt 0 ]; then
    log "cpufreq: governor and energy_performance_preference -> performance on all cores"
  else
    log "cpufreq: no cpufreq controls found -- skipping."
  fi
  if [ "$changed" -gt 0 ]; then warn_power_profiles_daemon; fi
}

# power-profiles-daemon (on by default on Ubuntu desktop installs) applies its
# own "balanced" profile -- governor powersave, EPP balance_performance --
# after this runs, so the Health page reports drift after every reboot.
# setup.sh masks it; this names it in the journal if it is back (a reinstall,
# or masked by hand on one box but not another).
warn_power_profiles_daemon() {
  local state
  state=$(systemctl is-enabled power-profiles-daemon.service 2>/dev/null) || true
  case "$state" in
    ""|not-found|masked|masked-runtime) ;;
    *) log "cpufreq: power-profiles-daemon is $state and will put back its own CPU profile -- mask it: sudo systemctl mask --now power-profiles-daemon.service" ;;
  esac
}
apply_cpu_performance

# Interface-independent settings first, so they're applied even when the
# interface can't be detected below. route_localnet in particular is what
# sni-router's relay needs; skipping it after a power cut where the default
# route came up late silently broke bump/splice HTTPS (internal #86).
if sysctl -w net.core.netdev_max_backlog=5000 >/dev/null 2>&1; then
  log "net.core.netdev_max_backlog -> 5000 (was the kernel stock default of 1000)"
else
  log "could not set net.core.netdev_max_backlog (needs root, or not supported here) -- skipping."
fi

# route_localnet (item 6 above) -- not interface-specific, applied to `all`
# and `lo` regardless of which interface is detected below.
for scope in all lo; do
  if sysctl -w net.ipv4.conf."$scope".route_localnet=1 >/dev/null 2>&1; then
    log "net.ipv4.conf.$scope.route_localnet -> 1"
  else
    log "could not set net.ipv4.conf.$scope.route_localnet (needs root, or not supported here) -- skipping."
  fi
done

# The default route can appear after network-online.target (e.g. the router
# still booting after a power cut): wait up to 2 minutes for it instead of
# giving up at once -- this oneshot unit never runs again (internal #86).
iface=""
tries=0
while [ -z "$iface" ] && [ "$tries" -lt 60 ]; do
  iface="$(ip route get 1.1.1.1 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n1)"
  [ -n "$iface" ] || { tries=$((tries + 1)); sleep 2; }
done
if [ -z "$iface" ]; then
  log "could not auto-detect the primary network interface after 2 minutes (no default route) -- skipping the per-interface tuning."
  exit 0
fi
log "tuning interface: $iface"

# The rps_cpus bitmap for the first $1 cores, as the kernel writes one:
# 32-bit hex groups joined by commas, highest first. One shift of a 64-bit
# shell number went negative at 63 cores (internal #463).
rps_mask() {
  local left="$1" groups="" group
  while [ "$left" -gt 0 ]; do
    if [ "$left" -ge 32 ]; then
      group=ffffffff
      left=$((left - 32))
    else
      group="$(printf '%x' $(( (1 << left) - 1 )))"
      left=0
    fi
    groups="$group${groups:+,$groups}"
  done
  echo "${groups:-0}"
}

cpu_count="$(nproc 2>/dev/null || echo 1)"
mask="$(rps_mask "$cpu_count")"

# Global RFS flow-table size (item 7) -- a standard starting value per
# upstream kernel docs, divided evenly across however many RX queues are
# found below (see that item's header comment for the full rationale).
rfs_total_entries=32768
if sysctl -w net.core.rps_sock_flow_entries="$rfs_total_entries" >/dev/null 2>&1; then
  log "net.core.rps_sock_flow_entries -> $rfs_total_entries"
else
  log "could not set net.core.rps_sock_flow_entries (needs root, or not supported here) -- skipping RFS."
  rfs_total_entries=0
fi

queue_count=0
for q in /sys/class/net/"$iface"/queues/rx-*; do
  [ -d "$q" ] || continue
  queue_count=$((queue_count + 1))
done
per_queue_flow_cnt=0
if [ "$queue_count" -gt 0 ] && [ "$rfs_total_entries" -gt 0 ]; then
  per_queue_flow_cnt=$((rfs_total_entries / queue_count))
fi

found_any=0
for q in /sys/class/net/"$iface"/queues/rx-*; do
  [ -d "$q" ] || continue
  found_any=1
  if [ -w "$q/rps_cpus" ] && echo "$mask" > "$q/rps_cpus" 2>/dev/null; then
    log "  $q/rps_cpus -> $mask (all $cpu_count cores)"
  else
    log "  could not set $q/rps_cpus (needs root, or not supported here) -- skipping."
  fi
  if [ "$per_queue_flow_cnt" -gt 0 ]; then
    if [ -w "$q/rps_flow_cnt" ] && echo "$per_queue_flow_cnt" > "$q/rps_flow_cnt" 2>/dev/null; then
      log "  $q/rps_flow_cnt -> $per_queue_flow_cnt"
    else
      log "  could not set $q/rps_flow_cnt (needs root, or not supported here) -- skipping."
    fi
  fi
done
if [ "$found_any" = "0" ]; then
  log "no RX queue sysfs entries found for $iface -- skipping RPS/RFS."
fi

if command -v ethtool >/dev/null 2>&1; then
  if ethtool -C "$iface" rx-usecs 50 rx-frames 8 >/dev/null 2>&1; then
    log "  interrupt coalescing set: rx-usecs=50 rx-frames=8"
  else
    log "  interrupt coalescing not supported/permitted on $iface -- skipping (RPS above still applies)."
  fi

  if ethtool -K "$iface" gro off gso off tso off >/dev/null 2>&1; then
    log "  GRO/GSO/TSO disabled (see this script's own header comment, item 3, for the 2026-09-17 incident this fixes)"
  else
    log "  GRO/GSO/TSO offloads not supported/permitted on $iface -- skipping."
  fi

  if ethtool --set-eee "$iface" eee off >/dev/null 2>&1; then
    log "  EEE (Energy Efficient Ethernet) disabled (see this script's own header comment, item 4)"
  else
    log "  EEE not supported/permitted on $iface -- skipping."
  fi
else
  log "ethtool not installed -- skipping interrupt coalescing/GRO-GSO-TSO/EEE tuning (RPS above doesn't need it)."
fi
