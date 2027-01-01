#!/usr/bin/env python3
"""Holidays and breaks (internal #276, the internal design notes).

On a holiday's dates every schedule that reaches its targets uses the
windows of the holiday's day type, Saturday or Sunday, instead of the real
day of the week. HolidayCalendar is the only place that remapping lives:
schedule_eval asks it which weekday to evaluate for a local date, and a
calendar with no holidays answers the real one, so an install with none
behaves exactly as before. HolidayCalendars builds a calendar from the
database for one person, group or device, or for the whole household.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Iterable

# datetime.weekday() of each day type.
DAY_TYPES = {"sat": 5, "sun": 6}

# Most days a yearly range may cover: fewer than a year, so it isn't every day.
MAX_YEARLY_DAYS = 364

# How specifically a holiday reaches a target; the more specific one wins.
REACH_EVERYONE = 0
REACH_GROUP = 1
REACH_PERSON = 2
REACH_DEVICE = 3

DAY_CODES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class HolidayDates:
    """One date range of a holiday, both ends inclusive. A yearly range
    repeats on the same month and day every year from its first year on;
    a range starting on 29 February moves to the 28th in other years."""

    holiday_id: int
    name: str
    day_type: str
    start: date
    end: date
    yearly: bool = False
    reach: int = REACH_EVERYONE

    def __post_init__(self) -> None:
        if self.day_type not in DAY_TYPES:
            raise ValueError(f"day_type must be one of {sorted(DAY_TYPES)}, not {self.day_type!r}")

        if self.end < self.start:
            raise ValueError("a holiday's dates must not end before they start")

        if self.yearly and (self.end - self.start).days >= MAX_YEARLY_DAYS:
            raise ValueError("a yearly holiday must be shorter than a year")

    def covers(self, day: date) -> bool:
        return self.opened(day) is not None

    def opened(self, day: date) -> date | None:
        """The first date of the occurrence that covers `day`, or None."""
        if not self.yearly:
            return self.start if self.start <= day <= self.end else None

        length = self.end - self.start

        for year in (day.year - 1, day.year):
            if year < self.start.year:
                continue

            first = self._in_year(year)

            if first <= day <= first + length:
                return first

        return None

    def overlaps(self, other: HolidayDates) -> bool:
        """Whether any date is covered by both ranges, in any year."""
        if self.yearly and not other.yearly:
            return other.overlaps(self)

        if self.yearly:
            year = max(self.start.year, other.start.year)
            firsts = [self._in_year(year), self._in_year(year + 1)]
        else:
            firsts = [self.start]

        length = (self.end - self.start).days

        return any(
            other.covers(first + timedelta(days=offset)) for first in firsts for offset in range(length + 1)
        )

    def a_year_later(self) -> HolidayDates:
        first = self._in_year(self.start.year + 1)

        return replace(self, start=first, end=first + (self.end - self.start))

    def _in_year(self, year: int) -> date:
        try:
            return self.start.replace(year=year)
        except ValueError:
            return self.start.replace(year=year, day=28)


class HolidayCalendar:
    """Which day of the week the schedules evaluate on each local date.

    Where two holidays cover one date, the one that reaches the target more
    specifically wins (a device over a person over a group over Everyone),
    then the one whose occurrence started later."""

    def __init__(self, ranges: Iterable[HolidayDates] = ()) -> None:
        self._ranges = tuple(ranges)

    def __bool__(self) -> bool:
        return bool(self._ranges)

    def holiday_on(self, day: date) -> HolidayDates | None:
        covering = [(r.reach, r.opened(day), r.holiday_id, r) for r in self._ranges if r.covers(day)]

        if not covering:
            return None

        return max(covering, key=lambda entry: entry[:3])[3]

    def weekday(self, day: date) -> int:
        found = self.holiday_on(day)

        if found is None:
            return day.weekday()

        return DAY_TYPES[found.day_type]

    def day_code(self, day: date) -> str:
        return DAY_CODES[self.weekday(day)]

    def yesterday_code(self, day: date) -> str:
        return self.day_code(day - timedelta(days=1))


NO_HOLIDAYS = HolidayCalendar()


class HolidayCalendars:
    """Reads the holidays tables into a HolidayCalendar."""

    _RANGES = """
        SELECT * FROM (
            SELECT h.id AS holiday_id, h.name, h.day_type, d.start_date, d.end_date, d.yearly,
                   CASE
                       WHEN EXISTS (SELECT 1 FROM holiday_devices x
                                    WHERE x.holiday_id = h.id AND x.device_id = :device_id) THEN :device_reach
                       WHEN EXISTS (SELECT 1 FROM holiday_users x
                                    WHERE x.holiday_id = h.id AND x.user_id = :user_id) THEN :person_reach
                       WHEN EXISTS (SELECT 1 FROM holiday_groups x
                                    WHERE x.holiday_id = h.id AND x.group_id = :group_id) THEN :group_reach
                       WHEN h.is_global = 1 THEN :everyone_reach
                   END AS reach
            FROM holiday_dates d JOIN holidays h ON h.id = d.holiday_id
        ) WHERE reach IS NOT NULL
        ORDER BY holiday_id, start_date
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def for_target(
        self, *, user_id: int | None = None, group_id: int | None = None, device_id: int | None = None,
    ) -> HolidayCalendar:
        if self._conn.execute("SELECT 1 FROM holiday_dates LIMIT 1").fetchone() is None:
            return NO_HOLIDAYS

        parameters = {
            "user_id": user_id, "group_id": group_id, "device_id": device_id,
            "device_reach": REACH_DEVICE, "person_reach": REACH_PERSON,
            "group_reach": REACH_GROUP, "everyone_reach": REACH_EVERYONE,
        }
        ranges = [self._dates(row) for row in self._conn.execute(self._RANGES, parameters)]

        return HolidayCalendar(ranges) if ranges else NO_HOLIDAYS

    def household(self) -> HolidayCalendar:
        """Everyone's holidays, for the checks that decide for the whole
        household at once (the always-on schedules)."""
        return self.for_target()

    @staticmethod
    def _dates(row: sqlite3.Row) -> HolidayDates:
        return HolidayDates(
            holiday_id=row["holiday_id"],
            name=row["name"],
            day_type=row["day_type"],
            start=date.fromisoformat(row["start_date"]),
            end=date.fromisoformat(row["end_date"]),
            yearly=bool(row["yearly"]),
            reach=row["reach"],
        )
