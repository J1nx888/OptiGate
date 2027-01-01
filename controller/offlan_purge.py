"""Startup cleanup of device rows discovery recorded off the LAN.

Before identity.record_binding() filtered non-LAN addresses, the discovery loop could record Docker
bridge addresses (172.17.x on docker0) as real devices.
"""
from __future__ import annotations

import logging
import sqlite3

import db
import matching

log = logging.getLogger("controller")

# Rows with bindings and no admin intent: no label, person, group or ignore, and no quarantine,
# bypass-login, completed login, SSL-Bump or device grant. Deleting a device with any of those let it
# come back as a fresh PREAUTH device; a quarantined one could then log in at the portal (internal #100).
# Nor a tunnel away from home: it would go with the device and cut the phone off (internal #819).
CANDIDATES_SQL = (
    "SELECT d.id FROM devices d "
    "WHERE d.label IS NULL AND d.user_id IS NULL AND d.group_id IS NULL AND d.ignored = 0 "
    "AND d.quarantined_at IS NULL AND d.bypass_login = 0 AND d.is_authenticated = 0 "
    "AND d.bump_enabled = 0 "
    "AND NOT EXISTS (SELECT 1 FROM device_domains dd WHERE dd.device_id = d.id) "
    "AND NOT EXISTS (SELECT 1 FROM tunnel_peers p WHERE p.device_id = d.id) "
    "AND EXISTS (SELECT 1 FROM device_bindings b WHERE b.device_id = d.id)"
)


class OffLanJunkPurge:
    """Deletes devices whose every binding is outside local_network and that carry no admin intent.
    A manually added device has no bindings and one in-LAN binding keeps a device."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        if conn is None:
            raise ValueError("the off-LAN purge needs a database connection")
        self._conn = conn

    def run(self) -> int:
        """The number of device rows removed; 0 while local_network is empty (the LAN check is off)."""
        if not (db.get_setting(self._conn, "local_network") or "").strip():
            return 0

        removed = 0
        for row in self._conn.execute(CANDIDATES_SQL).fetchall():
            if self._off_lan(row["id"]):
                self._conn.execute("DELETE FROM device_bindings WHERE device_id = ?", (row["id"],))
                self._conn.execute("DELETE FROM devices WHERE id = ?", (row["id"],))
                removed += 1

        if removed:
            self._conn.commit()
            log.info("purged %d off-LAN discovery-junk device row(s) (the internal development log finding #3)", removed)
        return removed

    def _off_lan(self, device_id: int) -> bool:
        binds = self._conn.execute(
            "SELECT ipv4_address FROM device_bindings WHERE device_id = ?", (device_id,)
        ).fetchall()
        return bool(binds) and all(not matching.ip_in_configured_lan(self._conn, b["ipv4_address"]) for b in binds)
