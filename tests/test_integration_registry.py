"""common/integration_registry.py: the list of integrations and their
on/off state (internal #172, the internal design notes)."""
from __future__ import annotations

import pytest

import db
import integration_folders
import integration_registry as registry
import yt_policy

# Tile content types (the internal design notes, "Service tiles").
CONTENT_TYPES = ("video", "streaming", "live", "chat", "games", "learning", "books")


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
    # Then each integration folder's, by name (internal #152).
    assert keys == [registry.YOUTUBE, registry.CRUNCHYROLL, *integration_folders.FOLDERS.names()]
    for entry in registry.all_integrations():
        assert entry.content_type in CONTENT_TYPES
        assert entry.tile_kind in (registry.TILE_WATCH_PAGE, registry.TILE_SITE)
        assert (entry.site_url is not None) == (entry.tile_kind == registry.TILE_SITE)
        assert entry.enabled_setting.endswith("_enabled")


def test_every_admin_link_opens_the_service_over_https_with_the_id():
    """The admin's "open it on the service" links (internal #228): at least one
    per approved kind, so every approved thing can be opened; an entry may
    link more (an integration folder's own items in the Report)."""
    links = registry.admin_links()
    assert set(links) == {entry.key for entry in registry.all_integrations()}
    for entry in registry.all_integrations():
        assert set(links[entry.key]) >= set(entry.approved_kinds)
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


# ---- the network facts of an embedded player ----

def _with_example_player(monkeypatch):
    """A second integration watched through an embedded player, so the
    shared code is shown to need no change for it."""
    from dataclasses import replace

    example = replace(
        registry.get(registry.YOUTUBE), key="exampletv", name="ExampleTV", enabled_setting="exampletv_enabled",
        person_sql="SELECT 1 FROM integration_people WHERE integration = 'exampletv' AND user_id = ?",
        people_sql="SELECT user_id AS id FROM integration_people WHERE integration = 'exampletv'",
        embed=registry.Embed(host="player.example.com", domain_pattern=r"player\.example\.com",
                             domain_note="ExampleTV's player", site_hosts=("example.com", "www.example.com"),
                             blocking_hosts=("www.example.com", "player.example.com")),
    )
    # The built-in entries only: what it shows mustn't depend on the
    # repository's integration folders (internal #152).
    monkeypatch.setattr(registry, "_REGISTRY", (*registry._BUILT_IN, example))
    monkeypatch.setattr(registry, "_BY_KEY", {entry.key: entry for entry in registry._REGISTRY})
    return example


def _with_example_site(monkeypatch):
    """An integration used on its own site, whose host is decrypted and
    decided by its own check: the shared code needs no change for it."""
    from dataclasses import replace

    example = replace(
        registry.get(registry.CRUNCHYROLL), key="examplechat", name="ExampleChat",
        enabled_setting="examplechat_enabled",
        person_sql="SELECT 1 FROM integration_people WHERE integration = 'examplechat' AND user_id = ?",
        people_sql="SELECT user_id AS id FROM integration_people WHERE integration = 'examplechat'",
        site_url="https://chat.example.com/", admin_path="integrations/examplechat",
        item_links=(), admin_links=(), approved_kinds=(),
        site=registry.Site(host="chat.example.com", domain_pattern=r"chat\.example\.com",
                           domain_note="ExampleChat's site",
                           denied_hosts=("chat.example.net", "chat.example.org")),
    )
    monkeypatch.setattr(registry, "_REGISTRY", (*registry._BUILT_IN, example))
    monkeypatch.setattr(registry, "_BY_KEY", {entry.key: entry for entry in registry._REGISTRY})
    return example


def test_a_site_is_a_decrypted_host_but_not_an_embedded_player(monkeypatch):
    example = _with_example_site(monkeypatch)
    assert example.decrypted is example.site
    assert [entry.key for entry in registry.embedded()] == [registry.YOUTUBE], "no Watch-page player"
    assert [entry.key for entry in registry.decrypting()] == [registry.YOUTUBE, "examplechat"]
    assert registry.by_decrypted_host("Chat.Example.com.").key == "examplechat"
    assert registry.by_decrypted_host("www.youtube-nocookie.com").key == registry.YOUTUBE
    assert registry.by_decrypted_host("evil-chat.example.com") is None
    assert registry.by_embed_host("chat.example.com") is None
    assert registry.decrypted_patterns() == {r"www\.youtube-nocookie\.com", r"chat\.example\.com"}


def test_an_integration_cannot_have_both_a_player_and_a_site():
    from dataclasses import replace

    with pytest.raises(ValueError, match="not both"):
        replace(registry.get(registry.YOUTUBE),
                site=registry.Site(host="x.example.com", domain_pattern=r"x\.example\.com", domain_note="x"))


@pytest.mark.parametrize("name", ["x.example.com", "a.x.example.com"])
def test_a_site_cannot_deny_its_own_host(name):
    with pytest.raises(ValueError, match="can't be a denied host"):
        registry.Site(host="x.example.com", domain_pattern=r"x\.example\.com", domain_note="x",
                      denied_hosts=(name,))


def test_a_site_denies_no_other_host_unless_it_says_so():
    site = registry.Site(host="x.example.com", domain_pattern=r"x\.example\.com", domain_note="x")
    assert site.denied_hosts == ()


def test_an_integration_with_neither_decrypts_nothing():
    assert registry.get(registry.CRUNCHYROLL).decrypted is None
    assert registry.CRUNCHYROLL not in {entry.key for entry in registry.decrypting()}


def test_youtubes_network_facts_are_the_ones_yt_policy_uses():
    embed = registry.get(registry.YOUTUBE).embed
    assert (embed.host, embed.domain_pattern, embed.site_hosts, embed.needs_bump) == (
        yt_policy.EMBED_HOST, yt_policy.EMBED_DOMAIN_PATTERN,
        ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtube.googleapis.com",
         "www.youtubeeducation.com"), True)
    assert registry.get(registry.CRUNCHYROLL).embed is None


def test_a_player_host_names_its_integration_whatever_its_case_or_trailing_dot(monkeypatch):
    _with_example_player(monkeypatch)
    assert [entry.key for entry in registry.embedded()] == [registry.YOUTUBE, "exampletv"]
    assert registry.by_embed_host("WWW.YouTube-NoCookie.com.").key == registry.YOUTUBE
    assert registry.by_embed_host("player.example.com").key == "exampletv"
    assert registry.by_embed_host("www.youtube.com") is None
    assert registry.by_embed_host("evil-player.example.com") is None
