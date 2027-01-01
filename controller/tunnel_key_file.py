#!/usr/bin/env python3
"""Hands the box's private tunnel key to tunnel-manager (internal #214).

tunnel-manager is a Go service and can't open stored secrets, so while
protection away from home is on, this writes the key to a file on the
`optigate_tunnel` volume, mode 0600, which tunnel-manager mounts read-only.
While it is off the file is removed. The volume is mounted only together
with tunnel-manager; without it, this doesn't run. The key itself lives in the database,
encrypted (common/tunnel_key.py); the file is only its working copy.

When the stored key can't be opened (the secrets volume is missing or
another one), that copy is the key the phones know, so it is stored again.
Without it the file stays away and the failure goes to Events: a parent
restores a full backup or makes a new key (internal #819).
"""
from __future__ import annotations

import os
import sqlite3

import system_events
import tunnel
from atomic_file import AtomicFile
from periodic import PeriodicTask
from tunnel_key import BoxKey, BoxKeyUnreadable, KeyPair

KEY_FILE_MODE = 0o600
DEFAULT_PATH = "/tunnel/box.key"

EVENT_SOURCE = "tunnel-key"


class BoxKeyFile:
    """The key file tunnel-manager reads, kept in step with the stored key."""

    def __init__(self, path: str) -> None:
        if not path:
            raise ValueError("BoxKeyFile needs a path")

        self._file = AtomicFile(path, KEY_FILE_MODE)

    def sync(self, conn: sqlite3.Connection) -> None:
        if not tunnel.enabled(conn):
            self._remove()
            return

        try:
            key = BoxKey(conn).ensure()
        except BoxKeyUnreadable:
            key = self._take_back(conn)

        if self._current() != key:
            self._file.write_text(key)

    def _take_back(self, conn: sqlite3.Connection) -> str:
        """The file's key, stored again. Raises when the file has none."""
        copy = self._current()
        if not copy:
            raise BoxKeyUnreadable()
        try:
            keys = KeyPair(copy)
        except ValueError:
            raise BoxKeyUnreadable() from None

        BoxKey(conn).store(keys)
        system_events.log_event(
            conn, EVENT_SOURCE, "recovery",
            "The box's key for protection away from home couldn't be opened, so its working copy was stored again. "
            "Phones keep working.",
        )

        return keys.private_key

    def _current(self) -> str | None:
        try:
            with open(self._file.path, encoding="ascii") as f:
                return f.read()
        except FileNotFoundError:
            return None

    def _remove(self) -> None:
        try:
            os.unlink(self._file.path)
        except FileNotFoundError:
            pass

    @classmethod
    def run_loop(cls, interval: float, path: str, on_error=None, on_success=None) -> PeriodicTask:
        """Runs sync() on its own thread with its own DB connection."""
        return PeriodicTask.with_connection(
            interval, cls(path).sync, thread_name="tunnel-key-file", on_error=on_error, on_success=on_success
        )
