"""common/category_list_store.py: a list sync writes only the difference,
in short transactions, and never holds the write lock for the whole list
(internal #166)."""
from __future__ import annotations

import sqlite3

import pytest

import db
from category_list_store import CategoryListStore

NOW = "2026-10-09T00:00:00Z"


def _category(conn, name="Games") -> int:
    return conn.execute(
        "INSERT INTO categories (name, is_global, created_at) VALUES (?, 0, ?)", (name, NOW)
    ).lastrowid


def _row(conn, category_id, pattern, source="subscription"):
    return conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, ?, ?)",
        (category_id, pattern, source, "2026-01-01T00:00:00Z"),
    ).lastrowid


def _rows(conn, category_id) -> dict[str, tuple]:
    return {
        r["pattern"]: (r["id"], r["source"])
        for r in conn.execute("SELECT id, pattern, source FROM category_domains WHERE category_id = ?", (category_id,))
    }


def _transactions(conn, action) -> list[list[str]]:
    """The statements `action` ran, grouped by write transaction."""
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    action()
    conn.set_trace_callback(None)

    groups, current = [], None
    for statement in statements:
        if statement.startswith("BEGIN IMMEDIATE"):
            current = []
        elif statement == "COMMIT" and current is not None:
            groups.append(current)
            current = None
        elif current is not None:
            current.append(statement)

    return groups


def test_an_unchanged_row_is_left_alone_and_only_the_difference_is_written(conn):
    category = _category(conn)
    kept = _row(conn, category, r"kept\.example")
    _row(conn, category, r"gone\.example")

    CategoryListStore(conn).replace_subscription(category, [r"kept\.example", r"new\.example"], "hash-2", NOW)

    rows = _rows(conn, category)
    assert set(rows) == {r"kept\.example", r"new\.example"}
    assert rows[r"kept\.example"][0] == kept, "an unchanged row keeps its id: it was never rewritten"
    stored = conn.execute("SELECT last_synced_at, last_subscription_hash FROM categories").fetchone()
    assert tuple(stored) == (NOW, "hash-2")


def test_manual_rows_are_never_touched_even_when_the_list_names_the_same_pattern(conn):
    category = _category(conn)
    manual = _row(conn, category, r"mine\.example", source="manual")
    _row(conn, category, r"other-manual\.example", source="manual")

    CategoryListStore(conn).replace_subscription(category, [r"mine\.example", r"listed\.example"], "h", NOW)

    rows = _rows(conn, category)
    assert rows[r"mine\.example"] == (manual, "manual")
    assert rows[r"other-manual\.example"][1] == "manual"
    assert rows[r"listed\.example"][1] == "subscription"


def test_another_categorys_rows_are_never_touched(conn):
    games, news = _category(conn, "Games"), _category(conn, "News")
    _row(conn, news, r"shared\.example")

    CategoryListStore(conn).replace_subscription(games, [r"shared\.example"], "h", NOW)
    CategoryListStore(conn).replace_subscription(games, [], "h2", NOW)

    assert set(_rows(conn, news)) == {r"shared\.example"}
    assert _rows(conn, games) == {}


def test_a_big_change_is_applied_in_chunks_each_its_own_short_transaction(conn, monkeypatch):
    monkeypatch.setattr(CategoryListStore, "CHUNK_ROWS", 10)
    category = _category(conn)
    for i in range(25):
        _row(conn, category, rf"old{i}\.example")
    patterns = [rf"new{i}\.example" for i in range(31)]

    groups = _transactions(
        conn, lambda: CategoryListStore(conn).replace_subscription(category, patterns, "h", NOW)
    )

    deletes = [g for g in groups if g and g[0].startswith("DELETE FROM category_domains")]
    inserts = [g for g in groups if g and g[0].startswith("INSERT OR IGNORE INTO category_domains")]
    assert (len(deletes), len(inserts)) == (3, 4), "25 rows and 31 rows at 10 per transaction"
    assert set(_rows(conn, category)) == set(patterns)


def test_working_out_the_difference_takes_no_write_lock_on_the_database(conn):
    category = _category(conn)
    _row(conn, category, r"same\.example")
    other = db.get_conn()
    other.execute("PRAGMA busy_timeout=50")
    other.execute("BEGIN IMMEDIATE")  # another process is mid-write
    try:
        CategoryListStore(conn)._stage(category, [r"same\.example", r"new\.example"])
        assert conn.execute("SELECT COUNT(*) FROM temp.fresh").fetchone()[0] == 1
    finally:
        other.execute("ROLLBACK")
        other.close()


def test_a_sync_cut_short_keeps_the_old_hash_so_the_next_run_finishes_it(conn, monkeypatch):
    monkeypatch.setattr(CategoryListStore, "CHUNK_ROWS", 2)
    category = _category(conn)
    conn.execute("UPDATE categories SET last_subscription_hash = 'old-hash' WHERE id = ?", (category,))
    patterns = [rf"p{i}\.example" for i in range(6)]
    conn.execute(
        "CREATE TRIGGER fail_on_fifth BEFORE INSERT ON category_domains "
        "WHEN NEW.pattern = 'p4\\.example' BEGIN SELECT RAISE(ABORT, 'simulated crash'); END"
    )

    with pytest.raises(sqlite3.IntegrityError):
        CategoryListStore(conn).replace_subscription(category, patterns, "new-hash", NOW)

    assert not conn.in_transaction
    assert len(_rows(conn, category)) == 4, "the two chunks before the failure stay"
    assert conn.execute("SELECT last_subscription_hash FROM categories").fetchone()[0] == "old-hash"

    conn.execute("DROP TRIGGER fail_on_fifth")
    CategoryListStore(conn).replace_subscription(category, patterns, "new-hash", NOW)
    assert set(_rows(conn, category)) == set(patterns)
    assert conn.execute("SELECT last_subscription_hash FROM categories").fetchone()[0] == "new-hash"


def test_the_staging_tables_are_gone_afterwards(conn):
    category = _category(conn)
    CategoryListStore(conn).replace_subscription(category, [r"a\.example"], "h", NOW)

    assert conn.execute("SELECT COUNT(*) FROM sqlite_temp_master").fetchone()[0] == 0


def test_deleting_a_categorys_rows_is_chunked(conn, monkeypatch):
    monkeypatch.setattr(CategoryListStore, "CHUNK_ROWS", 10)
    category = _category(conn)
    for i in range(25):
        _row(conn, category, rf"d{i}\.example", source="manual" if i < 5 else "subscription")

    assert CategoryListStore(conn).delete_subscription_rows(category) == 20
    assert len(_rows(conn, category)) == 5
    assert CategoryListStore(conn).delete_all_rows(category) == 5


def test_delete_in_chunks_removes_only_matching_rows_and_counts_them(conn):
    category = _category(conn)
    for i in range(7):
        _row(conn, category, rf"x{i}\.example")
    _row(conn, category, r"keep\.example", source="manual")

    deleted = db.delete_in_chunks(conn, "category_domains", "source = ?", ("subscription",), chunk_rows=3)

    assert deleted == 7
    assert set(_rows(conn, category)) == {r"keep\.example"}
