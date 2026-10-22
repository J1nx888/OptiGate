"""common/integration_registry.py: the list of integrations and their
on/off state (internal #172, the internal design notes)."""
from __future__ import annotations

import pytest

import db
import integration_registry as registry
import yt_policy


def _user(conn, name="kid", stage=None):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, youtube_stage, created_at) VALUES (?, ?, 'x', ?, ?)",
        (name, name, stage, db.now_iso()),
    ).lastrowid


def _crunchyroll_on(conn, *user_ids):
    db.set_setting(conn, "crunchyroll_enabled", "1")
    for user_id in user_ids:
        conn.execute("INSERT INTO integration_people (integration, user_id) VALUES ('crunchyroll', ?)", (user_id,))


# ---- the entries ----

def test_the_registry_lists_the_built_integrations_once_each():
    keys = [entry.key for entry in registry.all_integrations()]
    assert keys == [registry.YOUTUBE, registry.CRUNCHYROLL]
    for entry in registry.all_integrations():
        assert entry.content_type in registry.CONTENT_TYPES
        assert entry.tile_kind in (registry.TILE_WATCH_PAGE, registry.TILE_SITE)
        assert (entry.site_url is not None) == (entry.tile_kind == registry.TILE_SITE)
        assert entry.enabled_setting.endswith("_enabled")


def test_every_admin_link_opens_the_service_over_https_with_the_id():
    """The admin's "open it on the service" links (internal #228): one per
    approved kind, so every approved thing can be opened."""
    links = registry.admin_links()
    assert set(links) == {entry.key for entry in registry.all_integrations()}
    for entry in registry.all_integrations():
        assert set(links[entry.key]) == set(entry.approved_kinds)
        for template in links[entry.key].values():
            assert template.startswith("https://")
            assert template.count("{id}") == 1


def test_youtube_entry_matches_what_yt_policy_stores():
    # The registry holds these as literals so yt_policy can import it.
    entry = registry.get(registry.YOUTUBE)
    assert entry.enabled_setting == yt_policy.ENABLED_SETTING
    assert f"'{yt_policy.STAGE_CURATED}'" in entry.person_sql
    assert f"'{yt_policy.STAGE_CURATED}'" in entry.people_sql


def test_an_unknown_key_is_an_error_not_off(conn):
    with pytest.raises(KeyError):
        registry.enabled(conn, "no-such-integration")


# ---- YouTube: unchanged behaviour ----

def test_youtube_is_off_until_its_setting_is_1(conn):
    assert registry.enabled(conn, registry.YOUTUBE) is False
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "0")
    assert registry.enabled(conn, registry.YOUTUBE) is False
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    assert registry.enabled(conn, registry.YOUTUBE) is True


def test_youtube_person_needs_the_household_switch_and_their_own(conn):
    on, off = _user(conn, "on", stage="curated"), _user(conn, "off")
    assert registry.enabled_for_user(conn, registry.YOUTUBE, on) is False  # household off
    assert registry.people_switched_on(conn, registry.YOUTUBE) == []
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    assert registry.enabled_for_user(conn, registry.YOUTUBE, on) is True
    assert registry.enabled_for_user(conn, registry.YOUTUBE, off) is False
    assert registry.enabled_for_user(conn, registry.YOUTUBE, None) is False
    assert registry.people_switched_on(conn, registry.YOUTUBE) == [on]


def test_a_leftover_youtube_stage_is_not_switched_on(conn):
    # "kids" and "app" were removed stages (yt_policy.normalize_stage).
    uid = _user(conn, stage="kids")
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    assert registry.enabled_for_user(conn, registry.YOUTUBE, uid) is False


# ---- Crunchyroll ----

def test_crunchyroll_is_off_until_its_setting_is_1(conn):
    assert registry.enabled(conn, registry.CRUNCHYROLL) is False  # a fresh install
    db.set_setting(conn, "crunchyroll_enabled", "1")
    assert registry.enabled(conn, registry.CRUNCHYROLL) is True


def test_crunchyroll_person_needs_the_household_switch_and_their_own(conn):
    managed, other = _user(conn, "managed"), _user(conn, "other")
    conn.execute("INSERT INTO integration_people (integration, user_id) VALUES ('crunchyroll', ?)", (managed,))
    assert registry.enabled_for_user(conn, registry.CRUNCHYROLL, managed) is False  # household off
    assert registry.people_switched_on(conn, registry.CRUNCHYROLL) == []
    db.set_setting(conn, "crunchyroll_enabled", "1")
    assert registry.enabled_for_user(conn, registry.CRUNCHYROLL, managed) is True
    assert registry.enabled_for_user(conn, registry.CRUNCHYROLL, other) is False
    assert registry.people_switched_on(conn, registry.CRUNCHYROLL) == [managed]


def test_one_integrations_people_are_not_anothers(conn):
    uid = _user(conn)
    db.set_setting(conn, "crunchyroll_enabled", "1")
    conn.execute("INSERT INTO integration_people (integration, user_id) VALUES ('something-else', ?)", (uid,))
    assert registry.enabled_for_user(conn, registry.CRUNCHYROLL, uid) is False


# ---- tiles ----

def test_tiles_are_only_the_integrations_on_for_that_person(conn):
    both, cr_only, neither = _user(conn, "both", stage="curated"), _user(conn, "cr"), _user(conn, "none")
    _crunchyroll_on(conn, both, cr_only)
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    assert registry.tiles_for_user(conn, both) == [
        {"key": "youtube", "name": "YouTube", "content_type": "video",
         "tile_kind": registry.TILE_WATCH_PAGE, "site_url": None},
        {"key": "crunchyroll", "name": "Crunchyroll", "content_type": "streaming",
         "tile_kind": registry.TILE_SITE, "site_url": "https://www.crunchyroll.com/"},
    ]
    assert [t["key"] for t in registry.tiles_for_user(conn, cr_only)] == ["crunchyroll"]
    assert registry.tiles_for_user(conn, neither) == []
    assert registry.tiles_for_user(conn, None) == []
