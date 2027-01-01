"""common/integration_switch.py: switching an integration on and off, the
stash, and the first value of Crunchyroll's switch on an upgrade (internal #172,
the internal design notes)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

import authz_helper
import crunchyroll_defaults
import db
import dns_rules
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


def _json(rules) -> list[dict]:
    return [rule.to_json() for rule in rules]


def _player_rules(conn) -> list[dict]:
    devices = dns_rules.EligibleDevices.load(conn)
    return _json(dns_rules.EmbeddedPlayerRules(conn, devices, datetime.now(timezone.utc)).rules())


def _what_the_rest_of_the_system_sees(conn) -> dict:
    """The domain tables, the DNS rules built from them, and sni-router's
    list: what "off" must leave identical to "never installed"."""
    devices = dns_rules.EligibleDevices.load(conn)
    return {
        "configuration": _configuration(conn),
        "bump_deny_rules": _json(dns_rules.DomainDenyRules(conn, devices, "bump").rules()),
        "splice_deny_rules": _json(dns_rules.DomainDenyRules(conn, devices, "splice").rules()),
        "ech_strip_rules": _json(dns_rules.EchStripRules(devices).rules()),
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


def _off_equals_never_for_an_embedded_player(conn, key):
    kid = _user(conn)
    never = {**_what_the_rest_of_the_system_sees(conn),
             "player_rules": _player_rules(conn)}

    _on(conn, key)
    with db.transaction(conn):
        switch.set_person(conn, key, kid, True)
    on = _what_the_rest_of_the_system_sees(conn)
    assert registry.get(key).decrypted.domain_pattern in on["configuration"]

    # Off for the household, or on for nobody: as if never installed, and
    # nothing kept aside (an embedded player has no stash).
    with db.transaction(conn):
        switch.set_person(conn, key, kid, False)
    assert {**_what_the_rest_of_the_system_sees(conn),
            "player_rules": _player_rules(conn)} == never
    with db.transaction(conn):
        switch.set_person(conn, key, kid, True)
    _off(conn, key)
    assert {**_what_the_rest_of_the_system_sees(conn),
            "player_rules": _player_rules(conn)} == never
    # Who is switched on is kept for next time.
    assert conn.execute("SELECT user_id FROM integration_people WHERE integration = ?", (key,)).fetchone()[0] == kid


def test_an_embedded_player_switched_off_is_identical_to_never_installed(conn, monkeypatch):
    """The standing test for an integration watched through an embedded
    player whose people are integration_people rows (internal #152), shown on a
    made-up one so it runs without any integration folder."""
    from test_integration_registry import _with_example_player
    _with_example_player(monkeypatch)
    assert switch.switches_people("exampletv") and not switch.manages_rows("exampletv")
    _off_equals_never_for_an_embedded_player(conn, "exampletv")


def test_a_site_of_its_own_switched_off_is_identical_to_never_installed(conn, monkeypatch):
    """The same standing test for an integration used on its own site,
    whose host is decrypted while it is on for someone (internal #140, A2)."""
    from test_integration_registry import _with_example_site
    _with_example_site(monkeypatch)
    assert switch.switches_people("examplechat") and not switch.manages_rows("examplechat")
    _off_equals_never_for_an_embedded_player(conn, "examplechat")


def test_a_site_row_exists_exactly_while_the_integration_is_on_and_someone_is_switched_on(conn, monkeypatch):
    from test_integration_registry import _with_example_site

    example = _with_example_site(monkeypatch)
    rows = lambda: conn.execute(  # noqa: E731
        "SELECT pattern, mode, kind, is_global, protected, note FROM domains WHERE pattern = ?",
        (example.site.domain_pattern,)).fetchall()

    switch.set_enabled(conn, "examplechat", True)
    assert rows() == [], "on, but nobody is switched on"
    kid = _user(conn)
    switch.set_person(conn, "examplechat", kid, True)
    assert [tuple(r) for r in rows()] == [(r"chat\.example\.com", "bump", "generic", 1, 1, "ExampleChat's site")]
    switch.set_person(conn, "examplechat", kid, False)
    assert rows() == [], "nobody left"
    switch.set_person(conn, "examplechat", kid, True)
    switch.set_enabled(conn, "examplechat", False)
    assert rows() == [], "household switch off"


@pytest.mark.parametrize("key", [e.key for e in registry.all_integrations() if switch.switches_people(e.key)])
def test_every_embedded_player_switched_off_is_identical_to_never_installed(conn, key):
    """...and on each one the registry has (an integration folder's)."""
    _off_equals_never_for_an_embedded_player(conn, key)


def test_youtube_is_switched_on_its_own_page_not_here():
    assert not switch.switches_people(registry.YOUTUBE)
    assert switch.manages_rows(CR)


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


def test_a_row_the_admin_added_while_it_was_off_stays_theirs(conn):
    _on(conn)
    _off(conn)
    conn.execute(
        "INSERT INTO domains (pattern, mode, is_global, note, created_at) VALUES (?, 'bump', 0, 'mine', ?)",
        (r"vimeo\.com", db.now_iso()),
    )
    assert switch.owned_domain_ids(conn, CR) == []
    _on(conn)
    row = conn.execute("SELECT mode, note, protected FROM domains WHERE pattern = ?", (r"vimeo\.com",)).fetchone()
    # The live row wins over the stashed one, and stays the parent's (internal #823).
    assert (row["mode"], row["note"], row["protected"]) == ("bump", "mine", 0)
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


def _given_the_retired_rules(conn) -> int:
    """An install from before internal #463: the broad rules are live and recorded."""
    cr = _cr_id(conn)
    conn.executemany("INSERT OR IGNORE INTO domain_paths (domain_id, pattern) VALUES (?, ?)",
                     [(cr, pattern) for pattern in crunchyroll_defaults.RETIRED_PATHS])
    recorded = set(json.loads(db.get_setting(conn, crunchyroll_defaults.SEEDED_PATHS_SETTING)))
    recorded -= {crunchyroll_defaults.STATIC_FILE_PATH, r"^/v1/"}
    db.set_setting(conn, crunchyroll_defaults.SEEDED_PATHS_SETTING,
                   json.dumps(sorted(recorded | set(crunchyroll_defaults.RETIRED_PATHS))))
    return cr


@pytest.mark.parametrize("through_stash", [False, True], ids=["live", "stashed"])
def test_a_retired_rule_is_replaced_once_and_one_the_admin_adds_back_stays(conn, through_stash):
    """internal #463: `/v1/` anywhere and any path ending in an extension were
    blanket allows; they give way to anchored rules, live or stashed."""
    _on(conn)
    _given_the_retired_rules(conn)
    if through_stash:
        _off(conn)
        _on(conn)
    else:
        with db.transaction(conn):
            switch.reconcile(conn, CR)  # what every proxy start does

    paths = _configuration(conn)[crunchyroll_defaults.DOMAIN_PATTERN]["paths"]
    assert not set(crunchyroll_defaults.RETIRED_PATHS) & set(paths)
    assert {crunchyroll_defaults.STATIC_FILE_PATH, r"^/v1/"} <= set(paths)

    conn.execute("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)", (_cr_id(conn), r"/v1/"))
    with db.transaction(conn):
        switch.reconcile(conn, CR)
    assert r"/v1/" in _configuration(conn)[crunchyroll_defaults.DOMAIN_PATTERN]["paths"]


@pytest.mark.parametrize("path, allowed", [
    ("/build/app.js", True),
    ("/content/v2/cms/episodes/GX1?locale=a.json", False),
    ("/content/v2/cms/objects.json", False),
    ("/v1/track", True),
    ("/content/v2/cms/episodes/GX1/v1/", False),
], ids=["static_file", "extension_in_query", "content_api_json", "leading_v1", "v1_inside"])
def test_the_narrowed_rules_allow_only_what_they_say(path, allowed):
    import re

    rules = [re.compile(rule, re.IGNORECASE) for rule in crunchyroll_defaults.CRUNCHYROLL_PATHS]
    assert any(rule.search(path) for rule in rules) is allowed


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

    conn.execute("PRAGMA user_version = 0")  # an older database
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
    conn.execute("PRAGMA user_version = 0")  # an older database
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


# ---- an embedded player's domain row ----

def test_a_player_row_exists_exactly_while_the_integration_is_on_and_someone_is_switched_on(conn, monkeypatch):
    from test_integration_registry import _with_example_player

    example = _with_example_player(monkeypatch)
    rows = lambda: conn.execute(  # noqa: E731
        "SELECT pattern, mode, kind, is_global, protected, note FROM domains WHERE pattern = ?",
        (example.embed.domain_pattern,)).fetchall()

    assert switch.sync_embed_domain(conn, "exampletv") is False and rows() == []
    db.set_setting(conn, "exampletv_enabled", "1")
    assert switch.sync_embed_domain(conn, "exampletv") is False, "on, but nobody is switched on"
    conn.execute("INSERT INTO integration_people (integration, user_id) VALUES ('exampletv', ?)", (_user(conn),))
    assert switch.sync_embed_domain(conn, "exampletv") is True
    assert [tuple(r) for r in rows()] == [(r"player\.example\.com", "bump", "generic", 1, 1, "ExampleTV's player")]

    conn.execute("UPDATE domains SET mode = 'splice', is_global = 0 WHERE pattern = ?", (example.embed.domain_pattern,))
    assert switch.sync_embed_domain(conn, "exampletv") is True
    assert tuple(rows()[0])[1:5] == ("bump", "generic", 1, 1), "repaired"

    db.set_setting(conn, "exampletv_enabled", "0")
    assert switch.sync_embed_domain(conn, "exampletv") is False and rows() == []
    assert conn.execute("SELECT COUNT(*) FROM domains WHERE pattern = ?",
                        (registry.get(registry.YOUTUBE).embed.domain_pattern,)).fetchone()[0] == 0, "YouTube's untouched"


def test_an_integration_without_a_player_has_no_player_row(conn):
    with pytest.raises(ValueError):
        switch.sync_embed_domain(conn, CR)
