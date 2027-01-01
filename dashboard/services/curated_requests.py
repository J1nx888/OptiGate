"""Kids' requests in a curated integration: asking from the Watch page,
taking a request back, clearing answered ones, a parent's answer, the
pending cap, and "declined before" (internal #170). Shared by every curated
integration; each one describes its request table once in a
RequestTable and keeps only what is its own (what can be asked for, how
an approval is granted).

A request table has these columns, plus the display columns the spec
lists:

    id, user_id, device_id, kind, target_id, status ('pending',
    'approved', 'declined'), parent_note, created_at, decided_at,
    kid_dismissed, declined_by_block

Kid-facing: a viewer only ever sees or touches its own requests, and the
display columns are copied from OptiGate's own rows, never from the
request body. Table and column names come from code, never from a
request, so they are formatted into the SQL; every value is a parameter."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Callable

import db
from services.access import AccessSelection
from services.result import Notice, ServiceError
from services.timefmt import iso_utc
from services.watch_viewer import Viewer

# Matches how long the sync keeps answered requests (controller/yt_sync.py
# HISTORY_DAYS). Counted here too, because that prune only runs with the
# controller.
MEMORY_DAYS = 30


@dataclass(frozen=True)
class RequestTable:
    table: str
    kinds: tuple[str, ...]
    # Display columns copied from the target at creation, besides target_id.
    copied: tuple[str, ...]
    # (column, kind) naming what a target belongs to (a video's channel),
    # so "declined before" also reports declines of that; None if nothing.
    parent: tuple[str, str] | None
    max_pending: int
    # The parent side's refusals. Functions, so each raise is a fresh
    # error and the codes stay literals the i18n test can see.
    not_found: Callable[[], ServiceError]
    already_decided: Callable[[], ServiceError]


def _who(viewer: Viewer) -> tuple[str, int | None]:
    """The column and value a viewer's requests are recorded under."""
    user_id, device_id = viewer.requester
    return ("user_id", user_id) if user_id is not None else ("device_id", device_id)


# ---- the kid's side ----

def pending(conn, spec: RequestTable, viewer: Viewer) -> set[tuple[str, str]]:
    """(kind, target_id) of the viewer's requests still waiting."""
    column, value = _who(viewer)
    return {(r["kind"], r["target_id"]) for r in conn.execute(
        f"SELECT kind, target_id FROM {spec.table} WHERE {column} = ? AND status = 'pending'", (value,))}


def create(
    conn,
    spec: RequestTable,
    viewer: Viewer,
    kind: str,
    target_id: str,
    *,
    lookup: Callable[[sqlite3.Connection, str, str], dict | None],
    refuse: Callable[[sqlite3.Connection, Viewer, str, str, dict], None],
    extra: dict[str, object] | None = None,
) -> Notice:
    """Record a request. `lookup` finds the target's display columns in
    OptiGate's own rows (None: never seen, so it can't be asked for);
    `refuse` raises when the integration won't take it (blocked, or
    already approved). Then: one open request per target, and at most
    `max_pending` waiting. `extra` is more columns the integration sets
    itself (a batch id, for requests asked for together)."""
    if kind not in spec.kinds:
        raise ServiceError("watch.request.bad_kind", "That can't be requested.", field="kind")
    target = lookup(conn, kind, target_id)
    if target is None:
        raise ServiceError("watch.request.unknown", "Search for it first, then ask.", status=404)
    refuse(conn, viewer, kind, target_id, target)
    waiting = pending(conn, spec, viewer)
    if (kind, target_id) in waiting:
        return Notice("watch.request.already_pending", "You already asked for this. A parent will look at it.")
    if len(waiting) >= spec.max_pending:
        raise ServiceError("watch.request.limit_reached",
                           "You have lots of requests waiting. Wait for a parent to answer some first.", status=429)
    user_id, device_id = viewer.requester
    extra = extra or {}
    names = (*spec.copied, *extra)
    columns = ", ".join(names)
    marks = ", ".join("?" for _ in names)
    conn.execute(
        f"INSERT INTO {spec.table} (user_id, device_id, kind, target_id, {columns}, created_at) "
        f"VALUES (?, ?, ?, ?, {marks}, ?)",
        (user_id, device_id, kind, target_id, *(target[c] for c in spec.copied), *extra.values(), db.now_iso()),
    )
    return Notice("watch.request.sent", "Request sent. A parent will see it on the dashboard.")


def own_list(conn, spec: RequestTable, viewer: Viewer, limit: int = 50) -> list[sqlite3.Row]:
    """The viewer's requests it hasn't cleared, newest first."""
    column, value = _who(viewer)
    return conn.execute(
        f"SELECT * FROM {spec.table} WHERE {column} = ? AND kid_dismissed = 0 ORDER BY created_at DESC LIMIT ?",
        (value, limit),
    ).fetchall()


def _own(conn, spec: RequestTable, viewer: Viewer, request_id: int) -> sqlite3.Row:
    """One of the viewer's own requests, or a 404: a kid can never touch
    (or learn about) someone else's."""
    column, value = _who(viewer)
    row = conn.execute(
        f"SELECT * FROM {spec.table} WHERE id = ? AND {column} = ? AND kid_dismissed = 0", (request_id, value)
    ).fetchone()
    if row is None:
        raise ServiceError("watch.request.not_found", "That request isn't on your list any more.", status=404)
    return row


def cancel(conn, spec: RequestTable, viewer: Viewer, request_id: int) -> Notice:
    """The kid takes back a request a parent hasn't answered yet: it
    leaves the parent's list too."""
    row = _own(conn, spec, viewer, request_id)
    if row["status"] != "pending":
        raise ServiceError("watch.request.already_answered", "A parent already answered that one.", status=409)
    conn.execute(f"DELETE FROM {spec.table} WHERE id = ? AND status = 'pending'", (request_id,))
    return Notice("watch.request.cancelled", "Request cancelled.")


def dismiss(conn, spec: RequestTable, viewer: Viewer, request_id: int) -> Notice:
    """Hide an answered request from the kid's own list. It changes
    nothing else: an approval stays approved."""
    row = _own(conn, spec, viewer, request_id)
    if row["status"] == "pending":
        raise ServiceError("watch.request.still_waiting",
                           "A parent hasn't answered that yet. Cancel it instead.", status=409)
    conn.execute(f"UPDATE {spec.table} SET kid_dismissed = 1 WHERE id = ?", (request_id,))
    return Notice("watch.request.dismissed", "Removed from your list.")


def dismiss_answered(conn, spec: RequestTable, viewer: Viewer) -> Notice:
    column, value = _who(viewer)
    conn.execute(f"UPDATE {spec.table} SET kid_dismissed = 1 WHERE {column} = ? AND status != 'pending'", (value,))
    return Notice("watch.request.dismissed_all", "Answered requests removed from your list.")


# ---- the parent's side ----

def parent_list(conn, spec: RequestTable, limit: int = 100) -> list[sqlite3.Row]:
    """Waiting requests first, then the newest, with the requester's
    name (`user_name`, else `device_name`)."""
    return conn.execute(
        f"SELECT q.*, u.display_name AS user_name, COALESCE(d.label, d.mac_address) AS device_name "
        f"FROM {spec.table} q LEFT JOIN users u ON u.id = q.user_id LEFT JOIN devices d ON d.id = q.device_id "
        "ORDER BY q.status = 'pending' DESC, q.created_at DESC LIMIT ?",
        (limit,),
    ).fetchall()


def pending_count(conn, spec: RequestTable) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {spec.table} WHERE status = 'pending'").fetchone()[0]


def open_request(conn, spec: RequestTable, request_id: int) -> sqlite3.Row:
    """A request still waiting for an answer, or the spec's refusal."""
    request = conn.execute(f"SELECT * FROM {spec.table} WHERE id = ?", (request_id,)).fetchone()
    if request is None:
        raise spec.not_found()
    if request["status"] != "pending":
        raise spec.already_decided()
    return request


def answer(conn, spec: RequestTable, request_id: int, status: str, note: str = "") -> None:
    """Record the parent's answer: 'approved' or 'declined', with the
    optional note the kid sees."""
    conn.execute(
        f"UPDATE {spec.table} SET status = ?, parent_note = ?, decided_at = ? WHERE id = ?",
        (status, note or None, db.now_iso(), request_id),
    )


def decline_for_block(conn, spec: RequestTable, kind: str, target_id: str, now: str) -> None:
    """A parent blocked something: every request still waiting for it is
    declined (marked as declined by the block). Blocking a parent (a
    channel) declines the requests for everything it holds too."""
    where = "kind = ? AND target_id = ?"
    params: tuple = (kind, target_id)
    if spec.parent is not None and kind == spec.parent[1]:
        where = f"({where} OR {spec.parent[0]} = ?)"
        params = (kind, target_id, target_id)
    conn.execute(
        f"UPDATE {spec.table} SET status = 'declined', declined_by_block = 1, decided_at = ? "
        f"WHERE status = 'pending' AND {where}",
        (now, *params),
    )


def requester_scope(request: sqlite3.Row) -> AccessSelection:
    """Who an approval from a request is for by default: its person, else
    its device."""
    if request["user_id"] is not None:
        return AccessSelection(False, user_ids=frozenset({request["user_id"]}))
    if request["device_id"] is not None:
        return AccessSelection(False, device_ids=frozenset({request["device_id"]}))
    return AccessSelection(False)


class DeclineHistory:
    """What a parent declined in the last month, for the Requests card: a
    request for something declined before says so, for whom, and why.
    Information only; nothing here refuses a request. Read once,
    answering for any pending request."""

    def __init__(self, conn: sqlite3.Connection, spec: RequestTable) -> None:
        self._parent = spec.parent
        cutoff = db.iso_secs_ago(MEMORY_DAYS * 24 * 60 * 60)

        # Oldest first, so the last row seen for a person is their latest.
        self._declines = conn.execute(
            "SELECT q.kind, q.target_id, q.user_id, q.device_id, q.parent_note, q.decided_at, "
            "q.declined_by_block, u.display_name AS user_name, COALESCE(d.label, d.mac_address) AS device_name "
            f"FROM {spec.table} q LEFT JOIN users u ON u.id = q.user_id LEFT JOIN devices d ON d.id = q.device_id "
            "WHERE q.status = 'declined' AND q.decided_at >= ? ORDER BY q.decided_at, q.id",
            (cutoff,),
        ).fetchall()

    def for_request(self, request: sqlite3.Row) -> dict | None:
        """Earlier declines of what `request` asks for, and of what it
        belongs to (a video's channel); None when there are none. The
        parent part is reported under "channel" for every integration."""
        item = self._by_person(request["kind"], request["target_id"], request)

        parent = []
        if self._parent is not None:
            column, kind = self._parent
            if request["kind"] != kind and request[column]:
                parent = self._by_person(kind, request[column], request)

        if not item and not parent:
            return None

        return {"item": item, "channel": parent}

    def _by_person(self, kind: str, target_id: str, request: sqlite3.Row) -> list[dict]:
        people: dict[tuple, dict] = {}

        for decline in self._declines:
            if (decline["kind"], decline["target_id"]) != (kind, target_id):
                continue

            person = (decline["user_id"], decline["device_id"])
            entry = people.setdefault(person, {
                "name": decline["user_name"] or decline["device_name"] or "?",
                "same_requester": person == (request["user_id"], request["device_id"]),
                "count": 0,
                "note": None,
            })
            entry["count"] += 1
            entry["last_declined_at"] = iso_utc(decline["decided_at"])
            entry["automatic"] = bool(decline["declined_by_block"])
            entry["note"] = decline["parent_note"] or entry["note"]

        # The person asking now first, then the most recent.
        latest_first = sorted(people.values(), key=lambda entry: entry["last_declined_at"], reverse=True)
        return sorted(latest_first, key=lambda entry: not entry["same_requester"])
