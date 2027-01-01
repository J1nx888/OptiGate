"""What each book is called: a parent's title (kd_books), else what Amazon
answered once (kd_lookups). The parent's always wins."""
from __future__ import annotations

import logging
import sqlite3

import db
import integration_registry as registry

from og_integrations.kindle.amazon import Amazon, Edition, LookupFailed
from og_integrations.kindle.decision import REFUSALS, Approvals
from og_integrations.kindle.registry import INTEGRATION

log = logging.getLogger("kindle.titles")

_MINUTE = 60
_HOUR = 60 * _MINUTE
_DAY = 24 * _HOUR


class LookupStore:
    """kd_lookups: one row per ID asked about, a failed one included."""

    # A failure keeps every ID from being asked about this long, and its
    # own ID for longer; Amazon may learn of an unknown ID later.
    _PAUSE_SECONDS = _MINUTE
    _RETRY_FAILED_SECONDS = 10 * _MINUTE
    _RETRY_UNKNOWN_SECONDS = _DAY
    _KEEP_SECONDS = 365 * _DAY
    # How many IDs a child's tries can make the box ask about.
    _HOURLY_LIMIT = 60

    _FOUND, _UNKNOWN, _FAILED = "found", "unknown", "failed"

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def edition(self, asin: str) -> Edition:
        row = self._conn.execute("SELECT title, binding FROM kd_lookups WHERE asin = ?", (asin,)).fetchone()
        return Edition() if row is None else Edition(row["title"], row["binding"])

    def may_ask(self, asin: str) -> bool:
        return not (self._settled(asin) or self._paused() or self._over_the_limit())

    def _settled(self, asin: str) -> bool:
        return self._conn.execute(
            "SELECT 1 FROM kd_lookups WHERE asin = ? AND (outcome = ? OR looked_up_at > "
            "CASE outcome WHEN ? THEN ? ELSE ? END)",
            (asin, self._FOUND, self._UNKNOWN, db.iso_secs_ago(self._RETRY_UNKNOWN_SECONDS),
             db.iso_secs_ago(self._RETRY_FAILED_SECONDS))).fetchone() is not None

    def _paused(self) -> bool:
        return self._conn.execute("SELECT 1 FROM kd_lookups WHERE outcome = ? AND looked_up_at > ?",
                                  (self._FAILED, db.iso_secs_ago(self._PAUSE_SECONDS))).fetchone() is not None

    def _over_the_limit(self) -> bool:
        asked = self._conn.execute("SELECT COUNT(*) FROM kd_lookups WHERE looked_up_at > ?",
                                   (db.iso_secs_ago(_HOUR),)).fetchone()[0]
        return asked >= self._HOURLY_LIMIT

    def keep(self, asin: str, edition: Edition) -> None:
        self._write(asin, self._FOUND if edition.title else self._UNKNOWN, edition)

    def keep_failure(self, asin: str) -> None:
        self._write(asin, self._FAILED, Edition())

    def _write(self, asin: str, outcome: str, edition: Edition) -> None:
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM kd_lookups WHERE looked_up_at < ?", (db.iso_secs_ago(self._KEEP_SECONDS),))
            self._conn.execute(
                "INSERT OR REPLACE INTO kd_lookups (asin, title, binding, outcome, looked_up_at) VALUES (?, ?, ?, ?, ?)",
                (asin, edition.title, edition.binding, outcome, db.now_iso()))


class Titles:
    """Titles for the dashboard, asking Amazon for one nobody gave. Never
    called inside a transaction: asking takes a moment."""

    def __init__(self, conn: sqlite3.Connection, amazon: Amazon | None = None) -> None:
        self._conn = conn
        self._amazon = amazon or Amazon()
        self._store = LookupStore(conn)
        self._approvals = Approvals(conn)

    def known(self, asin: str) -> str:
        """Without asking; "" when nobody knows."""
        return self._approvals.title(asin) or ""

    def edition(self, asin: str) -> Edition:
        """Amazon's answer, asked for once; while Amazon Kindle is off, only
        an earlier one."""
        if registry.enabled(self._conn, INTEGRATION.key) and self._store.may_ask(asin):
            try:
                self._store.keep(asin, self._amazon.edition(asin))
            except LookupFailed as error:
                self._store.keep_failure(asin)
                log.info("a book's title wasn't looked up: %s", error)

        return self._store.edition(asin)

    def of_refusal(self, row: sqlite3.Row) -> str:
        """A refused book's title, also kept on the log's rows about it."""
        asin = row["series_id"]
        title = row["series_name"] or self.known(asin) or self.edition(asin).title

        if title and not row["series_name"]:
            marks = ",".join("?" * len(REFUSALS))
            self._conn.execute(
                f"UPDATE access_log SET series_name = ? WHERE series_id = ? AND reason IN ({marks}) "
                "AND COALESCE(series_name, '') = ''", (title, asin, *REFUSALS))
        return title
