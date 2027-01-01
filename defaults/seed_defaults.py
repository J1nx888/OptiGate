#!/usr/bin/env python3
"""Seed the database with sane defaults on first run. Idempotent: every
insert uses INSERT OR IGNORE / set_setting_if_absent, so re-running this
against an already-configured database changes nothing. Anything the admin
has since edited or removed via the dashboard stays as they left it:
deleted starter categories via deleted_category_names, and deleted AI-site
domains via _seed_new_items() (internal #63). An integration's rows are not
seeded here: common/integration_switch.py creates them when it is switched
on (internal #172).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import category_catalog_sync
import db
import integration_switch
from ai_sites_seed import AI_SITE_DOMAINS
from filter_lists import CustomRulesList

# Starter categories. URLs are from The Block List Project
# (https://github.com/blocklistproject/Lists, MIT, actively maintained)
# for all but "AI" (v2fly/domain-list-community -- see that category's
# own comment below for why it, and only it, was rebased). Counts shift
# as the upstream lists update; the split below is what drives the
# is_global/scoped behavior the dashboard's category routes enforce
# (matching.MAX_SCOPED_CATEGORY_DOMAINS = 5000):
#   - Porn, Gambling, Drugs, Fraud, Facebook are all already well over
#     the threshold -- Everyone-only, regardless of what an admin later
#     tries to scope them to.
#   - TikTok, Twitter/X, WhatsApp are small enough to scope to a
#     specific kid/device if wanted.
# None are seeded `is_global` by default -- an admin has to actually decide
# to turn a category on (and for whom) from the Categories page; seeding
# the row alone blocks nothing. None have any `category_domains` rows yet
# either -- that only happens once something calls
# `common/category_fetch.py`'s `fetch_and_sync_category()` (the
# controller's own daily background loop, or the dashboard's "Sync now"
# button).
#
# No public blocklist exists for "Weapons" -- seeded with
# subscription_url=None, manual-curation-only, ready for an admin to add
# domains directly from the category's Manage page.
_BLOCKLISTPROJECT_ADGUARD = "https://blocklistproject.github.io/Lists/adguard/{}-ags.txt"

# Checked every category below against v2fly/domain-list-community's own
# catalog before rebasing anything onto it -- only "AI" turned out to be
# a clean swap:
#   - AI: v2fly's "AI Services" (category-ai-!cn) resolves to real
#     domains, a strict upgrade over the previous subscription_url=None
#     (manual-curation-only, see AI_SITE_DOMAINS below, which stays
#     seeded alongside this; a 'manual' row and a 'subscription' row
#     coexist fine).
#   - Adult: v2fly's "Porn" list covers far fewer domains than
#     BlockListProject's current one -- not worth the coverage drop for
#     the single most safety-critical category here. Left on
#     BlockListProject, unchanged.
#   - Gambling/Drugs/Fraud & Scams/Weapons: v2fly has no equivalent
#     category for any of these at all. Kept on their current
#     BlockListProject sources (or, for Weapons, no source at all)
#     rather than drop real protection with nothing to replace it.
#   - Facebook/TikTok/Twitter/X/WhatsApp: v2fly only offers one combined
#     "Social Media" category, not per-service ones -- collapsing these
#     four into it would lose the ability to toggle one platform
#     without touching the others. Kept separate, unchanged. (v2fly's
#     combined Social Media category is still available to any admin
#     who wants it, manually, via the Categories page's own "Add from
#     catalog" picker.)
DEFAULT_CATEGORIES = [
    ("Adult", _BLOCKLISTPROJECT_ADGUARD.format("porn")),
    ("Gambling", _BLOCKLISTPROJECT_ADGUARD.format("gambling")),
    ("Drugs", _BLOCKLISTPROJECT_ADGUARD.format("drugs")),
    ("Fraud & Scams", _BLOCKLISTPROJECT_ADGUARD.format("fraud")),
    ("Facebook", _BLOCKLISTPROJECT_ADGUARD.format("facebook")),
    ("TikTok", _BLOCKLISTPROJECT_ADGUARD.format("tiktok")),
    ("Twitter/X", _BLOCKLISTPROJECT_ADGUARD.format("twitter")),
    ("WhatsApp", _BLOCKLISTPROJECT_ADGUARD.format("whatsapp")),
    ("AI", category_catalog_sync.resolve_subscription_url("category-ai-!cn")),
    ("Weapons", None),
]

# The household's built-in ad and tracker lists
# (docs/features/filter-lists.md): the AdGuard DNS filter and the uBlock
# Origin lists, with Unbreak, their exception list: the lists the household
# had before the move from AdGuard. Fetched at run time by
# controller/filter_lists_sync.py, never stored in this repository.
_UASSETS = "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters"
DEFAULT_FILTER_LISTS = (
    ("AdGuard DNS filter", "https://adguardteam.github.io/HostlistsRegistry/assets/filter_1.txt"),
    ("uBO - filters", f"{_UASSETS}/filters.txt"),
    ("uBO - Badware", f"{_UASSETS}/badware.txt"),
    ("uBO - Privacy", f"{_UASSETS}/privacy.txt"),
    ("uBO - Resource abuse", f"{_UASSETS}/resource-abuse.txt"),
    ("uBO - Unbreak (exceptions)", f"{_UASSETS}/unbreak.txt"),
)


def seed(conn) -> None:
    # Taken before anything below inserts: see _seed_new_items().
    upgrading = _has_seeded_before(conn)
    # Integrations own their domain rows (internal #172): nothing of Crunchyroll's
    # is seeded here any more. This makes the tables match each switch --
    # a switched-on integration gets any default added in this release
    # (`protected` rows the dashboard keeps off the Domains page and
    # won't delete), a switched-off one has no rows at all.
    with db.transaction(conn):
        integration_switch.reconcile_all(conn)

    # This runs on every proxy container start/restart, and INSERT OR
    # IGNORE only skips a name that's CURRENTLY present -- it has no way
    # to tell "never created yet" apart from "an admin deleted this on
    # purpose" (e.g. "Weapons"), so without this check a
    # deliberately-removed starter category would silently come back on
    # the next restart. deleted_category_names is dashboard.py's own
    # record of every category name an admin has explicitly deleted
    # (db.add_deleted_category_name(), written from delete_category()/
    # bulk_delete_categories()) -- checked here so seeding respects it.
    deleted_names = set(db.get_deleted_category_names(conn))
    for name, subscription_url in DEFAULT_CATEGORIES:
        if name in deleted_names:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO categories (name, subscription_url, is_global, created_at) "
            "VALUES (?, ?, 0, ?)",
            (name, subscription_url, db.now_iso()),
        )

    # AI category starter domains: a one-time manual snapshot (see
    # ai_sites_seed.py's own docstring for provenance/exclusions), tagged
    # source='manual' -- the same tag an admin's own hand-added domain gets,
    # and therefore never touched or duplicated by a re-seed. They sit
    # alongside the category's v2fly subscription (DEFAULT_CATEGORIES
    # above), which common/category_fetch.py syncs. The INSERT OR IGNORE
    # above leaves an existing row alone, so an install whose AI category
    # predates that subscription has no subscription_url: these starter
    # domains are all it has until an admin adds the address.
    ai_row = conn.execute("SELECT id FROM categories WHERE name = 'AI'").fetchone()
    if ai_row:
        now = db.now_iso()
        with db.transaction(conn):
            new_domains = _seed_new_items(conn, "seeded_ai_site_domains", AI_SITE_DOMAINS, upgrading)
            if new_domains:
                added = conn.executemany(
                    "INSERT OR IGNORE INTO category_domains (category_id, pattern, source, created_at) "
                    "VALUES (?, ?, 'manual', ?)",
                    [(ai_row["id"], re.escape(domain), now) for domain in new_domains],
                ).rowcount
                if added:
                    # The DNS plugin's copy of this list is re-exported (controller/dns_sets.py).
                    db.bump_category_domains_version(conn, ai_row["id"])

    # Built-in filter lists can be turned off but never deleted, so INSERT OR
    # IGNORE never brings back a list an admin removed. All six in one
    # transaction.
    with db.transaction(conn):
        for name, url in DEFAULT_FILTER_LISTS:
            conn.execute(
                "INSERT OR IGNORE INTO filter_lists (name, url, builtin, created_at) VALUES (?, ?, 1, ?)",
                (name, url, db.now_iso()),
            )
        # The household's own rules (Settings -> Filtering -> Custom rules), a
        # built-in list without an address: empty until the admin writes in it.
        CustomRulesList(conn).ensure(db.now_iso())


def _seed_new_items(conn, setting_key: str, items, upgrading: bool) -> list[str]:
    """The items of a seed list this install hasn't seeded before, and
    records the whole list as seeded. This runs on every proxy start, and
    INSERT OR IGNORE alone re-added any AI-site domain or Crunchyroll path
    rule the admin had deleted (internal #63). Items added to the list in a later
    release are still seeded once. An install with no record yet (first run
    after upgrading) already had every current item seeded by earlier
    versions, so nothing is re-added then either."""
    items = list(items)
    recorded = db.get_setting(conn, setting_key)
    if recorded is None:
        seeded = set(items) if upgrading else set()
    else:
        seeded = set(json.loads(recorded))
    new = [item for item in items if item not in seeded]
    db.set_setting(conn, setting_key, json.dumps(sorted(seeded | set(items))))
    return new


def _has_seeded_before(conn) -> bool:
    """Whether seed() has run against this database before (it always
    creates the AI category). Checked at the start of seed(), before this
    run creates it."""
    return conn.execute("SELECT 1 FROM categories WHERE name = 'AI'").fetchone() is not None


def main() -> int:
    conn = db.get_conn()
    db.init_db(conn)
    seed(conn)
    conn.commit()
    conn.close()
    print("Seed complete (idempotent -- existing data untouched).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
