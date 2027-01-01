"""Whether a device is online and when it was last seen, in one place, so
that every page says the same of it (internal #771)."""
from __future__ import annotations

from datetime import datetime, timedelta

from services.timefmt import iso_utc_dt, parse_utc_ts


class Presence:
    """Reads the times a device was seen at against now."""

    # A phone checks in every 5 minutes, but Android can space that to about
    # 15 in deep sleep: a shorter time would flip a sleeping phone's state.
    ONLINE_WITHIN = timedelta(minutes=20)

    def __init__(self, now: datetime) -> None:
        self._now = now

    def of(self, *seen_at: str | None) -> dict:
        """From every time it was seen, each None where it never was."""
        latest = max((at for at in map(parse_utc_ts, seen_at) if at is not None), default=None)
        return {
            "online": self._recent(latest),
            "last_seen_at": iso_utc_dt(latest) if latest is not None else None,
        }

    def is_recent(self, seen_at: str | None) -> bool:
        return self._recent(parse_utc_ts(seen_at))

    def _recent(self, at: datetime | None) -> bool:
        return at is not None and self._now - at <= self.ONLINE_WITHIN
