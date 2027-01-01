#!/usr/bin/env python3
"""Turns tunnel-manager's heartbeats into each peer's status, and alerts
the parents (internal #214, slice 4, the internal design notes).

- Connected: a handshake in the last 3 minutes, or received bytes grew in
  the last 60 s.
- VPN off: no handshake for 10 minutes while the device is at home: the
  kernel confirmed it on the home network (`last_confirmed_at`, not
  `last_seen_at`, which a stale neighbour entry keeps refreshing after the
  phone has left, internal #463), or its last check-in came from the home
  network, less than the "asleep at home" time ago. No alert: the box
  filters it at home either way.
- Not seen: no handshake for the "not seen" time, and not at home as
  above; so a phone last seen at home alerts only after the "asleep at
  home" time.
- Pending: never connected since the peer was made.
Between those thresholds a peer keeps the status it has. An idle phone
checks in every few minutes, which the 10 minutes leaves Connected.

A peer that becomes Not seen sends one alert; that alert stays open until
the peer is Connected again, which sends a "back" alert. So a repeat needs
a new Connected and then the whole "not seen" time without a handshake.
A parent can acknowledge a Not seen peer on the dashboard, which takes it
out of the banner; becoming Connected clears that too.
A failed send is logged as a system event and tried again next cycle; it
never holds up the status itself.

A phone the OptiGate app manages also reports whether its protection is
on (controller/managed_protection.py), and one whose tunnel is Connected
but which stopped checking in has its own alert
(controller/managed_checkins.py); both are checked in the same cycle.

Every change is also kept in `tunnel_status_history` for HISTORY_DAYS,
for reading how long phones sleep. Tapping an alert opens Integrations >
Away from home, which says which device it is and what its status means.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Callable

import db
import tunnel
from managed_checkins import ManagedCheckins
from managed_protection import ManagedProtection
from ntfy_sender import NtfySender
from parent_alert import ParentAlert
from periodic import PeriodicTask

PENDING = "pending"
CONNECTED = "connected"
NOT_SEEN = "not_seen"
VPN_OFF = "vpn_off"

HANDSHAKE_FRESH = timedelta(minutes=3)
RECEIVED_FRESH = timedelta(seconds=60)
VPN_OFF_AFTER = timedelta(minutes=10)
HISTORY_DAYS = 14

NEEDS_ATTENTION = "OptiGate: a protected device needs attention."
BACK = "OptiGate: a protected device is connected again."
EVENT_SOURCE = "tunnel_alerts"


class PeerStatus:
    """Policy: one peer's status at `now`, from its heartbeat row. Every
    stored time shares db.now_iso()'s fixed-width UTC form, so they
    compare as strings."""

    def __init__(self, now: datetime, not_seen: timedelta, asleep: timedelta,
                 home: tunnel.HomeNetwork) -> None:
        self._handshake_fresh = self.stamp(now - HANDSHAKE_FRESH)
        self._received_fresh = self.stamp(now - RECEIVED_FRESH)
        self._vpn_off = self.stamp(now - VPN_OFF_AFTER)
        self._asleep = self.stamp(now - asleep)
        self._not_seen = self.stamp(now - not_seen)
        self._home = home

    @staticmethod
    def stamp(moment: datetime) -> str:
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def of(self, row) -> str:
        handshake = row["last_handshake_at"]
        received = row["rx_changed_at"]

        if handshake is None and received is None:
            return PENDING
        if (handshake or "") >= self._handshake_fresh or (received or "") >= self._received_fresh:
            return CONNECTED
        if self._at_home_now(row):
            return VPN_OFF if (handshake or "") < self._vpn_off else row["status"]
        if (handshake or "") < self._not_seen:
            return NOT_SEEN
        return row["status"]

    def _at_home_now(self, row) -> bool:
        """Confirmed on the home network, or last checked in from it, less than the "asleep at home" time ago."""
        if (row["lan_seen_at"] or "") >= self._asleep:
            return True
        return self._home.contains(row["last_endpoint"]) and (row["last_handshake_at"] or "") >= self._asleep


class TunnelStatus:
    """Keeps `tunnel_peers.status` current and sends the alerts."""

    def __init__(
        self,
        sender_for: Callable[[sqlite3.Connection], NtfySender] = NtfySender.from_settings,
        dashboard_url: str | None = None,
    ) -> None:
        """`dashboard_url`: DASHBOARD_URL, for the dashboard's port."""
        self._parents = ParentAlert(EVENT_SOURCE, sender_for, dashboard_url)
        self._managed = ManagedProtection(self._parents.send)
        self._checkins = ManagedCheckins(self._parents.send)

    def sync(self, conn: sqlite3.Connection, now: datetime | None = None) -> None:
        """Does nothing while the feature is off: every peer would read as
        Not seen once tunnel-manager removes the interface."""
        if not tunnel.enabled(conn):
            return
        if now is None:
            now = datetime.now(timezone.utc)

        rows = conn.execute(
            """
            SELECT p.id, p.device_id, p.status, p.status_changed_at, p.last_handshake_at, p.rx_changed_at,
                   p.alerted_at, p.last_endpoint,
                   (SELECT MAX(b.last_confirmed_at) FROM device_bindings b WHERE b.device_id = p.device_id) AS lan_seen_at
            FROM tunnel_peers p
            """
        ).fetchall()
        home = tunnel.HomeNetwork.load(conn)
        status = PeerStatus(now, timedelta(minutes=tunnel.not_seen_minutes(conn)),
                            timedelta(minutes=tunnel.asleep_minutes(conn)), home)
        stamp = PeerStatus.stamp(now)

        statuses = {row["id"]: status.of(row) for row in rows}
        changed = [row for row in rows if statuses[row["id"]] != row["status"]]
        if changed:
            self._record(conn, changed, statuses, now, home)

        unseen = [row["id"] for row in rows if statuses[row["id"]] == NOT_SEEN and row["alerted_at"] is None]
        back = [row["id"] for row in rows if statuses[row["id"]] == CONNECTED and row["alerted_at"] is not None]
        self._alert(conn, NEEDS_ATTENTION, unseen, stamp)
        self._alert(conn, BACK, back, None)
        self._managed.sync(conn, stamp)
        self._checkins.sync(conn, now, self._connected_since(rows, statuses, stamp))

    @staticmethod
    def _connected_since(rows: list, statuses: dict, stamp: str) -> dict[int, str]:
        """When each Connected peer became Connected: now for one that just did."""
        return {
            row["device_id"]: stamp if row["status"] != CONNECTED else (row["status_changed_at"] or "")
            for row in rows if statuses[row["id"]] == CONNECTED
        }

    @staticmethod
    def _record(conn: sqlite3.Connection, changed: list, statuses: dict, now: datetime,
                home: tunnel.HomeNetwork) -> None:
        """The new statuses, and the same changes in the history, which
        drops what is older than HISTORY_DAYS. VPN off means the device
        was just seen on the home network, so it is at home whatever its
        last endpoint. Connected ends an acknowledgement, so the next
        Not seen shows in the banner again."""
        stamp = PeerStatus.stamp(now)
        connected = [row["id"] for row in changed if statuses[row["id"]] == CONNECTED]
        with db.transaction(conn):
            conn.executemany(
                "UPDATE tunnel_peers SET status = ?, status_changed_at = ? WHERE id = ?",
                [(statuses[row["id"]], stamp, row["id"]) for row in changed],
            )
            conn.executemany("UPDATE tunnel_peers SET acknowledged_at = NULL WHERE id = ?",
                             [(i,) for i in connected])
            conn.executemany(
                "INSERT INTO tunnel_status_history (device_id, status, at_home, last_handshake_at, changed_at) "
                "VALUES (?, ?, ?, ?, ?)",
                [
                    (row["device_id"], statuses[row["id"]],
                     int(statuses[row["id"]] == VPN_OFF or home.contains(row["last_endpoint"])),
                     row["last_handshake_at"], stamp)
                    for row in changed
                ],
            )
            conn.execute(
                "DELETE FROM tunnel_status_history WHERE changed_at < ?",
                (PeerStatus.stamp(now - timedelta(days=HISTORY_DAYS)),),
            )

    def _alert(self, conn: sqlite3.Connection, message: str, peer_ids: list[int], alerted_at: str | None) -> None:
        """One message for every peer in `peer_ids`; their alert is marked
        only once it is delivered."""
        if not peer_ids or not self._parents.send(conn, message):
            return

        with db.transaction(conn):
            conn.executemany("UPDATE tunnel_peers SET alerted_at = ? WHERE id = ?", [(alerted_at, i) for i in peer_ids])

    @classmethod
    def run_loop(cls, interval: float, dashboard_url: str | None = None, on_error=None, on_success=None) -> PeriodicTask:
        return PeriodicTask.with_connection(
            interval,
            cls(dashboard_url=dashboard_url).sync,
            thread_name="tunnel-status",
            on_error=on_error,
            on_success=on_success,
        )
