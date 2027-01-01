"""Global Allow groups (internal #27): common/allowlist_groups.py's
write-through, and common/db.py's one-time migration of notes into groups.
Enforcement is checked through matching.device_allowlist_reason() --
the same function controller/dns_rules.py uses -- to show a group
change reaches what actually gets allowed."""
from __future__ import annotations

import allowlist_groups as ag
import db
import matching
from allowlist_groups import Scope


def _user(conn, name="jordan"):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name, name.title(), db.now_iso()),
    ).lastrowid


def _device(conn, mac, user_id=None):
    return conn.execute(
        "INSERT INTO devices (mac_address, user_id, is_authenticated, created_at) VALUES (?, ?, 1, ?)",
        (mac, user_id, db.now_iso()),
    ).lastrowid


def _entry(conn, pattern, is_global=0, note=None):
    return conn.execute(
        "INSERT INTO adguard_allowlist (pattern, is_global, note, created_at) VALUES (?, ?, ?, ?)",
        (pattern, is_global, note, db.now_iso()),
    ).lastrowid


def _allowed(conn, device_id, entry_id):
    device = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
    entry = conn.execute("SELECT * FROM adguard_allowlist WHERE id = ?", (entry_id,)).fetchone()
    return matching.device_allowlist_reason(conn, device, entry)


def test_a_group_scope_change_reaches_enforcement_for_every_member(conn):
    jordan = _user(conn)
    tablet = _device(conn, "aa:bb:cc:00:00:01", user_id=jordan)
    other = _device(conn, "aa:bb:cc:00:00:02")
    group = ag.create_group(conn, "Messenger Kids", Scope(False))
    members = [_entry(conn, r"messenger\.com"), _entry(conn, r"[a-z0-9_-]*\.fbcdn\.net")]
    for m in members:
        ag.add_to_group(conn, m, group)
    assert all(_allowed(conn, tablet, m) is None for m in members)

    assert ag.set_group_scope(conn, group, Scope(False, user_ids=frozenset({jordan}))) == 2

    assert all(_allowed(conn, tablet, m) == "user_allowlist" for m in members)
    assert all(_allowed(conn, other, m) is None for m in members)

    ag.set_group_scope(conn, group, Scope(True))
    assert all(_allowed(conn, other, m) == "global_allowlist" for m in members)
    # Switching to "everyone" replaced the user grant rather than keeping it underneath.
    assert conn.execute("SELECT COUNT(*) FROM user_adguard_allowlist").fetchone()[0] == 0


def test_joining_a_group_replaces_the_entrys_own_scope(conn):
    jordan = _user(conn)
    device = _device(conn, "aa:bb:cc:00:00:03")
    group = ag.create_group(conn, "Roblox", Scope(False, device_ids=frozenset({device})))
    entry = _entry(conn, r"roblox\.com", is_global=1)
    conn.execute("INSERT INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?, ?)", (jordan, entry))

    ag.add_to_group(conn, entry, group)

    row = conn.execute("SELECT is_global, allowlist_group_id FROM adguard_allowlist WHERE id = ?", (entry,)).fetchone()
    assert (row["is_global"], row["allowlist_group_id"]) == (0, group)
    assert conn.execute("SELECT COUNT(*) FROM user_adguard_allowlist WHERE allowlist_id = ?", (entry,)).fetchone()[0] == 0
    assert _allowed(conn, device, entry) == "device_allowlist"


def test_leaving_a_group_keeps_the_scope(conn):
    device = _device(conn, "aa:bb:cc:00:00:04")
    group = ag.create_group(conn, "Bark", Scope(False, device_ids=frozenset({device})))
    entry = _entry(conn, r"bark\.us")
    ag.add_to_group(conn, entry, group)

    ag.remove_from_group(conn, entry)

    assert conn.execute("SELECT allowlist_group_id FROM adguard_allowlist WHERE id = ?", (entry,)).fetchone()[0] is None
    assert _allowed(conn, device, entry) == "device_allowlist"


def test_deleting_a_group_deletes_its_domains_and_nothing_else(conn):
    group = ag.create_group(conn, "Messenger Kids", Scope(True))
    for pattern in (r"messenger\.com", r"api\.facebook\.com", r"connect\.facebook\.net"):
        ag.add_to_group(conn, _entry(conn, pattern), group)
    outsider = _entry(conn, r"bark\.us", is_global=1)

    assert ag.delete_group_and_entries(conn, group) == 3

    assert [r[0] for r in conn.execute("SELECT id FROM adguard_allowlist")] == [outsider]
    assert conn.execute("SELECT COUNT(*) FROM allowlist_groups").fetchone()[0] == 0


def test_group_names_are_unique_ignoring_case(conn):
    ag.create_group(conn, "Messenger Kids", Scope(True))
    assert ag.find_group(conn, "  messenger kids ")["name"] == "Messenger Kids"


# ---- the one-time migration (common/db.py) --------------------------------

def _rerun_migration(conn):
    conn.execute("DELETE FROM settings WHERE key = 'allowlist_groups_migrated'")
    conn.execute("PRAGMA user_version = 0")  # an older database
    db.init_db(conn)


def test_notes_become_groups_with_nobodys_access_changing(conn):
    jordan = _user(conn)
    tablet = _device(conn, "aa:bb:cc:00:00:05", user_id=jordan)
    messenger = [_entry(conn, p, is_global=1, note="Required for Kids Messenger")
                 for p in (r"messenger\.com", r"api\.facebook\.com")]
    roblox = _entry(conn, r"roblox\.com", note="Roblox Needed")
    conn.execute("INSERT INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?, ?)", (jordan, roblox))
    loose = _entry(conn, r"bark\.us", is_global=1)
    before = {e: _allowed(conn, tablet, e) for e in messenger + [roblox, loose]}

    _rerun_migration(conn)

    groups = {r["name"]: r for r in conn.execute("SELECT * FROM allowlist_groups")}
    assert set(groups) == {"Required for Kids Messenger", "Roblox Needed"}
    assert groups["Required for Kids Messenger"]["is_global"] == 1
    assert ag.group_scope(conn, groups["Roblox Needed"]["id"]) == Scope(False, user_ids=frozenset({jordan}))
    rows = {r["id"]: r for r in conn.execute("SELECT * FROM adguard_allowlist")}
    assert all(rows[e]["allowlist_group_id"] == groups["Required for Kids Messenger"]["id"] for e in messenger)
    assert all(rows[e]["note"] is None for e in messenger + [roblox])
    assert rows[loose]["allowlist_group_id"] is None
    assert {e: _allowed(conn, tablet, e) for e in before} == before


def test_a_note_shared_by_entries_with_different_scopes_is_left_alone(conn):
    a = _entry(conn, r"a\.example", is_global=1, note="Mixed")
    b = _entry(conn, r"b\.example", is_global=0, note="Mixed")

    _rerun_migration(conn)

    assert conn.execute("SELECT COUNT(*) FROM allowlist_groups").fetchone()[0] == 0
    notes = [r[0] for r in conn.execute("SELECT note FROM adguard_allowlist WHERE id IN (?, ?)", (a, b))]
    assert notes == ["Mixed", "Mixed"]


def test_the_migration_runs_once(conn):
    entry = _entry(conn, r"a\.example", is_global=1, note="Once")
    _rerun_migration(conn)
    ag.remove_from_group(conn, entry)
    conn.execute("UPDATE adguard_allowlist SET note = 'Once' WHERE id = ?", (entry,))

    db.init_db(conn)  # marker set: no regrouping

    assert conn.execute("SELECT allowlist_group_id FROM adguard_allowlist WHERE id = ?", (entry,)).fetchone()[0] is None
