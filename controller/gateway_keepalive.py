#!/usr/bin/env python3
"""Keeps the KERNEL's own neighbor-table entry for the LAN gateway
resolved, on a short fixed interval, for as long as the controller runs.

Real incident, 2026-09-17: after a genuine power-outage reboot,
internet access silently failed for every `authenticated_v4`/`bump_v4`
device -- while devices in `bypass_v4` (which never route through this
box at all) worked fine. `ip neigh show 192.168.1.1` on the box showed
NO entry for the gateway at all, over an hour after boot, despite real
household traffic having been forwarded the whole time. A single manual
`ping 192.168.1.1` from the box resolved it instantly and cleanly (sub-
2ms, 0% loss) -- proving the LAN/router side was never the problem, and
that fixing this one kernel-level entry alone restored connectivity for
every affected device at once, since they all share this box's one
default route.

The reason nothing had already done this: `phase3/arp-worker`'s own
gateway verification (`internal/worker/safety.go`'s `ResolveGateway`,
called once per `replace_targets` generation) does a REAL ARP exchange
over its own raw socket -- but that's a completely separate mechanism
from the KERNEL's own neighbor table, which is what `net.ipv4`
forwarding actually consults when routing an intercepted device's
traffic onward to the internet. arp-worker's check proves the gateway
is who the controller thinks it is; it does nothing to keep the box's
own routing path to that gateway warm. Before this module, that
kernel-level entry was purely incidental -- it only got populated if
some OTHER outbound flow from this host happened to route toward the
gateway on its own and trigger normal Linux ARP resolution as a side
effect. Evidently that isn't reliable enough to depend on, especially
right after a reboot.

Reuses controller/active_scan.py's `nudge()` (a plain UDP datagram to a
closed port, forcing the kernel to (re)resolve that address's link-layer
info with no CAP_NET_RAW needed) rather than a real ping -- same zero-
privilege mechanism this project already uses and already trusts for
exactly this purpose, just aimed at one fixed, always-relevant address
instead of the LAN's variable device_bindings rows. No DB connection
needed at all: nudge() is a pure, stateless UDP send, and unlike
active_scan.py/network_sweep.py this module has nothing to read or
write in the database.
"""
from __future__ import annotations

import logging

import active_scan
from periodic import PeriodicTask

log = logging.getLogger("controller.gateway_keepalive")

# Comfortably shorter than Linux's default neighbor base_reachable_time
# (~30s) so the entry never has a chance to go fully stale between
# nudges, while still being a vanishingly cheap, infrequent background
# cost (one empty UDP datagram).
DEFAULT_INTERVAL_SECONDS = 20.0


def run_loop(
    gateway_ip: str, interval: float = DEFAULT_INTERVAL_SECONDS, on_error=None, on_success=None
) -> PeriodicTask:
    """Nudges `gateway_ip` every `interval` seconds, on its own
    background thread, until the returned `PeriodicTask.stop()` is
    called. Runs once immediately (PeriodicTask's own "run on start"
    behavior) so the gateway is warmed from the very first tick after a
    fresh boot, not just eventually."""

    def task() -> None:
        active_scan.nudge(gateway_ip)

    pt = PeriodicTask(interval, task, on_error=on_error, on_success=on_success, thread_name="gateway-keepalive")
    pt.start()
    return pt
