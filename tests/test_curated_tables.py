"""common/curated_tables.py: the block list, watch log and API call log
over tables that are not YouTube's, so another curated integration gets
them by describing its own tables. Plus
curated_requests.decline_for_block(), which blocking calls."""
from __future__ import annotations

import logging
import sqlite3

import pytest

import db
from curated_tables import ApiCallLog, BlockList, WatchLog
from services import curated_requests
from services.result import ServiceError, not_found

BLOCKED = BlockList("ex_blocked", parent_kind="show", parent_column="show_id", parent_title_column="show_title")
LOG = WatchLog("ex_watch", item_column="episode_id", events=("play", "end"))
CALLS = ApiCallLog("ex_calls")
REQUESTS = curated_requests.RequestTable(
    table="ex_requests", kinds=("show", "episode"), copied=("title", "show_id"), parent=("show_id", "show"),
    max_pending=5, not_found=lambda: not_found("ex.gone", "Gone."),
    already_decided=lambda: ServiceError("ex.done", "Done."),
)


@pytest.fixture
def tables(conn):
    conn.executescript("""
        CREATE TABLE ex_blocked (kind TEXT NOT NULL, target_id TEXT NOT NULL, title TEXT NOT NULL,
            show_id TEXT, show_title TEXT, created_at TEXT NOT NULL, PRIMARY KEY (kind, target_id));
        CREATE TABLE ex_watch (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, device_id INTEGER, user_id INTEGER,
            episode_id TEXT NOT NULL, event TEXT NOT NULL, position_seconds REAL);
        CREATE TABLE ex_calls (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, quota_day TEXT NOT NULL,
            method TEXT NOT NULL, units INTEGER NOT NULL, purpose TEXT NOT NULL, user_id INTEGER,
            device_id INTEGER, outcome TEXT NOT NULL, detail TEXT);
        CREATE TABLE ex_requests (id INTEGER PRIMARY KEY, user_id INTEGER, device_id INTEGER, kind TEXT NOT NULL,
            target_id TEXT NOT NULL, title TEXT NOT NULL, show_id TEXT, status TEXT NOT NULL DEFAULT 'pending',
            parent_note TEXT, created_at TEXT NOT NULL, decided_at TEXT,
            kid_dismissed INTEGER NOT NULL DEFAULT 0, declined_by_block INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE ex_episodes (episode_id TEXT, show_id TEXT);
    """)
    return conn


def test_a_blocked_parent_blocks_its_items(tables):
    BLOCKED.add(tables, "show", "s1", "Show One", None, None, db.now_iso())
    assert BLOCKED.blocks(tables, "episode", "e1", "s1")
    assert not BLOCKED.blocks(tables, "episode", "e1", "s2")
    assert not BLOCKED.blocks(tables, "episode", None, None)
    BLOCKED.add(tables, "episode", "e9", "Episode Nine", "s2", "Show Two", db.now_iso())
    assert BLOCKED.blocks(tables, "episode", "e9", "s2")
    assert BLOCKED.ids(tables, "show") == {"s1"} and BLOCKED.ids(tables, "episode") == {"e9"}


def test_the_not_blocked_sql_filters_items_and_their_parents(tables):
    tables.executemany("INSERT INTO ex_episodes VALUES (?, ?)", [("e1", "s1"), ("e2", "s2"), ("e3", "s3")])
    BLOCKED.add(tables, "show", "s1", "Show One", None, None, db.now_iso())
    BLOCKED.add(tables, "episode", "e2", "Episode Two", "s2", "Show Two", db.now_iso())
    sql = BLOCKED.not_blocked_sql("episode", "episode_id", "show_id")
    assert [r[0] for r in tables.execute(f"SELECT episode_id FROM ex_episodes WHERE {sql}")] == ["e3"]


def test_blocking_again_refreshes_the_title_and_unblocking_removes_it(tables):
    BLOCKED.add(tables, "show", "s1", "s1", None, None, "2026-10-01T00:00:00Z")
    BLOCKED.add(tables, "show", "s1", "Show One", None, None, "2026-10-02T00:00:00Z")
    BLOCKED.add(tables, "episode", "e1", "Episode One", "s9", "Show Nine", "2026-10-03T00:00:00Z")
    entries = BLOCKED.entries(tables)
    assert [(e["target_id"], e["title"]) for e in entries] == [("e1", "Episode One"), ("s1", "Show One")]
    assert entries[0]["show_title"] == "Show Nine"
    assert BLOCKED.title(tables, "show", "s1") == "Show One"
    BLOCKED.remove(tables, "show", "s1")
    assert BLOCKED.title(tables, "show", "s1") is None


def test_the_watch_log_records_and_prunes(tables):
    LOG.record(tables, 3, 4, "e1", "play", 12.5)
    row = tables.execute("SELECT * FROM ex_watch").fetchone()
    assert (row["device_id"], row["user_id"], row["episode_id"], row["event"], row["position_seconds"]) == (
        3, 4, "e1", "play", 12.5)
    LOG.prune(tables, "2000-01-01T00:00:00Z")
    assert tables.execute("SELECT COUNT(*) FROM ex_watch").fetchone()[0] == 1
    LOG.prune(tables, "2999-01-01T00:00:00Z")
    assert tables.execute("SELECT COUNT(*) FROM ex_watch").fetchone()[0] == 0


def test_the_api_call_log_counts_by_method_day_and_purpose(tables):
    CALLS.record(tables, "2026-10-23", "search", 1, "search", "ok", 4, None, None)
    CALLS.record(tables, "2026-10-23", "streams", 1, "sync", "ok", None, None, None)
    CALLS.record(tables, "2026-10-23", "streams", 1, "sync", "http_500", None, None, "x" * 300)
    CALLS.record(tables, "2026-10-22", "streams", 1, "sync", "ok", None, None, None)
    assert CALLS.units(tables, "2026-10-23", "search", only=True) == 1
    assert CALLS.units(tables, "2026-10-23", "search", only=False) == 2
    by = {(r["quota_day"], r["purpose"]): r["units"] for r in CALLS.units_by_day_and_purpose(tables, "2026-10-23")}
    assert by == {("2026-10-23", "search"): 1, ("2026-10-23", "sync"): 2}
    error = CALLS.last_error(tables)
    assert error["outcome"] == "http_500" and len(error["detail"]) == 200
    CALLS.prune(tables, "2999-01-01T00:00:00Z")
    assert CALLS.last_error(tables) is None


def test_bookkeeping_never_breaks_the_call(tables, caplog):
    tables.execute("DROP TABLE ex_calls")
    with caplog.at_level(logging.WARNING):
        CALLS.record(tables, "2026-10-23", "search", 1, "search", "ok", None, None, None)
    assert "could not record a search call" in caplog.text


def _request(conn, kind, target_id, show_id):
    return conn.execute(
        "INSERT INTO ex_requests (user_id, kind, target_id, title, show_id, created_at) VALUES (1, ?, ?, 'T', ?, ?)",
        (kind, target_id, show_id, db.now_iso()),
    ).lastrowid


def _status(conn, request_id):
    row = conn.execute("SELECT status, declined_by_block FROM ex_requests WHERE id = ?", (request_id,)).fetchone()
    return row["status"], row["declined_by_block"]


def test_blocking_declines_the_waiting_requests_it_covers(tables):
    show = _request(tables, "show", "s1", "s1")
    episode = _request(tables, "episode", "e1", "s1")
    other = _request(tables, "episode", "e2", "s2")
    lone = _request(tables, "episode", "e3", "s3")

    curated_requests.decline_for_block(tables, REQUESTS, "episode", "e3", db.now_iso())
    assert _status(tables, lone) == ("declined", 1) and _status(tables, other) == ("pending", 0)

    curated_requests.decline_for_block(tables, REQUESTS, "show", "s1", db.now_iso())
    assert _status(tables, show) == ("declined", 1) and _status(tables, episode) == ("declined", 1)
    assert _status(tables, other) == ("pending", 0)


def test_unknown_tables_fail_loudly(tables):
    with pytest.raises(sqlite3.OperationalError):
        BlockList("nope", "show", "show_id", "show_title").ids(tables, "show")
