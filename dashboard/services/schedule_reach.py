"""Which schedules and categories reach whom, and through what (internal #256).

The category page lists the schedules a category is in; the person, group
and device pages list every category that reaches them. Both are answered
here, once, from the tables and the schedule evaluation enforcement reads:
controller/dns_rules.py's CategoryApplicability blocks a category for a
device when it applies to the device at all times
(matching.category_applies_to_device()), or through a schedule that is not
a full lockout, applies to the device and is in effect for it
(schedule_eval.schedule_is_active_for_device(), override-aware). Built on
the same calls, so a page cannot disagree with what is blocked."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

import matching
import schedule_eval
from services.holidays import holiday_today_json, household_today
from services.schedules import schedule_summary_json
from services.timefmt import iso_utc_dt, parse_utc_ts

# How far ahead "until" is looked for. A schedule still on after this
# (e.g. every day, all day) shows "Active now" with no end.
UNTIL_HORIZON = timedelta(days=7)

# Why a row blocks less than it says, for the page to flag.
NOTE_EMPTY = "empty"  # the category has no domains, so it blocks nothing yet


@dataclass(frozen=True)
class _Links:
    """A thing's link tables to people, groups and devices."""
    key: str
    users: str
    groups: str
    devices: str


SCHEDULE_LINKS = _Links("schedule_id", "schedule_users", "schedule_groups", "schedule_devices")
CATEGORY_LINKS = _Links("category_id", "category_users", "category_groups", "category_devices")


def _linked(conn, table: str, key: str, item_id: int, column: str, value: int | None) -> bool:
    if value is None:
        return False
    return conn.execute(
        f"SELECT 1 FROM {table} WHERE {key} = ? AND {column} = ?", (item_id, value)
    ).fetchone() is not None


def _device_name(device) -> str:
    return device["label"] or device["mac_address"]


def _unit(device) -> dict:
    """The ids enforcement judges a device on."""
    return {"user_id": device["user_id"], "group_id": device["group_id"], "device_id": device["id"]}


class Target:
    """Whom a page is about: a person, a group, one device, or the whole
    household (the category page). `devices` are the devices enforcement
    applies the answer to."""

    PERSON = "person"
    GROUP = "group"
    DEVICE = "device"
    HOUSEHOLD = "household"

    def __init__(self, kind: str, target_id: int | None, devices: list[sqlite3.Row],
                 person_name: str | None = None, group_name: str | None = None) -> None:
        self.kind = kind
        self.id = target_id
        self.devices = devices
        self._person_name = person_name
        self._group_name = group_name

    @classmethod
    def person(cls, conn, user_id: int) -> "Target":
        devices = conn.execute(
            "SELECT * FROM devices WHERE user_id = ? ORDER BY COALESCE(label, mac_address)", (user_id,)
        ).fetchall()
        return cls(cls.PERSON, user_id, devices)

    @classmethod
    def group(cls, conn, group_id: int) -> "Target":
        devices = conn.execute(
            "SELECT * FROM devices WHERE group_id = ? ORDER BY COALESCE(label, mac_address)", (group_id,)
        ).fetchall()
        return cls(cls.GROUP, group_id, devices)

    @classmethod
    def device(cls, conn, device: sqlite3.Row) -> "Target":
        person = group = None
        if device["user_id"] is not None:
            row = conn.execute("SELECT display_name FROM users WHERE id = ?", (device["user_id"],)).fetchone()
            person = row["display_name"] if row else None
        if device["group_id"] is not None:
            row = conn.execute("SELECT name FROM groups WHERE id = ?", (device["group_id"],)).fetchone()
            group = row["name"] if row else None
        return cls(cls.DEVICE, device["id"], [device], person, group)

    @classmethod
    def household(cls, conn) -> "Target":
        return cls(cls.HOUSEHOLD, None, conn.execute("SELECT * FROM devices ORDER BY id").fetchall())

    def via(self, conn, links: _Links, row) -> list[dict]:
        """How a schedule or category (`row`, with its `is_global`)
        reaches this target; empty when it doesn't. The same routes
        enforcement follows: Everyone, the person or group, or the device
        (a device has a person or a group, never both)."""
        found: list[dict] = []
        if row["is_global"]:
            found.append({"kind": "everyone"})
        item = row["id"]
        if self.kind == self.PERSON:
            if _linked(conn, links.users, links.key, item, "user_id", self.id):
                found.append({"kind": "assigned"})
        elif self.kind == self.GROUP:
            if _linked(conn, links.groups, links.key, item, "group_id", self.id):
                found.append({"kind": "assigned"})
        elif self.kind == self.DEVICE:
            device = self.devices[0]
            if _linked(conn, links.users, links.key, item, "user_id", device["user_id"]):
                found.append({"kind": "person", "person_name": self._person_name})
            if _linked(conn, links.groups, links.key, item, "group_id", device["group_id"]):
                found.append({"kind": "group", "group_name": self._group_name})
            if _linked(conn, links.devices, links.key, item, "device_id", device["id"]):
                found.append({"kind": "assigned"})
        if self.kind in (self.PERSON, self.GROUP):
            for device in self.devices:
                if _linked(conn, links.devices, links.key, item, "device_id", device["id"]):
                    found.append({"kind": "device", "device_name": _device_name(device)})
        return found

    def ids(self) -> dict:
        """What it is judged on itself: the person or group alone, or the
        device with its person and group."""
        if self.kind == self.PERSON:
            return {"user_id": self.id}
        if self.kind == self.GROUP:
            return {"group_id": self.id}
        if self.kind == self.DEVICE:
            return _unit(self.devices[0])
        return {}

    def units(self, conn, schedule) -> list[dict]:
        """What a schedule's state is evaluated for: each of the target's
        devices it reaches, as enforcement does. With none, the target
        itself (a person or group with no devices yet, or, for the
        household, the people and groups the schedule names), so the page
        still says when it would be on."""
        reached = [d for d in self.devices if matching.schedule_applies_to_device(conn, d, schedule)]
        if reached:
            return [_unit(d) for d in reached]
        if self.kind in (self.PERSON, self.GROUP):
            return [self.ids()]
        if self.kind == self.HOUSEHOLD:
            if schedule["is_global"]:
                return [{}]
            users = conn.execute("SELECT user_id FROM schedule_users WHERE schedule_id = ?", (schedule["id"],))
            groups = conn.execute("SELECT group_id FROM schedule_groups WHERE schedule_id = ?", (schedule["id"],))
            return [{"user_id": r[0]} for r in users] + [{"group_id": r[0]} for r in groups]
        return []


def _in_effect(conn, schedule, units: list[dict], moment: datetime) -> bool:
    return any(schedule_eval.schedule_is_active_for_target(conn, schedule, moment, **u) for u in units)


def _shifted(conn, schedule, units: list[dict], now: datetime) -> bool:
    """A "Shift mode now" override is what holds it on, for any unit."""
    for unit in units:
        override = schedule_eval.active_override_for_target(conn, now, **unit)
        if override is not None and override["schedule_id"] == schedule["id"]:
            return True
    return False


def _moments(conn, schedule, units: list[dict], now: datetime, horizon: timedelta) -> list[datetime]:
    """Every moment within `horizon` at which the schedule's state for
    `units` could change: its own windows opening or closing, a regular
    schedule's when it is a fallback (one opening ends it), and any
    override ending."""
    schedules = [schedule]
    if schedule_eval.is_fallback(schedule):
        schedules += [s for s in conn.execute("SELECT * FROM schedules") if not schedule_eval.is_fallback(s)]
    moments: set[datetime] = set()
    for s in schedules:
        windows = schedule_eval.windows_for(conn, s["id"])
        moments.update(schedule_eval.change_points(windows, s["time_zone"], now, horizon))
    for unit in units:
        override = schedule_eval.active_override_for_target(conn, now, **unit)
        expires = parse_utc_ts(override["expires_at"]) if override is not None else None
        if expires is not None and now < expires <= now + horizon:
            moments.add(expires)
    return sorted(moments)


def ends(conn, schedule, units: list[dict], now: datetime, horizon: timedelta = UNTIL_HORIZON) -> datetime | None:
    """The first moment within `horizon` at which the schedule is no
    longer in effect for any of `units` (a window closes, a regular
    schedule takes over from a fallback, a shift ends), or None."""
    for moment in _moments(conn, schedule, units, now, horizon):
        if not _in_effect(conn, schedule, units, moment):
            return moment
    return None


@dataclass(frozen=True)
class InEffect:
    """A schedule in effect, and what it is on for. `device`: only that one
    of a person's or group's devices, not the person or group."""

    schedule: sqlite3.Row
    units: list[dict]
    device: sqlite3.Row | None = None


class ScheduleReach:
    """Whether a schedule is in effect for a target as a whole, or only on
    some of a person's or group's devices (internal #771)."""

    def __init__(self, conn, target: Target) -> None:
        self._conn = conn
        self._target = target

    def at(self, schedule: sqlite3.Row, moment: datetime) -> list[InEffect]:
        """The whole target's first, then one for each device on its own."""
        if self._target.kind in (Target.PERSON, Target.GROUP):
            return self._shared_and_alone(schedule, moment)

        units = self._target.units(self._conn, schedule)
        return [InEffect(schedule, units)] if _in_effect(self._conn, schedule, units, moment) else []

    def _shared_and_alone(self, schedule: sqlite3.Row, moment: datetime) -> list[InEffect]:
        itself = self._target.ids()
        theirs = matching.schedule_applies_to_target(self._conn, schedule, **itself) and _in_effect(
            self._conn, schedule, [itself], moment)
        filtered = [d for d in self._target.devices
                    if not d["ignored"] and matching.schedule_applies_to_device(self._conn, d, schedule)]
        if not filtered:
            return [InEffect(schedule, [itself])] if theirs else []

        on = [d for d in filtered if _in_effect(self._conn, schedule, [_unit(d)], moment)]
        shared = [d for d in on if theirs and not self._has_its_own(d, moment)]
        alone = [d for d in on if d not in shared]
        return (
            ([InEffect(schedule, [_unit(d) for d in shared])] if shared else [])
            + [InEffect(schedule, [_unit(d)], d) for d in alone]
        )

    def _has_its_own(self, device: sqlite3.Row, moment: datetime) -> bool:
        """A schedule was chosen for now on this device alone."""
        return schedule_eval.active_override_for_target(self._conn, moment, device_id=device["id"]) is not None


def targets_json(conn, schedule) -> dict:
    """Who a schedule is set for, by name."""
    sid = schedule["id"]
    return {
        "everyone": bool(schedule["is_global"]),
        "users": [{"id": r["id"], "name": r["display_name"]} for r in conn.execute(
            "SELECT u.id, u.display_name FROM schedule_users su JOIN users u ON u.id = su.user_id "
            "WHERE su.schedule_id = ? ORDER BY u.display_name COLLATE NOCASE", (sid,))],
        "groups": [{"id": r["id"], "name": r["name"]} for r in conn.execute(
            "SELECT g.id, g.name FROM schedule_groups sg JOIN groups g ON g.id = sg.group_id "
            "WHERE sg.schedule_id = ? ORDER BY g.name COLLATE NOCASE", (sid,))],
        "devices": [{"id": r["id"], "name": r["name"]} for r in conn.execute(
            "SELECT d.id, COALESCE(d.label, d.mac_address) AS name FROM schedule_devices sd "
            "JOIN devices d ON d.id = sd.device_id WHERE sd.schedule_id = ? ORDER BY name COLLATE NOCASE", (sid,))],
    }


def schedule_row(conn, schedule, target: Target, now: datetime) -> dict:
    """One schedule as every page draws it: name, windows, time zone,
    flags, who it is set for, and whether it is in effect for `target`
    right now (and until when, and whether a shift holds it on).
    `on_devices` names the devices when it is on for those alone."""
    found = ScheduleReach(conn, target).at(schedule, now)
    whole = [each for each in found if each.device is None]
    units = [unit for each in whole or found for unit in each.units]
    until = ends(conn, schedule, units, now) if found else None
    return {
        **schedule_summary_json(conn, schedule),
        "targets": targets_json(conn, schedule),
        "on_now": bool(found),
        "on_devices": [] if whole else [_device_name(each.device) for each in found],
        "until": iso_utc_dt(until) if until is not None else None,
        "shifted": _shifted(conn, schedule, units, now),
        "category_ids": [r[0] for r in conn.execute(
            "SELECT category_id FROM schedule_categories WHERE schedule_id = ? ORDER BY category_id",
            (schedule["id"],))],
    }


def schedules_reaching(conn, target: Target, now: datetime) -> list[dict]:
    """Every schedule that reaches a person, group or device, with `via`
    (how) -- the person page's Schedules card, and what the Categories
    card's schedule rows point at."""
    result = []
    for schedule in conn.execute("SELECT * FROM schedules ORDER BY name COLLATE NOCASE"):
        via = target.via(conn, SCHEDULE_LINKS, schedule)
        if via:
            result.append({**schedule_row(conn, schedule, target, now), "via": via})
    return result


class TargetNow:
    """The schedules in effect for a person, group or device right now, and
    what follows: Home's child cards and the top of each one's page."""

    def __init__(self, conn, target: Target, now: datetime) -> None:
        self._conn = conn
        self._now = now
        self._reach = ScheduleReach(conn, target)

    def all(self) -> list[dict]:
        """[{id, name, lockout_all, until, shifted, device}], the one that
        says most first: a full lockout, then a regular schedule, then a
        fallback. After those, what is on for one of a person's or group's
        devices alone, with that `device` ({id, name})."""
        whole: dict[int, datetime | None] = {}
        rows = []
        for found in self._in_effect_at(self._now):
            schedule_id = found.schedule["id"]
            until = ends(self._conn, found.schedule, found.units, self._now)
            if found.device is None:
                whole[schedule_id] = until
            elif schedule_id in whole and whole[schedule_id] == until:
                continue  # said already
            rows.append(self._json(found, until))
        return rows

    def then(self) -> dict | None:
        """{name, lockout_all} of the one that says most once the first of
        `all()` ends, for whom that one is; None when nothing follows or it
        has no end."""
        first = next(iter(self._in_effect_at(self._now)), None)
        until = ends(self._conn, first.schedule, first.units, self._now) if first else None
        if until is None:
            return None

        whose = self if first.device is None else TargetNow(self._conn, Target.device(self._conn, first.device), until)
        following = next((each for each in whose._in_effect_at(until) if each.device is None), None)
        if following is None:
            return None
        return {"name": following.schedule["name"], "lockout_all": bool(following.schedule["lockout_all"])}

    def _in_effect_at(self, moment: datetime) -> list[InEffect]:
        found = [each for schedule in self._conn.execute("SELECT * FROM schedules ORDER BY name COLLATE NOCASE")
                 for each in self._reach.at(schedule, moment)]
        return sorted(found, key=lambda each: (each.device is not None, not each.schedule["lockout_all"],
                                               schedule_eval.is_fallback(each.schedule)))

    def _json(self, found: InEffect, until: datetime | None) -> dict:
        schedule, device = found.schedule, found.device
        return {
            "id": schedule["id"],
            "name": schedule["name"],
            "lockout_all": bool(schedule["lockout_all"]),
            "until": iso_utc_dt(until) if until is not None else None,
            "shifted": _shifted(self._conn, schedule, found.units, self._now),
            "device": {"id": device["id"], "name": _device_name(device)} if device is not None else None,
        }


def schedules_with_category(conn, category_id: int, now: datetime) -> list[dict]:
    """The schedules a category is in, for its page; "on now" means in
    effect for anyone in the household."""
    household = Target.household(conn)
    return [
        schedule_row(conn, s, household, now) for s in conn.execute(
            "SELECT s.* FROM schedule_categories sc JOIN schedules s ON s.id = sc.schedule_id "
            "WHERE sc.category_id = ? ORDER BY s.name COLLATE NOCASE", (category_id,))
    ]


def blocking(conn, target: Target, now: datetime) -> dict:
    """What is blocked for a person, group or device, and through what:
    `schedules` (every schedule that reaches it) and `rows`, one per
    reason -- a full-lockout schedule (it blocks everything, so no
    category is listed under it), then each category blocked at all
    times or during a schedule, by category name -- and `holiday`, the
    holiday it is on today (internal #276), or None."""
    schedules = schedules_reaching(conn, target, now)
    rows: list[dict] = [
        {"category": None, "schedule_id": s["id"], "via": s["via"], "now": s["on_now"], "until": s["until"],
         "note": None}
        for s in schedules if s["lockout_all"]
    ]
    blocking_schedules = [s for s in schedules if not s["lockout_all"]]
    for category in conn.execute(
        f"SELECT c.*, {matching.CATEGORY_DOMAIN_COUNT_SQL} AS domain_count "
        "FROM categories c ORDER BY c.name COLLATE NOCASE"
    ):
        note = NOTE_EMPTY if category["domain_count"] == 0 else None
        ref = {"id": category["id"], "name": category["name"]}
        via = target.via(conn, CATEGORY_LINKS, category)
        if via:
            rows.append({"category": ref, "schedule_id": None, "via": via, "now": True, "until": None,
                         "note": note})
        for s in blocking_schedules:
            if category["id"] in s["category_ids"]:
                rows.append({"category": ref, "schedule_id": s["id"], "via": s["via"], "now": s["on_now"],
                             "until": s["until"], "note": note})
    holiday = holiday_today_json(conn, household_today(conn, now), **target.ids())
    return {"schedules": schedules, "rows": rows, "holiday": holiday}
