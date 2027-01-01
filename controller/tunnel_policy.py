#!/usr/bin/env python3
"""What the tunnel forwards for each peer (internal #214, slice 3,
the internal design notes).

Each tunnel peer's device is classified exactly as its LAN addresses are
(policy_state.DeviceClassifier), and the result is written to
`tunnel_peers.policy`, where tunnel-manager reads it into its sets:
- 'allowed': authenticated, forwarded straight to the internet;
- 'bump': authenticated and bump-eligible, forwarded through Squid;
- 'blocked': everything else (pre-auth, quarantined, paused, in a
  lockout, or Ignore/Bypass, which can't be given a tunnel). Only the
  resolver and the kids' page answer.

While interception is turned off from the dashboard (internal #142), Squid is
out of the path for the home network, so 'bump' becomes 'allowed' here
too. DNS filtering and every block stay: the tunnel never opens up.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import db
import interception_off
from periodic import PeriodicTask
from policy_class import PolicyClass
from policy_state import DEVICE_COLUMNS, DEVICE_JOINS, DeviceClassifier

BLOCKED = "blocked"
ALLOWED = "allowed"
BUMP = "bump"


class TunnelPolicy:
    """Keeps `tunnel_peers.policy` in step with each peer's device."""

    def sync(self, conn: sqlite3.Connection, now: datetime | None = None) -> None:
        """Writes only the peers whose policy changed. An interception-off
        setting that can't be parsed raises, so the stored policy stays."""
        if now is None:
            now = datetime.now(timezone.utc)

        bump_on = interception_off.read(conn, now) is None
        classifier = DeviceClassifier(conn, now)
        rows = conn.execute(
            f"""
            SELECT p.id AS peer_id, p.policy AS stored, {DEVICE_COLUMNS}
            FROM tunnel_peers p
            JOIN devices d ON d.id = p.device_id
            {DEVICE_JOINS}
            """
        ).fetchall()

        changes = []
        for row in rows:
            wanted = self._policy_for(classifier, row, bump_on)
            if wanted != row["stored"]:
                changes.append((wanted, row["peer_id"]))

        if changes:
            with db.transaction(conn):
                conn.executemany("UPDATE tunnel_peers SET policy = ? WHERE id = ?", changes)

    def _policy_for(self, classifier: DeviceClassifier, row, bump_on: bool) -> str:
        policy_class = classifier.classify(row)
        if policy_class != PolicyClass.AUTHENTICATED:
            return BLOCKED
        if bump_on and classifier.bumps(row, policy_class):
            return BUMP
        return ALLOWED

    @classmethod
    def run_loop(cls, interval: float, on_error=None, on_success=None) -> PeriodicTask:
        """Runs sync() on its own thread with its own DB connection."""
        return PeriodicTask.with_connection(
            interval, cls().sync, thread_name="tunnel-policy", on_error=on_error, on_success=on_success
        )
