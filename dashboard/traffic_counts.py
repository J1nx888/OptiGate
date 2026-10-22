"""DNS lookups counted per hour, device and kind (internal #145).

The Report's unwanted-traffic and own-rules figures need real counts.
access_log can't give them: it keeps one row per 5 minutes for a repeat,
and only a sample of allowed lookups. adguard_report_sync.py already
reads every entry of AdGuard's query log, so it counts each one here as
it goes; services/traffic_figures.py reads the counts back.

A burst past the query log pages one poll reads
(adguard_report_sync._QUERYLOG_MAX_PAGES) is not counted.
"""
from __future__ import annotations

import sqlite3
from collections import Counter

import db

# What AdGuard answered and nobody's rule blocked.
ALLOWED = "allowed"
# Blocked by AdGuard's own lists (ads, trackers, malware): nothing the
# household set up. `name` is the list.
UNWANTED = "unwanted"
# Blocked by a rule the household made: a category (`name`) or a site on
# the Domains page (`name` empty).
OWN_RULE = "own_rule"
# Blocked by OptiGate's own protective rules (anti-DoH, ECH strip) or a
# rule typed into AdGuard by hand. In neither figure.
SYSTEM = "system"

UNKNOWN_DEVICE = 0

RETENTION_DAYS = 365

HOUR_LENGTH = len("2026-10-10T21")


def hour_of(ts: str) -> str:
    """The UTC hour bucket of a now_iso()-style timestamp."""
    return ts[:HOUR_LENGTH]


class Tally:
    """One poll's counts, added up in memory and saved together."""

    def __init__(self) -> None:
        self._counts: Counter = Counter()

    def add(self, ts: str, device_id: int | None, kind: str, name: str | None = None) -> None:
        self._counts[(hour_of(ts), device_id or UNKNOWN_DEVICE, kind, name or "")] += 1

    def save(self, conn: sqlite3.Connection) -> None:
        """Adds to the stored counts. The caller owns the transaction, so a
        poll that is rolled back and read again is not counted twice."""
        conn.executemany(
            "INSERT INTO traffic_counts (hour, device_id, kind, name, count) VALUES (?,?,?,?,?) "
            "ON CONFLICT(hour, device_id, kind, name) DO UPDATE SET count = count + excluded.count",
            [(*bucket, count) for bucket, count in self._counts.items()],
        )


def prune(conn: sqlite3.Connection, *, retention_days: int = RETENTION_DAYS) -> int:
    cutoff = hour_of(db.iso_secs_ago(retention_days * 86400))
    return db.delete_in_chunks(conn, "traffic_counts", "hour < ?", (cutoff,))
