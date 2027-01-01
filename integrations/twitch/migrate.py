"""Changes to Twitch's tables after they were first released, as numbered
migrations (internal #185, common/schema_migrations.py): common/db.py runs the
ones this database hasn't had, each in its own transaction, after
schema.sql. Migration 1 is every change from before the numbering, so its
checks stay idempotent.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from schema_migrations import Migration

# Added in B8: the stream and category a watch event was for.
_WATCH_EVENT_COLUMNS = ("stream_id", "category_id", "category_name")
# Added in internal #332 step 4: the past broadcast a watch event was for.
_WATCH_EVENT_BROADCAST = ("video_id",)
# Added after B11: the channel's login on a request, for the parent's
# link to it on twitch.tv. batch_id: internal #332 step 8, past broadcasts
# asked for together.
_REQUEST_COLUMNS = ("login", "batch_id")
# Added in internal #332 step 7: the streamer's description of a broadcast.
_BROADCAST_COLUMNS = ("description",)


def _migrate_broadcast_requests(conn: sqlite3.Connection) -> None:
    """tw_requests.kind gains 'broadcast' (internal #332 step 5). A CHECK can't
    be widened in place, so the table is rebuilt as yt_requests was
    (common/db.py _migrate_yt_live_requests). Detected from the stored
    CREATE text, so it runs once and never on a database created from
    schema.sql. Nothing references tw_requests and it has no index."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'tw_requests'").fetchone()
    if row is None or "'broadcast'" in row["sql"]:
        return
    old = [r["name"] for r in conn.execute("PRAGMA table_info(tw_requests)")]
    conn.execute("ALTER TABLE tw_requests RENAME TO tw_requests_pre_broadcast")
    schema = (Path(__file__).with_name("schema.sql")).read_text(encoding="utf-8")
    create = schema.split("CREATE TABLE IF NOT EXISTS tw_requests (", 1)[1].split(");", 1)[0]
    conn.execute(f"CREATE TABLE tw_requests ({create})")
    columns = ", ".join(old)
    conn.execute(f"INSERT INTO tw_requests ({columns}) SELECT {columns} FROM tw_requests_pre_broadcast")
    conn.execute("DROP TABLE tw_requests_pre_broadcast")


def migrate(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(tw_watch_events)")}
    for column in _WATCH_EVENT_COLUMNS + _WATCH_EVENT_BROADCAST:
        if column not in columns:
            conn.execute(f"ALTER TABLE tw_watch_events ADD COLUMN {column} TEXT")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(tw_requests)")}
    for column in _REQUEST_COLUMNS:
        if column not in columns:
            conn.execute(f"ALTER TABLE tw_requests ADD COLUMN {column} TEXT")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(tw_broadcasts)")}
    for column in _BROADCAST_COLUMNS:
        if columns and column not in columns:
            conn.execute(f"ALTER TABLE tw_broadcasts ADD COLUMN {column} TEXT")
    _migrate_broadcast_requests(conn)


def _drop_shared_wont_play(conn: sqlite3.Connection) -> None:
    """One mark hid a broadcast from every child. Whose it was isn't known,
    so the old marks go; one that still won't start is marked again."""
    if any(row["name"] == "wont_play_at" for row in conn.execute("PRAGMA table_info(tw_broadcasts)")):
        conn.execute("ALTER TABLE tw_broadcasts DROP COLUMN wont_play_at")


MIGRATIONS = (
    Migration(1, "every change from before numbered migrations", migrate),
    Migration(2, "tw_broadcasts.wont_play_at becomes tw_broadcast_wont_play, per person", _drop_shared_wont_play),
)
