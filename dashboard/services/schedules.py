"""Schedules: structured data for the API (the internal planning notes section 2e) and the
Schedules pages' rules (step 16, moved from dashboard.py with the same
checks and wording). Window labels and gap spans are sent as data -- the SPA
formats them in the viewer's language."""
from __future__ import annotations

import re
import sqlite3
import zoneinfo
from dataclasses import dataclass

import db
import schedule_coverage
import schedule_eval
from services import csvexport
from services.access import AccessLinks, AccessSelection
from services.always_blocked import AlwaysBlocked
from services.applies_to import AppliesTo
from services.pausing import STALE_SELECTION_MESSAGE
from services.overrides import ScheduleChoices
from services.result import Notice, ServiceError, not_found
from services.timefmt import iso_utc_dt

DAY_CODES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_LABELS = {"mon": "Mon", "tue": "Tue", "wed": "Wed", "thu": "Thu", "fri": "Fri", "sat": "Sat", "sun": "Sun"}

# Most windows one schedule may have -- far more than any real week needs.
MAX_SCHEDULE_WINDOWS = 20


def windows_json(conn, schedule_id: int) -> list[dict]:
    """[{"days": ["mon", ...], "start_time": "15:00", "end_time": "20:30"}]
    -- the SPA formats the "Mon–Thu 15:00–20:30" label itself (localised)."""
    return [
        {"days": w["days_of_week"].split(","), "start_time": w["start_time"], "end_time": w["end_time"]}
        for w in schedule_eval.windows_for(conn, schedule_id)
    ]


def schedule_summary_json(conn, schedule) -> dict:
    return {
        "id": schedule["id"], "name": schedule["name"], "time_zone": schedule["time_zone"],
        "lockout_all": bool(schedule["lockout_all"]), "is_fallback": bool(schedule["is_fallback"]),
        "is_global": bool(schedule["is_global"]),
        "category_count": conn.execute(
            "SELECT COUNT(*) AS c FROM schedule_categories WHERE schedule_id = ?", (schedule["id"],)
        ).fetchone()["c"],
        "windows": windows_json(conn, schedule["id"]),
    }


def coverage_json(rows: list[dict]) -> list[dict]:
    """schedule_coverage.with_gaps() rows as JSON: gap start/end as UTC ISO
    strings instead of the legacy English "Tue 20:00-20:30" spans."""
    return [
        {"kind": r["kind"], "id": r["id"], "label": r["label"],
         "gaps": [{"start": iso_utc_dt(a), "end": iso_utc_dt(b)} for a, b in r["gaps"]]}
        for r in rows
    ]


# ---------------------------------------------------------------- windows

def format_days(days_of_week: str) -> str:
    """ "mon,tue,wed,thu" -> "Mon–Thu", "sat,sun" -> "Sat, Sun", all seven
    -> "Every day": runs of three or more days collapse to a range."""
    chosen = set(days_of_week.split(","))
    if chosen >= set(DAY_CODES):
        return "Every day"
    runs, run = [], []
    for code in DAY_CODES:
        if code in chosen:
            run.append(code)
        elif run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    parts = []
    for run in runs:
        if len(run) >= 3:
            parts.append(f"{DAY_LABELS[run[0]]}–{DAY_LABELS[run[-1]]}")
        else:
            parts.extend(DAY_LABELS[code] for code in run)
    return ", ".join(parts)


def window_label(window) -> str:
    """ "Mon–Thu 15:00–20:30" (all day when start equals end) -- for the CSV
    and the classic pages; the SPA builds its own, localised."""
    days = format_days(window["days_of_week"])
    if window["start_time"] == window["end_time"]:
        return f"{days} all day"
    return f"{days} {window['start_time']}–{window['end_time']}"


def valid_time(value: str) -> bool:
    match = re.match(r"^(\d{2}):(\d{2})$", value or "")
    return bool(match) and int(match.group(1)) <= 23 and int(match.group(2)) <= 59


@dataclass(frozen=True)
class WindowInput:
    days: list[str]
    start_time: str
    end_time: str


def validate_windows(rows: list[WindowInput]) -> list[tuple[str, str, str]]:
    """(days_of_week, start, end) tuples, duplicates dropped -- or
    ServiceError(field="windows") with the legacy wording."""
    windows: list[tuple[str, str, str]] = []
    for row in rows:
        days = ",".join(d for d in DAY_CODES if d in row.days) or None
        if not days:
            raise ServiceError("schedules.windows.no_day", "Pick at least one day for every time window.",
                               field="windows")
        if not (valid_time(row.start_time) and valid_time(row.end_time)):
            raise ServiceError("schedules.windows.no_time", "Every time window needs a start and end time.",
                               field="windows")
        if (days, row.start_time, row.end_time) not in windows:
            windows.append((days, row.start_time, row.end_time))
    if not windows:
        raise ServiceError("schedules.windows.none", "Add at least one time window.", field="windows")
    if len(windows) > MAX_SCHEDULE_WINDOWS:
        raise ServiceError(
            "schedules.windows.over_limit", f"A schedule can have at most {MAX_SCHEDULE_WINDOWS} time windows.",
            params={"max": MAX_SCHEDULE_WINDOWS}, field="windows",
        )
    return windows


def replace_schedule_windows(conn, schedule_id, windows: list[tuple[str, str, str]]) -> None:
    """No commit, like replace_schedule_access()."""
    conn.execute("DELETE FROM schedule_windows WHERE schedule_id = ?", (schedule_id,))
    conn.executemany(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (?, ?, ?, ?)",
        [(schedule_id, *window) for window in windows],
    )


SCHEDULE_ACCESS = AccessLinks("schedules", "schedule_id", "schedule_users", "schedule_groups", "schedule_devices")


def replace_schedule_access(conn, schedule_id, access: AccessSelection) -> None:
    """Replaces one schedule's whole target set (Everyone + users + groups +
    devices) and ends the "Use another schedule" choices for whoever it no
    longer covers. No commit, so a bulk caller can make one transaction.
    Never touches schedule_categories: what a schedule blocks is a separate
    concern from who it applies to."""
    SCHEDULE_ACCESS.replace(conn, schedule_id, access)
    ScheduleChoices(conn, schedule_id).end_uncovered()


# ---------------------------------------------------------------- pages

def schedule_or_404(conn, schedule_id):
    row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    if row is None:
        raise not_found("schedules.not_found", "That schedule no longer exists.")
    return row


def _check_time_zone(time_zone: str) -> None:
    if time_zone not in zoneinfo.available_timezones():
        raise ServiceError("schedules.time_zone.invalid", "That doesn't look like a real time zone.",
                           field="time_zone")


def active_overrides(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT so.*, s.name AS schedule_name, u.display_name AS user_name, "
        "g.name AS group_name, COALESCE(d.label, d.mac_address) AS device_name "
        "FROM schedule_overrides so "
        "JOIN schedules s ON s.id = so.schedule_id "
        "LEFT JOIN users u ON u.id = so.user_id "
        "LEFT JOIN groups g ON g.id = so.group_id "
        "LEFT JOIN devices d ON d.id = so.device_id "
        "WHERE so.expires_at > ? ORDER BY so.expires_at",
        (db.now_iso(),),
    ).fetchall()
    return [
        {"id": o["id"], "schedule_name": o["schedule_name"],
         "target_label": o["user_name"] or o["group_name"] or o["device_name"],
         "target_kind": "user" if o["user_id"] else "group" if o["group_id"] else "device",
         "expires_at": o["expires_at"]}
        for o in rows
    ]


def list_view(conn, household_time_zone: str) -> dict:
    rows = conn.execute("SELECT * FROM schedules ORDER BY is_global DESC, name").fetchall()
    applies_to = AppliesTo(conn, SCHEDULE_ACCESS)
    return {
        "items": [{**schedule_summary_json(conn, s), "applies_to": applies_to.of(s)} for s in rows],
        "household_time_zone": household_time_zone,
        "coverage_gaps": coverage_json(schedule_coverage.with_gaps(conn, household_time_zone or "UTC")),
        "active_overrides": active_overrides(conn),
    }


def add_schedule(conn, *, name: str, windows: list[WindowInput], time_zone: str, lockout_all: bool,
                 is_fallback: bool, access: AccessSelection | None = None) -> tuple[Notice, int]:
    """`access` None: for no one until its page says so. A schedule and who
    it is for are saved together or not at all."""
    name = (name or "").strip()
    if not name:
        raise ServiceError("schedules.name.required", "Name is required.", field="name")
    parsed = validate_windows(windows)
    _check_time_zone(time_zone)
    try:
        with db.transaction(conn):
            schedule_id = conn.execute(
                "INSERT INTO schedules (name, time_zone, lockout_all, is_fallback, is_global, created_at) "
                "VALUES (?, ?, ?, ?, 0, ?)",
                (name, time_zone, int(lockout_all), int(is_fallback), db.now_iso()),
            ).lastrowid
            replace_schedule_windows(conn, schedule_id, parsed)
            if access is not None:
                replace_schedule_access(conn, schedule_id, access)
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" in str(exc):
            raise ServiceError("schedules.add.duplicate", f"{name!r} already exists.", params={"name": name},
                               status=409, field="name") from exc
        raise ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409) from exc
    return Notice("schedules.add.done", f"Added {name}.", {"name": name}), schedule_id


def delete_schedule(conn, schedule_id) -> Notice:
    conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
    conn.commit()
    return Notice("schedules.delete.done", "Schedule removed.")


def unique_schedule_name(conn, base: str) -> str:
    """ "Copy of Bedtime", then "Copy of Bedtime (2)", "(3)"..."""
    name, n = base, 2
    while conn.execute("SELECT 1 FROM schedules WHERE name = ?", (name,)).fetchone():
        name = f"{base} ({n})"
        n += 1
    return name


# Everything a schedule is made of, copied row for row by copy_schedule().
SCHEDULE_CHILD_COLUMNS = (
    ("schedule_windows", "days_of_week, start_time, end_time"),
    ("schedule_categories", "category_id"),
    ("schedule_users", "user_id"),
    ("schedule_groups", "group_id"),
    ("schedule_devices", "device_id"),
    ("schedule_apps", "package, label"),
)


def copy_schedule(conn, schedule_id) -> tuple[Notice, int]:
    """A new schedule with the same windows, time zone, lockout setting,
    categories, targets and apps on managed phones, named "Copy of <name>". Blocks only add up, so
    an unedited copy changes nothing. A "Shift mode now" override isn't
    copied."""
    source = schedule_or_404(conn, schedule_id)
    with db.transaction(conn):
        name = unique_schedule_name(conn, f"Copy of {source['name']}")
        new_id = conn.execute(
            "INSERT INTO schedules (name, time_zone, lockout_all, is_fallback, is_global, created_at, app_mode) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, source["time_zone"], source["lockout_all"], source["is_fallback"], source["is_global"],
             db.now_iso(), source["app_mode"]),
        ).lastrowid
        for table, columns in SCHEDULE_CHILD_COLUMNS:
            conn.execute(
                f"INSERT INTO {table} (schedule_id, {columns}) SELECT ?, {columns} FROM {table} WHERE schedule_id = ?",
                (new_id, source["id"]),
            )
    notice = Notice(
        "schedules.copy.done",
        f"Copied {source['name']} to {name}, with the same times, blocks and people. Change what you need and save.",
        {"source": source["name"], "name": name},
    )
    return notice, new_id


def bulk_delete(conn, schedule_ids: set[int]) -> Notice:
    if not schedule_ids:
        raise ServiceError("common.no_selection", "No schedules selected.", params={"what": "schedules"})
    placeholders = ",".join("?" * len(schedule_ids))
    conn.execute(f"DELETE FROM schedules WHERE id IN ({placeholders})", tuple(schedule_ids))
    conn.commit()
    n = len(schedule_ids)
    return Notice("schedules.bulk_delete.done", f"Deleted {n} schedule{'s' if n != 1 else ''}.", {"count": n})


def bulk_access(conn, schedule_ids: set[int], access: AccessSelection) -> Notice:
    """The same targets for every checked schedule, one transaction; never
    touches what they block. Unknown ids are skipped; level "error" when
    none of them exists."""
    if not schedule_ids:
        raise ServiceError("common.no_selection", "No schedules selected.", params={"what": "schedules"})
    placeholders = ",".join("?" * len(schedule_ids))
    existing = [r["id"] for r in conn.execute(f"SELECT id FROM schedules WHERE id IN ({placeholders})",
                                              tuple(schedule_ids))]
    try:
        with db.transaction(conn):
            for schedule_id in existing:
                replace_schedule_access(conn, schedule_id, access)
    except sqlite3.IntegrityError as exc:
        raise ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409) from exc
    n = len(existing)
    return Notice("schedules.bulk_access.done", f"Access updated for {n} schedule{'s' if n != 1 else ''}.",
                  {"count": n}, "success" if existing else "error")


def export_csv(conn) -> str:
    applies_to = AppliesTo(conn, SCHEDULE_ACCESS)
    rows = []
    for s in conn.execute("SELECT * FROM schedules ORDER BY name").fetchall():
        if s["lockout_all"]:
            effect = "Full lockout"
        else:
            count = conn.execute("SELECT COUNT(*) c FROM schedule_categories WHERE schedule_id = ?",
                                 (s["id"],)).fetchone()["c"]
            effect = f"{count} categories"
        if s["is_fallback"]:
            effect += " (fallback)"
        rows.append([s["name"], "; ".join(window_label(w) for w in schedule_eval.windows_for(conn, s["id"])),
                     s["time_zone"], effect, applies_to.text(s)])
    return csvexport.csv_response_text(["Name", "When", "Time zone", "Effect", "Applies to"], rows)


def detail(conn, schedule_id, household_time_zone: str) -> dict:
    s = schedule_or_404(conn, schedule_id)
    ids = {
        table: sorted(r[0] for r in conn.execute(f"SELECT {column} FROM {table} WHERE schedule_id = ?",
                                                 (schedule_id,)))
        for table, column in (("schedule_users", "user_id"), ("schedule_groups", "group_id"),
                              ("schedule_devices", "device_id"), ("schedule_categories", "category_id"))
    }
    always = AlwaysBlocked(conn)
    return {
        "schedule": schedule_summary_json(conn, s),
        "access": {"is_global": bool(s["is_global"]), "user_ids": ids["schedule_users"],
                   "group_ids": ids["schedule_groups"], "device_ids": ids["schedule_devices"]},
        "category_ids": ids["schedule_categories"],
        "all_categories": [
            {"id": c["id"], "name": c["name"], "always": always.of(c["id"])}
            for c in conn.execute("SELECT id, name FROM categories ORDER BY name")
        ],
        "coverage_gaps": coverage_json(
            schedule_coverage.with_gaps(conn, household_time_zone or "UTC", schedule_id=schedule_id)),
    }


def update_schedule(conn, schedule_id, *, name: str | None, windows: list[WindowInput], time_zone: str,
                    lockout_all: bool, is_fallback: bool, access: AccessSelection,
                    category_ids: set[int] | None) -> Notice:
    """One atomic save (the internal development log item 3): a bad value anywhere leaves the
    whole schedule unchanged. `name` None = unchanged. `category_ids` None =
    leave the categories as they are: the form hides that section during a
    full lockout, so saving a lockout schedule never wipes its categories."""
    if name is not None:
        name = name.strip()
    if name == "":
        raise ServiceError("schedules.name.required", "Name is required.", field="name")
    parsed = validate_windows(windows)
    _check_time_zone(time_zone)
    if name is not None and conn.execute(
        "SELECT 1 FROM schedules WHERE name = ? AND id != ?", (name, schedule_id)
    ).fetchone():
        raise ServiceError("schedules.name.taken", f"Another schedule is already called {name!r}.",
                           params={"name": name}, status=409, field="name")
    try:
        # One transaction (internal #75): a target or category deleted since the
        # page loaded used to fail half-way, after the old targets were
        # already deleted, silently switching the schedule off for them.
        with db.transaction(conn):
            conn.execute(
                "UPDATE schedules SET name = COALESCE(?, name), time_zone = ?, lockout_all = ?, is_fallback = ? "
                "WHERE id = ?",
                (name, time_zone, int(lockout_all), int(is_fallback), schedule_id),
            )
            replace_schedule_windows(conn, schedule_id, parsed)
            replace_schedule_access(conn, schedule_id, access)
            if category_ids is not None:
                conn.execute("DELETE FROM schedule_categories WHERE schedule_id = ?", (schedule_id,))
                for cid in category_ids:
                    conn.execute("INSERT OR IGNORE INTO schedule_categories (schedule_id, category_id) VALUES (?,?)",
                                 (schedule_id, cid))
    except sqlite3.IntegrityError as exc:
        raise ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409) from exc
    return Notice("schedules.update.done", "Saved.")
