#!/usr/bin/env python3
"""Managed phones at home that the box leaves alone: no ARP interception.

Two kinds, both told by the phone's signed check-ins:

- Locked down (internal #632): always-on VPN and lockdown are both on, so
  everything goes through the tunnel to the box, and Android lets the
  phone reach nothing else. Intercepting it as well only wakes it every
  announcement (Test-S23 lost 12% overnight to that, 2026-11-30).
- In an emergency bypass: a parent turned OptiGate's filtering off on it,
  with a code, and means it at home with the box up too (owner,
  2026-12-14). Its backup filter is all that blocks sites then.

Only the Wi-Fi address the phone itself reports is left alone, so a laptop
that copies its MAC stays intercepted at any other address (internal #819). It
counts for the phone's own device, and for an unassigned device with a
randomized MAC: on one, the phone is another device to the box, unassigned
and quarantined, and a bypass left a phone with no internet at all
(2026-12-14). A known device that takes the phone's address stays
intercepted.

Only while its tunnel comes from home: a phone away keeps heartbeating
over mobile data. And only while the box hears from it: a phone that is
switched off leaves its address free for a copy. Asleep, it still checks
in, so TUNNEL_ALIVE_SECONDS is longer than the longest sleep between two
check-ins; a locked-down phone intercepted anyway keeps its internet, and
only its battery pays.

Where interception could cost the phone its internet, the box waits the
whole HEARTBEAT_FRESH_SECONDS: in a bypass, whose traffic must not depend
on a box that may be half broken, and on a randomized MAC, which the box
lets out nowhere. For the same reason a bypassed phone whose app is too
old to report its address is known by its MAC alone.

A phone is also intercepted again the moment a heartbeat says it is
neither, or once a parent asks to remove it.
"""
from __future__ import annotations

import json
import sqlite3

import db
from phone_protection import BYPASSED, ON, protection
from tunnel import HomeNetwork

# Reports come every 5 minutes; Android may space them to about 15 in deep sleep.
HEARTBEAT_FRESH_SECONDS = 45 * 60

# One such pause and a margin; overnight, reports were 5 minutes apart (2026-12-08).
TUNNEL_ALIVE_SECONDS = 20 * 60

# The "locally administered" bit of a MAC's first byte, which every randomized MAC has set.
_LOCAL_MAC_BIT = 0x02


class UninterceptedPhones:
    """Read once per cycle; says which addresses on the home network are such a phone's."""

    def __init__(self, conn: sqlite3.Connection, home: HomeNetwork) -> None:
        fresh_since = db.iso_secs_ago(HEARTBEAT_FRESH_SECONDS)
        rows = conn.execute(
            """
            SELECT m.device_id, m.heartbeat, p.last_endpoint,
                   MAX(m.heartbeat_at, COALESCE(p.last_handshake_at, '')) AS heard_at
            FROM managed_devices m
            JOIN tunnel_peers p ON p.device_id = m.device_id
            WHERE m.heartbeat IS NOT NULL AND m.heartbeat_at >= ? AND m.removal_requested_at IS NULL
            """,
            (fresh_since,),
        ).fetchall()
        left_alone = [row for row in rows
                      if home.contains(row["last_endpoint"]) and protection(row["heartbeat"]) in (ON, BYPASSED)]
        alive_since = db.iso_secs_ago(TUNNEL_ALIVE_SECONDS)

        self._addresses = frozenset(self._wifi_address(row["heartbeat"]) for row in left_alone) - {None}
        self._locked_down = {
            row["device_id"]: self._wifi_address(row["heartbeat"]) for row in left_alone
            if protection(row["heartbeat"]) == ON and row["heard_at"] >= alive_since
        }
        self._bypassed = {
            row["device_id"]: self._wifi_address(row["heartbeat"]) for row in left_alone
            if protection(row["heartbeat"]) == BYPASSED
        }

    def covers(self, device_id: int | None, user_id: int | None, mac_address: str, ipv4_address: str) -> bool:
        """Whether the device holding `ipv4_address` is one of them."""
        if self._locked_down.get(device_id) == ipv4_address:
            return True
        if device_id in self._bypassed and self._bypassed[device_id] in (ipv4_address, None):
            return True

        return ipv4_address in self._addresses and user_id is None and self._randomized(mac_address)

    @staticmethod
    def _wifi_address(heartbeat: str) -> str | None:
        """None from an app before it said, or a phone that isn't on Wi-Fi."""
        return json.loads(heartbeat).get("wifi_address")

    @staticmethod
    def _randomized(mac_address: str) -> bool:
        return bool(int(mac_address.split(":")[0], 16) & _LOCAL_MAC_BIT)
