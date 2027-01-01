#!/usr/bin/env python3
"""The router answering with another hardware address than the one OptiGate was set up with (GATEWAY_MAC;
internal #823). arp-worker then refuses every new device list, and never trusts the new address by itself: another
device could be posing as the router. The controller stores its reason in interception_runtime, where the
parents' alert (controller/router_watch.py) and the Health page find it."""
from __future__ import annotations

# arp-worker's fault reason (phase3/arp-worker/cmd/pp-arp-worker/main.go).
GATEWAY_CHANGED = "gateway_changed"


class RouterChange:
    @staticmethod
    def named_in(fail_open_reason: str | None) -> bool:
        return GATEWAY_CHANGED in (fail_open_reason or "")
