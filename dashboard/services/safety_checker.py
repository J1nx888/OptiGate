"""Safety scanning's checker, the optional `safety-worker` service
(docker-compose.yml): it judges the conversations the phones send and writes
down what flagged videos say. setup.sh asks whether to install it and keeps
the answer as SAFETY_CHECKER in .env."""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Mapping

from services.safety_transcripts import JobFolder


class SafetyChecker:

    SETTING = "SAFETY_CHECKER"
    WANTED = "yes"
    RUNNING = "running"
    # Wanted on this box, but silent.
    STOPPED = "stopped"
    LEFT_OUT = "left_out"

    def __init__(self, folder: JobFolder | None = None, environ: Mapping[str, str] | None = None) -> None:
        self._folder = folder or JobFolder()
        self._environ = os.environ if environ is None else environ

    def state(self) -> str:
        if self._folder.worker_alive():
            return self.RUNNING
        wanted = self._environ.get(self.SETTING, "").strip().lower() == self.WANTED
        return self.STOPPED if wanted else self.LEFT_OUT

    def left_out(self) -> bool:
        return self.state() == self.LEFT_OUT

    def status(self, conn: sqlite3.Connection) -> dict:
        """For the Health page: how it stands, and the phones scanned that would use it."""
        phones = conn.execute(
            "SELECT COALESCE(NULLIF(d.label, ''), d.mac_address) FROM managed_devices m "
            "JOIN devices d ON d.id = m.device_id WHERE m.safety_scan = 1 ORDER BY 1"
        ).fetchall()
        return {"state": self.state(), "phones": [row[0] for row in phones]}
