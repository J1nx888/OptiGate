"""Screen time on managed phones (internal #214 Phase 2 slice 4,
the internal design notes, "Bedtime and downtime").

Bedtime is the box's own full-lockout schedules: while one is in effect
for a phone, the phone pauses every app but its dialer, texting app and
clock and its person's bedtime apps (BedtimeApps). Downtime is a
non-lockout schedule's own list of apps (ScheduleApps), paused while it
is in effect, or with "only these apps" the only ones that work then
besides calls (internal #718). PhonePlan turns both into the next two weeks of periods
from the same schedule evaluation enforcement uses, holidays and
overrides included, so a phone keeps to them with no signal.
"""
from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import db
import matching
import schedule_eval
from services import schedules
from services.app_approvals import PhoneApp
from services.result import Notice, ServiceError
from services.phone_plan import PhonePerson, plan_version
from services.timefmt import iso_utc_dt, parse_utc_ts

# How far ahead a phone is told its periods; it fetches again long before.
HORIZON = timedelta(days=14)

# Most apps one list may hold.
MAX_APPS = 200

# What a schedule's apps mean on managed phones (schedules.app_mode, internal #718):
# paused while it is on, or the only ones that work then besides calls.
PAUSE = "pause"
ONLY = "only"
APP_MODES = (PAUSE, ONLY)


class _AppList:
    """One list of (package, label) rows hanging from a parent row."""

    def __init__(self, conn: sqlite3.Connection, table: str, column: str, owner: int) -> None:
        self._conn = conn
        self._table = table
        self._column = column
        self._owner = owner

    def all(self) -> list[dict]:
        rows = self._conn.execute(
            f"SELECT package, label FROM {self._table} WHERE {self._column} = ? ORDER BY label COLLATE NOCASE",
            (self._owner,),
        )
        return [{"package": row["package"], "label": row["label"]} for row in rows]

    def packages(self) -> list[str]:
        return sorted(app["package"] for app in self.all())

    def replace(self, apps: list[PhoneApp]) -> None:
        with db.transaction(self._conn):
            self._write(apps)

    def _write(self, apps: list[PhoneApp]) -> None:
        self._conn.execute(f"DELETE FROM {self._table} WHERE {self._column} = ?", (self._owner,))
        self._conn.executemany(
            f"INSERT INTO {self._table} ({self._column}, package, label) VALUES (?, ?, ?)",
            [(self._owner, app.package, app.label) for app in apps],
        )


class ScheduleApps(_AppList):
    """The apps a non-lockout schedule pauses on the managed phones it
    reaches, or with its mode ONLY the only ones that work there."""

    def __init__(self, conn: sqlite3.Connection, schedule_id: int) -> None:
        super().__init__(conn, "schedule_apps", "schedule_id", schedule_id)

    def mode(self) -> str:
        return self._conn.execute("SELECT app_mode FROM schedules WHERE id = ?", (self._owner,)).fetchone()[0]

    def set(self, apps: list[PhoneApp], mode: str) -> None:
        with db.transaction(self._conn):
            self._write(apps)
            self._conn.execute("UPDATE schedules SET app_mode = ? WHERE id = ?", (mode, self._owner))


class BedtimeApps(_AppList):
    """A person's apps that keep working at bedtime."""

    def __init__(self, conn: sqlite3.Connection, user_id: int) -> None:
        super().__init__(conn, "bedtime_apps", "user_id", user_id)


class KnownApps:
    """The apps the managed phones reported, for a parent to pick from."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def household(self) -> list[dict]:
        """Every phone's apps, each with the phones that have it: two apps of
        one name (a Samsung and a Google Calendar) are told apart by them."""
        apps = self._listed("")
        devices = self._devices()

        return [{**app, "devices": devices.get(app["package"], [])} for app in apps]

    def on_device(self, device_id: int) -> list[dict]:
        return self._listed("WHERE m.device_id = ?", device_id)

    def _listed(self, where: str, *params) -> list[dict]:
        rows = self._conn.execute(
            "SELECT a.package, MIN(a.label) AS label FROM managed_device_apps a "
            f"JOIN managed_devices m ON m.id = a.managed_device_id {where} "
            "GROUP BY a.package ORDER BY label COLLATE NOCASE",
            params,
        )
        return [{"package": row["package"], "label": row["label"]} for row in rows]

    def _devices(self) -> dict[str, list[str]]:
        """Each package's phones by name, sorted."""
        rows = self._conn.execute(
            "SELECT DISTINCT a.package, COALESCE(d.label, d.mac_address) AS name FROM managed_device_apps a "
            "JOIN managed_devices m ON m.id = a.managed_device_id JOIN devices d ON d.id = m.device_id "
            "ORDER BY name COLLATE NOCASE",
        )
        devices: dict[str, list[str]] = {}

        for row in rows:
            devices.setdefault(row["package"], []).append(row["name"])

        return devices

    @staticmethod
    def choose(packages: list[str], offered: list[dict]) -> list[PhoneApp]:
        """The `packages` a parent ticked, each one of the `offered` apps."""
        labels = {app["package"]: app["label"] for app in offered}

        if len(set(packages)) > MAX_APPS:
            raise ServiceError("screen_time.over_limit", f"Choose at most {MAX_APPS} apps.",
                               params={"max": MAX_APPS}, field="packages")

        unknown = [p for p in packages if p not in labels]
        if unknown:
            raise ServiceError("screen_time.unknown_app", "That app isn't on a managed phone.", field="packages")

        return [PhoneApp(package, labels[package], preloaded=False, pausable=True) for package in sorted(set(packages))]


@dataclass(frozen=True)
class _State:
    """What a phone does during one stretch of time."""

    bedtime: bool
    apps: frozenset[str]
    # The only apps that work besides calls, or None when no "only these apps" schedule is on.
    only: frozenset[str] | None = None

    def idle(self) -> bool:
        return not self.bedtime and not self.apps and self.only is None


class PlanInputs:
    """Every row a phone's plan is worked out from, as one stamp: the
    device's person and group, its own screen time off, and every
    schedule, holiday and bedtime apps table whole (all small). A changed
    row anywhere in them changes the stamp."""

    _TABLES = (
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND (name LIKE 'schedule%' OR name LIKE 'holiday%' OR name = 'bedtime_apps') ORDER BY name"
    )

    def __init__(self, conn: sqlite3.Connection, device: sqlite3.Row) -> None:
        self._conn = conn
        self._device = device

    def stamp(self) -> str:
        digest = hashlib.sha256(repr(tuple(self._device)).encode("utf-8"))
        off = self._conn.execute(
            "SELECT screen_time_off_until FROM managed_devices WHERE device_id = ?", (self._device["id"],),
        ).fetchone()
        digest.update(repr(off and off[0]).encode("utf-8"))
        digest.update(repr(ReportedApps(self._conn, self._device["id"]).packages()).encode("utf-8"))

        for (table,) in self._conn.execute(self._TABLES).fetchall():
            rows = sorted(repr(tuple(row)) for row in self._conn.execute(f'SELECT * FROM "{table}"'))
            digest.update(f"\n{table}\n".encode("utf-8"))
            digest.update("\n".join(rows).encode("utf-8"))

        return digest.hexdigest()


class ReportedApps:
    """The apps one managed phone last reported. An "only these apps" period
    also lists the ones outside its list to pause, for an app from before
    internal #718, which reads only that list: it pauses those and misses apps
    installed since its last report, instead of pausing nothing."""

    def __init__(self, conn: sqlite3.Connection, device_id: int) -> None:
        self._conn = conn
        self._device_id = device_id

    def packages(self) -> frozenset[str]:
        rows = self._conn.execute(
            "SELECT a.package FROM managed_device_apps a JOIN managed_devices m ON m.id = a.managed_device_id "
            "WHERE m.device_id = ?",
            (self._device_id,),
        )
        return frozenset(row[0] for row in rows)


@dataclass(frozen=True)
class _KeptPlan:
    """A phone's answer, good from `since` until `until` while its inputs
    keep `stamp`."""

    stamp: str
    since: datetime
    until: datetime
    answer: dict

    def serves(self, stamp: str, now: datetime) -> bool:
        return self.stamp == stamp and self.since <= now < self.until


class PhonePlan:
    """One managed phone's bedtime and downtime periods from now to the
    horizon. The span is counted from the start of the UTC day, so the
    answer only changes when a period ends, a day passes, or a parent
    changes something (PlanInputs). Each phone's answer is kept until
    then: every check-in asks for its version, and working the two weeks
    out costs over a thousand queries (internal #463)."""

    # Device id -> its last answer, for this process.
    _kept: dict[int, _KeptPlan] = {}

    def __init__(self, conn: sqlite3.Connection, device_id: int, now: datetime | None = None) -> None:
        self._conn = conn
        self._device = conn.execute("SELECT id, user_id, group_id FROM devices WHERE id = ?", (device_id,)).fetchone()
        self._now = now or datetime.now(timezone.utc)

    def answer(self) -> dict:
        """GET /managed/api/v1/time. Callers don't change it: it may be kept."""
        if self._device is None:
            return self._work_out()

        stamp = PlanInputs(self._conn, self._device).stamp()
        kept = PhonePlan._kept.get(self._device["id"])

        if kept is not None and kept.serves(stamp, self._now):
            return kept.answer

        answer = self._work_out()
        PhonePlan._kept[self._device["id"]] = _KeptPlan(stamp, self._now, self._good_until(answer), answer)
        return answer

    def _work_out(self) -> dict:
        body = {"periods": self.periods(), "bedtime_apps": self._bedtime_apps()}
        return {"version": plan_version(body), **body}

    def _good_until(self, answer: dict) -> datetime:
        """When the answer next changes by itself: a period ends, or the UTC day turns."""
        tomorrow = self._now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        ends = (parse_utc_ts(period["end"]) for period in answer["periods"])
        return min([tomorrow, *(end for end in ends if end is not None)])

    def version(self) -> str:
        return self.answer()["version"]

    def periods(self) -> list[dict]:
        if self._device is None:
            return []

        reaching = [s for s in self._conn.execute("SELECT * FROM schedules")
                    if matching.schedule_applies_to_device(self._conn, self._device, s)]
        apps = {s["id"]: frozenset(ScheduleApps(self._conn, s["id"]).packages()) for s in reaching}

        if not any(s["lockout_all"] or apps[s["id"]] or s["app_mode"] == ONLY for s in reaching):
            return []

        day = self._now.replace(hour=0, minute=0, second=0, microsecond=0)
        start = day - timedelta(days=1)
        end = day + timedelta(days=1) + HORIZON

        stretches = self._stretches(reaching, apps, start, end)
        reported = ReportedApps(self._conn, self._device["id"]).packages()

        return [self._period(a, b, state, reported) for a, b, state in stretches if b > self._now and not state.idle()]

    @staticmethod
    def _period(start: datetime, end: datetime, state: _State, reported: frozenset[str]) -> dict:
        """One period as the phone reads it; `only` only while an "only these apps" schedule is on."""
        period = {"start": iso_utc_dt(start), "end": iso_utc_dt(end), "bedtime": state.bedtime}

        if state.only is None:
            return {**period, "apps": sorted(state.apps)}

        return {**period, "apps": sorted(state.apps | (reported - state.only)), "only": sorted(state.only)}

    def _stretches(self, schedules: list, apps: dict, start: datetime, end: datetime) -> list[tuple]:
        """[start, end) cut where anything could change, each piece judged
        at its middle, and neighbours in the same state joined."""
        marks = {start, end} | self._override_ends(start, end)

        for schedule in schedules:
            windows = schedule_eval.windows_for(self._conn, schedule["id"])
            marks.update(schedule_eval.change_points(windows, schedule["time_zone"], start, end - start))

        ordered = sorted(m for m in marks if start <= m <= end)
        stretches: list[tuple] = []

        for a, b in zip(ordered, ordered[1:]):
            state = self._state_at(schedules, apps, a + (b - a) / 2)

            if stretches and stretches[-1][2] == state and stretches[-1][1] == a:
                stretches[-1] = (stretches[-1][0], b, state)
            else:
                stretches.append((a, b, state))

        return stretches

    def _state_at(self, schedules: list, apps: dict, moment: datetime) -> _State:
        active = [s for s in schedules if schedule_eval.schedule_is_active_for_device(self._conn, s, self._device, moment)]

        if any(s["lockout_all"] for s in active):
            return _State(bedtime=True, apps=frozenset())

        paused = frozenset().union(*(apps[s["id"]] for s in active if s["app_mode"] == PAUSE))
        lists = [apps[s["id"]] for s in active if s["app_mode"] == ONLY]

        # With two "only these apps" lists on, only the apps on both work.
        only = frozenset.intersection(*lists) if lists else None
        return _State(bedtime=False, apps=paused, only=only)

    def _override_ends(self, start: datetime, end: datetime) -> set[datetime]:
        """When an override ends, or bedtime and downtime turned off on the phone come back."""
        rows = self._conn.execute(
            "SELECT expires_at FROM schedule_overrides WHERE device_id = ? OR user_id = ? OR group_id = ? "
            "UNION ALL SELECT screen_time_off_until FROM managed_devices "
            "WHERE device_id = ? AND screen_time_off_until IS NOT NULL",
            (self._device["id"], self._device["user_id"], self._device["group_id"], self._device["id"]),
        )
        moments = (parse_utc_ts(row[0]) for row in rows)
        return {m for m in moments if m is not None and start < m < end}

    def _bedtime_apps(self) -> list[str]:
        if self._device is None or self._device["user_id"] is None:
            return []

        return BedtimeApps(self._conn, self._device["user_id"]).packages()



class ScreenTime:
    """The dashboard's side: a schedule's downtime apps and a person's
    bedtime apps, picked from the apps the managed phones reported."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def schedule_view(self, schedule_id: int) -> dict:
        apps = ScheduleApps(self._conn, schedule_id)

        return {
            "apps": apps.all(),
            "known": KnownApps(self._conn).household(),
            "mode": apps.mode(),
        }

    def set_schedule_apps(self, schedule_id: int, packages: list[str], mode: str | None = None) -> Notice:
        """`mode` None keeps the schedule's own; a full lockout's is PAUSE."""
        schedule = schedules.schedule_or_404(self._conn, schedule_id)
        mode = mode or (PAUSE if schedule["lockout_all"] else schedule["app_mode"])

        if schedule["lockout_all"] and (packages or mode == ONLY):
            raise ServiceError("screen_time.lockout_pauses_all",
                               "A full lockout already pauses every app on managed phones.", field="packages")

        current = ScheduleApps(self._conn, schedule_id)
        current.set(KnownApps.choose(packages, current.all() + KnownApps(self._conn).household()), mode)

        if mode == ONLY:
            return Notice("screen_time.schedule_saved_only",
                          "Saved. While the schedule is on, only these apps and calls work on managed phones.")

        return Notice("screen_time.schedule_saved", "Saved. Managed phones pause these apps while the schedule is on.")

    def bedtime_view(self, device_id: int) -> dict | None:
        """The device page's part, or None for a phone without a person."""
        person = self._person(device_id)
        if person is None:
            return None

        return {
            "apps": BedtimeApps(self._conn, person["id"]).all(),
            "known": KnownApps(self._conn).on_device(device_id),
        }

    def set_bedtime_apps(self, device_id: int, packages: list[str]) -> Notice:
        person = self._phone_person().required(device_id)

        current = BedtimeApps(self._conn, person["id"])
        current.replace(KnownApps.choose(packages, current.all() + KnownApps(self._conn).on_device(device_id)))
        return Notice("screen_time.bedtime_saved", "Saved. These apps keep working at bedtime on every one of the person's phones.")

    def _person(self, device_id: int) -> sqlite3.Row | None:
        return self._phone_person().of(device_id)

    def _phone_person(self) -> PhonePerson:
        return PhonePerson(self._conn, "screen_time.no_person",
                           "Assign this phone to a person first: bedtime apps belong to a person.")
