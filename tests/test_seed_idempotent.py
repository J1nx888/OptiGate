"""defaults/seed_defaults.py: idempotent first-run seeding."""
from __future__ import annotations

import re

import pytest

import crunchyroll_defaults
import db
import integration_switch
import seed_defaults
from ai_sites_seed import AI_SITE_DOMAINS


@pytest.fixture(autouse=True)
def _crunchyroll_switched_on(conn):
    """These tests describe an install that uses Crunchyroll: its rows
    exist only while it is switched on (internal #172), and seed() then keeps
    them up to date. The last test covers an install with it off."""
    db.set_setting(conn, "crunchyroll_enabled", "1")


def _counts(conn):
    return {
        "domains": conn.execute("SELECT COUNT(*) c FROM domains").fetchone()["c"],
        "domain_paths": conn.execute("SELECT COUNT(*) c FROM domain_paths").fetchone()["c"],
        "categories": conn.execute("SELECT COUNT(*) c FROM categories").fetchone()["c"],
        "category_domains": conn.execute("SELECT COUNT(*) c FROM category_domains").fetchone()["c"],
    }


def test_seed_is_idempotent_on_row_counts(conn):
    seed_defaults.seed(conn)
    conn.commit()
    first = _counts(conn)

    seed_defaults.seed(conn)
    conn.commit()
    second = _counts(conn)

    assert first == second
    assert first["domains"] > 0
    assert first["domain_paths"] == len(crunchyroll_defaults.CRUNCHYROLL_PATHS)
    assert first["categories"] == len(seed_defaults.DEFAULT_CATEGORIES)
    assert first["category_domains"] == len(AI_SITE_DOMAINS)


def test_seed_does_not_resurrect_an_explicitly_deleted_default_category(conn):
    """seed() runs on every proxy container start/restart, and its own
    INSERT OR IGNORE can't tell "never created yet" apart from "an admin
    deleted this on purpose" -- a deleted starter category must not come
    back on the next restart. db.add_deleted_category_name() is
    dashboard.py's own record of an explicit delete; seed() must skip
    re-inserting any name recorded there."""
    seed_defaults.seed(conn)
    conn.commit()
    before = conn.execute("SELECT COUNT(*) c FROM categories").fetchone()["c"]
    assert before == len(seed_defaults.DEFAULT_CATEGORIES)

    weapons_id = conn.execute("SELECT id FROM categories WHERE name = 'Weapons'").fetchone()["id"]
    conn.execute("DELETE FROM categories WHERE id = ?", (weapons_id,))
    db.add_deleted_category_name(conn, "Weapons")
    conn.commit()

    seed_defaults.seed(conn)
    conn.commit()

    after = conn.execute("SELECT COUNT(*) c FROM categories").fetchone()["c"]
    assert after == before - 1, "a deliberately-deleted starter category must not be re-seeded"
    assert conn.execute("SELECT id FROM categories WHERE name = 'Weapons'").fetchone() is None


def test_default_categories_seeded_not_global(conn):
    """Seeding a category row alone blocks nothing -- is_global defaults to
    0 for every starter category, AI included, regardless of whether it has
    domains yet."""
    seed_defaults.seed(conn)
    conn.commit()
    rows = conn.execute("SELECT name, subscription_url, is_global FROM categories ORDER BY name").fetchall()
    assert len(rows) == len(seed_defaults.DEFAULT_CATEGORIES)
    assert all(r["is_global"] == 0 for r in rows)


def test_subscription_categories_have_no_domains_until_first_sync(conn):
    """Every subscription-based starter category gets no category_domains
    rows until something actually calls common/category_fetch.py's
    fetch_and_sync_category() (the controller's own daily loop, or the
    dashboard's "Sync now" button). AI is excluded from this check
    because it's the one category that carries BOTH a real
    subscription_url AND a manual domain snapshot seeded with its
    domains already in place -- see
    test_ai_category_seeded_with_manual_and_subscription_source below
    for that hybrid case specifically."""
    seed_defaults.seed(conn)
    conn.commit()
    subscribed_ids = [
        r["id"] for r in conn.execute(
            "SELECT id FROM categories WHERE subscription_url IS NOT NULL AND name != 'AI'"
        )
    ]
    assert subscribed_ids, "expected at least one non-AI subscription category to actually check"
    for category_id in subscribed_ids:
        count = conn.execute(
            "SELECT COUNT(*) c FROM category_domains WHERE category_id = ?", (category_id,)
        ).fetchone()["c"]
        assert count == 0


def test_ai_category_seeded_with_manual_and_subscription_source(conn):
    """AI carries a real subscription_url (v2fly's AI Services,
    category-ai-!cn) ON TOP OF (not instead of) the pre-existing
    one-time manual snapshot (defaults/ai_sites_seed.py) -- a 'manual'
    row and a 'subscription' row-to-be must coexist fine on the same
    category, same as any other category with both."""
    import category_catalog_sync

    seed_defaults.seed(conn)
    conn.commit()
    ai_row = conn.execute("SELECT id, subscription_url FROM categories WHERE name = 'AI'").fetchone()
    assert ai_row["subscription_url"] == category_catalog_sync.resolve_subscription_url("category-ai-!cn")

    rows = conn.execute(
        "SELECT pattern, source FROM category_domains WHERE category_id = ?", (ai_row["id"],)
    ).fetchall()
    assert len(rows) == len(AI_SITE_DOMAINS)
    assert all(r["source"] == "manual" for r in rows)

    patterns = {r["pattern"] for r in rows}
    for domain in ("chatgpt.com", "claude.ai", "anthropic.com", "character.ai", "midjourney.co"):
        assert re.escape(domain) in patterns


def test_adult_category_deliberately_stays_on_blocklistproject(conn):
    """v2fly's own Porn category resolves to far fewer domains than
    BlockListProject's current Adult list -- a real coverage regression
    for the single most safety-critical category here, so this one must
    stay on BlockListProject. Guards against someone "finishing the
    rebase" later without re-checking that tradeoff."""
    seed_defaults.seed(conn)
    conn.commit()
    row = conn.execute("SELECT subscription_url FROM categories WHERE name = 'Adult'").fetchone()
    assert "blocklistproject" in row["subscription_url"]
    assert "v2fly" not in row["subscription_url"]


def test_gambling_drugs_fraud_and_weapons_are_not_rebased(conn):
    """v2fly has no equivalent category for any of these four -- rebasing
    would drop real protection with nothing to replace it. Weapons keeps
    subscription_url=None (no public list exists for it from either
    source)."""
    seed_defaults.seed(conn)
    conn.commit()
    for name in ("Gambling", "Drugs", "Fraud & Scams"):
        row = conn.execute("SELECT subscription_url FROM categories WHERE name = ?", (name,)).fetchone()
        assert "blocklistproject" in row["subscription_url"]
    weapons = conn.execute("SELECT subscription_url FROM categories WHERE name = 'Weapons'").fetchone()
    assert weapons["subscription_url"] is None


def test_facebook_tiktok_twitter_whatsapp_stay_separate_not_collapsed(conn):
    """v2fly only offers one combined 'Social Media' category --
    collapsing these four into it would lose per-platform toggling. Each
    must still exist as its own category on its original BlockListProject
    source."""
    seed_defaults.seed(conn)
    conn.commit()
    for name in ("Facebook", "TikTok", "Twitter/X", "WhatsApp"):
        row = conn.execute("SELECT subscription_url FROM categories WHERE name = ?", (name,)).fetchone()
        assert row is not None, f"{name} must still exist as its own category"
        assert "blocklistproject" in row["subscription_url"]


def test_seed_never_overwrites_an_already_existing_categorys_subscription_url(conn):
    """Idempotent contract this whole file's own docstring claims -- an
    admin who already picked a different source for a category (or a
    future version of DEFAULT_CATEGORIES that changes a URL again) must
    never have that silently overwritten by re-seeding."""
    conn.execute(
        "INSERT INTO categories (name, subscription_url, is_global, created_at) VALUES (?, ?, 0, ?)",
        ("AI", "https://example.invalid/admin-picked-this-instead.txt", db.now_iso()),
    )
    conn.commit()

    seed_defaults.seed(conn)
    conn.commit()

    row = conn.execute("SELECT subscription_url FROM categories WHERE name = 'AI'").fetchone()
    assert row["subscription_url"] == "https://example.invalid/admin-picked-this-instead.txt"


def test_ai_category_reseed_preserves_admin_added_domain(conn):
    """Re-running seed() must not disturb a domain an admin added to the AI
    category by hand -- same INSERT OR IGNORE idempotency as everything else
    in this module, keyed on (category_id, pattern). (Note, same as the
    pre-existing GLOBAL_SPLICE_DOMAINS/TRUSTED_DOMAINS seeds: this does NOT
    protect against a *deleted* default reappearing on reseed -- INSERT OR
    IGNORE can't tell "never inserted" from "admin removed it" -- only
    against duplication/data loss for rows the admin adds.)"""
    seed_defaults.seed(conn)
    conn.commit()
    ai_row = conn.execute("SELECT id FROM categories WHERE name = 'AI'").fetchone()

    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) "
        "VALUES (?, ?, 'manual', ?)",
        (ai_row["id"], re.escape("some-admin-added-ai-site.example"), db.now_iso()),
    )
    conn.commit()

    seed_defaults.seed(conn)
    conn.commit()

    patterns = {
        r["pattern"]
        for r in conn.execute(
            "SELECT pattern FROM category_domains WHERE category_id = ?", (ai_row["id"],)
        )
    }
    assert re.escape("some-admin-added-ai-site.example") in patterns
    assert len(patterns) == len(AI_SITE_DOMAINS) + 1


def test_seed_twice_leaves_a_category_admin_edit_untouched(conn):
    seed_defaults.seed(conn)
    conn.commit()
    conn.execute("UPDATE categories SET is_global = 1 WHERE name = 'Adult'")
    conn.commit()

    seed_defaults.seed(conn)
    conn.commit()

    row = conn.execute("SELECT is_global FROM categories WHERE name = 'Adult'").fetchone()
    assert row["is_global"] == 1


def test_seed_twice_leaves_admin_edits_untouched(conn):
    seed_defaults.seed(conn)
    conn.commit()
    conn.execute("UPDATE domains SET mode = 'bump' WHERE pattern = ?", (r"ctfassets\.net",))
    conn.commit()

    seed_defaults.seed(conn)
    conn.commit()

    row = conn.execute("SELECT mode FROM domains WHERE pattern = ?", (r"ctfassets\.net",)).fetchone()
    assert row["mode"] == "bump"  # re-seeding must not clobber an admin's change


def test_seed_marks_global_splice_and_trusted_domains_protected(conn):
    """These are infrastructure the Crunchyroll integration depends on,
    not an admin's own pick -- delete_domain()/bulk_delete_domains()
    refuse to remove a protected=1 row, and the Domains page hides them
    entirely (they live on the Crunchyroll integration page instead)."""
    seed_defaults.seed(conn)
    conn.commit()
    for pattern, _note in crunchyroll_defaults.GLOBAL_SPLICE_DOMAINS + crunchyroll_defaults.TRUSTED_DOMAINS:
        row = conn.execute("SELECT protected FROM domains WHERE pattern = ?", (pattern,)).fetchone()
        assert row is not None
        assert row["protected"] == 1, f"{pattern!r} should be seeded protected"


def test_seed_leaves_a_parents_own_rule_for_an_infrastructure_domain_alone(conn):
    """The proxy seeds at every start: a parent's rule for a site
    Crunchyroll also uses stays theirs to edit and delete (internal #823)."""
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, protected, note, created_at) "
        "VALUES (?, 'splice', 'generic', 1, 0, 'Crunchyroll CMS assets', datetime('now'))",
        (r"ctfassets\.net",),
    )
    conn.commit()

    seed_defaults.seed(conn)
    conn.commit()

    row = conn.execute("SELECT protected FROM domains WHERE pattern = ?", (r"ctfassets\.net",)).fetchone()
    assert row["protected"] == 0


def test_seed_marks_crunchyroll_domain_protected(conn):
    seed_defaults.seed(conn)
    conn.commit()
    row = conn.execute("SELECT protected FROM domains WHERE pattern = ?", (r"crunchyroll\.com",)).fetchone()
    assert row["protected"] == 1


def test_crunchyrollcdn_is_trusted_not_splice(conn):
    """crunchyrollcdn.com must end up 'trusted', not silently dropped
    into 'splice' by being listed in both domain lists."""
    seed_defaults.seed(conn)
    conn.commit()
    row = conn.execute(
        "SELECT mode FROM domains WHERE pattern = ?", (r"crunchyrollcdn\.com",)
    ).fetchone()
    assert row is not None
    assert row["mode"] == "trusted"


def test_crunchyroll_domain_seeded_as_global_bump(conn):
    seed_defaults.seed(conn)
    conn.commit()
    row = conn.execute(
        "SELECT * FROM domains WHERE pattern = ?", (r"crunchyroll\.com",)
    ).fetchone()
    assert row is not None
    assert row["mode"] == "bump"
    assert row["kind"] == "crunchyroll"
    assert row["is_global"] == 1


def test_crunchyrollsvc_playback_host_is_not_seeded(conn):
    """Production playback is served from www.crunchyroll.com/playback
    (already covered by the crunchyroll.com domain) -- crunchyrollsvc.com
    is dev-only and must NOT be seeded as a separate domain."""
    seed_defaults.seed(conn)
    conn.commit()
    row = conn.execute(
        "SELECT * FROM domains WHERE pattern = ?", (r"crunchyrollsvc\.com",)
    ).fetchone()
    assert row is None


def test_crunchyroll_paths_attached_to_crunchyroll_domain_only(conn):
    seed_defaults.seed(conn)
    conn.commit()
    cr_row = conn.execute("SELECT id FROM domains WHERE pattern = ?", (r"crunchyroll\.com",)).fetchone()
    count = conn.execute(
        "SELECT COUNT(*) c FROM domain_paths WHERE domain_id = ?", (cr_row["id"],)
    ).fetchone()["c"]
    assert count == len(crunchyroll_defaults.CRUNCHYROLL_PATHS)


def test_crunchyroll_personalization_path_is_allowed(conn):
    """The 'Top 10'-style recommendation API must be reachable through
    the path allowlist."""
    import matching

    seed_defaults.seed(conn)
    conn.commit()
    cr_row = conn.execute("SELECT id FROM domains WHERE pattern = ?", (r"crunchyroll\.com",)).fetchone()
    path = (
        "/personalization/v2/personalization?collectionId=Curation_Collections/"
        "Dynamic/Top_10_US&vendor=thinkanalytics&locale=en-US"
    )
    assert matching.path_allowed(conn, cr_row["id"], path) is True


@pytest.mark.parametrize("path", [
    "/license/v1/license/widevine",
    "/recommendations/v1/next/web/G50UZ1VM1?preferred_text_language=en-US",
    "/playlist/v1/manifest/eyJhY2NvdW50Ijoi.eyJhc3NldCI6.0a1b/manifest.mpd?x=1",
], ids=["licence", "next-episode", "manifest"])
def test_crunchyroll_player_paths_are_allowed(conn, path):
    """The player's id-free calls. Refusing the licence (2026-12-11) or the
    moved manifest (2026-12-14) stopped every episode playing."""
    import matching

    seed_defaults.seed(conn)
    conn.commit()
    cr_row = conn.execute("SELECT id FROM domains WHERE pattern = ?", (r"crunchyroll\.com",)).fetchone()
    assert matching.path_allowed(conn, cr_row["id"], path) is True


def test_crunchyroll_playlist_rule_covers_only_the_manifest(conn):
    import matching

    seed_defaults.seed(conn)
    conn.commit()
    cr_row = conn.execute("SELECT id FROM domains WHERE pattern = ?", (r"crunchyroll\.com",)).fetchone()
    assert matching.path_allowed(conn, cr_row["id"], "/playlist/v1/other/G50UZ1VM1") is False


def test_all_seeded_domain_patterns_are_unique(conn):
    seed_defaults.seed(conn)
    conn.commit()
    patterns = [r["pattern"] for r in conn.execute("SELECT pattern FROM domains")]
    assert len(patterns) == len(set(patterns))


def test_seed_does_not_resurrect_a_deleted_ai_domain_or_crunchyroll_path(conn):
    """internal #63: seed runs on every proxy start, and INSERT OR IGNORE alone
    re-added any AI-site domain or Crunchyroll path rule the admin had
    deleted."""
    seed_defaults.seed(conn)
    ai_id = conn.execute("SELECT id FROM categories WHERE name = 'AI'").fetchone()["id"]
    deleted_domain = re.escape(AI_SITE_DOMAINS[0])
    conn.execute("DELETE FROM category_domains WHERE category_id = ? AND pattern = ?", (ai_id, deleted_domain))
    cr_id = conn.execute(r"SELECT id FROM domains WHERE pattern = 'crunchyroll\.com'").fetchone()["id"]
    deleted_path = crunchyroll_defaults.CRUNCHYROLL_PATHS[0]
    conn.execute("DELETE FROM domain_paths WHERE domain_id = ? AND pattern = ?", (cr_id, deleted_path))
    conn.commit()

    seed_defaults.seed(conn)

    assert conn.execute(
        "SELECT 1 FROM category_domains WHERE category_id = ? AND pattern = ?", (ai_id, deleted_domain)
    ).fetchone() is None
    assert conn.execute(
        "SELECT 1 FROM domain_paths WHERE domain_id = ? AND pattern = ?", (cr_id, deleted_path)
    ).fetchone() is None


def test_seed_still_adds_an_item_new_to_the_seed_list(conn, monkeypatch):
    """A seed item added in a later release still reaches an existing
    install once (internal #63 tracks what was seeded, not just "seeded once")."""
    seed_defaults.seed(conn)
    monkeypatch.setitem(integration_switch._DEFAULT_PATHS, "crunchyroll", (
        crunchyroll_defaults.DOMAIN_PATTERN, [*crunchyroll_defaults.CRUNCHYROLL_PATHS, r"^/new-endpoint/"],
        crunchyroll_defaults.SEEDED_PATHS_SETTING))

    seed_defaults.seed(conn)

    cr_id = conn.execute(r"SELECT id FROM domains WHERE pattern = 'crunchyroll\.com'").fetchone()["id"]
    assert conn.execute(
        "SELECT 1 FROM domain_paths WHERE domain_id = ? AND pattern = '^/new-endpoint/'", (cr_id,)
    ).fetchone() is not None


def test_seed_creates_no_integration_rows_while_crunchyroll_is_off(conn):
    """A fresh install: nothing of Crunchyroll's is seeded (internal #172)."""
    db.set_setting(conn, "crunchyroll_enabled", "0")
    seed_defaults.seed(conn)
    seed_defaults.seed(conn)
    assert conn.execute("SELECT COUNT(*) AS c FROM domains").fetchone()["c"] == 0
    assert conn.execute("SELECT COUNT(*) AS c FROM domain_paths").fetchone()["c"] == 0
    assert conn.execute("SELECT COUNT(*) AS c FROM categories").fetchone()["c"] > 0


def test_seeding_twice_leaves_the_six_built_in_filter_lists_and_custom_rules_turned_on(conn):
    seed_defaults.seed(conn)
    seed_defaults.seed(conn)

    rows = conn.execute("SELECT name, url, enabled, allowlist, builtin FROM filter_lists ORDER BY id").fetchall()
    assert [tuple(row) for row in rows] == [
        *((name, url, 1, 0, 1) for name, url in seed_defaults.DEFAULT_FILTER_LISTS),
        ("Custom rules", None, 1, 0, 1),
    ]


def test_the_seed_adds_the_custom_rules_list_once(conn):
    seed_defaults.seed(conn)
    conn.execute("UPDATE filter_lists SET name = 'Our rules', rules_text = '||mine.example^' "
                 "WHERE builtin = 1 AND url IS NULL")

    seed_defaults.seed(conn)

    rows = conn.execute("SELECT name, rules_text FROM filter_lists WHERE builtin = 1 AND url IS NULL").fetchall()
    assert [tuple(row) for row in rows] == [("Our rules", "||mine.example^")]


def test_a_built_in_list_the_admin_turned_off_stays_off(conn):
    seed_defaults.seed(conn)
    conn.execute("UPDATE filter_lists SET enabled = 0 WHERE name = 'uBO - filters'")

    seed_defaults.seed(conn)

    assert conn.execute("SELECT enabled FROM filter_lists WHERE name = 'uBO - filters'").fetchone()["enabled"] == 0
