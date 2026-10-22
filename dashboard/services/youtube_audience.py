"""Who still has each YouTube approval on their Watch page (internal #139, owner
request 2026-10-03).

A kid can remove an approved channel, or a directly approved video, from
their own Watch page, and put it back. That is a tidy-up, not a
restriction: it changes nothing about the approval, anyone else's Watch
page, or what the proxy allows.

An approval is "unwatched" when no switched-on person has it any more:
everyone it is approved for has removed it, or it is approved for nobody
who is switched on. The admin page lists those so a parent can remove the
approval or keep it. `yt_unwatched.since` records how long that has been
true; "Keep" hides the row, and it comes back once REMIND_DAYS have passed
since it was kept and still nobody has it.

Used by services/youtube.py (admin) and services/youtube_watch.py (kid).
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import db
import integration_registry
import yt_policy
from services.result import Notice, ServiceError
from services.timefmt import iso_utc

KINDS = ("channel", "video")
REMIND_DAYS = 30
_DIRECT_VIDEOS = (
    "SELECT video_id FROM yt_video_users UNION SELECT video_id FROM yt_video_groups "
    "UNION SELECT video_id FROM yt_video_devices"
)


def _parse(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _stamp(now: datetime | None) -> str:
    return now.strftime("%Y-%m-%dT%H:%M:%SZ") if now is not None else db.now_iso()


# ---- a kid's own removals ----

def removed_ids(conn: sqlite3.Connection, user_id: int | None, kind: str) -> set[str]:
    if user_id is None:
        return set()
    return {r[0] for r in conn.execute(
        "SELECT target_id FROM yt_user_removed WHERE user_id = ? AND kind = ?", (user_id, kind))}


def remove_for(conn: sqlite3.Connection, user_id: int | None, device: sqlite3.Row, kind: str,
               target_id: str) -> Notice:
    """Take one of the viewer's own approvals off their Watch page."""
    if kind not in KINDS:
        raise ServiceError("watch.removed.bad_kind", "That can't be removed.", field="kind")
    theirs = user_id is not None and (
        target_id in yt_policy.approved_ids(conn, kind, device)
        # A single video inside one of their channels can be hidden too (internal #155).
        or (kind == "video" and _channel_of(conn, target_id) in yt_policy.approved_ids(conn, "channel", device))
    )
    if not theirs:
        raise ServiceError("watch.removed.not_yours", "That isn't on your Watch page.", status=404)
    with db.transaction(conn):
        conn.execute(
            "INSERT OR IGNORE INTO yt_user_removed (user_id, kind, target_id, created_at) VALUES (?, ?, ?, ?)",
            (user_id, kind, target_id, db.now_iso()),
        )
        _reconcile(conn)
    return Notice("watch.removed.done", "Removed from your Watch page. You can put it back any time.")


def _channel_of(conn: sqlite3.Connection, video_id: str) -> str | None:
    row = conn.execute("SELECT channel_id FROM yt_videos WHERE video_id = ?", (video_id,)).fetchone()
    return row[0] if row is not None else None


def restore_for(conn: sqlite3.Connection, user_id: int | None, kind: str, target_id: str) -> Notice:
    if kind not in KINDS:
        raise ServiceError("watch.removed.bad_kind", "That can't be removed.", field="kind")
    with db.transaction(conn):
        conn.execute(
            "DELETE FROM yt_user_removed WHERE user_id = ? AND kind = ? AND target_id = ?",
            (user_id if user_id is not None else -1, kind, target_id),
        )
        _reconcile(conn)
    return Notice("watch.removed.restored", "It's back on your Watch page.")


# ---- who has what ----

def _approved(conn: sqlite3.Connection, kind: str) -> set[str]:
    """Every approval of this kind that exists at all."""
    if kind == "channel":
        return {r[0] for r in conn.execute("SELECT channel_id FROM yt_channels")}
    return {r[0] for r in conn.execute(
        f"SELECT video_id FROM yt_videos WHERE everyone = 1 OR video_id IN ({_DIRECT_VIDEOS})")}


def _watched(conn: sqlite3.Connection, kind: str) -> set[str]:
    """Approvals at least one switched-on person still has: approved for
    them (as everyone, the person, a group or device of theirs) and not
    removed by them."""
    watched: set[str] = set()
    for user in conn.execute("SELECT id, youtube_stage FROM users"):
        if yt_policy.normalize_stage(user["youtube_stage"]) is None:
            continue
        # The person with no device still holds what is approved for them
        # by name; each device adds what its group or the device itself has.
        identities: list = [{"user_id": user["id"], "group_id": None, "id": None}]
        identities += conn.execute(
            "SELECT id, user_id, group_id FROM devices WHERE user_id = ? AND ignored = 0", (user["id"],)
        ).fetchall()
        theirs: set[str] = set()
        for identity in identities:
            theirs |= yt_policy.approved_ids(conn, kind, identity)
        watched |= theirs - removed_ids(conn, user["id"], kind)
    return watched


def people_with(conn: sqlite3.Connection, kind: str, target_id: str) -> set[int]:
    """The people one approval reaches: by name, through a device of
    theirs, or as everyone (each person switched on right now). A group
    reaches nobody by name: a device in a group has no person."""
    root, key, users_t, _, devices_t = yt_policy.SCOPE_TABLES[kind]
    row = conn.execute(f"SELECT everyone FROM {root} WHERE {key} = ?", (target_id,)).fetchone()

    if row is None:
        return set()

    people = set(integration_registry.people_switched_on(conn, integration_registry.YOUTUBE)) if row[0] else set()
    people |= {r[0] for r in conn.execute(
        f"SELECT user_id FROM {users_t} WHERE {key} = :t "
        f"UNION SELECT d.user_id FROM {devices_t} x JOIN devices d ON d.id = x.device_id "
        f"WHERE x.{key} = :t AND d.user_id IS NOT NULL AND d.ignored = 0",
        {"t": target_id},
    )}

    return people


def reconcile(conn: sqlite3.Connection, now: datetime | None = None) -> None:
    """`_reconcile()` as one write of its own. The changes are worked out
    before the write lock is taken, and it is taken only when there are
    any: the admin page calls this on every load (internal #166)."""
    changes = _changes(conn, now)
    if not changes:
        return

    with db.transaction(conn):
        _apply(conn, changes)


def _reconcile(conn: sqlite3.Connection, now: datetime | None = None) -> None:
    """Bring `yt_unwatched` in line with who has what right now, inside
    the caller's transaction."""
    _apply(conn, _changes(conn, now))


def _apply(conn: sqlite3.Connection, changes: list[tuple[str, tuple]]) -> None:
    for sql, params in changes:
        conn.execute(sql, params)


def _changes(conn: sqlite3.Connection, now: datetime | None = None) -> list[tuple[str, tuple]]:
    """The statements that bring `yt_unwatched` in line with who has what
    right now: a row appears (with `since` = now) when an approval loses
    its last watcher and goes when it gains one or the approval is
    removed. Removals that point at an approval that no longer exists are
    dropped, so approving the same thing again later starts clean. Empty
    while the household switch is off: nobody is watching anything then,
    and that says nothing about what is wanted."""
    if not integration_registry.enabled(conn, integration_registry.YOUTUBE):
        return []

    stamp = _stamp(now)
    changes: list[tuple[str, tuple]] = []
    for kind in KINDS:
        approved = _approved(conn, kind)
        # A hidden video inside an approved channel (internal #155) stays hidden
        # for as long as that channel is approved.
        channels = _approved(conn, "channel") if kind == "video" else set()
        for row in conn.execute("SELECT DISTINCT target_id FROM yt_user_removed WHERE kind = ?", (kind,)).fetchall():
            if row[0] not in approved and (kind != "video" or _channel_of(conn, row[0]) not in channels):
                changes.append(("DELETE FROM yt_user_removed WHERE kind = ? AND target_id = ?", (kind, row[0])))

        unwatched = approved - _watched(conn, kind)
        known = {r[0] for r in conn.execute("SELECT target_id FROM yt_unwatched WHERE kind = ?", (kind,))}
        for target_id in sorted(known - unwatched):
            changes.append(("DELETE FROM yt_unwatched WHERE kind = ? AND target_id = ?", (kind, target_id)))
        for target_id in sorted(unwatched - known):
            changes.append(("INSERT OR IGNORE INTO yt_unwatched (kind, target_id, since) VALUES (?, ?, ?)",
                            (kind, target_id, stamp)))

    return changes


def _titles(conn: sqlite3.Connection, kind: str, target_id: str) -> tuple[str, str | None, str | None]:
    """(title, channel_id, channel_title) for display."""
    if kind == "channel":
        row = conn.execute("SELECT title FROM yt_channels WHERE channel_id = ?", (target_id,)).fetchone()
        return (row["title"] if row else target_id), None, None
    row = conn.execute("SELECT title, channel_id, channel_title FROM yt_videos WHERE video_id = ?",
                       (target_id,)).fetchone()
    return (row["title"], row["channel_id"], row["channel_title"]) if row else (target_id, None, None)


def unwatched(conn: sqlite3.Connection, now: datetime | None = None) -> list[dict]:
    """What the admin page's "Nobody is watching these" card shows: every
    unwatched approval that was never kept, or was kept REMIND_DAYS or
    more ago (`reminder` true: it is being raised again)."""
    reconcile(conn, now)
    current = now or datetime.now(timezone.utc)
    items = []
    for row in conn.execute("SELECT * FROM yt_unwatched ORDER BY since, kind, target_id"):
        kept_days = (current - _parse(row["kept_at"])).days if row["kept_at"] else None
        if kept_days is not None and kept_days < REMIND_DAYS:
            continue
        title, channel_id, channel_title = _titles(conn, row["kind"], row["target_id"])
        items.append({
            "kind": row["kind"],
            "target_id": row["target_id"],
            "title": title,
            "channel_id": channel_id,
            "channel_title": channel_title,
            "since": iso_utc(row["since"]),
            "days": max(0, (current - _parse(row["since"])).days),
            "reminder": kept_days is not None,
            "removed_by": [r[0] for r in conn.execute(
                "SELECT u.display_name FROM yt_user_removed r JOIN users u ON u.id = r.user_id "
                "WHERE r.kind = ? AND r.target_id = ? ORDER BY u.display_name COLLATE NOCASE",
                (row["kind"], row["target_id"]))],
        })
    return items


def keep(conn: sqlite3.Connection, kind: str, target_id: str, now: datetime | None = None) -> Notice:
    """The parent wants the approval kept: hide its row for REMIND_DAYS."""
    with db.transaction(conn):
        changed = conn.execute(
            "UPDATE yt_unwatched SET kept_at = ? WHERE kind = ? AND target_id = ?", (_stamp(now), kind, target_id)
        ).rowcount
    if not changed:
        raise ServiceError("youtube.unwatched.not_found", "That is no longer on the list.", status=404)
    return Notice("youtube.unwatched.kept",
                  "Kept. If nobody has it in {days} days, it will be listed again.", {"days": REMIND_DAYS})
