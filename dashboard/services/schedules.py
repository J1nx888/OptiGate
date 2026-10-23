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
import matching
import schedule_coverage
import schedule_eval
from services import csvexport
from services.access import AccessSelection
from services.pausing import STALE_SELECTION_MESSAGE
from services.result import Notice, ServiceError, chain, not_found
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


def replace_schedule_access(conn, schedule_id, access: AccessSelection) -> None:
    """Replaces one schedule's whole target set (Everyone + users + groups +
    devices). No commit, so a bulk caller can make one transaction. Never
    touches schedule_categories: what a schedule blocks is a separate
    concern from who it applies to."""
    conn.execute("UPDATE schedules SET is_global = ? WHERE id = ?", (int(access.is_global), schedule_id))
    conn.execute("DELETE FROM schedule_users WHERE schedule_id = ?", (schedule_id,))
    for uid in access.user_ids:
        conn.execute("INSERT OR IGNORE INTO schedule_users (schedule_id, user_id) VALUES (?,?)", (schedule_id, uid))
    conn.execute("DELETE FROM schedule_groups WHERE schedule_id = ?", (schedule_id,))
    for gid in access.group_ids:
        conn.execute("INSERT OR IGNORE INTO schedule_groups (schedule_id, group_id) VALUES (?,?)", (schedule_id, gid))
    conn.execute("DELETE FROM schedule_devices WHERE schedule_id = ?", (schedule_id,))
    for did in access.device_ids:
        conn.execute("INSERT OR IGNORE INTO schedule_devices (schedule_id, device_id) VALUES (?,?)",
                     (schedule_id, did))


# ---------------------------------------------------------------- too large

_DOMAIN_COUNT_SQL = "(SELECT COUNT(*) FROM category_domains cd WHERE cd.category_id = c.id)"


def saved_category_ids(conn, schedule_id) -> set[int]:
    return {r[0] for r in conn.execute("SELECT category_id FROM schedule_categories WHERE schedule_id = ?",
                                       (schedule_id,))}


def too_large_categories(conn, category_ids: set[int]) -> list[str]:
    """The names of the categories among `category_ids` over
    matching.MAX_SCOPED_CATEGORY_DOMAINS. AdGuard can switch a list that
    size on only for the whole house (adguard_sync's
    sync_category_subscriptions()), so a schedule that isn't for Everyone
    would never block them -- the same rule as categories.add_to_schedule()."""
    if not category_ids:
        return []
    placeholders = ",".join("?" * len(category_ids))
    return [r["name"] for r in conn.execute(
        f"SELECT c.name FROM categories c WHERE c.id IN ({placeholders}) AND {_DOMAIN_COUNT_SQL} > ? "
        "ORDER BY c.name COLLATE NOCASE",
        (*category_ids, matching.MAX_SCOPED_CATEGORY_DOMAINS),
    )]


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
    return {
        "items": [schedule_summary_json(conn, s) for s in rows],
        "household_time_zone": household_time_zone,
        "coverage_gaps": coverage_json(schedule_coverage.with_gaps(conn, household_time_zone or "UTC")),
        "active_overrides": active_overrides(conn),
    }


def add_schedule(conn, *, name: str, windows: list[WindowInput], time_zone: str, lockout_all: bool,
                 is_fallback: bool) -> tuple[Notice, int]:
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
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" in str(exc):
            raise ServiceError("schedules.add.duplicate", f"{name!r} already exists.", params={"name": name},
                               status=409, field="name") from exc
        raise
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
)


def copy_schedule(conn, schedule_id) -> tuple[Notice, int]:
    """A new schedule with the same windows, time zone, lockout setting,
    categories and targets, named "Copy of <name>". Blocks only add up, so
    an unedited copy changes nothing. A "Shift mode now" override isn't
    copied."""
    source = schedule_or_404(conn, schedule_id)
    with db.transaction(conn):
        name = unique_schedule_name(conn, f"Copy of {source['name']}")
        new_id = conn.execute(
            "INSERT INTO schedules (name, time_zone, lockout_all, is_fallback, is_global, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name, source["time_zone"], source["lockout_all"], source["is_fallback"], source["is_global"],
             db.now_iso()),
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
    touches what they block. Unknown ids are skipped. A schedule with a
    category too large for anyone but Everyone is skipped too (not fatal to
    the batch, as in categories.bulk_access()) and named, when the new
    targets aren't Everyone. Level "error" when nothing applied."""
    if not schedule_ids:
        raise ServiceError("common.no_selection", "No schedules selected.", params={"what": "schedules"})
    placeholders = ",".join("?" * len(schedule_ids))
    rows = conn.execute(f"SELECT id, name FROM schedules WHERE id IN ({placeholders}) ORDER BY name COLLATE NOCASE",
                        tuple(schedule_ids)).fetchall()
    blocked = [] if access.is_global else [
        r for r in rows if too_large_categories(conn, saved_category_ids(conn, r["id"]))
    ]
    blocked_ids = {r["id"] for r in blocked}
    applicable = [r["id"] for r in rows if r["id"] not in blocked_ids]
    if applicable:
        try:
            with db.transaction(conn):
                for schedule_id in applicable:
                    replace_schedule_access(conn, schedule_id, access)
        except sqlite3.IntegrityError as exc:
            raise ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409) from exc
    n = len(applicable)
    level = "success" if applicable else "error"
    main = Notice("schedules.bulk_access.done", f"Access updated for {n} schedule{'s' if n != 1 else ''}.",
                  {"count": n}, level)
    extra = []
    if blocked:
        names = ", ".join(r["name"] for r in blocked)
        extra.append(Notice(
            "schedules.bulk_access.skipped_too_large",
            f" Skipped (they block a category too large for anyone but Everyone): {names}.",
            {"names": names, "max": matching.MAX_SCOPED_CATEGORY_DOMAINS}, level,
        ))
    return chain(main, extra)


def export_csv(conn) -> str:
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
                     s["time_zone"], effect, "Everyone" if s["is_global"] else "Per-user/group/device"])
    return csvexport.csv_response_text(["Name", "When", "Time zone", "Effect", "Applies to"], rows)


def detail(conn, schedule_id, household_time_zone: str) -> dict:
    s = schedule_or_404(conn, schedule_id)
    ids = {
        table: sorted(r[0] for r in conn.execute(f"SELECT {column} FROM {table} WHERE schedule_id = ?",
                                                 (schedule_id,)))
        for table, column in (("schedule_users", "user_id"), ("schedule_groups", "group_id"),
                              ("schedule_devices", "device_id"), ("schedule_categories", "category_id"))
    }
    return {
        "schedule": schedule_summary_json(conn, s),
        "access": {"is_global": bool(s["is_global"]), "user_ids": ids["schedule_users"],
                   "group_ids": ids["schedule_groups"], "device_ids": ids["schedule_devices"]},
        "category_ids": ids["schedule_categories"],
        # over_threshold: blocked by this schedule only while it is for
        # Everyone (too_large_categories()).
        "all_categories": [
            {"id": c["id"], "name": c["name"],
             "over_threshold": c["domain_count"] > matching.MAX_SCOPED_CATEGORY_DOMAINS}
            for c in conn.execute(f"SELECT c.id, c.name, {_DOMAIN_COUNT_SQL} AS domain_count FROM categories c "
                                  "ORDER BY c.name")
        ],
        "max_scoped": matching.MAX_SCOPED_CATEGORY_DOMAINS,
        "coverage_gaps": coverage_json(
            schedule_coverage.with_gaps(conn, household_time_zone or "UTC", schedule_id=schedule_id)),
    }


def update_schedule(conn, schedule_id, *, name: str | None, windows: list[WindowInput], time_zone: str,
                    lockout_all: bool, is_fallback: bool, access: AccessSelection,
                    category_ids: set[int] | None) -> Notice:
    """One atomic save (the internal development log item 3): a bad value anywhere leaves the
    whole schedule unchanged. `name` None = unchanged. `category_ids` None =
    leave the categories as they are: the form hides that section during a
    full lockout, so saving a lockout schedule never wipes its categories.
    A schedule left not for Everyone may not keep a category too large to
    be enforced on it (too_large_categories()), lockout or not."""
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
    if not access.is_global:
        kept = category_ids if category_ids is not None else saved_category_ids(conn, schedule_id)
        too_large = too_large_categories(conn, kept)
        if too_large:
            names = ", ".join(too_large)
            raise ServiceError(
                "schedules.categories.too_large",
                f"Too large to block on a schedule that isn't for Everyone, so they would not be blocked: {names}. "
                "Take them off this schedule, or set it for Everyone.",
                params={"names": names, "max": matching.MAX_SCOPED_CATEGORY_DOMAINS}, status=409,
            )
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
