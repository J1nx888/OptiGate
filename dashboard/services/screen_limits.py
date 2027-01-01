"""Daily and per-app limits on managed phones (internal #214 Phase 2 slice 5,
the internal design notes, "Daily and per-app limits").

Each person has minutes a day by day of the week (DailyLimits) and in
chosen apps (AppLimits). Each phone counts its own time and reports it
(PhoneUsage), so a limit covers all of a person's phones. A parent adds
time for one day (ExtraTime), unasked or answering a child's request
(TimeRequests). PhoneLimits is the part a phone keeps for offline use.
Days are the household's: midnight in its time zone, as for schedules.
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone

import db
import system_events
from holiday_calendar import HolidayCalendar, HolidayCalendars
from services.device_alerts import SCREEN_TIME_PART, DeviceAlerts
from services.result import Notice, ServiceError
from services.screen_time import MAX_APPS, KnownApps
from services.timefmt import household_tz
from services.phone_plan import PhonePerson, plan_version

EVENT_SOURCE = "screen-limits"

WEEKDAYS = 7
MAX_MINUTES = 24 * 60

# A parent adds any whole number of minutes; a whole day is no limit for
# the rest of that day, which the phone needs no other way to say.
MIN_GRANT = 1
UNLIMITED = MAX_MINUTES

WAITING = "waiting"
GRANTED = "granted"
DECLINED = "declined"

# Days of limits a phone is told beyond today, so it keeps them offline.
DAYS_AHEAD = 14

# A child's requests a day, so asking can't flood the parents' alerts.
MAX_REQUESTS_A_DAY = 10


class HouseholdDay:
    """The household's calendar day, which limits count by."""

    def __init__(self, conn: sqlite3.Connection, now: datetime | None = None) -> None:
        self._zone = household_tz(conn)
        self._now = now or datetime.now(timezone.utc)

    def time_zone(self) -> str:
        return self._zone.key

    def today(self) -> date:
        return self._now.astimezone(self._zone).date()

    def reported(self, text: str) -> date:
        """A phone's day: today or yesterday, whose last minutes it may send after midnight."""
        try:
            day = date.fromisoformat(text)
        except ValueError:
            day = None

        if day not in (self.today(), self.today() - timedelta(days=1)):
            raise ServiceError("limits.bad_day", "That isn't today or yesterday in the household's time zone.",
                               field="date")

        return day


class DailyLimits:
    """One person's minutes a day by day of the week; None is no limit."""

    def __init__(self, conn: sqlite3.Connection, user_id: int) -> None:
        self._conn = conn
        self._user_id = user_id

    def minutes(self) -> list[int | None]:
        rows = self._conn.execute("SELECT weekday, minutes FROM daily_limits WHERE user_id = ?", (self._user_id,))
        by_day = {row["weekday"]: row["minutes"] for row in rows}
        return [by_day.get(weekday) for weekday in range(WEEKDAYS)]

    def on(self, day: date, calendar: HolidayCalendar) -> int | None:
        """A holiday counts as the day of the week it is set to."""
        return self.minutes()[calendar.weekday(day)]

    def replace(self, days: list[int | None]) -> None:
        if len(days) != WEEKDAYS:
            raise ServiceError("limits.bad_days", "Give a limit, or none, for each of the seven days.", field="days")

        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM daily_limits WHERE user_id = ?", (self._user_id,))
            self._conn.executemany(
                "INSERT INTO daily_limits (user_id, weekday, minutes) VALUES (?, ?, ?)",
                [(self._user_id, weekday, minutes) for weekday, minutes in enumerate(days) if minutes is not None],
            )


class AppLimits:
    """One person's minutes a day in chosen apps."""

    def __init__(self, conn: sqlite3.Connection, user_id: int) -> None:
        self._conn = conn
        self._user_id = user_id

    def all(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT package, label, minutes FROM app_limits WHERE user_id = ? ORDER BY label COLLATE NOCASE",
            (self._user_id,),
        )
        return [dict(row) for row in rows]

    def replace(self, limits: list[tuple[str, str, int]]) -> None:
        """(package, label, minutes) rows."""
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM app_limits WHERE user_id = ?", (self._user_id,))
            self._conn.executemany(
                "INSERT INTO app_limits (user_id, package, label, minutes) VALUES (?, ?, ?, ?)",
                [(self._user_id, package, label, minutes) for package, label, minutes in limits],
            )


class PhoneUsage:
    """The minutes each of a person's phones counted in each app."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def record(self, managed_device_id: int, day: date, apps: dict[str, int], today: date) -> None:
        """Replaces the phone's minutes for `day`; days before yesterday go."""
        with db.transaction(self._conn):
            self._conn.execute(
                "DELETE FROM managed_device_usage WHERE managed_device_id = ? AND (day = ? OR day < ?)",
                (managed_device_id, day.isoformat(), (today - timedelta(days=1)).isoformat()),
            )
            self._conn.executemany(
                "INSERT INTO managed_device_usage (managed_device_id, day, package, minutes) VALUES (?, ?, ?, ?)",
                [(managed_device_id, day.isoformat(), package, minutes) for package, minutes in apps.items()],
            )

    def of_person(self, user_id: int, day: date, other_than: int | None = None) -> dict[str, int]:
        """Minutes per app on all the person's phones, or all but `other_than`."""
        rows = self._conn.execute(
            "SELECT u.package, SUM(u.minutes) AS minutes FROM managed_device_usage u "
            "JOIN managed_devices m ON m.id = u.managed_device_id JOIN devices d ON d.id = m.device_id "
            "WHERE d.user_id = ? AND u.day = ? AND u.managed_device_id IS NOT ? GROUP BY u.package",
            (user_id, day.isoformat(), other_than),
        )
        return {row["package"]: row["minutes"] for row in rows}

    def not_counting(self, user_id: int) -> list[dict]:
        """[{id, name}]: the person's phones that last reported they may not
        count. Such a phone acts as if any limit is used up."""
        rows = self._conn.execute(
            "SELECT d.id, COALESCE(NULLIF(d.label, ''), d.mac_address) AS name "
            "FROM managed_devices m JOIN devices d ON d.id = m.device_id "
            "WHERE d.user_id = ? AND m.usage_access = 0 ORDER BY d.id",
            (user_id,),
        )
        return [dict(row) for row in rows]

    def most_used(self, user_id: int, day: date, limit: int) -> list[dict]:
        """[{label, minutes}]: the apps used most on all the person's
        phones. One no phone of theirs has any more has no name: left out."""
        rows = self._conn.execute(
            "WITH phones AS (SELECT m.id FROM managed_devices m JOIN devices d ON d.id = m.device_id "
            "WHERE d.user_id = ?) "
            "SELECT names.label, SUM(used.minutes) AS minutes FROM managed_device_usage used "
            "JOIN (SELECT package, MIN(label) AS label FROM managed_device_apps "
            "WHERE managed_device_id IN (SELECT id FROM phones) GROUP BY package) names "
            "ON names.package = used.package "
            "WHERE used.managed_device_id IN (SELECT id FROM phones) AND used.day = ? AND used.minutes > 0 "
            "GROUP BY used.package ORDER BY minutes DESC, names.label COLLATE NOCASE LIMIT ?",
            (user_id, day.isoformat(), limit),
        )
        return [dict(row) for row in rows]


class ExtraTime:
    """Minutes a parent added to one person's limits for one day."""

    def __init__(self, conn: sqlite3.Connection, user_id: int) -> None:
        self._conn = conn
        self._user_id = user_id

    def add(self, day: date, package: str | None, minutes: int) -> None:
        with db.transaction(self._conn):
            self.insert(day, package, minutes)

    def insert(self, day: date, package: str | None, minutes: int, request_id: int | None = None,
               on_phone: bool = False) -> None:
        """`add()` inside a transaction the caller already holds. `on_phone`: a parent added it on the phone
        itself (services/phone_overrides.py)."""
        self._conn.execute(
            "INSERT INTO extra_time (user_id, day, package, minutes, request_id, created_at, added_on_phone) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (self._user_id, day.isoformat(), package, minutes, request_id, db.now_iso(), int(on_phone)),
        )

    def on(self, day: date) -> dict:
        """{"total": whole-phone minutes, "apps": {package: minutes}}, each at most a day."""
        rows = self._conn.execute(
            "SELECT package, MIN(SUM(minutes), ?) AS minutes FROM extra_time WHERE user_id = ? AND day = ? "
            "AND taken_back_at IS NULL GROUP BY package",
            (UNLIMITED, self._user_id, day.isoformat()),
        ).fetchall()

        return {
            "total": next((row["minutes"] for row in rows if row["package"] is None), 0),
            "apps": {row["package"]: row["minutes"] for row in rows if row["package"] is not None},
        }

    def unasked(self, day: date) -> list[dict]:
        """Time a parent added on `day` without a request, oldest first."""
        rows = self._conn.execute(
            "SELECT id, package, minutes, created_at, taken_back_at, added_on_phone FROM extra_time "
            "WHERE user_id = ? AND day = ? AND request_id IS NULL ORDER BY id",
            (self._user_id, day.isoformat()),
        )
        return [dict(row) for row in rows]

    def granted(self, day: date) -> dict[int, dict]:
        """The time given in answer to each of `day`'s requests, by request id."""
        rows = self._conn.execute(
            "SELECT id, request_id, taken_back_at FROM extra_time "
            "WHERE user_id = ? AND day = ? AND request_id IS NOT NULL",
            (self._user_id, day.isoformat()),
        )
        return {row["request_id"]: dict(row) for row in rows}

    def take_back(self, extra_id: int, day: date) -> dict | None:
        """Takes back `day`'s entry `extra_id`; the entry, or None when it
        isn't one of this person's for `day` or was already taken back."""
        with db.transaction(self._conn):
            row = self._conn.execute(
                "UPDATE extra_time SET taken_back_at = ? WHERE id = ? AND user_id = ? AND day = ? "
                "AND taken_back_at IS NULL RETURNING package, minutes",
                (db.now_iso(), extra_id, self._user_id, day.isoformat()),
            ).fetchone()
        return dict(row) if row else None


class TimeRequests:
    """One person's requests for more time."""

    def __init__(self, conn: sqlite3.Connection, user_id: int) -> None:
        self._conn = conn
        self._user_id = user_id

    def ask(self, device_id: int, day: date, package: str | None, label: str | None) -> tuple[dict, bool]:
        """The request, and whether it is new: asking again while one waits answers that one, unless
        its phone is no longer theirs, which hides it from the parents (internal #771). Checked and saved in one
        transaction: two of the child's phones may ask at the same moment (internal #817)."""
        with db.transaction(self._conn):
            waiting = self._conn.execute(
                "SELECT * FROM time_requests WHERE user_id = ? AND day = ? AND package IS ? AND status = ? "
                "AND device_id IN (SELECT id FROM devices WHERE user_id = ?)",
                (self._user_id, day.isoformat(), package, WAITING, self._user_id),
            ).fetchone()
            if waiting is not None:
                return dict(waiting), False

            asked = self._conn.execute(
                "SELECT COUNT(*) FROM time_requests WHERE user_id = ? AND day = ?", (self._user_id, day.isoformat()),
            ).fetchone()[0]
            if asked >= MAX_REQUESTS_A_DAY:
                raise ServiceError("limits.too_many_requests", "That's enough asking for today.", status=429)

            request_id = self._conn.execute(
                "INSERT INTO time_requests (user_id, device_id, day, package, label, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (self._user_id, device_id, day.isoformat(), package, label, db.now_iso()),
            ).lastrowid

        return self.get(request_id), True

    def get(self, request_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM time_requests WHERE id = ? AND user_id = ?", (request_id, self._user_id),
        ).fetchone()
        return dict(row) if row else None

    def on(self, day: date) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM time_requests WHERE user_id = ? AND day = ? ORDER BY id", (self._user_id, day.isoformat()),
        )
        return [dict(row) for row in rows]

    def answer(self, request: dict, minutes: int | None, extra: ExtraTime) -> bool:
        """Answers a waiting request and adds its minutes in one transaction. False when it was answered
        already: a double click, or two parents at once, must not add the time twice (internal #463)."""
        with db.transaction(self._conn):
            claimed = self._conn.execute(
                "UPDATE time_requests SET status = ?, minutes = ?, decided_at = ? WHERE id = ? AND status = ?",
                (GRANTED if minutes else DECLINED, minutes, db.now_iso(), request["id"], WAITING),
            ).rowcount
            if claimed and minutes:
                extra.insert(date.fromisoformat(request["day"]), request["package"], minutes, request["id"])
        return bool(claimed)


class TimeRequestAlerts:
    """The parents' ntfy alert that a child asks for more time."""

    def __init__(self, alerts: DeviceAlerts | None = None) -> None:
        self._alerts = alerts or DeviceAlerts(EVENT_SOURCE)

    def send(self, conn: sqlite3.Connection, person: str, device_id: int, label: str | None) -> bool:
        what = label or "their phone"
        message = f"OptiGate: {person} asks for more time on {what}. Answer on the device page."

        return self._alerts.send(conn, device_id, message, SCREEN_TIME_PART)


class PhoneLimits:
    """What one managed phone keeps: its person's limits for yesterday,
    today and the next two weeks, holidays applied, so it counts and
    pauses with no signal."""

    def __init__(self, conn: sqlite3.Connection, device_id: int, now: datetime | None = None) -> None:
        self._conn = conn
        self._device = conn.execute("SELECT id, user_id, group_id FROM devices WHERE id = ?", (device_id,)).fetchone()
        self._day = HouseholdDay(conn, now)

    def answer(self) -> dict:
        """GET /managed/api/v1/limits."""
        body = {"time_zone": self._day.time_zone(), "days": self._days(), "apps": self._apps()}
        return {"version": plan_version(body), **body}

    def version(self) -> str:
        return self.answer()["version"]

    def on(self, day: date) -> int | None:
        """The day's minutes, or None for no limit."""
        return self._minutes([day])[0]

    def _days(self) -> list[dict]:
        today = self._day.today()
        days = [today + timedelta(days=offset) for offset in range(-1, DAYS_AHEAD + 1)]
        return [{"date": day.isoformat(), "minutes": minutes} for day, minutes in zip(days, self._minutes(days))]

    def _minutes(self, days: list[date]) -> list[int | None]:
        if self._person() is None:
            return [None for _ in days]

        calendar = HolidayCalendars(self._conn).for_target(
            user_id=self._device["user_id"], group_id=self._device["group_id"], device_id=self._device["id"],
        )
        limits = DailyLimits(self._conn, self._device["user_id"])
        return [limits.on(day, calendar) for day in days]

    def _apps(self) -> list[dict]:
        if self._person() is None:
            return []

        return [{"package": a["package"], "minutes": a["minutes"]} for a in AppLimits(self._conn, self._device["user_id"]).all()]

    def _person(self) -> int | None:
        return self._device["user_id"] if self._device else None



class ScreenLimits:
    """Limits for the phone (its report and requests) and for the device
    page (setting limits, adding time, answering requests), all through
    the phone's person."""

    def __init__(self, conn: sqlite3.Connection, alerts: TimeRequestAlerts | None = None,
                 now: datetime | None = None) -> None:
        self._conn = conn
        self._alerts = alerts or TimeRequestAlerts()
        self._now = now
        self._day = HouseholdDay(conn, now)

    # ---- the phone ----

    def policy(self, device_id: int) -> dict:
        return PhoneLimits(self._conn, device_id, self._now).answer()

    def version(self, device_id: int) -> str:
        return PhoneLimits(self._conn, device_id, self._now).version()

    def report(self, managed_device_id: int, device_id: int, day_text: str, usage_access: bool,
               apps: dict[str, int]) -> dict:
        """Keeps the phone's minutes; answers what the person's other phones
        used, the day's extra time and its requests."""
        day = self._day.reported(day_text)

        with db.transaction(self._conn):
            self._conn.execute("UPDATE managed_devices SET usage_access = ? WHERE id = ?",
                               (int(usage_access), managed_device_id))
        PhoneUsage(self._conn).record(managed_device_id, day, apps, self._day.today())

        person = self._person(device_id)
        if person is None:
            return {"date": day.isoformat(), "others": {"total": 0, "apps": {}}, "extra": {"total": 0, "apps": {}},
                    "requests": []}

        others = PhoneUsage(self._conn).of_person(person["id"], day, other_than=managed_device_id)
        return {
            "date": day.isoformat(),
            "others": {"total": sum(others.values()), "apps": others},
            "extra": ExtraTime(self._conn, person["id"]).on(day),
            "requests": [self._phone_request(r) for r in TimeRequests(self._conn, person["id"]).on(day)],
        }

    def ask(self, device_id: int, day_text: str, package: str | None) -> dict:
        """A child's "Ask for more time"; the parents hear of a new one."""
        day = self._day.reported(day_text)
        person = self._person_or_refuse(device_id)
        label = self._label(device_id, person["id"], package) if package else None

        request, new = TimeRequests(self._conn, person["id"]).ask(device_id, day, package, label)
        if new:
            self._alerts.send(self._conn, person["display_name"], device_id, label)

        return self._phone_request(request)

    # ---- the device page ----

    def view(self, device_id: int) -> dict | None:
        """The Manage card's part, or None for a phone without a person."""
        person = self._person(device_id)
        if person is None:
            return None

        today = self._day.today()
        used = PhoneUsage(self._conn).of_person(person["id"], today)
        extra = ExtraTime(self._conn, person["id"]).on(today)
        requests = TimeRequests(self._conn, person["id"]).on(today)
        usage_access = self._conn.execute(
            "SELECT usage_access FROM managed_devices WHERE device_id = ?", (device_id,),
        ).fetchone()

        return {
            "days": DailyLimits(self._conn, person["id"]).minutes(),
            "apps": [
                {**app, "used": used.get(app["package"], 0), "extra": extra["apps"].get(app["package"], 0)}
                for app in AppLimits(self._conn, person["id"]).all()
            ],
            "known": [
                {**app, "used": used.get(app["package"], 0)} for app in KnownApps(self._conn).on_device(device_id)
            ],
            "today": self.today(device_id),
            "requests": [
                {"id": r["id"], "package": r["package"], "label": r["label"], "created_at": r["created_at"]}
                for r in requests if r["status"] == WAITING
            ],
            "answers": self._answers(device_id, person["id"], today, requests),
            "usage_access": None if usage_access is None or usage_access[0] is None else bool(usage_access[0]),
        }

    def today(self, device_id: int) -> dict | None:
        """What the phone's person used of today's limit, on all their
        phones; None for a phone without a person. `minutes` None is no limit."""
        person = self._person(device_id)
        if person is None:
            return None

        today = self._day.today()
        return {
            "date": today.isoformat(),
            "minutes": PhoneLimits(self._conn, device_id, self._now).on(today),
            "used": sum(PhoneUsage(self._conn).of_person(person["id"], today).values()),
            "extra": ExtraTime(self._conn, person["id"]).on(today)["total"],
            "not_counting": PhoneUsage(self._conn).not_counting(person["id"]),
        }

    def change_limits(self, device_id: int, days: list[int | None] | None, apps: dict[str, int | None]) -> Notice:
        """`days` None keeps them. `apps`: minutes, or None for no limit, by package, for apps on the
        person's list or this phone; the person's other apps keep theirs, which another parent may have
        just set (internal #771)."""
        person = self._person_or_refuse(device_id)
        limits = AppLimits(self._conn, person["id"])

        saved = limits.all()
        minutes = {app["package"]: app["minutes"] for app in saved} | apps
        limited = {package: allowed for package, allowed in minutes.items() if allowed is not None}
        if len(limited) > MAX_APPS:
            raise ServiceError("limits.over_app_limit", f"Limit at most {MAX_APPS} apps.", params={"max": MAX_APPS},
                               field="apps")
        chosen = KnownApps.choose(list(limited), saved + KnownApps(self._conn).on_device(device_id))

        if days is not None:
            DailyLimits(self._conn, person["id"]).replace(days)
        limits.replace([(app.package, app.label, limited[app.package]) for app in chosen])
        return Notice("limits.saved", "Saved. The phones apply it within a few minutes while they are on.")

    def add_time(self, device_id: int, package: str | None, minutes: int) -> Notice:
        """Extra time today, unasked, for the whole phone or one app."""
        person = self._person_or_refuse(device_id)
        if package is not None:
            self._label(device_id, person["id"], package)

        ExtraTime(self._conn, person["id"]).add(self._day.today(), package, minutes)
        return self._added(minutes)

    def answer(self, device_id: int, request_id: int, minutes: int | None) -> Notice:
        """`minutes` None says no."""
        person = self._person_or_refuse(device_id)
        requests = TimeRequests(self._conn, person["id"])
        request = requests.get(request_id)

        if request is None or not requests.answer(request, minutes, ExtraTime(self._conn, person["id"])):
            raise ServiceError("limits.request_gone", "That request was already answered.", status=404)
        if minutes is None:
            return Notice("limits.request_declined", "Said no. The phone shows the answer.")
        return self._added(minutes)

    def take_back(self, device_id: int, extra_id: int) -> Notice:
        """Takes back time a parent added today, unasked or answering a
        request (internal #483). The phones apply it at their next check-in; the
        request, if any, stays answered."""
        person = self._person_or_refuse(device_id)
        entry = ExtraTime(self._conn, person["id"]).take_back(extra_id, self._day.today())
        if entry is None:
            raise ServiceError("limits.extra_gone", "That time was already taken back, or isn't today's.", status=404)

        what = self._labels(device_id, person["id"]).get(entry["package"], entry["package"]) \
            if entry["package"] else "the whole phone"
        if entry["minutes"] >= UNLIMITED:
            message = f"A parent ended no limit today for {person['display_name']} ({what})."
            notice = Notice("limits.unlimited_ended",
                            "No limit today ended. The phones count the usual limit again from their next check-in.")
        else:
            message = f"A parent took back {entry['minutes']} minutes added today for {person['display_name']} ({what})."
            notice = Notice("limits.time_taken_back",
                            f"Took back {entry['minutes']} minutes. The phones apply it at their next check-in.",
                            params={"minutes": entry["minutes"]})
        system_events.log_event(self._conn, EVENT_SOURCE, "info", message)
        return notice

    # ---- shared ----

    @staticmethod
    def _added(minutes: int) -> Notice:
        if minutes >= UNLIMITED:
            return Notice("limits.unlimited_today", "No limit for the rest of today.")

        return Notice("limits.time_added", f"Added {minutes} minutes for today.", params={"minutes": minutes})

    def _answers(self, device_id: int, user_id: int, day: date, requests: list[dict]) -> list[dict]:
        """The day's answered requests and the time a parent added unasked, in order.
        `minutes` is None for a no; `asked` tells an answer from time added unasked."""
        labels = self._labels(device_id, user_id)
        extra = ExtraTime(self._conn, user_id)
        granted = extra.granted(day)
        answered = [
            {"package": r["package"], "label": r["label"], "minutes": r["minutes"], "at": r["decided_at"],
             "asked": True, "on_phone": False, **self._extra_ref(granted.get(r["id"]))}
            for r in requests if r["status"] != WAITING
        ]
        added = [
            {"package": e["package"], "label": labels.get(e["package"], e["package"]) if e["package"] else None,
             "minutes": e["minutes"], "at": e["created_at"], "asked": False, "on_phone": bool(e["added_on_phone"]),
             **self._extra_ref(e)}
            for e in extra.unasked(day)
        ]
        return sorted(answered + added, key=lambda answer: answer["at"] or "")

    @staticmethod
    def _extra_ref(entry: dict | None) -> dict:
        """Which extra_time row an answer added (null for a no) and whether
        it was taken back, so the device page can offer Take back."""
        if entry is None:
            return {"extra_id": None, "taken_back": False}
        return {"extra_id": entry["id"], "taken_back": entry["taken_back_at"] is not None}

    @staticmethod
    def _phone_request(row: dict) -> dict:
        return {"id": row["id"], "package": row["package"], "status": row["status"], "minutes": row["minutes"]}

    def _labels(self, device_id: int, user_id: int) -> dict[str, str]:
        offered = AppLimits(self._conn, user_id).all() + KnownApps(self._conn).on_device(device_id)
        return {app["package"]: app["label"] for app in offered}

    def _label(self, device_id: int, user_id: int, package: str) -> str:
        labels = self._labels(device_id, user_id)

        if package not in labels:
            raise ServiceError("limits.unknown_app", "That app isn't on this phone.", field="package")

        return labels[package]

    def _person(self, device_id: int) -> sqlite3.Row | None:
        return self._phone_person().of(device_id)

    def _person_or_refuse(self, device_id: int) -> sqlite3.Row:
        return self._phone_person().required(device_id)

    def _phone_person(self) -> PhonePerson:
        return PhonePerson(self._conn, "limits.no_person",
                           "Assign this phone to a person first: limits belong to a person.")
