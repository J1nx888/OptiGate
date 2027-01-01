"""Holidays and breaks (internal #276, the internal design notes): the admin's named
holidays and their dates. common/holiday_calendar.py is what the schedules
evaluate; this is how the admin edits what it reads.

A holiday is created once ("Snow Day", "Christmas") with its day type and
who it is for, and gets dates whenever they are known. Every change is
recorded on the Events page.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import db
import schedule_eval
import system_events
from holiday_calendar import DAY_CODES, DAY_TYPES, MAX_YEARLY_DAYS, HolidayCalendars, HolidayDates
from services.admin import display_name as admin_name
from services.access import AccessSelection
from services.pausing import STALE_SELECTION_MESSAGE
from services.result import Notice, ServiceError, not_found
from services.timefmt import household_tz

# Longest one date range may be: a summer break fits, a typo of a year doesn't.
MAX_HOLIDAY_DAYS = 366

EVENT_SOURCE = "holidays"

_ACCESS_TABLES = (("holiday_users", "user_id"), ("holiday_groups", "group_id"), ("holiday_devices", "device_id"))


def household_today(conn: sqlite3.Connection, now: datetime | None = None) -> date:
    """The household's local date: what "today" means for a holiday."""
    return (now or datetime.now(timezone.utc)).astimezone(household_tz(conn)).date()


def holiday_today_json(conn: sqlite3.Connection, today: date, **target: int | None) -> dict | None:
    """The holiday a person, group or device is on `today`, for the pages'
    note ("Snow Day: behaving like Sunday"), or None."""
    found = HolidayCalendars(conn).for_target(**target).holiday_on(today)

    if found is None:
        return None

    return {"id": found.holiday_id, "name": found.name, "day_type": found.day_type}


@dataclass(frozen=True)
class DateInput:
    """One date range as the admin typed it: "YYYY-MM-DD" text."""

    start: str
    end: str
    yearly: bool = False


class HolidayRecords:
    """Reads holidays and their dates, and answers for one holiday's targets."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def holiday_or_404(self, holiday_id: int) -> sqlite3.Row:
        row = self._conn.execute("SELECT * FROM holidays WHERE id = ?", (holiday_id,)).fetchone()

        if row is None:
            raise not_found("holidays.not_found", "That holiday no longer exists.")

        return row

    def dates_or_404(self, holiday_id: int, dates_id: int) -> sqlite3.Row:
        row = self._conn.execute(
            "SELECT * FROM holiday_dates WHERE id = ? AND holiday_id = ?", (dates_id, holiday_id)
        ).fetchone()

        if row is None:
            raise not_found("holidays.dates.not_found", "Those dates no longer exist.")

        return row

    def access(self, holiday: sqlite3.Row) -> AccessSelection:
        ids = {
            column: frozenset(r[0] for r in self._conn.execute(
                f"SELECT {column} FROM {table} WHERE holiday_id = ?", (holiday["id"],)
            ))
            for table, column in _ACCESS_TABLES
        }

        return AccessSelection(bool(holiday["is_global"]), ids["user_id"], ids["group_id"], ids["device_id"])

    def ranges(self, holiday: sqlite3.Row) -> list[tuple[int, HolidayDates]]:
        """(holiday_dates id, its range), oldest first."""
        return [
            (row["id"], HolidayDates(
                holiday_id=holiday["id"], name=holiday["name"], day_type=holiday["day_type"],
                start=date.fromisoformat(row["start_date"]), end=date.fromisoformat(row["end_date"]),
                yearly=bool(row["yearly"]),
            ))
            for row in self._conn.execute(
                "SELECT * FROM holiday_dates WHERE holiday_id = ? ORDER BY start_date, id", (holiday["id"],)
            )
        ]

    def all_holidays(self) -> list[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM holidays ORDER BY name COLLATE NOCASE").fetchall()


class HolidayView:
    """The holidays as JSON for the admin pages, judged against `today` (the
    household's local date)."""

    def __init__(self, records: HolidayRecords, today: date) -> None:
        self._records = records
        self._today = today

    def list_view(self) -> dict:
        return {
            "items": [self._holiday_json(h) for h in self._records.all_holidays()],
            "today": self._today.isoformat(),
            "max_days": MAX_HOLIDAY_DAYS,
        }

    def detail(self, holiday_id: int) -> dict:
        return {"holiday": self._holiday_json(self._records.holiday_or_404(holiday_id)),
                "today": self._today.isoformat(), "max_days": MAX_HOLIDAY_DAYS}

    def _holiday_json(self, holiday: sqlite3.Row) -> dict:
        dates = [self._dates_json(dates_id, r) for dates_id, r in self._records.ranges(holiday)]

        return {
            "id": holiday["id"],
            "name": holiday["name"],
            "day_type": holiday["day_type"],
            "access": self._records.access(holiday).to_json(),
            "dates": dates,
            "active_today": any(d["status"] == "current" for d in dates),
        }

    def _dates_json(self, dates_id: int, dates: HolidayDates) -> dict:
        return {
            "id": dates_id,
            "start": dates.start.isoformat(),
            "end": dates.end.isoformat(),
            "yearly": dates.yearly,
            "status": self._status(dates),
        }

    def _status(self, dates: HolidayDates) -> str:
        """current, upcoming or past; a yearly range is never past."""
        if dates.covers(self._today):
            return "current"

        if dates.yearly or dates.start > self._today:
            return "upcoming"

        return "past"


class HolidayPreview:
    """One date as a holiday's page previews it: which day's windows the
    schedules use, and the windows that start that day. On one of the
    holiday's dates that is its day type, on any other the real weekday.
    Listed are the schedules that could reach the holiday's people: all of
    them for a holiday for Everyone, otherwise those for Everyone or naming
    one of the same people, groups or devices."""

    _SCHEDULE_TABLES = (("schedule_users", "user_id"), ("schedule_groups", "group_id"),
                        ("schedule_devices", "device_id"))

    def __init__(self, conn: sqlite3.Connection, records: HolidayRecords) -> None:
        self._conn = conn
        self._records = records

    def on(self, holiday_id: int, day_text: str) -> dict:
        holiday = self._records.holiday_or_404(holiday_id)

        try:
            day = date.fromisoformat(day_text)
        except ValueError as exc:
            raise ServiceError("holidays.preview.invalid", "Pick a date to preview.", field="date") from exc

        covered = any(r.covers(day) for _, r in self._records.ranges(holiday))
        code = holiday["day_type"] if covered else DAY_CODES[day.weekday()]
        access = self._records.access(holiday)
        schedules = []

        for schedule in self._conn.execute("SELECT * FROM schedules ORDER BY name COLLATE NOCASE"):
            windows = [
                {"start_time": w["start_time"], "end_time": w["end_time"]}
                for w in schedule_eval.windows_for(self._conn, schedule["id"])
                if code in w["days_of_week"].split(",")
            ]

            if windows and self._reaches(schedule, access):
                schedules.append({"id": schedule["id"], "name": schedule["name"], "windows": windows})

        return {"date": day.isoformat(), "covered": covered, "day": code, "schedules": schedules}

    def _reaches(self, schedule: sqlite3.Row, access: AccessSelection) -> bool:
        if access.is_global or schedule["is_global"]:
            return True

        chosen = {"user_id": access.user_ids, "group_id": access.group_ids, "device_id": access.device_ids}

        return any(
            row[0] in chosen[column]
            for table, column in self._SCHEDULE_TABLES
            for row in self._conn.execute(f"SELECT {column} FROM {table} WHERE schedule_id = ?", (schedule["id"],))
        )


class HolidayClashes:
    """Two holidays may not cover the same date for the same target at the
    same level (both for Everyone, or both naming one person, group or
    device): neither would be more specific, so which wins would be a
    guess. A more specific holiday may overlap a broader one; it wins."""

    def __init__(self, records: HolidayRecords) -> None:
        self._records = records

    def check(self, holiday: sqlite3.Row, access: AccessSelection, ranges: list[HolidayDates]) -> None:
        for other in self._records.all_holidays():
            if other["id"] == holiday["id"] or not self._same_level(access, self._records.access(other)):
                continue

            for _, theirs in self._records.ranges(other):
                if any(mine.overlaps(theirs) for mine in ranges):
                    raise self._clash(other, theirs)

    @staticmethod
    def _same_level(mine: AccessSelection, theirs: AccessSelection) -> bool:
        if mine.is_global or theirs.is_global:
            return mine.is_global and theirs.is_global

        return bool(mine.user_ids & theirs.user_ids or mine.group_ids & theirs.group_ids
                    or mine.device_ids & theirs.device_ids)

    @staticmethod
    def _clash(other: sqlite3.Row, theirs: HolidayDates) -> ServiceError:
        start, end = theirs.start.isoformat(), theirs.end.isoformat()

        return ServiceError(
            "holidays.dates.clash",
            f"{other['name']} ({start} to {end}) already covers some of these dates for the same people. "
            "Change one of them, or make one of them for fewer people.",
            params={"name": other["name"], "start": start, "end": end}, status=409, field="dates",
        )


class HolidayEditor:
    """The admin's changes to holidays, each checked and recorded."""

    def __init__(self, conn: sqlite3.Connection, records: HolidayRecords, clashes: HolidayClashes) -> None:
        self._conn = conn
        self._records = records
        self._clashes = clashes
        self._admin = admin_name(conn)

    def add(self, *, name: str, day_type: str, access: AccessSelection) -> tuple[Notice, int]:
        name = self._checked_name(name)
        self._check_day_type(day_type)
        self._check_access(access)

        try:
            with db.transaction(self._conn):
                holiday_id = self._conn.execute(
                    "INSERT INTO holidays (name, day_type, is_global, created_at) VALUES (?, ?, ?, ?)",
                    (name, day_type, int(access.is_global), db.now_iso()),
                ).lastrowid
                self._replace_access(holiday_id, access)
                self._log(f'Holiday "{name}" added by {self._admin}.')
        except sqlite3.IntegrityError as exc:
            raise self._integrity_error(exc, name) from exc

        return Notice("holidays.add.done", f"Added {name}. Add its dates when you know them.", {"name": name}), \
            holiday_id

    def update(self, holiday_id: int, *, name: str, day_type: str, access: AccessSelection) -> Notice:
        holiday = self._records.holiday_or_404(holiday_id)
        name = self._checked_name(name)
        self._check_day_type(day_type)
        self._check_access(access)
        self._clashes.check(holiday, access, [r for _, r in self._records.ranges(holiday)])

        try:
            with db.transaction(self._conn):
                self._conn.execute(
                    "UPDATE holidays SET name = ?, day_type = ?, is_global = ? WHERE id = ?",
                    (name, day_type, int(access.is_global), holiday_id),
                )
                self._replace_access(holiday_id, access)
                self._log(f'Holiday "{name}" changed by {self._admin}.')
        except sqlite3.IntegrityError as exc:
            raise self._integrity_error(exc, name) from exc

        return Notice("holidays.update.done", "Saved.")

    def delete(self, holiday_id: int) -> Notice:
        holiday = self._records.holiday_or_404(holiday_id)

        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM holidays WHERE id = ?", (holiday_id,))
            self._log(f'Holiday "{holiday["name"]}" deleted by {self._admin}.')

        return Notice("holidays.delete.done", f"Deleted {holiday['name']}.", {"name": holiday["name"]})

    def add_dates(self, holiday_id: int, typed: DateInput) -> tuple[Notice, int]:
        holiday = self._records.holiday_or_404(holiday_id)

        return self._insert_dates(holiday, self._parsed(holiday, typed))

    def start_today(self, holiday_id: int, today: date, until: str = "") -> tuple[Notice, int]:
        """ "Snow Day today" (no `until`) or "Start now, until <date>"."""
        holiday = self._records.holiday_or_404(holiday_id)
        dates = self._parsed(holiday, DateInput(today.isoformat(), until or today.isoformat()))

        return self._insert_dates(holiday, dates)

    def copy_to_next_year(self, holiday_id: int, dates_id: int) -> tuple[Notice, int]:
        holiday = self._records.holiday_or_404(holiday_id)
        self._records.dates_or_404(holiday_id, dates_id)
        source = dict(self._records.ranges(holiday))[dates_id]

        if source.yearly:
            raise ServiceError("holidays.dates.already_yearly", "These dates already repeat every year.",
                               status=409)

        return self._insert_dates(holiday, source.a_year_later())

    def delete_dates(self, holiday_id: int, dates_id: int) -> Notice:
        holiday = self._records.holiday_or_404(holiday_id)
        row = self._records.dates_or_404(holiday_id, dates_id)

        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM holiday_dates WHERE id = ?", (dates_id,))
            self._log(f'Dates {row["start_date"]} to {row["end_date"]} removed from holiday "{holiday["name"]}" '
                      f"by {self._admin}.")

        return Notice("holidays.dates.delete.done", "Dates removed.")

    def _insert_dates(self, holiday: sqlite3.Row, dates: HolidayDates) -> tuple[Notice, int]:
        self._clashes.check(holiday, self._records.access(holiday), [dates])
        start, end = dates.start.isoformat(), dates.end.isoformat()

        with db.transaction(self._conn):
            dates_id = self._conn.execute(
                "INSERT INTO holiday_dates (holiday_id, start_date, end_date, yearly, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (holiday["id"], start, end, int(dates.yearly), db.now_iso()),
            ).lastrowid
            yearly = " (every year)" if dates.yearly else ""
            self._log(f'Dates {start} to {end}{yearly} added to holiday "{holiday["name"]}" by {self._admin}.')

        return Notice("holidays.dates.add.done", f"{holiday['name']}: {start} to {end} added.",
                      {"name": holiday["name"], "start": start, "end": end}), dates_id

    @staticmethod
    def _parsed(holiday: sqlite3.Row, typed: DateInput) -> HolidayDates:
        try:
            start, end = date.fromisoformat(typed.start), date.fromisoformat(typed.end)
        except ValueError as exc:
            raise ServiceError("holidays.dates.invalid", "Pick a start and an end date.", field="dates") from exc

        if end < start:
            raise ServiceError("holidays.dates.backwards", "The end date is before the start date.", field="dates")

        if end - start >= timedelta(days=MAX_YEARLY_DAYS if typed.yearly else MAX_HOLIDAY_DAYS):
            raise ServiceError(
                "holidays.dates.too_long", f"Dates can cover at most {MAX_HOLIDAY_DAYS} days, and less than a "
                "year when they repeat every year.", params={"max": MAX_HOLIDAY_DAYS}, field="dates",
            )

        return HolidayDates(holiday_id=holiday["id"], name=holiday["name"], day_type=holiday["day_type"],
                            start=start, end=end, yearly=typed.yearly)

    @staticmethod
    def _checked_name(name: str) -> str:
        name = (name or "").strip()

        if not name:
            raise ServiceError("holidays.name.required", "Name is required.", field="name")

        return name

    @staticmethod
    def _check_day_type(day_type: str) -> None:
        if day_type not in DAY_TYPES:
            raise ServiceError("holidays.day_type.invalid", "Pick Saturday or Sunday.", field="day_type")

    @staticmethod
    def _check_access(access: AccessSelection) -> None:
        if not access.is_global and not access.is_scoped:
            raise ServiceError("holidays.access.none", "Pick who this holiday is for.", field="access")

    def _replace_access(self, holiday_id: int, access: AccessSelection) -> None:
        chosen = {"user_id": access.user_ids, "group_id": access.group_ids, "device_id": access.device_ids}

        for table, column in _ACCESS_TABLES:
            self._conn.execute(f"DELETE FROM {table} WHERE holiday_id = ?", (holiday_id,))
            self._conn.executemany(
                f"INSERT INTO {table} (holiday_id, {column}) VALUES (?, ?)",
                [(holiday_id, target_id) for target_id in sorted(chosen[column])],
            )

    def _log(self, message: str) -> None:
        system_events.log_event(self._conn, EVENT_SOURCE, "info", message)

    @staticmethod
    def _integrity_error(exc: sqlite3.IntegrityError, name: str) -> ServiceError:
        if "UNIQUE" in str(exc):
            return ServiceError("holidays.name.taken", f"Another holiday is already called {name!r}.",
                                params={"name": name}, status=409, field="name")

        return ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409)
