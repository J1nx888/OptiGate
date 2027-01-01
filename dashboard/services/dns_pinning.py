"""DNS-pinned connections' blocking (internal #134 phase 2,
the internal design notes): the per-device and per-person
switches, the household's allow-list, and what the Health card's report
rows say about each connection.

Report mode keeps watching every device. A device blocks only when its own
switch or its person's is on, and only while the household's check is on
(settings.dns_pinning_mode = 'report'): the controller turns the switches
into the policy's pin_enforce list and the allow-list into pin_expected
(controller/policy_state.py), and nftables-manager refuses the device's
web connections to an address DNS never gave it, except to the allow-list.
"""
from __future__ import annotations

import ipaddress
import json

import db
from services.result import Notice, ServiceError, not_found
from services.timefmt import iso_utc

MAX_EXPECTED = 200
NOTE_MAX_LENGTH = 200
# Wider than this can't be an app's built-in servers; it would switch the
# check off for a large part of the internet.
WIDEST_PREFIX = 8


def _note(on: bool, checking: bool) -> Notice:
    if not on:
        return Notice("dns_pinning.enforce.off", "Connections are only recorded now, not refused.")
    if checking:
        return Notice("dns_pinning.enforce.on",
                      "Connections to addresses DNS didn't give are refused within a few seconds.")
    return Notice("dns_pinning.enforce.on_not_checking",
                  "Saved. Nothing is refused until DNS-pinned connection checking is turned on "
                  "(System > Health).")


class PinBlocking:
    """The switches and the allow-list, on one connection."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def checking(self) -> bool:
        return db.get_setting(self._conn, "dns_pinning_mode", "off") == "report"

    def set_device(self, device_id: int, on: bool) -> Notice:
        if self._conn.execute("UPDATE devices SET dns_pin_enforce = ? WHERE id = ?",
                              (int(on), device_id)).rowcount == 0:
            raise not_found("devices.not_found", "That device no longer exists.")
        self._conn.commit()
        return _note(on, self.checking())

    def set_user(self, user_id: int, on: bool) -> Notice:
        if self._conn.execute("UPDATE users SET dns_pin_enforce = ? WHERE id = ?",
                              (int(on), user_id)).rowcount == 0:
            raise not_found("users.not_found", "That child no longer exists.")
        self._conn.commit()
        return _note(on, self.checking())

    # ---- The allow-list ----

    def expected(self) -> list[dict]:
        rows = self._conn.execute("SELECT cidr, note, created_at FROM dns_pin_expected").fetchall()
        rows = sorted(rows, key=lambda r: ipaddress.ip_network(r["cidr"]))
        return [{"cidr": r["cidr"], "note": r["note"], "created_at": iso_utc(r["created_at"])} for r in rows]

    def expected_view(self) -> dict:
        return {"entries": self.expected(), "max_entries": MAX_EXPECTED, "checking": self.checking()}

    def add_expected(self, value: str, note: str = "") -> Notice:
        network = parse_network(value)
        existing = [ipaddress.ip_network(r["cidr"]) for r in self._conn.execute("SELECT cidr FROM dns_pin_expected")]
        clash = next((other for other in existing if other.overlaps(network)), None)
        if clash is not None:
            raise ServiceError("dns_pinning.expected.overlaps",
                               f"That overlaps {canonical(clash)}, already on the list.",
                               params={"other": canonical(clash)}, field="cidr", status=409)
        if len(existing) >= MAX_EXPECTED:
            raise ServiceError("dns_pinning.expected.full", f"The list is full ({MAX_EXPECTED} entries).",
                               params={"max": MAX_EXPECTED}, status=409)
        self._conn.execute("INSERT INTO dns_pin_expected (cidr, note, created_at) VALUES (?, ?, ?)",
                           (canonical(network), (note or "").strip(), db.now_iso()))
        self._conn.commit()
        return Notice("dns_pinning.expected.added", f"{canonical(network)} is never refused now.",
                      params={"cidr": canonical(network)})

    def remove_expected(self, value: str) -> Notice:
        cidr = canonical(parse_network(value))
        if self._conn.execute("DELETE FROM dns_pin_expected WHERE cidr = ?", (cidr,)).rowcount == 0:
            raise not_found("dns_pinning.expected.not_found", "That entry is no longer on the list.")
        self._conn.commit()
        return Notice("dns_pinning.expected.removed", f"{cidr} is checked like any other address again.",
                      params={"cidr": cidr})

class RowStatus:
    """Each report row's status: `expected` (an allow-listed destination),
    `blocked` (from a device that blocks now, per the policy the controller
    last wrote), or `recorded`. `blocked` is the device's state now: a row
    recorded before its switch was turned on reads as blocked too."""

    def __init__(self, conn) -> None:
        self._nets = [ipaddress.ip_network(r["cidr"]) for r in conn.execute("SELECT cidr FROM dns_pin_expected")]
        row = conn.execute("SELECT desired_policy_json FROM interception_runtime WHERE singleton_id = 1").fetchone()
        try:
            policy = json.loads(row["desired_policy_json"]) if row and row["desired_policy_json"] else {}
        except ValueError:
            policy = {}
        enforce = policy.get("pin_enforce") if isinstance(policy, dict) else None
        self._enforced = {ip for ip in enforce if isinstance(ip, str)} if isinstance(enforce, list) else set()

    @property
    def enforced_count(self) -> int:
        """Device addresses that block now."""
        return len(self._enforced)

    def of(self, device_ip: str, dst_ip: str) -> str:
        try:
            address = ipaddress.ip_address(dst_ip)
        except ValueError:
            address = None
        if address is not None and any(address in net for net in self._nets):
            return "expected"
        if device_ip in self._enforced:
            return "blocked"
        return "recorded"


def parse_network(value: str) -> ipaddress.IPv4Network:
    """An IPv4 network ("23.246.0.0/18") or address ("203.0.113.7", a /32).
    Host bits are refused rather than dropped, so a typo can't silently
    turn into a different network."""
    text = (value or "").strip()
    try:
        network = ipaddress.ip_network(text, strict=True)
    except ValueError as exc:
        raise ServiceError("dns_pinning.expected.invalid",
                           "Enter an IPv4 address or network, such as 23.246.0.0/18.", field="cidr") from exc
    if network.version != 4:
        raise ServiceError("dns_pinning.expected.ipv4_only", "Only IPv4: the check covers IPv4 only.",
                           field="cidr")
    if not network.is_global:
        raise ServiceError("dns_pinning.expected.not_public",
                           "That's a private or local network, which the check never covers.", field="cidr")
    if network.prefixlen < WIDEST_PREFIX:
        raise ServiceError("dns_pinning.expected.too_wide", f"That's too wide: /{WIDEST_PREFIX} is the widest allowed.",
                           params={"prefix": WIDEST_PREFIX}, field="cidr")
    return network


def canonical(network: ipaddress.IPv4Network) -> str:
    """How nft lists the element: a bare address for a /32."""
    return str(network.network_address) if network.prefixlen == 32 else str(network)
