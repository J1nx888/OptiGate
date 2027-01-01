"""Whether a platform accepts the credentials OptiGate uses now (internal #771):
an integration's page says "Saved, and working" only from this.

One setting holds how the platform took the last request sent with a set
of credentials, and a short fingerprint of that set. An answer about other
credentials (replaced, removed, or changed by a restore) therefore never
counts for the ones in use. The credentials themselves can't be worked
out from the fingerprint: they are long random values."""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Iterator

import db

log = logging.getLogger(__name__)

FINGERPRINT_LENGTH = 16


@dataclass(frozen=True)
class CredentialCheck:
    setting: str
    # Which failures of a request count against its credentials.
    counts: Callable[[Exception], bool]

    @contextmanager
    def request(self, conn: sqlite3.Connection, *credentials: str) -> Iterator[None]:
        """Around one request sent with `credentials`: records how it went."""
        try:
            yield
        except Exception as exc:
            if self.counts(exc):
                self._record(conn, credentials, worked=False)
            raise
        self._record(conn, credentials, worked=True)

    def last(self, conn: sqlite3.Connection, *credentials: str) -> dict[str, Any] | None:
        """{worked, at} of the last request sent with `credentials`; None
        when none was."""
        try:
            stored = json.loads(self.stored(conn) or "")
            if stored["of"] == self._fingerprint(credentials):
                return {"worked": bool(stored["worked"]), "at": str(stored["at"])}
        except (ValueError, TypeError, KeyError):
            pass
        return None

    def stored(self, conn: sqlite3.Connection) -> str | None:
        """What restore() takes, for putting earlier credentials back."""
        return db.get_setting(conn, self.setting)

    def restore(self, conn: sqlite3.Connection, stored: str | None) -> None:
        """Back to what stored() gave; None forgets the check."""
        if stored is None:
            conn.execute("DELETE FROM settings WHERE key = ?", (self.setting,))
        else:
            db.set_setting(conn, self.setting, stored)

    def _record(self, conn: sqlite3.Connection, credentials: tuple[str, ...], *, worked: bool) -> None:
        """Never lets bookkeeping break the request itself."""
        value = json.dumps({"of": self._fingerprint(credentials), "worked": worked, "at": db.now_iso()})
        try:
            db.set_setting(conn, self.setting, value)
        except sqlite3.Error as exc:
            log.warning("%s: could not record the check: %s", self.setting, exc)

    @staticmethod
    def _fingerprint(credentials: tuple[str, ...]) -> str:
        return hashlib.sha256(json.dumps(credentials).encode("utf-8")).hexdigest()[:FINGERPRINT_LENGTH]
