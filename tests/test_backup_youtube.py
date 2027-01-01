"""Backup format 4 carries YouTube approvals (common/backup.py,
the internal planning notes §4)."""
from __future__ import annotations

import backup
import db


def _user(conn, name="kid"):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name, name, db.now_iso()),
    ).lastrowid


def _video(conn, video_id, *, everyone=0):
    conn.execute(
        "INSERT INTO yt_videos (video_id, channel_id, title, everyone, last_synced_at) VALUES (?, 'UC1', 'T', ?, ?)",
        (video_id, everyone, db.now_iso()),
    )


def test_export_carries_channels_scopes_and_only_directly_approved_videos(conn):
    uid = _user(conn)
    conn.execute("INSERT INTO yt_channels (channel_id, title, approved_at) VALUES ('UC1', 'C', ?)", (db.now_iso(),))
    conn.execute("INSERT INTO yt_channel_users (channel_id, user_id) VALUES ('UC1', ?)", (uid,))
    _video(conn, "approvedAAAA")
    conn.execute("INSERT INTO yt_video_users (video_id, user_id) VALUES ('approvedAAAA', ?)", (uid,))
    _video(conn, "cachedBBBBBB")
    conn.commit()

    data = backup.export_config(conn)

    assert data["format_version"] == backup.FORMAT_VERSION
    assert [r["channel_id"] for r in data["yt_channels"]] == ["UC1"]
    assert [r["video_id"] for r in data["yt_videos"]] == ["approvedAAAA"]
    assert len(data["yt_channel_users"]) == 1 and len(data["yt_video_users"]) == 1


def test_a_version_4_backup_round_trips_youtube_approvals_and_user_options(conn):
    uid = _user(conn)
    conn.execute("UPDATE users SET youtube_stage = 'curated', yt_search_enabled = 1 WHERE id = ?", (uid,))
    conn.execute("INSERT INTO yt_channels (channel_id, title, approved_at) VALUES ('UC1', 'C', ?)", (db.now_iso(),))
    conn.execute("INSERT INTO yt_channel_users (channel_id, user_id) VALUES ('UC1', ?)", (uid,))
    _video(conn, "approvedAAAA", everyone=1)
    conn.commit()
    data = backup.export_config(conn)

    conn.execute("DELETE FROM yt_channels")
    conn.execute("DELETE FROM yt_videos")
    conn.execute("UPDATE users SET youtube_stage = NULL")
    conn.commit()
    backup.restore_config(conn, data)

    user = conn.execute("SELECT * FROM users WHERE username = 'kid'").fetchone()
    assert (user["youtube_stage"], user["yt_search_enabled"]) == ("curated", 1)
    assert conn.execute("SELECT COUNT(*) FROM yt_channel_users").fetchone()[0] == 1
    assert conn.execute("SELECT everyone FROM yt_videos WHERE video_id = 'approvedAAAA'").fetchone()[0] == 1


def test_restoring_a_cached_video_that_already_exists_replaces_it_instead_of_failing(conn):
    _video(conn, "approvedAAAA", everyone=1)
    conn.commit()
    data = backup.export_config(conn)
    backup.restore_config(conn, data)  # yt_videos already has the row: must not hit UNIQUE
    assert conn.execute("SELECT everyone FROM yt_videos WHERE video_id = 'approvedAAAA'").fetchone()[0] == 1


def test_a_version_3_backup_keeps_current_youtube_approvals_reattached_by_username(conn):
    uid = _user(conn)
    conn.execute("INSERT INTO yt_channels (channel_id, title, approved_at) VALUES ('UC1', 'C', ?)", (db.now_iso(),))
    conn.execute("INSERT INTO yt_channel_users (channel_id, user_id) VALUES ('UC1', ?)", (uid,))
    conn.commit()
    data = backup.export_config(conn)
    data["format_version"] = 3
    for table in backup._YOUTUBE_TABLES + backup._YOUTUBE_SCOPE_TABLES:
        data.pop(table)

    backup.restore_config(conn, data)

    rows = conn.execute(
        "SELECT u.username FROM yt_channel_users s JOIN users u ON u.id = s.user_id WHERE s.channel_id = 'UC1'"
    ).fetchall()
    assert [r["username"] for r in rows] == ["kid"]


def _block(conn, kind, target_id, title):
    conn.execute("INSERT INTO yt_blocked (kind, target_id, title, created_at) VALUES (?, ?, ?, ?)",
                 (kind, target_id, title, db.now_iso()))


def test_the_block_list_round_trips_and_a_restore_replaces_it(conn):
    """Format version 5: a restore must not quietly lose (or keep stale)
    what a parent blocked."""
    _block(conn, "channel", "UCbad", "Bad channel")
    _block(conn, "video", "badvideoAAA", "Bad video")
    conn.commit()
    data = backup.export_config(conn)
    assert sorted(r["target_id"] for r in data["yt_blocked"]) == ["UCbad", "badvideoAAA"]

    conn.execute("DELETE FROM yt_blocked WHERE kind = 'video'")
    _block(conn, "video", "laterBBBBBB", "Blocked after the backup")
    conn.commit()
    backup.restore_config(conn, data)

    rows = sorted(tuple(r) for r in conn.execute("SELECT kind, target_id, title FROM yt_blocked"))
    assert rows == [("channel", "UCbad", "Bad channel"), ("video", "badvideoAAA", "Bad video")]


def test_a_version_4_backup_leaves_the_current_block_list_alone(conn):
    data = backup.export_config(conn)
    data["format_version"] = 4
    del data["yt_blocked"]
    _block(conn, "channel", "UCbad", "Bad channel")
    conn.commit()

    backup.restore_config(conn, data)

    assert conn.execute("SELECT COUNT(*) FROM yt_blocked").fetchone()[0] == 1


def test_a_backup_without_its_block_list_is_refused(conn):
    data = backup.export_config(conn)
    del data["yt_blocked"]
    try:
        backup.restore_config(conn, data)
    except backup.RestoreError as exc:
        assert "yt_blocked" in str(exc)
    else:
        raise AssertionError("a malformed backup must be refused")


def _watch_state(conn, uid):
    """A favorite, a hidden video, a waiting request and an answered one."""
    conn.execute("INSERT INTO yt_favorites (user_id, video_id, created_at) VALUES (?, 'favoriteAAA', ?)",
                 (uid, db.now_iso()))
    conn.execute("INSERT INTO yt_user_removed (user_id, kind, target_id, created_at) VALUES (?, 'video', 'hiddenBBBBB', ?)",
                 (uid, db.now_iso()))
    conn.execute("INSERT INTO yt_requests (user_id, kind, target_id, title, created_at) "
                 "VALUES (?, 'video', 'waitingCCCC', 'Waiting', ?)", (uid, db.now_iso()))
    conn.execute("INSERT INTO yt_requests (user_id, kind, target_id, title, status, parent_note, decided_at, created_at) "
                 "VALUES (?, 'channel', 'UCdeclined', 'Declined', 'declined', 'Not yet', ?, ?)",
                 (uid, db.now_iso(), db.now_iso()))


def test_favorites_hidden_items_and_requests_round_trip(conn):
    """Format version 6: what the kids did on the Watch page comes back,
    and what happened after the backup does not."""
    uid = _user(conn)
    _watch_state(conn, uid)
    conn.commit()
    data = backup.export_config(conn)
    assert data["format_version"] == backup.FORMAT_VERSION

    conn.execute("DELETE FROM yt_favorites")
    conn.execute("DELETE FROM yt_requests WHERE status = 'pending'")
    conn.execute("INSERT INTO yt_user_removed (user_id, kind, target_id, created_at) VALUES (?, 'channel', 'UClater', ?)",
                 (uid, db.now_iso()))
    conn.commit()
    backup.restore_config(conn, data)

    assert [tuple(r) for r in conn.execute("SELECT user_id, video_id FROM yt_favorites")] == [(uid, "favoriteAAA")]
    assert [tuple(r) for r in conn.execute("SELECT kind, target_id FROM yt_user_removed")] == [("video", "hiddenBBBBB")]
    requests = sorted(tuple(r) for r in conn.execute("SELECT target_id, status, parent_note FROM yt_requests"))
    assert requests == [("UCdeclined", "declined", "Not yet"), ("waitingCCCC", "pending", None)]


def test_a_request_made_from_a_device_without_a_person_round_trips(conn):
    did = conn.execute("INSERT INTO devices (mac_address, created_at) VALUES ('aa:bb:cc:dd:ee:20', ?)",
                       (db.now_iso(),)).lastrowid
    conn.execute("INSERT INTO yt_requests (device_id, kind, target_id, title, created_at) "
                 "VALUES (?, 'video', 'waitingCCCC', 'Waiting', ?)", (did, db.now_iso()))
    conn.commit()

    backup.restore_config(conn, backup.export_config(conn))

    assert [tuple(r) for r in conn.execute("SELECT device_id, target_id FROM yt_requests")] == [(did, "waitingCCCC")]


def test_a_version_5_backup_restores_without_the_watch_state_sections(conn):
    """An older backup has no such sections: it still restores, and the
    current ones go with the users they belonged to."""
    uid = _user(conn)
    data = backup.export_config(conn)
    data["format_version"] = 5
    for table in ("yt_favorites", "yt_user_removed", "yt_requests"):
        del data[table]
    _watch_state(conn, uid)
    conn.commit()

    backup.restore_config(conn, data)

    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
    for table in ("yt_favorites", "yt_user_removed", "yt_requests"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_a_version_6_backup_without_its_requests_is_refused(conn):
    data = backup.export_config(conn)
    del data["yt_requests"]
    try:
        backup.restore_config(conn, data)
    except backup.RestoreError as exc:
        assert "yt_requests" in str(exc)
    else:
        raise AssertionError("a malformed backup must be refused")


def _live_setup(conn):
    uid = _user(conn)
    conn.execute("INSERT INTO yt_channels (channel_id, title, approved_at, include_live) VALUES ('UC1', 'C', ?, 1)",
                 (db.now_iso(),))
    conn.execute("INSERT INTO yt_channel_users (channel_id, user_id) VALUES ('UC1', ?)", (uid,))
    conn.execute("INSERT INTO yt_live_access (channel_id) VALUES ('UC1')")
    conn.execute("INSERT INTO yt_live_users (channel_id, user_id) VALUES ('UC1', ?)", (uid,))
    conn.commit()
    return uid


def test_who_live_streams_are_on_for_round_trips(conn):
    """Format 10 (internal #310)."""
    uid = _live_setup(conn)
    data = backup.export_config(conn)
    assert [r["user_id"] for r in data["yt_live_users"]] == [uid]

    conn.execute("DELETE FROM yt_live_access")
    conn.commit()
    backup.restore_config(conn, data)

    assert [tuple(r) for r in conn.execute("SELECT channel_id, user_id FROM yt_live_users")] == [("UC1", uid)]


def test_a_backup_from_before_live_was_per_person_turns_it_on_for_who_has_the_channel(conn):
    """A version 9 backup only says live was on (include_live): on for
    whoever has the channel, as the upgrade does."""
    uid = _live_setup(conn)
    data = backup.export_config(conn)
    data["format_version"] = 9
    for table in ("yt_live_access", "yt_live_users", "yt_live_groups", "yt_live_devices"):
        del data[table]

    backup.restore_config(conn, data)

    assert [tuple(r) for r in conn.execute("SELECT channel_id, user_id FROM yt_live_users")] == [("UC1", uid)]
