"""Two of common/db.py's migrations: devices.last_seen_at, and internal #45's
one-time copy of Always Allow grants on a curated site. Moved from the
classic interface's test file (the internal planning notes)."""
from __future__ import annotations


def test_devices_migration_adds_last_seen_at_to_an_existing_database(tmp_path, monkeypatch):
    """Simulates a database created before last_seen_at existed (by
    creating the devices table without it), then confirms init_db()'s
    migration adds the column without touching existing rows."""
    import db as db_mod
    db_path = tmp_path / "pre_migration.db"
    monkeypatch.setattr(db_mod, "DB_PATH", db_path)
    conn = db_mod.get_conn()
    conn.executescript("""
        CREATE TABLE devices (
            id INTEGER PRIMARY KEY,
            mac_address TEXT UNIQUE NOT NULL,
            label TEXT,
            user_id INTEGER,
            group_id INTEGER,
            ignored INTEGER NOT NULL DEFAULT 0,
            last_known_ip TEXT,
            bump_enabled INTEGER NOT NULL DEFAULT 0,
            bypass_login INTEGER NOT NULL DEFAULT 0,
            is_authenticated INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
    """)
    conn.execute(
        "INSERT INTO devices (mac_address, created_at) VALUES ('aa:bb:cc:dd:ee:ff', datetime('now'))"
    )
    conn.commit()
    conn.close()

    db_mod.init_db()

    conn = db_mod.get_conn()
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(devices)")}
    assert "last_seen_at" in columns
    row = conn.execute("SELECT * FROM devices WHERE mac_address = 'aa:bb:cc:dd:ee:ff'").fetchone()
    assert row is not None
    assert row["last_seen_at"] is None
    conn.close()


def test_migration_copies_always_allow_grants_on_a_curated_site_once(conn):
    """internal #45: existing Always Allow grants on a curated site become
    domain grants once, so nobody loses access; a grant removed later
    isn't re-added by the next startup."""
    import db as db_mod
    db_conn = conn
    db_conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('kid9', 'kid9', 'x', datetime('now'))"
    )
    user_id = db_conn.execute("SELECT id FROM users WHERE username = 'kid9'").fetchone()["id"]
    db_conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) "
        "VALUES ('example\\.com', 'splice', 'generic', 0, datetime('now'))"
    )
    domain_id = db_conn.execute("SELECT id FROM domains WHERE pattern = 'example\\.com'").fetchone()["id"]
    db_conn.execute("INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES ('example.com', 0, datetime('now'))")
    entry_id = db_conn.execute("SELECT id FROM adguard_allowlist").fetchone()["id"]
    db_conn.execute("INSERT INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?, ?)", (user_id, entry_id))
    db_conn.execute("DELETE FROM settings WHERE key = ?", (db_mod.CURATED_ALLOWLIST_MIGRATION_MARKER,))
    db_conn.commit()

    db_mod._migrate_curated_allowlist_grants(db_conn)
    grant = "SELECT COUNT(*) FROM user_domains WHERE user_id = ? AND domain_id = ?"
    assert db_conn.execute(grant, (user_id, domain_id)).fetchone()[0] == 1

    db_conn.execute("DELETE FROM user_domains")
    db_mod._migrate_curated_allowlist_grants(db_conn)
    assert db_conn.execute(grant, (user_id, domain_id)).fetchone()[0] == 0
