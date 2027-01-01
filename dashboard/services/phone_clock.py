"""Times a managed phone reports, in milliseconds on its own clock, as the
dashboard shows them: in Events in the household's time zone, and on the
device page as ISO in UTC."""
from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timedelta, timezone

from services.timefmt import household_tz, moment_label

# The latest time the box takes from a phone, the start of the year 3000: a later one is a broken clock, and
# datetime can't hold much more.
LATEST_MS = 32_503_680_000_000

# How far a phone's clock may run ahead of the box's: the same five minutes its signed requests may.
_MAX_AHEAD = timedelta(minutes=5)

_MS_PER_SECOND = 1000
_ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class PhoneClock:
    """A phone's millisecond times as Events and the device page show them."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def moment(self, ms: int) -> str:
        """For Events: "at 3:05 PM", "yesterday at ..." in the household's time zone."""
        zone = household_tz(self._conn)
        return moment_label(self.when(ms).astimezone(zone), datetime.now(timezone.utc))

    @staticmethod
    def ahead(ms: int) -> bool:
        """Whether what is said to have happened then hasn't happened yet: the phone's clock was wrong."""
        return ms > (time.time() + _MAX_AHEAD.total_seconds()) * _MS_PER_SECOND

    @staticmethod
    def when(ms: int) -> datetime:
        return datetime.fromtimestamp(ms / _MS_PER_SECOND, tz=timezone.utc)

    @classmethod
    def iso(cls, ms: int | None) -> str | None:
        """For the device page; None stays None."""
        return None if ms is None else cls.when(ms).strftime(_ISO_FORMAT)
