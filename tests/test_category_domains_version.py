"""Every change to a category's entries gives the category a new domains_version (common/db.py): the
controller re-exports a category's set file for the DNS plugin only when that version changes
(controller/dns_sets.py)."""
from __future__ import annotations

import ast
import io
import re
import sqlite3
from pathlib import Path

import backup
import category_fetch
import db
import seed_defaults
from category_list_store import CategoryListStore
from services import categories

REPO = Path(__file__).resolve().parent.parent
SCANNED = ("common", "controller", "dashboard", "defaults")
_WRITE = re.compile(
    r"\b(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|DELETE\s+FROM|UPDATE)\s+category_(?:domains|overrides)\b", re.IGNORECASE
)
_STARTS_A_WRITE = re.compile(r"^\s*(?:INSERT|UPDATE|DELETE)\b", re.IGNORECASE)
_TABLES = {"category_domains", "category_overrides"}
# A writer that names its tables through a variable the scan can't follow.
INDIRECT_WRITERS = {("common/backup.py", "restore_config")}
KNOWN_WRITERS = {
    ("common/backup.py", "restore_config"),
    ("common/category_list_store.py", "delete_all_rows"),
    ("common/category_list_store.py", "replace_subscription"),
    ("common/db.py", "_migrate_locked"),
    ("common/service_categories.py", "_replace_entries"),
    ("common/db.py", "escape_legacy_dot_patterns"),
    ("dashboard/services/categories.py", "add_domain"),
    ("dashboard/services/categories.py", "bulk_add_domains"),
    ("dashboard/services/categories.py", "delete_domain"),
    ("dashboard/services/categories.py", "update_subscription"),
    # The Playwright tests' seed for the Kids Dashboard (internal #174, after the plan was written).
    ("dashboard/e2e_server.py", "seed_kids"),
    ("defaults/seed_defaults.py", "seed"),
}


def _writers() -> dict[tuple[str, str], ast.AST]:
    found = {}
    for folder in SCANNED:
        for path in sorted((REPO / folder).rglob("*.py")):
            relative = path.relative_to(REPO).as_posix()
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                texts = [
                    child.value for child in ast.walk(node)
                    if isinstance(child, ast.Constant) and isinstance(child.value, str)
                ]
                direct = any(_WRITE.search(text) for text in texts)
                by_name = bool(_TABLES & set(texts)) and any(_STARTS_A_WRITE.match(text) for text in texts)
                chunked = any(_calls(child, "delete_in_chunks") and _names_a_table(child) for child in ast.walk(node))
                if direct or by_name or chunked or (relative, node.name) in INDIRECT_WRITERS:
                    found[(relative, node.name)] = node
    return found


def _calls(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Call) and name in (getattr(node.func, "attr", None), getattr(node.func, "id", None))


def _names_a_table(call: ast.Call) -> bool:
    return any(isinstance(arg, ast.Constant) and arg.value in _TABLES for arg in call.args)


def _bumps(node: ast.AST) -> bool:
    return any(_calls(child, "bump_category_domains_version") for child in ast.walk(node))


def _category(conn, name="Games", subscription_url=None):
    return conn.execute(
        "INSERT INTO categories (name, subscription_url, created_at) VALUES (?, ?, ?)",
        (name, subscription_url, db.now_iso()),
    ).lastrowid


def _version(conn, category_id):
    return conn.execute("SELECT domains_version FROM categories WHERE id = ?", (category_id,)).fetchone()[0]


def test_every_function_that_writes_category_entries_gives_the_category_a_new_version():
    writers = _writers()

    assert set(writers) == KNOWN_WRITERS
    assert sorted(key for key, node in writers.items() if not _bumps(node)) == []


def test_a_new_category_starts_at_zero_and_a_bump_renews_one_category_or_every_category(conn):
    games, music = _category(conn, "Games"), _category(conn, "Music")
    assert (_version(conn, games), _version(conn, music)) == (0, 0)

    db.bump_category_domains_version(conn, games)
    assert _version(conn, games) != 0 and _version(conn, music) == 0

    before = _version(conn, games)
    db.bump_category_domains_version(conn)
    assert _version(conn, games) != before and _version(conn, music) != 0


def test_an_existing_database_gets_the_column_and_every_category_a_version_once(tmp_path):
    conn = sqlite3.connect(tmp_path / "before.db", isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, subscription_url TEXT, "
        "last_synced_at TEXT, is_global INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, last_subscription_hash TEXT)"
    )
    conn.execute("INSERT INTO categories (name, created_at) VALUES ('Games', '2026-10-01T00:00:00Z')")

    db.init_db(conn)
    first = _version(conn, 1)
    db.init_db(conn)

    assert first != 0
    assert _version(conn, 1) == first
    conn.close()


def test_adding_bulk_adding_and_deleting_manual_domains_renew_the_version_and_a_duplicate_does_not(conn):
    games = _category(conn)
    versions = [_version(conn, games)]

    categories.add_domain(conn, games, "roblox.com", False)
    versions.append(_version(conn, games))
    categories.add_domain(conn, games, "roblox.com", False)
    versions.append(_version(conn, games))
    categories.bulk_add_domains(conn, games, "minecraft.net\nroblox.com\n")
    versions.append(_version(conn, games))
    minecraft = conn.execute(
        "SELECT id FROM category_domains WHERE category_id = ? AND pattern = ?", (games, r"minecraft\.net")
    ).fetchone()[0]
    categories.delete_domain(conn, minecraft)
    versions.append(_version(conn, games))

    assert versions[1] != versions[0]
    assert versions[2] == versions[1]
    assert versions[3] != versions[2]
    assert versions[4] != versions[3]


def test_changing_the_subscription_renews_the_version(conn):
    games = _category(conn, subscription_url="https://lists.example/games.txt")
    before = _version(conn, games)

    categories.update_subscription(conn, games, "https://lists.example/other.txt")

    assert _version(conn, games) != before


def test_a_changed_subscription_list_renews_the_version_and_an_unchanged_one_does_not(monkeypatch, conn):
    games = _category(conn, subscription_url="https://lists.example/games.txt")
    body = {"text": b"||roblox.com^\n"}
    monkeypatch.setattr(category_fetch._OPENER, "open", lambda request, timeout=None: io.BytesIO(body["text"]))

    def sync():
        category = conn.execute("SELECT * FROM categories WHERE id = ?", (games,)).fetchone()
        category_fetch.fetch_and_sync_category(conn, category)
        return _version(conn, games)

    first = sync()
    second = sync()
    body["text"] = b"||roblox.com^\n||minecraft.net^\n"
    third = sync()

    assert first != 0
    assert second == first
    assert third != first


def test_a_chunked_delete_renews_the_version_once_done_and_an_empty_one_does_not(conn):
    games = _category(conn)
    for pattern, source in ((r"roblox\.com", "subscription"), (r"minecraft\.net", "manual")):
        conn.execute(
            "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, ?, ?)",
            (games, pattern, source, db.now_iso()),
        )
    store = CategoryListStore(conn)

    store.delete_all_rows(games)
    first = _version(conn, games)
    store.delete_all_rows(games)

    assert first != 0
    assert _version(conn, games) == first


def test_seeding_new_ai_domains_renews_the_ai_version_and_a_reseed_does_not(conn):
    seed_defaults.seed(conn)
    ai = conn.execute("SELECT id FROM categories WHERE name = 'AI'").fetchone()[0]
    first = _version(conn, ai)

    seed_defaults.seed(conn)

    assert first != 0
    assert _version(conn, ai) == first


def test_a_restore_renews_every_categorys_version_even_the_one_the_backup_carries(conn):
    games = _category(conn)
    db.bump_category_domains_version(conn, games)
    exported = _version(conn, games)
    data = backup.export_config(conn)

    backup.restore_config(conn, data)

    assert _version(conn, games) != exported


def test_rewriting_a_legacy_bare_dot_pattern_renews_only_its_categorys_version(conn):
    games, music = _category(conn, "Games"), _category(conn, "Music")
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, 'roblox.com', 'manual', ?)",
        (games, db.now_iso()),
    )

    db.escape_legacy_dot_patterns(conn)

    assert conn.execute("SELECT pattern FROM category_domains").fetchone()[0] == r"roblox\.com"
    assert _version(conn, games) != 0
    assert _version(conn, music) == 0


def test_porting_a_category_override_renews_its_categorys_version(conn):
    games = _category(conn)
    conn.execute(
        "INSERT INTO category_overrides (category_id, pattern, created_at) VALUES (?, 'roblox.com', ?)",
        (games, db.now_iso()),
    )

    conn.execute("PRAGMA user_version = 0")  # an older database
    db.init_db(conn)

    assert conn.execute("SELECT COUNT(*) FROM category_overrides").fetchone()[0] == 0
    assert _version(conn, games) != 0
