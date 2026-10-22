"""common/integration_switch.py: switching an integration on and off, the
stash, and the first value of Crunchyroll's switch on an upgrade (internal #172,
the internal design notes)."""
from __future__ import annotations

import json

import pytest

import adguard_sync
import authz_helper
import crunchyroll_defaults
import db
import integration_registry as registry
import integration_switch as switch
import sni_helper
import sni_router_sync
from helper_decisions import decided

CR = registry.CRUNCHYROLL
DEFAULT_ROWS = (
    len(crunchyroll_defaults.GLOBAL_SPLICE_DOMAINS) + len(crunchyroll_defaults.TRUSTED_DOMAINS) + 1
)


def _user(conn, name="kid"):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name, name, db.now_iso()),
    ).lastrowid


def _show(conn, user_id, series_id="G1"):
    conn.execute("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, ?, 'Show')", (user_id, series_id))


def _on(conn, key=CR):
    with db.transaction(conn):
        switch.set_enabled(conn, key, True)


def _off(conn, key=CR):
    with db.transaction(conn):
        switch.set_enabled(conn, key, False)


def _cr_id(conn):
    return conn.execute(
        "SELECT id FROM domains WHERE pattern = ?", (crunchyroll_defaults.DOMAIN_PATTERN,)
    ).fetchone()["id"]


def _configuration(conn) -> dict:
    """Everything the domain tables hold, without row ids: what must come
    back exactly after off then on."""
    domains = {}
    for d in conn.execute("SELECT * FROM domains ORDER BY pattern"):
        domains[d["pattern"]] = {
            **{c: d[c] for c in ("mode", "kind", "is_global", "protected", "note", "created_at")},
            "paths": sorted(r["pattern"] for r in conn.execute(
                "SELECT pattern FROM domain_paths WHERE domain_id = ?", (d["id"],))),
            "users": sorted(r["username"] for r in conn.execute(
                "SELECT u.username FROM user_domains a JOIN users u ON u.id = a.user_id WHERE a.domain_id = ?",
                (d["id"],))),
            "groups": sorted(r["name"] for r in conn.execute(
                "SELECT g.name FROM group_domains a JOIN groups g ON g.id = a.group_id WHERE a.domain_id = ?",
                (d["id"],))),
            "devices": sorted(r["mac_address"] for r in conn.execute(
                "SELECT v.mac_address FROM device_domains a JOIN devices v ON v.id = a.device_id "
                "WHERE a.domain_id = ?", (d["id"],))),
        }
    return domains


def _what_the_rest_of_the_system_sees(conn) -> dict:
    """The domain tables, the DNS rules built from them, and sni-router's
    list: what "off" must leave identical to "never installed"."""
    return {
        "configuration": _configuration(conn),
        "bump_deny_rules": adguard_sync.build_rules(conn),
        "splice_deny_rules": adguard_sync.build_splice_deny_rules(conn),
        "ech_strip_rules": adguard_sync.build_ech_strip_rules(conn),
        "sni_router_patterns": sni_router_sync._fetch_bump_or_splice_patterns(conn),
        "stash": conn.execute("SELECT COUNT(*) AS c FROM integration_stash").fetchone()["c"],
    }


# ---- a fresh install ----

def test_a_fresh_install_has_every_integration_off_and_no_integration_rows(conn):
    for entry in registry.all_integrations():
        assert registry.enabled(conn, entry.key) is False
    assert db.get_setting(conn, "crunchyroll_enabled") == "0"
    assert _configuration(conn) == {}
    assert conn.execute("SELECT COUNT(*) AS c FROM integration_people").fetchone()["c"] == 0


def test_unknown_and_unmanaged_keys_are_errors(conn):
    with pytest.raises(KeyError):
        switch.manages_rows("no-such-integration")
    assert switch.manages_rows(registry.YOUTUBE) is False
    with pytest.raises(ValueError):
        switch.set_enabled(conn, registry.YOUTUBE, True)


# ---- switching on ----

def test_switching_on_creates_the_default_rows(conn):
    _on(conn)
    assert registry.enabled(conn, CR) is True
    rows = _configuration(conn)
    assert len(rows) == DEFAULT_ROWS == len(switch.owned_domain_ids(conn, CR))
    cr = rows[crunchyroll_defaults.DOMAIN_PATTERN]
    assert (cr["mode"], cr["kind"], cr["is_global"], cr["protected"]) == ("bump", "crunchyroll", 1, 1)
    assert cr["paths"] == sorted(crunchyroll_defaults.CRUNCHYROLL_PATHS)
    assert rows[r"crunchyrollcdn\.com"]["mode"] == "trusted"
    assert rows[r"vimeo\.com"]["mode"] == "splice"
    # Only Crunchyroll's own domain has path rules.
    assert [p for p, r in rows.items() if r["paths"]] == [crunchyroll_defaults.DOMAIN_PATTERN]
    assert all(r["protected"] == 1 and r["is_global"] == 1 for r in rows.values())


def test_switching_on_twice_changes_nothing(conn):
    _on(conn)
    before = _configuration(conn)
    _on(conn)
    assert _configuration(conn) == before


# ---- off equals never installed (the standing test, every managed integration) ----

@pytest.mark.parametrize("key", switch.managed_keys())
def test_off_is_identical_to_never_installed(conn, key):
    kid = _user(conn)
    conn.execute(
        "INSERT INTO domains (pattern, mode, is_global, created_at) VALUES ('other\\.example', 'bump', 1, ?)",
        (db.now_iso(),),
    )
    never = _what_the_rest_of_the_system_sees(conn)

    _on(conn, key)
    with db.transaction(conn):
        switch.set_person(conn, key, kid, True)
    assert _what_the_rest_of_the_system_sees(conn) != never
    _off(conn, key)

    seen = _what_the_rest_of_the_system_sees(conn)
    assert seen.pop("stash") == 1 and never.pop("stash") == 0  # the only difference: what is kept for later
    assert seen == never
    assert switch.owned_domain_ids(conn, key) == []


def test_off_the_proxy_treats_crunchyroll_as_a_site_it_has_never_heard_of(conn):
    kid = _user(conn)
    device = conn.execute(
        "INSERT INTO devices (mac_address, user_id, bump_enabled, is_authenticated, created_at) "
        "VALUES ('aa:bb:cc:00:00:01', ?, 1, 1, ?)", (kid, db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, active) "
        "VALUES (?, 'aa:bb:cc:00:00:01', '192.168.1.200', ?, ?, 'snapshot', 1)", (device, db.now_iso(), db.now_iso()),
    )
    _on(conn)
    with db.transaction(conn):
        switch.set_person(conn, CR, kid, True)
    assert decided(sni_helper.handle_bump, conn, "192.168.1.200", "www.crunchyroll.com") is True
    watch = authz_helper.decide(conn, "192.168.1.200", "www.crunchyroll.com", "/not-a-known-crunchyroll-endpoint")
    assert watch.allowed is False  # checked: not in its path rules

    _off(conn)
    assert decided(sni_helper.handle_bump, conn, "192.168.1.200", "www.crunchyroll.com") is False
    off = authz_helper.decide(conn, "192.168.1.200", "www.crunchyroll.com", "/not-a-known-crunchyroll-endpoint")
    assert off.allowed is True
    assert [entry.reason for entry in off.entries] == ["unconfigured_domain"]


# ---- the round trip ----

def test_off_then_on_brings_back_exactly_what_was_there(conn):
    kid, other = _user(conn, "kid"), _user(conn, "other")
    group = conn.execute("INSERT INTO groups (name, created_at) VALUES ('TVs', ?)", (db.now_iso(),)).lastrowid
    device = conn.execute(
        "INSERT INTO devices (mac_address, created_at) VALUES ('aa:bb:cc:00:00:09', ?)", (db.now_iso(),)).lastrowid
    _on(conn)
    with db.transaction(conn):
        switch.set_person(conn, CR, kid, True)
    _show(conn, kid)
    cr = _cr_id(conn)
    # What an admin changed: a path rule removed, one added, a note, a
    # mode, and assignments.
    conn.execute("DELETE FROM domain_paths WHERE domain_id = ? AND pattern = ?", (cr, r"^/news"))
    conn.execute("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)", (cr, r"^/my-own-rule"))
    conn.execute("UPDATE domains SET note = 'edited by the admin' WHERE id = ?", (cr,))
    conn.execute("UPDATE domains SET mode = 'trusted', note = 'changed' WHERE pattern = ?", (r"vimeo\.com",))
    conn.execute("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (other, cr))
    conn.execute("INSERT INTO group_domains (group_id, domain_id) VALUES (?, ?)", (group, cr))
    conn.execute("INSERT INTO device_domains (device_id, domain_id) VALUES (?, ?)", (device, cr))
    before = _configuration(conn)

    _off(conn)
    assert _configuration(conn) == {}
    assert switch.has_stash(conn, CR)
    # Approvals and who is switched on are kept while it is off.
    assert conn.execute("SELECT COUNT(*) AS c FROM user_shows").fetchone()["c"] == 1
    assert conn.execute("SELECT COUNT(*) AS c FROM integration_people").fetchone()["c"] == 1
    assert registry.people_switched_on(conn, CR) == []  # ...but nobody is managed

    _on(conn)
    assert _configuration(conn) == before
    assert not switch.has_stash(conn, CR)
    assert registry.people_switched_on(conn, CR) == [kid]
    assert r"^/news" not in before[crunchyroll_defaults.DOMAIN_PATTERN]["paths"]  # the deleted rule stayed deleted


def test_rows_are_never_both_live_and_stashed(conn):
    _on(conn)
    assert (len(switch.owned_domain_ids(conn, CR)), switch.has_stash(conn, CR)) == (DEFAULT_ROWS, False)
    _off(conn)
    assert (len(switch.owned_domain_ids(conn, CR)), switch.has_stash(conn, CR)) == (0, True)
    _off(conn)  # again: the stash is kept, not replaced by nothing
    stashed = json.loads(conn.execute("SELECT data FROM integration_stash").fetchone()["data"])
    assert stashed["version"] == switch.STASH_VERSION and len(stashed["domains"]) == DEFAULT_ROWS


def test_a_stashed_assignment_to_someone_since_removed_is_skipped(conn):
    gone = _user(conn, "gone")
    _on(conn)
    conn.execute("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (gone, _cr_id(conn)))
    _off(conn)
    conn.execute("DELETE FROM users WHERE id = ?", (gone,))
    _on(conn)
    assert _configuration(conn)[crunchyroll_defaults.DOMAIN_PATTERN]["users"] == []


def test_a_row_the_admin_added_while_it_was_off_is_kept_as_theirs_until_switched_on(conn):
    _on(conn)
    _off(conn)
    conn.execute(
        "INSERT INTO domains (pattern, mode, is_global, note, created_at) VALUES (?, 'bump', 0, 'mine', ?)",
        (r"vimeo\.com", db.now_iso()),
    )
    assert switch.owned_domain_ids(conn, CR) == []
    _on(conn)
    row = conn.execute("SELECT mode, note, protected FROM domains WHERE pattern = ?", (r"vimeo\.com",)).fetchone()
    # The live row wins over the stashed one; it becomes one of the integration's rows.
    assert (row["mode"], row["note"], row["protected"]) == ("bump", "mine", 1)
    assert len(_configuration(conn)) == DEFAULT_ROWS


def test_a_default_added_in_a_later_release_arrives_once_and_a_deleted_rule_stays_deleted(conn, monkeypatch):
    _on(conn)
    cr = _cr_id(conn)
    conn.execute("DELETE FROM domain_paths WHERE domain_id = ? AND pattern = ?", (cr, r"^/news"))
    monkeypatch.setattr(crunchyroll_defaults, "CRUNCHYROLL_PATHS",
                        crunchyroll_defaults.CRUNCHYROLL_PATHS + [r"^/new-in-this-release"])
    monkeypatch.setattr(crunchyroll_defaults, "GLOBAL_SPLICE_DOMAINS",
                        crunchyroll_defaults.GLOBAL_SPLICE_DOMAINS + [(r"new-support\.example", "New")])
    monkeypatch.setitem(switch._DEFAULT_PATHS, CR, (
        crunchyroll_defaults.DOMAIN_PATTERN, crunchyroll_defaults.CRUNCHYROLL_PATHS,
        crunchyroll_defaults.SEEDED_PATHS_SETTING))
    with db.transaction(conn):
        switch.reconcile(conn, CR)  # what every proxy start does
    rows = _configuration(conn)
    paths = rows[crunchyroll_defaults.DOMAIN_PATTERN]["paths"]
    assert r"^/new-in-this-release" in paths and r"^/news" not in paths
    assert r"new-support\.example" in rows
    # The same through a stash: off, then on.
    _off(conn)
    _on(conn)
    assert _configuration(conn) == rows


# ---- one person's switch ----

def test_a_persons_switch_changes_only_that_person(conn):
    kid, other = _user(conn, "kid"), _user(conn, "other")
    _on(conn)
    before = _what_the_rest_of_the_system_sees(conn)
    with db.transaction(conn):
        switch.set_person(conn, CR, kid, True)
        switch.set_person(conn, CR, kid, True)  # twice is once
    assert registry.people_switched_on(conn, CR) == [kid]
    assert registry.enabled_for_user(conn, CR, other) is False
    # It decides who is managed, not what is decrypted or denied in DNS.
    assert _what_the_rest_of_the_system_sees(conn) == before
    with db.transaction(conn):
        switch.set_person(conn, CR, kid, False)
    assert registry.people_switched_on(conn, CR) == []


def test_deleting_a_person_removes_their_switch(conn):
    kid = _user(conn)
    _on(conn)
    with db.transaction(conn):
        switch.set_person(conn, CR, kid, True)
    conn.execute("DELETE FROM users WHERE id = ?", (kid,))
    assert conn.execute("SELECT COUNT(*) AS c FROM integration_people").fetchone()["c"] == 0


# ---- the first value of the switch on an upgrade ----

def _as_before_the_switch_existed(conn):
    conn.execute("DELETE FROM settings WHERE key = 'crunchyroll_enabled'")
    conn.execute("DELETE FROM integration_people")


def test_upgrade_with_approved_shows_switches_it_on_for_everyone(conn):
    watcher, other = _user(conn, "watcher"), _user(conn, "other")
    _on(conn)  # the rows the old seeding left
    _show(conn, watcher, "G1")
    _show(conn, watcher, "G2")
    _as_before_the_switch_existed(conn)
    before = _configuration(conn)

    db.init_db(conn)

    assert registry.enabled(conn, CR) is True
    # Everyone, not only the people with a show: before the switch existed
    # a person with nothing approved could watch nothing, and still can't.
    assert registry.people_switched_on(conn, CR) == sorted([watcher, other])
    assert _configuration(conn) == before


def test_upgrade_with_only_the_seeded_domain_row_switches_it_on_too(conn):
    kid = _user(conn)
    _on(conn)
    _as_before_the_switch_existed(conn)
    db.init_db(conn)
    assert registry.enabled(conn, CR) is True
    assert registry.people_switched_on(conn, CR) == [kid]


def test_the_first_value_is_decided_once(conn):
    kid = _user(conn)
    _show(conn, kid)  # approvals alone, on an install that has decided "off"
    db.init_db(conn)
    assert registry.enabled(conn, CR) is False
    _on(conn)
    _off(conn)
    db.init_db(conn)  # every container start
    assert registry.enabled(conn, CR) is False
    assert switch.has_stash(conn, CR)


# ---- after a backup is restored (no format carries the switches yet) ----

def test_restored_rows_switch_it_on_and_keep_the_people_who_were_on(conn):
    was_on, has_show = _user(conn, "was_on"), _user(conn, "has_show")
    _show(conn, has_show)
    # The state right after a restore put the backup's rows in: the switch
    # still says off, the rows are live.
    _on(conn)
    db.set_setting(conn, "crunchyroll_enabled", "0")
    with db.transaction(conn):
        switch.adopt_restored_rows(conn, CR, [was_on])
    assert registry.enabled(conn, CR) is True
    # Someone was switched on here, so the choices made here stand.
    assert registry.people_switched_on(conn, CR) == [was_on]
    assert len(switch.owned_domain_ids(conn, CR)) == DEFAULT_ROWS


def test_restored_rows_on_a_clean_install_switch_it_on_for_everyone(conn):
    first, second = _user(conn, "first"), _user(conn, "second")
    _on(conn)
    db.set_setting(conn, "crunchyroll_enabled", "0")
    with db.transaction(conn):
        switch.adopt_restored_rows(conn, CR, [])
    assert registry.people_switched_on(conn, CR) == sorted([first, second])


def test_a_restore_without_its_rows_switches_it_off_and_keeps_this_installs_stash(conn):
    kid = _user(conn)
    _on(conn)
    conn.execute("UPDATE domains SET note = 'kept' WHERE id = ?", (_cr_id(conn),))
    _off(conn)
    db.set_setting(conn, "crunchyroll_enabled", "1")  # as if it were on when the restore ran
    with db.transaction(conn):
        switch.adopt_restored_rows(conn, CR, [kid])
    assert registry.enabled(conn, CR) is False
    assert _configuration(conn) == {}
    _on(conn)
    assert _configuration(conn)[crunchyroll_defaults.DOMAIN_PATTERN]["note"] == "kept"
