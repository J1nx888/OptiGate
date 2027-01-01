"""Pausing the internet for a person's devices (internal #42). Shared by the
children's, devices' and groups' pages."""
from __future__ import annotations

import db
import plain_number
from services.pauses import Pauses
from services.result import Notice, ServiceError

# Every route that spans more than one specific, already-known group ANDs
# this in alongside the plain `ignored = 0` check (see dashboard.py's
# comment above its alias).
NOT_GROUP_IGNORED_SQL = "(group_id IS NULL OR group_id NOT IN (SELECT id FROM groups WHERE ignored = 1))"


STALE_SELECTION_MESSAGE = (
    "Something you selected was removed in the meantime (e.g. a device or category). "
    "Nothing was saved -- reload the page and try again."
)


def set_quarantine(conn, where_sql: str, params: tuple, *, paused: bool) -> int:
    value = db.now_iso() if paused else None
    # Never commits: delete_user() resumes inside its own transaction.
    return conn.execute(f"UPDATE devices SET quarantined_at = ? WHERE {where_sql}", (value, *params)).rowcount


def set_user_pause(conn, user_ids, *, paused: bool) -> None:
    """Records the pause on the users themselves, not only on their
    current devices, so a device they log in later is paused too
    (internal #42). set_quarantine() still marks the existing devices, which
    is what every device badge on these pages shows."""
    ids = [n for n in (plain_number.parse(str(u)) for u in user_ids) if n is not None]
    if not ids:
        return
    placeholders = ",".join("?" * len(ids))
    if paused:
        conn.execute(
            f"UPDATE users SET paused_at = COALESCE(paused_at, ?) WHERE id IN ({placeholders})",
            (db.now_iso(), *ids),
        )
    else:
        conn.execute(f"UPDATE users SET paused_at = NULL WHERE id IN ({placeholders})", ids)


def plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def _no_users() -> ServiceError:
    return ServiceError("common.no_selection", "No children selected.", params={"what": "users"})


def _still_paused_with_the_house(conn, user_ids, resumed: Notice) -> Notice:
    placeholders = ",".join("?" * len(user_ids))
    devices = conn.execute(f"SELECT id FROM devices WHERE user_id IN ({placeholders})", tuple(user_ids))
    return Pauses(conn).after_resuming(resumed, [row["id"] for row in devices])


def pause_user(conn, user_id: int) -> Notice:
    set_user_pause(conn, [user_id], paused=True)
    n = set_quarantine(conn, "user_id = ? AND ignored = 0", (user_id,), paused=True)
    return Notice("users.pause.done", f"Paused the internet for {n} device{plural(n, '', 's')}.", {"count": n})


def resume_user(conn, user_id: int) -> Notice:
    set_user_pause(conn, [user_id], paused=False)
    n = set_quarantine(conn, "user_id = ? AND quarantined_at IS NOT NULL", (user_id,), paused=False)
    return _still_paused_with_the_house(
        conn, [user_id], Notice("users.resume.done", f"Resumed {n} device{plural(n, '', 's')}.", {"count": n}))


def bulk_pause_users(conn, user_ids: set[int]) -> Notice:
    """The Children page's "Pause everyone": pause_user() for several."""
    if not user_ids:
        raise _no_users()
    placeholders = ",".join("?" * len(user_ids))
    set_user_pause(conn, user_ids, paused=True)
    n = set_quarantine(conn, f"user_id IN ({placeholders}) AND ignored = 0", tuple(user_ids), paused=True)
    return Notice("users.bulk_pause.done", f"Paused {n} device{plural(n, '', 's')}.", {"count": n})


def bulk_resume_users(conn, user_ids: set[int]) -> Notice:
    """The Children page's "Resume everyone"."""
    if not user_ids:
        raise _no_users()
    placeholders = ",".join("?" * len(user_ids))
    set_user_pause(conn, user_ids, paused=False)
    n = set_quarantine(
        conn, f"user_id IN ({placeholders}) AND quarantined_at IS NOT NULL", tuple(user_ids), paused=False,
    )
    return _still_paused_with_the_house(
        conn, user_ids, Notice("users.bulk_resume.done", f"Resumed {n} device{plural(n, '', 's')}.", {"count": n}))
