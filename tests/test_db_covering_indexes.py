"""The covering indexes for the Activity page and the Watch page (internal #360): the
busiest dashboard queries read only an index, never the table.

Each test runs the real page code with a trace callback, so it checks the
SQL the page actually sends, then asks SQLite how it would run each query
against a household-sized table with planner statistics."""
from __future__ import annotations

import random
import re

import pytest

import db
from services import activity, report, youtube, youtube_watch

CHANNELS = [f"UC{i:022d}" for i in range(20)]
DEVICE_IP = "192.168.1.50"


def _index_names(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}


def _plan(conn, sql: str) -> str:
    return " | ".join(r["detail"] for r in conn.execute("EXPLAIN QUERY PLAN " + sql))


def _traced(conn, call) -> list[str]:
    """The statements `call` runs, with their values filled in."""
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    try:
        call()
    finally:
        conn.set_trace_callback(None)
    return statements


def _fill_access_log(conn) -> None:
    rng = random.Random(360)
    reasons = ["dns_allowed", "allowed_domain", "denied_domain", "dns_native_filter_deny"]
    conn.executemany(
        "INSERT INTO access_log (ts, username, domain, allowed, reason) VALUES (?, 'alex', ?, ?, ?)",
        [(db.iso_secs_ago(rng.randint(0, 30 * 86400)), f"d{rng.randint(0, 300)}.example",
          rng.randint(0, 1), rng.choice(reasons)) for _ in range(3000)],
    )
    conn.execute("ANALYZE")


def _fill_youtube(conn) -> object:
    now = db.now_iso()
    conn.execute("INSERT INTO settings (key, value) VALUES ('yt_enabled', '1')")
    user = conn.execute("INSERT INTO users (username, display_name, password_hash, youtube_stage, created_at) "
                        "VALUES ('sam', 'Sam', 'x', 'curated', ?)", (now,)).lastrowid
    device = conn.execute("INSERT INTO devices (mac_address, user_id, bump_enabled, is_authenticated, created_at) "
                          "VALUES ('02:00:00:00:00:01', ?, 1, 1, ?)", (user, now)).lastrowid
    conn.execute("INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, "
                 "source, active) VALUES (?, '02:00:00:00:00:01', ?, ?, ?, 'snapshot', 1)",
                 (device, DEVICE_IP, now, now))
    conn.executemany("INSERT INTO yt_channels (channel_id, title, everyone, include_shorts, approved_at) "
                     "VALUES (?, ?, ?, 1, ?)",
                     [(c, f"Channel {i}", int(i < 5), now) for i, c in enumerate(CHANNELS)])
    rng = random.Random(360)
    conn.executemany(
        "INSERT INTO yt_videos (video_id, channel_id, title, published_at, is_short, live_state, embeddable, "
        "description, last_synced_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(f"v{i:010d}", rng.choice(CHANNELS), f"Video {i}", db.iso_secs_ago(rng.randint(0, 900 * 86400)),
          rng.choice([0, 0, 0, 1, None]), rng.choice([None] * 20 + ["ended"]), int(rng.random() > 0.1),
          "words " * 50, now) for i in range(4000)],
    )
    conn.execute("ANALYZE")
    return youtube_watch.resolve_viewer(conn, DEVICE_IP)


def test_a_fresh_database_has_the_covering_indexes_and_not_the_old_timestamp_one(conn):
    names = _index_names(conn)
    assert {"idx_access_log_period", "idx_yt_videos_visible"} <= names
    assert "idx_access_log_ts" not in names


def test_an_existing_database_swaps_the_old_timestamp_index_for_the_covering_ones(conn):
    conn.execute("INSERT INTO access_log (ts, username, domain, allowed, reason) "
                 "VALUES (?, 'alex', 'a.example', 1, 'allowed_domain')", (db.now_iso(),))
    conn.execute("DROP INDEX idx_access_log_period")
    conn.execute("DROP INDEX idx_yt_videos_visible")
    conn.execute("CREATE INDEX idx_access_log_ts ON access_log(ts DESC)")

    conn.execute("PRAGMA user_version = 0")  # an older database
    db.init_db(conn)

    names = _index_names(conn)
    assert {"idx_access_log_period", "idx_yt_videos_visible"} <= names
    assert "idx_access_log_ts" not in names
    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 1


@pytest.mark.parametrize("show_routine", [False, True])
def test_the_activity_pages_counts_read_only_the_covering_index(conn, show_routine):
    _fill_access_log(conn)
    f = report.ReportFilters.from_args(conn, {"range": "7d", **({"show_routine": "1"} if show_routine else {})})

    statements = _traced(conn, lambda: (report.activity_bars(conn, f), activity.TopSites(conn, f).all()))

    counts = [s for s in statements if s.startswith("SELECT") and "COUNT(*)" in s]
    assert len(counts) == 2
    for sql in counts:
        assert "COVERING INDEX idx_access_log_period" in _plan(conn, sql), sql


def test_the_activity_pages_lists_start_from_the_period_index(conn):
    """No index holds a row's person, so these read the period's rows, never the whole log."""
    _fill_access_log(conn)
    f = report.ReportFilters.from_args(conn, {"range": "24h"})

    statements = _traced(conn, lambda: activity.activity_view(conn, f))

    lists = [s for s in statements if "MAX(id) id" in s]
    assert len(lists) == 2
    for sql in lists:
        assert "SEARCH access_log USING INDEX idx_access_log_period (ts>?)" in _plan(conn, sql), sql


@pytest.mark.parametrize("args", [{}, {"status": "blocked"}, {"target": "user:1"}, {"target": "device:1"}])
def test_whether_a_blocked_site_ever_opened_is_looked_up_by_its_person_and_name(conn, args):
    _fill_access_log(conn)
    now = db.now_iso()
    conn.execute("INSERT INTO users (id, username, display_name, password_hash, created_at) "
                 "VALUES (1, 'alex', 'Alex', 'x', ?)", (now,))
    conn.execute("INSERT INTO devices (id, mac_address, created_at) VALUES (1, '02:00:00:00:00:01', ?)", (now,))
    conn.executemany(
        "INSERT INTO access_log (ts, username, user_id, device_id, domain, allowed, reason) "
        "VALUES (?, 'alex', 1, 1, 'games.example', 0, 'dns_category_deny')", [(now,)] * 50)
    f = report.ReportFilters.from_args(conn, {"range": "30d", **args})

    lookups = [s for s in _traced(conn, lambda: activity.TopSites(conn, f).all()) if "EXISTS" in s]

    assert lookups
    for sql in lookups:
        plan = _plan(conn, sql)
        assert "SEARCH access_log USING INDEX idx_access_log_dedupe (username=? AND domain=? AND allowed=?)" in plan, plan


def test_the_activity_pages_totals_are_the_sum_of_its_bars(conn):
    _fill_access_log(conn)
    f = report.ReportFilters.from_args(conn, {"range": "7d"})
    where_sql, params = f.where()
    expected = {r["allowed"]: r["c"] for r in conn.execute(
        f"SELECT allowed, COUNT(*) c FROM access_log {where_sql} GROUP BY allowed", params)}

    totals = activity.activity_view(conn, f)["totals"]

    assert totals["allowed"] == expected.get(1, 0) and totals["blocked"] == expected.get(0, 0)
    assert totals["total"] == sum(expected.values()) > 0


def test_the_watch_pages_lists_sort_and_count_from_the_covering_index(conn):
    viewer = _fill_youtube(conn)

    statements = _traced(conn, lambda: youtube_watch.catalog(conn, viewer))

    sorted_keys = [s for s in statements if s.startswith("WITH keys AS MATERIALIZED")]
    counts = [s for s in statements if s.startswith("SELECT COUNT(*) FROM yt_videos")]
    assert sorted_keys and counts
    for sql in sorted_keys + counts:
        plan = _plan(conn, sql)
        assert "SCAN yt_videos" not in plan, sql
        # Favorites and history name their few videos, found by primary key.
        if not re.search(r"\)\s+AND video_id IN \(", sql):
            assert "COVERING INDEX idx_yt_videos_visible" in plan, sql


@pytest.mark.parametrize("sort", ["newest", "oldest"])
def test_a_watch_page_fetches_only_its_own_rows_in_the_sorted_order(conn, sort):
    viewer = _fill_youtube(conn)
    first = youtube_watch.channel_videos(conn, viewer, CHANNELS[0], 0, sort)
    second = youtube_watch.channel_videos(conn, viewer, CHANNELS[0], 1, sort)
    dates = [v["published_at"] for v in first["videos"] + second["videos"]]

    assert len(first["videos"]) == youtube_watch.VIDEO_PAGE and first["next_page"] == 1
    assert dates == sorted(dates, reverse=sort == "newest")
    assert not {v["video_id"] for v in first["videos"]} & {v["video_id"] for v in second["videos"]}


def test_the_admins_channel_counts_read_only_the_covering_index(conn):
    _fill_youtube(conn)

    statements = _traced(conn, lambda: youtube.view(conn))

    channel_list = next(s for s in statements if "FROM yt_channels c" in s)
    plan = _plan(conn, channel_list)
    assert plan.count("COVERING INDEX idx_yt_videos_visible") == 2, plan
