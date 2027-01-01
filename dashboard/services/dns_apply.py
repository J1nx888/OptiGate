"""When a change reaches the DNS server. Always Allow, Report approvals,
YouTube, SafeSearch overrides, the resolver, local names, filter lists and
DNS protections reach the OptiGate DNS App only through the controller's
next policy write or settings sync."""
from __future__ import annotations

from services import health
from services.result import Notice


def apply_note(conn) -> Notice:
    """Only the controller writes policy.json and Technitium's settings --
    one writer, so an admin click and the periodic cycle never race -- and
    only while the interception profile runs. Says which of the two
    applies, using the Health page's own liveness check, instead of always
    promising "soon". The text keeps its leading space: the legacy flash
    appends it."""
    if health.interception_controller_is_up(conn):
        return Notice("dns.apply.soon", " Usually takes effect within about a minute.")
    return Notice(
        "dns.apply.not_running",
        " Won't take effect until interception is started (docker compose --profile interception up -d).",
        level="warning",
    )
