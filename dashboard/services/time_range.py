"""The period of time a page shows (internal #254): today, a preset that ends
now ("Last 24 hours"), or a start and an end the admin picks, entered in
the household's time zone. Resolved once into an exact UTC window, so every
figure on a page counts the same rows, and cut into the bars a chart of
that window is drawn with.

The Activity page is the first to use it; nothing here knows about that
page, so another page with a time range can use it too.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta, timezone, tzinfo

from services.result import Notice
from services.timefmt import iso_utc_dt

# From local midnight to now, so as long as the day is old.
TODAY = "today"
# Every other preset is rolling and ends now: "Last 24 hours" is exactly
# the 24 hours before now, never "today".
ROLLING_PRESETS = {
    "1h": timedelta(hours=1),
    "24h": timedelta(hours=24),
    "3d": timedelta(days=3),
    "7d": timedelta(days=7),
    "14d": timedelta(days=14),
    "30d": timedelta(days=30),
}
PRESETS = (TODAY, *ROLLING_PRESETS)
DEFAULT_PRESET = TODAY
CUSTOM = "custom"

# The old ?days= addresses keep opening the same length of time; any other
# number of days always opened a week.
LEGACY_DAYS = {"1": "24h", "3": "3d", "7": "7d", "14": "14d", "30": "30d"}
LEGACY_DEFAULT = "7d"

MAX_CUSTOM_DAYS = 90

# What a datetime-local field sends, in the household's time zone.
LOCAL_FORMAT = "%Y-%m-%dT%H:%M"

FIVE_MINUTES = "5min"
HOUR = "hour"
DAY = "day"

# The bar size follows the length of the window: up to 2 hours in
# 5-minute bars, up to 3 days in hours, anything longer in days.
_FIVE_MINUTE_SPAN = timedelta(hours=2)
_HOUR_SPAN = timedelta(days=3)

# A stored timestamp's shape, to widen a leading part of one (an hour like
# `2026-10-23T14`) back into a full timestamp.
_TIMESTAMP_PAD = "0000-01-01T00:00:00Z"
_HOUR_PREFIX = len("2026-10-23T14")
_TEN_MINUTE_PREFIX = len("2026-10-23T14:3")
_MINUTE_PREFIX = len("2026-10-23T14:35")


@dataclass(frozen=True)
class TimeRange:
    """`start` and `end` are UTC; `end` is exclusive. `now` is the moment
    the range was resolved, where a preset ends. `error` says why a custom
    range was refused, in which case the range is the default preset."""

    preset: str
    start: datetime
    end: datetime
    tz: tzinfo
    now: datetime
    error: Notice | None = None

    @classmethod
    def of_preset(cls, key: str, tz: tzinfo, now: datetime | None = None,
                  error: Notice | None = None) -> "TimeRange":
        end = _utc_now(now)
        start = _local_midnight(end.astimezone(tz).date(), tz) if key == TODAY else end - ROLLING_PRESETS[key]
        return cls(key, start, end, tz, end, error)

    @classmethod
    def from_args(cls, args, tz: tzinfo, now: datetime | None = None) -> "TimeRange":
        """?range= is a preset key or `custom` with ?from= and ?to=; the old
        ?days= is read when there is no ?range=."""
        key = args.get("range", "") or ""
        if key in PRESETS:
            return cls.of_preset(key, tz, now)

        if key == CUSTOM or args.get("from") or args.get("to"):
            return cls._custom(args.get("from", ""), args.get("to", ""), tz, _utc_now(now))

        days = args.get("days", "")
        return cls.of_preset(LEGACY_DAYS.get(days, LEGACY_DEFAULT) if days else DEFAULT_PRESET, tz, now)

    @classmethod
    def _custom(cls, start_text: str, end_text: str, tz: tzinfo, now: datetime) -> "TimeRange":
        try:
            start = _parse_local(start_text, tz)
            end = _parse_local(end_text, tz)
        except ValueError:
            return cls._refused(Notice("time_range.invalid", "Pick a start and an end for the custom range.",
                                       level="error"), tz, now)

        end = min(end, now)
        if start >= now:
            return cls._refused(Notice("time_range.future", "The custom range starts in the future.",
                                       level="error"), tz, now)
        if start >= end:
            return cls._refused(Notice("time_range.order", "The custom range has to start before it ends.",
                                       level="error"), tz, now)
        if end - start > timedelta(days=MAX_CUSTOM_DAYS):
            return cls._refused(Notice("time_range.too_long",
                                       f"A custom range can be at most {MAX_CUSTOM_DAYS} days long.",
                                       {"days": MAX_CUSTOM_DAYS}, level="error"), tz, now)

        return cls(CUSTOM, start, end, tz, now)

    @classmethod
    def _refused(cls, error: Notice, tz: tzinfo, now: datetime) -> "TimeRange":
        return cls.of_preset(DEFAULT_PRESET, tz, now, error)

    @property
    def is_custom(self) -> bool:
        return self.preset == CUSTOM

    @property
    def is_default(self) -> bool:
        return self.preset == DEFAULT_PRESET

    @property
    def unit(self) -> str:
        span = self.end - self.start
        if span <= _FIVE_MINUTE_SPAN:
            return FIVE_MINUTES
        if span <= _HOUR_SPAN:
            return HOUR
        return DAY

    def sql(self, column: str = "ts") -> tuple[str, list]:
        """The condition on a stored UTC timestamp column. A preset has no
        upper bound: it ends now, and a row logged while the page is being
        built still counts the same in every query."""
        if self.is_custom:
            return f"{column} >= ? AND {column} < ?", [iso_utc_dt(self.start), iso_utc_dt(self.end)]
        return f"{column} >= ?", [iso_utc_dt(self.start)]

    def widened_to_hours(self) -> "TimeRange":
        """The whole UTC hours the window touches, for figures that are only
        counted by the hour. A preset still ends now."""
        start = self.start.replace(minute=0, second=0, microsecond=0)
        end = self.end
        if self.is_custom and end != end.replace(minute=0, second=0, microsecond=0):
            end = end.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        return replace(self, start=start, end=end)

    def bars(self, unit: str | None = None) -> "Bars":
        return Bars(self, unit or self.unit)

    def to_json(self) -> dict:
        return {
            "range": self.preset,
            "start": iso_utc_dt(self.start),
            "end": iso_utc_dt(self.end),
            # For the custom fields, in the household's time zone.
            "from": self.start.astimezone(self.tz).strftime(LOCAL_FORMAT),
            "to": self.end.astimezone(self.tz).strftime(LOCAL_FORMAT),
            "unit": self.unit,
            "error": self.error.to_json() if self.error else None,
            "presets": list(PRESETS),
            "default": DEFAULT_PRESET,
            "max_custom_days": MAX_CUSTOM_DAYS,
        }


@dataclass(frozen=True)
class Bar:
    start: datetime
    end: datetime
    # Shorter than its unit: the first or last bar of a window that does
    # not start or end on a boundary.
    partial: bool

    def to_json(self) -> dict:
        return {"start": iso_utc_dt(self.start), "end": iso_utc_dt(self.end), "partial": self.partial}


class Bars:
    """A window cut at the household's clock boundaries: every 5 minutes,
    on the hour, or at local midnight. A local day can be 23 or 25 hours
    long, so each bar's edges are real moments, never a fixed length."""

    def __init__(self, window: TimeRange, unit: str) -> None:
        self._window = window
        self.unit = unit

        edges = [window.start, *self._boundaries(), window.end]
        self.items = [
            Bar(start, end, partial=(i == 0 and self._floor(start) != start)
                or (i == len(edges) - 2 and self._floor(end) != end))
            for i, (start, end) in enumerate(zip(edges, edges[1:]))
        ]
        self._starts = [iso_utc_dt(bar.start) for bar in self.items]

    def __len__(self) -> int:
        return len(self.items)

    def index_of(self, stored: str) -> int:
        """The bar a stored timestamp, or its leading part (an hour such as
        `2026-10-23T14`), falls in. The window's own query keeps rows
        outside it away, so anything before the first bar is a row late in
        the first bar's first part, and anything after the last bar was
        logged while the page was being built: both count in the bar
        nearest them."""
        padded = stored + _TIMESTAMP_PAD[len(stored):]
        return min(max(bisect_right(self._starts, padded) - 1, 0), len(self.items) - 1)

    def prefix_length(self) -> int:
        """The longest stretch of a stored timestamp's leading characters
        that a query can group by without a group straddling a bar edge:
        the hour when every edge is on the hour (a whole-hour time zone),
        else the 10 minutes, else the minute. One grouped query then folds
        into bars in Python (internal #78: one query per bar was the slow part)."""
        inner = [bar.start for bar in self.items[1:]]
        if all(edge.minute == 0 for edge in inner):
            return _HOUR_PREFIX
        if all(edge.minute % 10 == 0 for edge in inner):
            return _TEN_MINUTE_PREFIX
        return _MINUTE_PREFIX

    def _boundaries(self) -> list[datetime]:
        """Every clock boundary strictly inside the window."""
        found = []
        edge = self._next(self._floor(self._window.start))
        while edge < self._window.end:
            found.append(edge)
            edge = self._next(edge)
        return found

    def _floor(self, moment: datetime) -> datetime:
        tz = self._window.tz
        if self.unit == FIVE_MINUTES:
            return moment.replace(minute=moment.minute - moment.minute % 5, second=0, microsecond=0)
        if self.unit == HOUR:
            local = moment.astimezone(tz)
            return local.replace(minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        return _local_midnight(moment.astimezone(tz).date(), tz)

    def _next(self, edge: datetime) -> datetime:
        if self.unit == FIVE_MINUTES:
            return edge + timedelta(minutes=5)
        if self.unit == HOUR:
            return edge + timedelta(hours=1)
        tz = self._window.tz
        # The day after the one this midnight starts, from the local date
        # at midday so a midnight that does not exist (a daylight-saving
        # change at 00:00) can't land the step on the same day again.
        midday = (edge + timedelta(hours=12)).astimezone(tz).date()
        return _local_midnight(midday + timedelta(days=1), tz)


def _local_midnight(day, tz: tzinfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=tz).astimezone(timezone.utc)


def _parse_local(text: str, tz: tzinfo) -> datetime:
    """A wall-clock time in the household's zone, as UTC. ValueError for
    anything else, an empty value included."""
    value = datetime.fromisoformat((text or "").strip())
    if value.tzinfo is None:
        value = value.replace(tzinfo=tz)

    try:
        return value.astimezone(timezone.utc)
    except OverflowError as error:
        raise ValueError(f"{text} is outside the years a date can have in UTC") from error


def _utc_now(now: datetime | None) -> datetime:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
