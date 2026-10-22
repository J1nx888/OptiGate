"""Which schedules and categories reach whom, and through what (internal #256).

The category page lists the schedules a category is in; the person, group
and device pages list every category that reaches them. Both are answered
here, once, from the tables and the schedule evaluation enforcement reads:
controller/adguard_sync.py's build_category_deny_rules() blocks a category
for a device when it applies to the device at all times
(matching.category_applies_to_device()), or through a schedule that is not
a full lockout, applies to the device and is in effect for it
(schedule_eval.schedule_is_active_for_device(), override-aware). Built on
the same calls, so a page cannot disagree with what is blocked.

A category over matching.MAX_SCOPED_CATEGORY_DOMAINS is enforced only for
Everyone (sync_category_subscriptions() turns AdGuard's own list on for
the whole house, and only for a schedule set for Everyone), so a row that
relies on anything narrower is flagged "too_large" instead of claimed."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

import matching
import schedule_eval
from services.schedules import schedule_summary_json
from services.timefmt import iso_utc_dt, parse_utc_ts

# How far ahead "until" is looked for. A schedule still on after this
# (e.g. every day, all day) shows "Active now" with no end.
UNTIL_HORIZON = timedelta(days=7)

# Why a row blocks less than it says, for the page to flag.
NOTE_EMPTY = "empty"  # the category has no domains, so it blocks nothing yet
NOTE_TOO_LARGE = "too_large"  # over the size limit and not set for Everyone: not enforced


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

    def units(self, conn, schedule) -> list[dict]:
        """What a schedule's state is evaluated for: each of the target's
        devices it reaches, as enforcement does. With none, the target
        itself (a person or group with no devices yet, or, for the
        household, the people and groups the schedule names), so the page
        still says when it would be on."""
        reached = [d for d in self.devices if matching.schedule_applies_to_device(conn, d, schedule)]
        if reached:
            return [{"user_id": d["user_id"], "group_id": d["group_id"], "device_id": d["id"]} for d in reached]
        if self.kind == self.PERSON:
            return [{"user_id": self.id}]
        if self.kind == self.GROUP:
            return [{"group_id": self.id}]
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
    right now (and until when, and whether a shift holds it on)."""
    units = target.units(conn, schedule)
    on_now = _in_effect(conn, schedule, units, now)
    until = ends(conn, schedule, units, now) if on_now else None
    return {
        **schedule_summary_json(conn, schedule),
        "targets": targets_json(conn, schedule),
        "on_now": on_now,
        "until": iso_utc_dt(until) if until is not None else None,
        "shifted": on_now and _shifted(conn, schedule, units, now),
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
    times or during a schedule, by category name."""
    schedules = schedules_reaching(conn, target, now)
    rows: list[dict] = [
        {"category": None, "schedule_id": s["id"], "via": s["via"], "now": s["on_now"], "until": s["until"],
         "note": None}
        for s in schedules if s["lockout_all"]
    ]
    blocking_schedules = [s for s in schedules if not s["lockout_all"]]
    for category in conn.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM category_domains cd WHERE cd.category_id = c.id) AS domain_count "
        "FROM categories c ORDER BY c.name COLLATE NOCASE"
    ):
        count = category["domain_count"]
        too_large = count > matching.MAX_SCOPED_CATEGORY_DOMAINS
        empty_note = NOTE_EMPTY if count == 0 else None
        ref = {"id": category["id"], "name": category["name"]}
        via = target.via(conn, CATEGORY_LINKS, category)
        if via:
            note = empty_note or (NOTE_TOO_LARGE if too_large and not category["is_global"] else None)
            rows.append({"category": ref, "schedule_id": None, "via": via, "now": True, "until": None,
                         "note": note})
        for s in blocking_schedules:
            if category["id"] in s["category_ids"]:
                note = empty_note or (NOTE_TOO_LARGE if too_large and not s["is_global"] else None)
                rows.append({"category": ref, "schedule_id": s["id"], "via": s["via"], "now": s["on_now"],
                             "until": s["until"], "note": note})
    return {"schedules": schedules, "rows": rows}
