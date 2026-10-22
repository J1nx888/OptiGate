"""common/db.py: the YouTube integration's tables and columns
(the internal planning notes) exist on a fresh
database and are added to an existing one without losing data."""
from __future__ import annotations

import db

YT_TABLES = {
    "yt_channels", "yt_videos", "yt_channel_users", "yt_channel_groups", "yt_channel_devices",
    "yt_video_users", "yt_video_groups", "yt_video_devices", "yt_requests", "yt_watch_events",
    "yt_searches", "yt_search_cache", "yt_search_items", "yt_api_calls", "yt_assets",
    "yt_user_removed", "yt_unwatched",
}


def _columns(conn, table):
    return {row["name"]: row for row in conn.execute(f"PRAGMA table_info({table})")}


def test_fresh_database_has_every_youtube_table(conn):
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert YT_TABLES <= tables


def test_fresh_database_has_the_youtube_user_and_device_columns_with_their_defaults(conn):
    users = _columns(conn, "users")
    assert users["youtube_stage"]["dflt_value"] is None
    assert users["yt_include_shorts"]["dflt_value"] == "0"
    assert users["yt_search_enabled"]["dflt_value"] == "0"
    assert users["yt_search_daily_limit"]["dflt_value"] == "10"
    assert "youtube_stage" in _columns(conn, "devices")


def test_migrate_adds_the_youtube_columns_to_an_older_database_without_losing_rows(conn):
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('kid', 'Kid', 'x', ?)",
        (db.now_iso(),),
    )
    conn.commit()
    for column in ("youtube_stage", "yt_include_shorts", "yt_search_enabled", "yt_search_daily_limit"):
        conn.execute(f"ALTER TABLE users DROP COLUMN {column}")
    conn.execute("ALTER TABLE devices DROP COLUMN youtube_stage")
    conn.commit()

    db._migrate(conn)

    row = conn.execute("SELECT * FROM users WHERE username = 'kid'").fetchone()
    assert row["youtube_stage"] is None
    assert (row["yt_include_shorts"], row["yt_search_enabled"], row["yt_search_daily_limit"]) == (0, 0, 10)
    assert "youtube_stage" in _columns(conn, "devices")


def test_migrate_is_idempotent_for_the_youtube_columns(conn):
    db._migrate(conn)
    db._migrate(conn)  # a second run must not raise "duplicate column name"


def test_deleting_a_channel_cascades_its_scope_rows(conn):
    uid = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('k', 'K', 'x', ?)",
        (db.now_iso(),),
    ).lastrowid
    conn.execute("INSERT INTO yt_channels (channel_id, title, approved_at) VALUES ('UC1', 'C', ?)", (db.now_iso(),))
    conn.execute("INSERT INTO yt_channel_users (channel_id, user_id) VALUES ('UC1', ?)", (uid,))
    conn.execute("DELETE FROM yt_channels WHERE channel_id = 'UC1'")
    assert conn.execute("SELECT COUNT(*) FROM yt_channel_users").fetchone()[0] == 0
