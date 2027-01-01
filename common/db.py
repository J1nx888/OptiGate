#!/usr/bin/env python3
"""Shared SQLite access for OptiGate: schema, connections, seeding.

Every component (sni_helper, authz_helper, dashboard) opens the same
database file on the shared volume. WAL mode + a busy timeout let multiple
processes read/write concurrently without needing a separate database
server.
"""
from __future__ import annotations

import json
import os
import re
import contextlib
import sqlite3
import time
from pathlib import Path

import integration_folders
from schema_migrations import CoreVersion, FolderVersion, Migration, MigrationRunner, TableRebuild

DB_PATH = Path(os.environ.get("OG_DB_PATH", "/config/optigate.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Bumped by triggers on every table common/policy_snapshot.py reads
-- (GENERATION_TABLES below), so a process rebuilds its policy snapshot
-- only after an edit (internal #184). `token` tells two database files apart.
CREATE TABLE IF NOT EXISTS config_generation (
    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    token        TEXT NOT NULL,
    generation   INTEGER NOT NULL
);

-- Each integration folder's migration number (internal #185,
-- common/schema_migrations.py). The core schema's is PRAGMA user_version.
CREATE TABLE IF NOT EXISTS integration_schema_versions (
    folder  TEXT PRIMARY KEY,
    version INTEGER NOT NULL
);

-- users.youtube_stage (YouTube integration, the internal design notes):
-- 'off' / 'kids' / 'curated' / 'app', NULL = not managed (no YouTube rules
-- at all). yt_include_shorts / yt_search_enabled / yt_search_daily_limit:
-- this person's Watch-page options (common/yt_policy.py).
-- yt_search_bonus / yt_search_bonus_day: extra live searches a parent
-- granted for one quota day (the Pacific-time day in yt_search_bonus_day);
-- ignored on any other day.
-- kids_alerts: alerts on this person's devices when a parent approves
-- something (internal #265); the household switch is the kids_alerts setting.
-- AUTOINCREMENT: access_log and the watch history name a child after
-- deletion, so an id is never given to another one.
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    display_name  TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    -- Set by "Pause <kid>'s internet", cleared by Resume. The pause
    -- belongs to the person, not only to the devices they had when it
    -- was clicked: controller/policy_state.py quarantines every device
    -- of a paused user, including one that logs in later with a new MAC,
    -- and the captive portal refuses their login (internal #42).
    paused_at     TEXT,
    youtube_stage         TEXT,
    yt_include_shorts     INTEGER NOT NULL DEFAULT 0,
    yt_search_enabled     INTEGER NOT NULL DEFAULT 0,
    yt_search_daily_limit INTEGER NOT NULL DEFAULT 10,
    yt_search_bonus       INTEGER NOT NULL DEFAULT 0,
    yt_search_bonus_day   TEXT,
    kids_alerts           INTEGER NOT NULL DEFAULT 0,
    -- SafeSearch on this person's devices (docs/features/dns-filtering.md): 'on' / 'off'
    -- override the household switch (setting safesearch_enabled); NULL inherits it.
    safesearch            TEXT CHECK (safesearch IN ('on', 'off')),
    -- 1 = refuse web connections to addresses DNS never gave this person's
    -- devices (internal #134 phase 2); see devices.dns_pin_enforce.
    dns_pin_enforce       INTEGER NOT NULL DEFAULT 0,
    -- 1 = new apps on this person's managed phones wait for a parent
    -- (internal #214 Phase 2 slice 3, app_approvals); 0 lifts it.
    app_approvals         INTEGER NOT NULL DEFAULT 1
);

-- Every domain the proxy knows about, and how to treat it.
--   mode: 'splice'  = host-only check via SNI, never decrypted
--         'bump'    = fully decrypted, path/show-level rules apply
--         'trusted' = always spliced, never checked or logged
--   kind: 'generic' or 'crunchyroll' (crunchyroll gets the show-level
--         resolution layer on top of the normal domain/path checks)
--   is_global: 1 = every user gets this automatically (infra deps);
--              0 = each user needs an explicit assignment (user_domains)
-- protected: 1 = infrastructure the Crunchyroll integration depends on
-- (seeded by defaults/seed_defaults.py's GLOBAL_SPLICE_DOMAINS/
-- TRUSTED_DOMAINS/crunchyroll.com itself) -- can't be deleted from the
-- dashboard (dashboard.py's delete_domain()/bulk_delete_domains()), and is
-- surfaced on the Crunchyroll integration page instead of the general
-- Domains page, so an admin browsing "my" domains doesn't mistake one for
-- something they added and safe to remove.
-- own_rule: the parent's own rule for a site an integration is using, as
-- JSON (common/own_rule.py); NULL when there was none.
CREATE TABLE IF NOT EXISTS domains (
    id         INTEGER PRIMARY KEY,
    pattern    TEXT UNIQUE NOT NULL,
    mode       TEXT NOT NULL CHECK (mode IN ('splice', 'bump', 'trusted')),
    kind       TEXT NOT NULL DEFAULT 'generic' CHECK (kind IN ('generic', 'crunchyroll')),
    is_global  INTEGER NOT NULL DEFAULT 0,
    protected  INTEGER NOT NULL DEFAULT 0,
    note       TEXT,
    created_at TEXT NOT NULL,
    own_rule   TEXT
);

CREATE TABLE IF NOT EXISTS user_domains (
    id        INTEGER PRIMARY KEY,
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    domain_id INTEGER NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
    UNIQUE(user_id, domain_id)
);

-- Allowed URL paths for a bump-mode domain. Global per domain (not
-- per-user) -- this is defense-in-depth against unrecognized endpoints,
-- same idea as v1's allowed_paths.txt, not something that varies by kid.
CREATE TABLE IF NOT EXISTS domain_paths (
    id        INTEGER PRIMARY KEY,
    domain_id INTEGER NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
    pattern   TEXT NOT NULL,
    UNIQUE(domain_id, pattern)
);

CREATE TABLE IF NOT EXISTS user_shows (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    series_id   TEXT NOT NULL,
    series_name TEXT NOT NULL,
    UNIQUE(user_id, series_id)
);

-- Integrations (internal #172, the internal design notes). The
-- household switch of each is a setting (crunchyroll_enabled, yt_enabled).
--
-- integration_people: the people an integration is switched on for.
-- YouTube still keeps its own in users.youtube_stage;
-- common/integration_registry.py hides the difference.
CREATE TABLE IF NOT EXISTS integration_people (
    integration TEXT NOT NULL,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (integration, user_id)
);

CREATE INDEX IF NOT EXISTS idx_integration_people_user ON integration_people(user_id);

-- integration_stash: what an integration had in domains, domain_paths
-- and the *_domains tables when it was switched off, as one JSON document
-- (common/integration_switch.py). Present exactly while the integration
-- is off and has been on before; its rows are then in no other table, so
-- nothing else has to know about a switched-off integration.
CREATE TABLE IF NOT EXISTS integration_stash (
    integration TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    stashed_at  TEXT NOT NULL
);

-- integration_news: what a parent newly approved for a person, shown on
-- the Kids Dashboard's "New for you" list (internal #224,
-- common/integration_news.py). One row per thing per person; approving
-- it again later brings the row back as new. Not backed up.
CREATE TABLE IF NOT EXISTS integration_news (
    id            INTEGER PRIMARY KEY,
    integration   TEXT NOT NULL,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind          TEXT NOT NULL,
    target_id     TEXT NOT NULL,
    title         TEXT NOT NULL,
    thumbnail_url TEXT,
    note          TEXT,
    created_at    TEXT NOT NULL,
    seen_at       TEXT,
    UNIQUE (integration, user_id, kind, target_id)
);

CREATE INDEX IF NOT EXISTS idx_integration_news_user ON integration_news(user_id, created_at);

-- integration_removed: what a child took off their own Kids Dashboard
-- list (internal #226, dashboard/services/integration_audience.py), for every
-- integration but YouTube, which keeps yt_user_removed. A tidy-up, not a
-- restriction: the approval and what a device may reach are unchanged.
CREATE TABLE IF NOT EXISTS integration_removed (
    integration TEXT NOT NULL,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,
    target_id   TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (integration, user_id, kind, target_id)
);

-- integration_unwatched: approvals no switched-on person still has on
-- their list, for the parent's "Nobody is watching these" card. Same
-- meaning as yt_unwatched: `since` is when that became true, `kept_at`
-- when a parent chose "Keep".
CREATE TABLE IF NOT EXISTS integration_unwatched (
    integration TEXT NOT NULL,
    kind        TEXT NOT NULL,
    target_id   TEXT NOT NULL,
    since       TEXT NOT NULL,
    kept_at     TEXT,
    PRIMARY KEY (integration, kind, target_id)
);

-- Crunchyroll CMS object-id -> parent series-id resolution cache.
CREATE TABLE IF NOT EXISTS series_cache (
    object_id  TEXT PRIMARY KEY,
    series_id  TEXT,
    expires_at REAL NOT NULL
);

-- A named category of shared devices (e.g. "TVs", "IoT", "Gaming
-- Computers") that gets its own domain allow-list, for devices that don't
-- belong to any one person. Parallel concept to `users`, not a kind of
-- user -- a device is assigned to at most one user OR one group (see
-- `devices` below), never both.
--   ignored: group-level equivalent of `devices.ignored`. A device's
--       EFFECTIVE ignored/BYPASS state is `devices.ignored OR (its
--       group's ignored, if it belongs to one)` -- this is additive,
--       not a replacement: a device keeps its own `ignored` bit (still
--       settable per-device regardless of group membership), and
--       flipping a group's `ignored` off doesn't touch any member
--       device's own bit, it only stops contributing to the OR. Every
--       policy-classification query that reads `devices.ignored`
--       (common/policy_class.py's classify_device(), and every
--       raw-SQL BYPASS filter that doesn't go through it --
--       controller/desired_state.py, controller/policy_state.py,
--       controller/dns_rules.py's EligibleDevices) must
--       LEFT JOIN groups and account for this column too, not just
--       devices.ignored alone, or a device sitting in an ignored group
--       would still get poisoned/filtered/blocked as if it weren't.
--   bypass_login: group-level equivalent of `devices.bypass_login` --
--       every device in the group skips the login page but is still
--       filtered for the group. Additive in the same way as `ignored`:
--       a device's EFFECTIVE bypass_login is its own OR its group's.
--       Read (as an OR) by controller/policy_state.py,
--       controller/dns_rules.py, the dashboard's pending-login
--       checks, identity.py's held-move check and mdns_lookup.py.
CREATE TABLE IF NOT EXISTS groups (
    id           INTEGER PRIMARY KEY,
    name         TEXT UNIQUE NOT NULL,
    ignored      INTEGER NOT NULL DEFAULT 0,
    bypass_login INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL
);

-- A group's domain allow-list -- the group-level equivalent of
-- `user_domains`. Same shape, same meaning: a row here grants every
-- device in this group access to this domain, independent of the
-- domain's own `is_global` flag.
CREATE TABLE IF NOT EXISTS group_domains (
    id        INTEGER PRIMARY KEY,
    group_id  INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    domain_id INTEGER NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
    UNIQUE(group_id, domain_id)
);

-- A physical device on the network, identified by MAC address.
--   user_id / group_id: at most one of these is set (enforced below) --
--       a device belongs to a specific person, OR to a shared-device
--       group ("TVs", "IoT"), OR neither. `ignored` is a third,
--       independent state (see below), not a third value of this pair.
--   ignored: "never do anything with this device, ever" -- a stronger,
--       distinct statement from just being unassigned. An unassigned
--       device is still a known device with no policy decided yet;
--       an ignored one (the admin's own laptop, a guest's phone) is
--       deliberately outside the whole system, for good.
--   bump_enabled: whether this device is one of the small, deliberately
--       curated set allowed to use SSL-Bump (path/show-level rules) at
--       all. A domain's 'bump' mode only actually bumps traffic from a
--       bump_enabled device; every other device gets that domain's
--       DNS/splice-level (whole-domain) treatment instead -- bump-tier is
--       device-driven, not domain-driven (see the v2 roadmap).
--   bypass_login: exempts a device that can't complete a login flow at
--       all (smart TV, Echo, thermostat) from the eventual captive-portal
--       gate, falling back to its user/group/ignored assignment above
--       instead of a personal login. Orthogonal to that assignment --
--       a bypass_login device can still belong to a user or a group.
--   is_authenticated: the eventual captive-portal gate's per-device flag.
--       Defaults to 1 (authenticated) for every device today, since
--       there's no login gate yet to fail -- added now, ahead of that
--       feature, specifically so building it later is additive (one more
--       rule keyed on this flag) rather than a schema change.
--   last_seen_at: when this device was last observed on the network.
--       NULL means "never observed" -- nothing populates this column yet
--       (that needs the interception layer or an equivalent mechanism),
--       so every device's is NULL today. Deliberately kept
--       distinct from "definitely stale": the stale-device cleanup below
--       only ever matches a real, old timestamp, never a NULL one, so
--       turning that feature on can't mass-delete every device just
--       because none of them have been seen yet.
--   quarantined_at: the operator-triggered isolation state (the
--       QUARANTINE policy class -- see common/policy_class.py). NULL
--       means not quarantined (the default for every device). Set by
--       dashboard.py's pause/resume routes (_set_quarantine()).
--   needs_owner: 1 once its child or group was deleted, or it was taken
--       out of its group, until a parent says whose it is ("the whole
--       house" included) or a child signs in on it. Display only.
--   pending_dismissed_at: the "Dismiss" action on the "Devices awaiting
--       login" card (dashboard.py's dismiss_pending_device()) -- purely
--       a display suppression, not a policy change. NULL means never
--       dismissed. A non-NULL value stops hiding the device again on
--       its own once something newer happens (a fresh device_bindings
--       row or captive-portal login attempt) -- devices()'s
--       pending_devices query compares timestamps to decide this
--       live, nothing ever writes this column back to NULL.
-- AUTOINCREMENT: as for users, an id is never used twice.
CREATE TABLE IF NOT EXISTS devices (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    mac_address           TEXT UNIQUE NOT NULL,
    label                 TEXT,
    user_id               INTEGER REFERENCES users(id) ON DELETE SET NULL,
    group_id              INTEGER REFERENCES groups(id) ON DELETE SET NULL,
    ignored               INTEGER NOT NULL DEFAULT 0,
    last_seen_at          TEXT,
    bump_enabled          INTEGER NOT NULL DEFAULT 0,
    bypass_login          INTEGER NOT NULL DEFAULT 0,
    is_authenticated      INTEGER NOT NULL DEFAULT 1,
    quarantined_at        TEXT,
    pending_dismissed_at  TEXT,
    needs_owner           INTEGER NOT NULL DEFAULT 0,
    created_at            TEXT NOT NULL,
    -- 1 = refuse this device's web connections to addresses DNS never gave
    -- it (internal #134 phase 2, the internal design notes), while
    -- the household's DNS-pinning check is on. Its person's switch does
    -- the same for every device assigned to them, so a new private MAC
    -- that signs in as them blocks too (controller/policy_state.py).
    dns_pin_enforce       INTEGER NOT NULL DEFAULT 0,
    CHECK (user_id IS NULL OR group_id IS NULL)
);

CREATE INDEX IF NOT EXISTS idx_devices_user ON devices(user_id);
CREATE INDEX IF NOT EXISTS idx_devices_group ON devices(group_id);

-- push_subscriptions: a browser on a device that turned on alerts (internal #265,
-- the internal design notes, dashboard/alert_sender.py). endpoint, p256dh and
-- auth come from the browser; endpoint is a push service URL checked by
-- dashboard/services/web_push.py. user_id is the device's person when the
-- row was last used; told_through is how far the "New for you" list has
-- been dealt with. The rest is the sender's limits and back-off.
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id              INTEGER PRIMARY KEY,
    device_id       INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    user_id         INTEGER REFERENCES users(id) ON DELETE SET NULL,
    endpoint        TEXT UNIQUE NOT NULL,
    p256dh          TEXT NOT NULL,
    auth            TEXT NOT NULL,
    installed       INTEGER NOT NULL DEFAULT 0,
    told_through    TEXT NOT NULL,
    last_sent_at    TEXT,
    sent_this_hour  INTEGER NOT NULL DEFAULT 0,
    hour_started_at TEXT,
    failures        INTEGER NOT NULL DEFAULT 0,
    retry_after     TEXT,
    created_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_push_subscriptions_device ON push_subscriptions(device_id);

-- A single device's own domain allow-list -- for granting one specific
-- device access directly, without needing to create a whole group for
-- it. Independent of (and can coexist with) that device's user_id/
-- group_id assignment -- e.g. a device assigned to a kid can still get
-- an extra domain granted just to it, on top of whatever that kid has.
CREATE TABLE IF NOT EXISTS device_domains (
    id        INTEGER PRIMARY KEY,
    device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    domain_id INTEGER NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
    UNIQUE(device_id, domain_id)
);

-- A named content category (Adult, Gambling, Social Media, AI...). The
-- OPPOSITE polarity from `domains`/`user_domains`/etc above -- those are
-- an allow-list (denied unless assigned); a category assignment means
-- BLOCK for that target. `is_global` = blocked for everyone.
--   subscription_url: where this category's domain list is fetched from
--       (common/category_fetch.py), or NULL for a purely
--       admin-curated category (e.g. "AI", "Weapons" -- no public list
--       exists for either).
--   last_synced_at: when subscription_url was last fetched successfully.
--       NULL means never synced (or subscription_url is NULL).
CREATE TABLE IF NOT EXISTS categories (
    id               INTEGER PRIMARY KEY,
    name             TEXT UNIQUE NOT NULL,
    subscription_url TEXT,
    last_synced_at   TEXT,
    is_global        INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL,
    -- SHA-256 (hex) of the last-applied subscription fetch's PARSED
    -- domain list (sorted, newline-joined -- see
    -- common/category_fetch.py's fetch_and_sync_category()), not the
    -- raw fetched bytes: a cosmetic-only change upstream (a comment
    -- line added, whitespace) must not be treated as "changed" if the
    -- resulting domain set is identical. NULL until the first sync.
    -- Lets a re-sync skip the DELETE+INSERT of every 'subscription' row
    -- entirely when nothing actually changed -- otherwise even the
    -- biggest seeded category (Adult, ~953K domains) rewrites itself
    -- wholesale on every scheduled cycle regardless of whether the
    -- upstream list changed.
    last_subscription_hash TEXT,
    -- A random stamp bump_category_domains_version() replaces in the same
    -- transaction as any change to this category's category_domains or
    -- category_overrides rows. controller/dns_sets.py rewrites the DNS
    -- plugin's copy of the list (/config/dns/sets/category-<id>.hset) only
    -- when the stamp differs from that file's header. Random, not a counter,
    -- so a backup restore can never bring back a value an old file still has.
    domains_version  INTEGER NOT NULL DEFAULT 0,
    -- A blocked service's category (common/service_categories.py): the
    -- service's id in service_catalog, NULL for an ordinary category; unique
    -- (idx_categories_service, created in _migrate_locked()). Its entries
    -- are 'subscription' rows only ServiceCategories writes, from the stored
    -- catalog; last_subscription_hash and last_synced_at then mean the digest
    -- of the entries last written and when they were last checked.
    service_id       TEXT,
    -- 0 once the service is turned off: no entries, targets and schedule
    -- links kept for turning it on again. Always 1 for an ordinary category.
    service_enabled  INTEGER NOT NULL DEFAULT 1
);

-- A category's resolved domain list. `source` distinguishes a
-- subscription-fetched row from an admin's manual addition so a re-sync
-- (common/category_fetch.py) can replace only 'subscription' rows for
-- that category and leave every 'manual' row untouched.
CREATE TABLE IF NOT EXISTS category_domains (
    id          INTEGER PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    pattern     TEXT NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('subscription', 'manual')),
    created_at  TEXT NOT NULL,
    UNIQUE(category_id, pattern)
);

-- The UNIQUE(category_id, pattern) constraint above already indexes
-- (category_id, pattern) together, but leads with category_id --
-- useless for a lookup keyed on `pattern` ALONE across every category
-- at once, which is exactly what
-- matching.find_categories_for_hostname()'s fast path needs. Without
-- this index that lookup falls back to a full Python-side linear regex
-- scan of every category_domains row, which is untenable at real
-- category sizes (Adult alone: ~953K domains).
CREATE INDEX IF NOT EXISTS idx_category_domains_pattern ON category_domains(pattern);
-- Manual rows are a sliver of this table. A query uses this index only
-- when it says source = 'manual' as a literal, never as a parameter.
CREATE INDEX IF NOT EXISTS idx_category_domains_manual
    ON category_domains(category_id, pattern) WHERE source = 'manual';

-- Admin-added allow-exceptions within a category -- a domain matching a
-- pattern here is never blocked by this category's own list, even though
-- it's otherwise a member (e.g. a specific site the subscribed "Social
-- Media" list catches but the admin wants to let through regardless).
CREATE TABLE IF NOT EXISTS category_overrides (
    id          INTEGER PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    pattern     TEXT NOT NULL,
    note        TEXT,
    created_at  TEXT NOT NULL,
    UNIQUE(category_id, pattern)
);

-- Global Always Allow (the table kept its old name): a domain that must
-- never be blocked by a category or a filter list. Distinct from `domains`
-- on purpose: a `domains` row is a content-permission decision
-- (splice/bump/trusted, path rules, Crunchyroll show approval); a row here
-- is a narrower, different claim that a specific hostname is never
-- DNS-denied for its audience, whichever list would otherwise catch it.
-- controller/dns_rules.py's AlwaysAllowRules turns each row into a
-- `bypass` rule in policy.json, which the OptiGate DNS App applies over
-- any list match. OptiGate's own hard denies (bump and splice sites, DoH
-- providers, YouTube's hosts) still win: a deny always beats Always Allow.
CREATE TABLE IF NOT EXISTS adguard_allowlist (
    id         INTEGER PRIMARY KEY,
    pattern    TEXT UNIQUE NOT NULL,
    note       TEXT,
    is_global  INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    -- The Global Allow group this entry belongs to, if any (see
    -- allowlist_groups below). Added by _migrate() on older databases.
    allowlist_group_id INTEGER REFERENCES allowlist_groups(id) ON DELETE SET NULL
);

-- Global Allow groups (internal #27): a named set of adguard_allowlist
-- entries for one app or purpose ("Messenger Kids"), which owns who the
-- whole set applies to -- allowing an app for a kid is one change, not
-- one per domain. Write-through (common/allowlist_groups.py): a group's
-- is_global and junction rows below are copied into each member's own
-- is_global/user_/group_/device_adguard_allowlist rows, so enforcement
-- (matching.device_allowlist_reason(), controller/dns_rules.py) reads
-- exactly the per-entry rows it always has.
CREATE TABLE IF NOT EXISTS allowlist_groups (
    id         INTEGER PRIMARY KEY,
    name       TEXT UNIQUE NOT NULL COLLATE NOCASE,
    is_global  INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_allowlist_groups (
    id                 INTEGER PRIMARY KEY,
    user_id            INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    allowlist_group_id INTEGER NOT NULL REFERENCES allowlist_groups(id) ON DELETE CASCADE,
    UNIQUE(user_id, allowlist_group_id)
);

CREATE TABLE IF NOT EXISTS group_allowlist_groups (
    id                 INTEGER PRIMARY KEY,
    group_id           INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    allowlist_group_id INTEGER NOT NULL REFERENCES allowlist_groups(id) ON DELETE CASCADE,
    UNIQUE(group_id, allowlist_group_id)
);

CREATE TABLE IF NOT EXISTS device_allowlist_groups (
    id                 INTEGER PRIMARY KEY,
    device_id          INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    allowlist_group_id INTEGER NOT NULL REFERENCES allowlist_groups(id) ON DELETE CASCADE,
    UNIQUE(device_id, allowlist_group_id)
);

-- Same shape as user_domains/group_domains/device_domains -- who a
-- non-global adguard_allowlist row applies to. See
-- common/matching.py's device_allowlist_reason() for the precedence
-- (is_global, then user, then group, then device -- same order
-- device_domain_reason() already uses).
CREATE TABLE IF NOT EXISTS user_adguard_allowlist (
    id           INTEGER PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    allowlist_id INTEGER NOT NULL REFERENCES adguard_allowlist(id) ON DELETE CASCADE,
    UNIQUE(user_id, allowlist_id)
);

CREATE TABLE IF NOT EXISTS group_adguard_allowlist (
    id           INTEGER PRIMARY KEY,
    group_id     INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    allowlist_id INTEGER NOT NULL REFERENCES adguard_allowlist(id) ON DELETE CASCADE,
    UNIQUE(group_id, allowlist_id)
);

CREATE TABLE IF NOT EXISTS device_adguard_allowlist (
    id           INTEGER PRIMARY KEY,
    device_id    INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    allowlist_id INTEGER NOT NULL REFERENCES adguard_allowlist(id) ON DELETE CASCADE,
    UNIQUE(device_id, allowlist_id)
);

-- The Categories page's "Add category from catalog" search picker -- a
-- searchable menu of ready-made subscription sources, so an admin
-- doesn't have to go find a raw blocklist URL themselves for a common
-- case like "Gaming"
-- or "Social Media". Sourced from
-- https://github.com/v2fly/domain-list-community's own data/category-*
-- files (common/category_catalog_sync.py resolves each one's own
-- include: graph at fetch time -- see that module's docstring). This
-- table is NOT itself a category -- picking a row here just pre-fills
-- the ordinary Add-category form's name + subscription_url, same as if
-- the admin had typed them in by hand; nothing here is ever assigned,
-- synced as a household category, or referenced by category_domains.
--   slug: stable key, the v2fly file's own name (minus the "category-"
--       prefix) -- e.g. "games-!cn". Never shown to the admin.
--   file_path: the actual v2fly data/ filename to fetch, e.g.
--       "category-games-!cn" -- category_catalog_sync.py builds the
--       real subscription_url from this at pick time (not stored here,
--       so a future change to v2fly's own repo layout only needs
--       updating in one place).
--   region: NULL for a global/default-relevant entry, shown in the
--       picker by default; a region code (e.g. "cn", "ru", "ir") for a
--       region-specific one (either a same-family alternate, like
--       Gaming (China) sitting next to the default Games entry, or a
--       family that ONLY exists in a region-specific form) -- hidden
--       unless the admin turns on the "show region-specific
--       categories" Settings toggle. Deliberately not a CHECK-
--       constrained enum: category_catalog_sync.py's own live refresh
--       classifies region codes from v2fly's file-naming convention
--       directly, which may grow a new one over time.
CREATE TABLE IF NOT EXISTS category_catalog (
    id           INTEGER PRIMARY KEY,
    slug         TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    file_path    TEXT NOT NULL,
    region       TEXT,
    updated_at   TEXT NOT NULL
);

-- Which user/group/device this category is blocked for -- same shape as
-- user_domains/group_domains/device_domains, opposite meaning (block, not
-- allow). Any category, whatever its size, can be blocked for anyone
-- (common/matching.py MAX_SCOPED_CATEGORY_DOMAINS).
CREATE TABLE IF NOT EXISTS category_users (
    id          INTEGER PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(category_id, user_id)
);

CREATE TABLE IF NOT EXISTS category_groups (
    id          INTEGER PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    group_id    INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    UNIQUE(category_id, group_id)
);

CREATE TABLE IF NOT EXISTS category_devices (
    id          INTEGER PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    device_id   INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    UNIQUE(category_id, device_id)
);

-- A policy (what's blocked, for whom) that applies while any of its
-- time windows is open. The windows themselves live in schedule_windows
-- below (internal #29): one Free Time policy can run Mon-Thu 15:00-20:30 and
-- Sat 07:00-21:30 without being duplicated per window.
--   time_zone: IANA name (e.g. "America/Chicago"). Stored per-schedule
--       (not read from a global default at evaluation time) so changing
--       the household default later doesn't silently move an existing
--       schedule's meaning.
--   lockout_all: 1 = full nftables-tier lockout (no internet at all) for
--       this schedule's targets while active -- controller/policy_state.py
--       reads this, NOT schedule_categories, when it's set. 0 = a normal
--       DNS-tier category block, using schedule_categories below.
--   app_mode: what its schedule_apps mean on managed phones (internal #718):
--       'pause' pauses those apps; 'only' pauses every app but those and
--       calls, apps installed later too. An 'only' list may be empty.
--   is_fallback: 1 = applies only while none of its target's OTHER
--       (non-fallback) schedules is active, and its own windows are open
--       -- a "Default" that closes the gaps between regular schedules
--       instead of leaving only the household-wide categories in force
--       there (owner decision 2026-09-28). See
--       common/schedule_eval.py's schedule_is_active_for_target().
CREATE TABLE IF NOT EXISTS schedules (
    id           INTEGER PRIMARY KEY,
    name         TEXT UNIQUE NOT NULL,
    time_zone    TEXT NOT NULL,
    lockout_all  INTEGER NOT NULL DEFAULT 0,
    is_global    INTEGER NOT NULL DEFAULT 0,
    is_fallback  INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    app_mode     TEXT NOT NULL DEFAULT 'pause' CHECK (app_mode IN ('pause', 'only'))
);

-- When a schedule is active: it is active while ANY of its windows is
-- open (overlapping windows are harmless). Every schedule has at least
-- one; the dashboard never saves a schedule without one (internal #29).
--   days_of_week: comma list of lowercase 3-letter day codes, e.g.
--       "mon,tue,wed,thu,fri". Evaluated in the schedule's time_zone, not
--       UTC -- see common/schedule_eval.py.
--   start_time / end_time: "HH:MM" in that zone. end_time < start_time
--       means an overnight window (e.g. bedtime "21:00" to "06:00") that
--       starts on each listed day; equal times mean all day.
CREATE TABLE IF NOT EXISTS schedule_windows (
    id           INTEGER PRIMARY KEY,
    schedule_id  INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    days_of_week TEXT NOT NULL,
    start_time   TEXT NOT NULL,
    end_time     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_schedule_windows_schedule ON schedule_windows(schedule_id);

-- Which categories are blocked while a (non-lockout_all) schedule is
-- active. Irrelevant for a lockout_all schedule (everything is blocked
-- regardless), but not disallowed -- just unused by policy_state.py/
-- controller/dns_rules.py in that case.
CREATE TABLE IF NOT EXISTS schedule_categories (
    id          INTEGER PRIMARY KEY,
    schedule_id INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    UNIQUE(schedule_id, category_id)
);

-- Who a schedule applies to -- same shape as category_users/groups/devices
-- above (and user_domains/etc before that).
CREATE TABLE IF NOT EXISTS schedule_users (
    id          INTEGER PRIMARY KEY,
    schedule_id INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(schedule_id, user_id)
);

CREATE TABLE IF NOT EXISTS schedule_groups (
    id          INTEGER PRIMARY KEY,
    schedule_id INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    group_id    INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    UNIQUE(schedule_id, group_id)
);

CREATE TABLE IF NOT EXISTS schedule_devices (
    id          INTEGER PRIMARY KEY,
    schedule_id INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    device_id   INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    UNIQUE(schedule_id, device_id)
);

-- A manual, time-boxed "shift mode now" action -- e.g. school lets out
-- early, so a parent forces the Free Time schedule
-- active for a kid right now instead of waiting for School's own window
-- to end, or starts School early one day. Deliberately a one-off action,
-- not a saved/reusable preset: created with expires_at computed from the
-- duration picked at creation time (dashboard.add_schedule_override()),
-- and read live (expires_at > now) with no background job needed --
-- same "compute on read, nothing to reconcile" pattern schedules' own
-- day/time windows already use (common/schedule_eval.py).
--   schedule_id: which schedule to force active. Must already target the
--       row's own user/group/device via is_global or the
--       schedule_users/groups/devices tables -- the dashboard route
--       enforces this before ever inserting a row here, since a forced
--       schedule that doesn't otherwise target this row would silently
--       do nothing at read time (schedule_is_active_for_device() still
--       gates on that same targeting check for every OTHER caller). Any
--       schedule is eligible.
--   user_id / group_id / device_id: exactly one is set -- same target
--       shape as schedule_users/groups/devices, but a single ad hoc row
--       instead of a saved many-to-many assignment. Enforced by the
--       dashboard route, not a CHECK constraint (SQLite has no clean way
--       to express "exactly one of these three columns is non-NULL").
--   expires_at: when this override stops applying. Once past, a row here
--       is simply inert -- nothing prunes it automatically (matches
--       system_events' own "nothing prunes this yet" convention), but
--       creating a new override for the same exact target deletes any
--       existing one for that target first (dashboard.py), so stale rows
--       don't silently pile up in the common case.
CREATE TABLE IF NOT EXISTS schedule_overrides (
    id          INTEGER PRIMARY KEY,
    schedule_id INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    user_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,
    group_id    INTEGER REFERENCES groups(id) ON DELETE CASCADE,
    device_id   INTEGER REFERENCES devices(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_schedule_overrides_expires ON schedule_overrides(expires_at);

-- A holiday or break (internal #276): on its dates every schedule that reaches
-- its targets uses the windows of day_type instead of the real day of the
-- week. Evaluated by common/holidays.py; with no rows nothing changes.
--   day_type: 'sat' or 'sun', fixed per holiday (owner decision 2026-10-23).
--   is_global: 1 = Everyone; 0 = the holiday_users/groups/devices below.
CREATE TABLE IF NOT EXISTS holidays (
    id          INTEGER PRIMARY KEY,
    name        TEXT UNIQUE NOT NULL,
    day_type    TEXT NOT NULL CHECK (day_type IN ('sat', 'sun')),
    is_global   INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);

-- A holiday's dates: local calendar dates ("YYYY-MM-DD"), both ends
-- inclusive, judged in each schedule's own time zone. yearly = 1 repeats
-- the same month and day every year from start_date's year on.
CREATE TABLE IF NOT EXISTS holiday_dates (
    id          INTEGER PRIMARY KEY,
    holiday_id  INTEGER NOT NULL REFERENCES holidays(id) ON DELETE CASCADE,
    start_date  TEXT NOT NULL,
    end_date    TEXT NOT NULL,
    yearly      INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    CHECK (end_date >= start_date)
);
CREATE INDEX IF NOT EXISTS idx_holiday_dates_holiday ON holiday_dates(holiday_id);

CREATE TABLE IF NOT EXISTS holiday_users (
    id          INTEGER PRIMARY KEY,
    holiday_id  INTEGER NOT NULL REFERENCES holidays(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(holiday_id, user_id)
);

CREATE TABLE IF NOT EXISTS holiday_groups (
    id          INTEGER PRIMARY KEY,
    holiday_id  INTEGER NOT NULL REFERENCES holidays(id) ON DELETE CASCADE,
    group_id    INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    UNIQUE(holiday_id, group_id)
);

CREATE TABLE IF NOT EXISTS holiday_devices (
    id          INTEGER PRIMARY KEY,
    holiday_id  INTEGER NOT NULL REFERENCES holidays(id) ON DELETE CASCADE,
    device_id   INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    UNIQUE(holiday_id, device_id)
);

-- Every observed MAC<->IPv4 pairing, feeding the interception
-- controller's desired-state
-- computation (controller/desired_state.py). A device's IP can change
-- (DHCP lease renewal) and an IP can be reassigned to a different MAC
-- over time (a departed device's lease reused by a new one) -- this
-- table keeps every observed pairing rather than overwriting in place,
-- so `active` distinguishes "this is the binding to trust right now"
-- from stale history, and last_seen_at lets a consumer judge freshness
-- rather than trusting a silently-clobbered single row.
--   source: where this observation came from -- 'rtnetlink' (kernel
--       neighbor-table events, lowest latency), 'snapshot' (periodic
--       `ip neigh` poll, catches anything rtnetlink missed), 'adguard'
--       (a DNS lookup from the device, from the DNS App's events),
--       'bettercap' (optional enrichment only, never load-bearing --
--       see the v2 roadmap notes), 'active_scan' (rate-limited direct
--       ARP probe, only for stale/onboarding devices).
--   confidence: RETIRED (internal #360): no longer written or read. It stays
--       one release so a controller image older than this one, which
--       still writes it on every sighting, keeps working against this
--       schema; drop it with RETIRED_COLUMNS once that can't happen.
--   device_id: nullable, deliberately -- a MAC never seen before gets
--       a binding row immediately (so nothing is silently dropped),
--       but is NOT auto-associated to a `devices` row from network
--       data alone (hostname/vendor guessing is exactly the
--       auto-merge the v2 roadmap rules out). A NULL device_id is a
--       pending binding awaiting a human association; ON DELETE SET
--       NULL means deleting a `devices` row later returns its
--       bindings to pending rather than discarding the observation.
--   hostname: nullable, best-effort mDNS reverse-PTR result for this
--       specific IP (controller/mdns_lookup.py), shown on the "Devices
--       awaiting login" card. DISPLAY ONLY, same rule as vendor lookup
--       (see common/oui_lookup.py's module docstring):
--       never consumed for auto-association, only ever rendered next
--       to a MAC for a human to look at. Left NULL if the device never
--       answers (most IoT gear, including most smart speakers).
--   last_confirmed_at: the last sighting the kernel had verified
--       (REACHABLE/PERMANENT/NOARP), unlike last_seen_at, which STALE
--       entries also refresh. controller/move_verifier.py uses it to tell
--       whether a device's old address still answers (internal #39).
CREATE TABLE IF NOT EXISTS device_bindings (
    id            INTEGER PRIMARY KEY,
    device_id     INTEGER REFERENCES devices(id) ON DELETE SET NULL,
    mac_address   TEXT NOT NULL,
    ipv4_address  TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    source        TEXT NOT NULL CHECK (source IN ('rtnetlink', 'snapshot', 'adguard', 'bettercap', 'active_scan')),
    confidence    REAL NOT NULL DEFAULT 1.0,
    active        INTEGER NOT NULL DEFAULT 1,
    hostname      TEXT,
    last_confirmed_at TEXT,
    UNIQUE(mac_address, ipv4_address)
);

CREATE INDEX IF NOT EXISTS idx_device_bindings_device ON device_bindings(device_id);
CREATE INDEX IF NOT EXISTS idx_device_bindings_ip_active ON device_bindings(ipv4_address, active);

-- tunnel_peers: protection away from home (internal #214, common/tunnel.py,
-- the internal design notes). One VPN peer per device, with a
-- fixed address inside the tunnel range. Deliberately not a kind of
-- device_bindings row: every LAN reader treats an active binding as a
-- LAN device, and a peer has no MAC.
--   public_key: the device's; its private key is shown once as a QR
--       code and never stored.
--   last_handshake_at, rx_bytes, rx_changed_at: the heartbeat, written by
--       tunnel-manager. status, status_changed_at: the controller's view
--       of it. policy: what the tunnel forwards for the peer, written by
--       controller/tunnel_policy.py from its device's classification and
--       read by tunnel-manager ('blocked' until first computed).
--       alerted_at: when the parents were sent a "not seen" alert that no
--       "back" alert has answered yet (controller/tunnel_status.py).
--       last_endpoint: the address the peer last connected from, without
--       its port, from tunnel-manager: a home address means the phone is
--       at home and reaches the box directly. acknowledged_at: when a
--       parent acknowledged that it is Not seen, which takes it out of
--       the dashboard's banner until it is Connected again. None of the
--       nine goes in a backup.
CREATE TABLE IF NOT EXISTS tunnel_peers (
    id                  INTEGER PRIMARY KEY,
    device_id           INTEGER NOT NULL UNIQUE REFERENCES devices(id) ON DELETE CASCADE,
    address             TEXT NOT NULL UNIQUE,
    public_key          TEXT NOT NULL UNIQUE,
    created_at          TEXT NOT NULL,
    last_handshake_at   TEXT,
    rx_bytes            INTEGER NOT NULL DEFAULT 0,
    rx_changed_at       TEXT,
    status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'connected', 'not_seen', 'vpn_off')),
    status_changed_at   TEXT,
    policy              TEXT NOT NULL DEFAULT 'blocked'
                        CHECK (policy IN ('blocked', 'allowed', 'bump')),
    alerted_at          TEXT,
    last_endpoint       TEXT,
    acknowledged_at     TEXT
);

-- admin_peers: the admin's phones that may manage OptiGate from away from
-- home over the same tunnel (internal #247, the internal design notes).
-- A separate table, not a kind of tunnel_peers row: an admin phone is not
-- a device, is never filtered, and reaches only the dashboard. Addresses
-- come from the top of the tunnel range down, keys and addresses are never
-- shared with tunnel_peers, and none of it goes in a backup.
--   public_key: the phone's; its private key is shown once as a QR code
--       and never stored.
--   last_handshake_at, last_endpoint: from tunnel-manager, as for
--       tunnel_peers. last_sign_in_at: the last dashboard sign-in from it.
-- Removing a phone deletes its dashboard sessions (admin_sessions'
-- foreign key).
CREATE TABLE IF NOT EXISTS admin_peers (
    id                  INTEGER PRIMARY KEY,
    name                TEXT NOT NULL,
    address             TEXT NOT NULL UNIQUE,
    public_key          TEXT NOT NULL UNIQUE,
    created_at          TEXT NOT NULL,
    last_handshake_at   TEXT,
    last_endpoint       TEXT,
    last_sign_in_at     TEXT
);

-- tunnel_status_history: each change of a protected device's status
-- (internal #214), written by controller/tunnel_status.py in the same
-- transaction as the change and kept 14 days, so the soak can read when
-- and for how long a phone stopped checking in, at home or away.
--   at_home: where the device last connected from, when it changed.
--   last_handshake_at: its last check-in then, so a change to Not seen
--       or VPN off shows when the silence began.
-- Keyed by device, so it outlives turning protection off and on.
CREATE TABLE IF NOT EXISTS tunnel_status_history (
    id                  INTEGER PRIMARY KEY,
    device_id           INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    status              TEXT NOT NULL,
    at_home             INTEGER NOT NULL,
    last_handshake_at   TEXT,
    changed_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tunnel_status_history_changed ON tunnel_status_history(changed_at);

-- managed_devices: phones the OptiGate app manages as device owner (internal #214
-- Phase 2, the internal design notes, dashboard/services/
-- managed_devices.py). A managed phone is a tunnel peer with more attached:
-- its tunnel_peers row (same device_id) carries the tunnel key the phone
-- made itself.
--   signing_key: the app's ECDSA P-256 public key (SubjectPublicKeyInfo
--       DER, base64); its private key never leaves the phone's Keystore.
--       Every request after enrolment is signed with it.
--   last_request_ms: the phone's clock on the last request accepted; a
--       request must be later, so a captured one can't be replayed.
--   heartbeat, heartbeat_at: the last heartbeat (JSON) and when the box
--       received it.
--   recovery_set_at: when the phone said its recovery code was shown to
--       the parent; the code itself never leaves the phone.
--   parent_secret: the secret behind the phone's parent code (internal #484,
--       services/parent_code.py), encrypted like a stored secret; NULL for
--       a phone enrolled before parent codes. A full backup carries it in
--       its encrypted envelope, not the config (common/parent_secrets.py).
--   removal_requested_at: a parent asked to remove management; the phone
--       is told on its next request and reports back when it is done.
--   protection_alerted_at: when the parents were told the last heartbeat
--       said the VPN's always-on or lockdown was off, until a heartbeat
--       says both are on again (controller/managed_protection.py).
--   usage_access: 1 or 0 as the phone last reported whether it may count
--       the time apps are open (slice 5); NULL before its first report.
--   hold, hold_at: a parent paused the phone ('pause': only the apps
--       bedtime leaves) or locked it ('lock': calls only), and since when;
--       NULL while neither (internal #449, #448, services/phone_hold.py). Live
--       state, not in a backup.
--   screen_time_off_until: a parent turned bedtime and downtime off on the
--       phone itself, behind the parent code, until then (UTC); its
--       full-lockout schedules and the schedules that pause its apps don't
--       run for it until then (schedule_eval.lifted_on_phone). NULL when
--       not, or a parent ended it on the dashboard. Live state, not in a
--       backup.
--   location_sharing: 1 when a parent turned on location sharing for this
--       phone (internal #532, services/phone_location.py); off by default, and
--       off again after a restore on another box (not in a backup).
--   location_unlocked: 1 when a parent lets the child turn Location off on
--       the phone while sharing is on; 0 keeps it locked on.
--   locate_requested_ms: a parent asked for a fresh position now ("Locate
--       now"), at this box time in milliseconds, which is also the
--       request's id; NULL once the phone answered it or none is waiting.
--       Live state, not in a backup.
--   last_wait_ms: like last_request_ms, for the phone's held connection
--       alone (/managed/api/v1/wait), which runs beside its other requests.
--   debugging_until: when the last USB debugging window a parent opened
--       ends (internal #549, services/phone_debugging.py); turning it off early
--       sets it to that moment, so a time in the past means off. NULL:
--       never opened since the phone enrolled. Live state, not in a backup.
--   safety_scan: 1 when a parent turned on safety scanning for this phone
--       (internal #534, services/phone_safety.py); off by default, and off again
--       after a restore on another box (not in a backup).
--   safety_changed_ms: when a parent last turned it on or off, at this box
--       time in milliseconds: the held connection's mark, so the phone
--       hears at once. NULL once the phone checked in after it.
--   safety_alerted_at: when the phone first reported that scanning can't
--       fully work (degraded or no_permission) while it is on: the parents'
--       banner and push alert (services/safety_alerts.py). NULL while it
--       works, or is off.
--   safety_acknowledged_at: when a parent last acknowledged that banner;
--       it shows again a day later while the problem lasts.
--   safety_push_searches: 1 when a parent wants this phone's search alerts
--       pushed (internal #535, services/safety_search_push.py); off by default,
--       so they are listed only (owner, 2026-12-04). Not in a backup.
--   checkins_alerted_at: when the parents were told the phone stopped
--       checking in while its tunnel stayed connected, until it checks in
--       again (controller/managed_checkins.py). Not in a backup.
CREATE TABLE IF NOT EXISTS managed_devices (
    id                      INTEGER PRIMARY KEY,
    device_id               INTEGER NOT NULL UNIQUE REFERENCES devices(id) ON DELETE CASCADE,
    signing_key             TEXT NOT NULL UNIQUE,
    app_version             TEXT NOT NULL,
    last_request_ms         INTEGER NOT NULL DEFAULT 0,
    heartbeat               TEXT,
    heartbeat_at            TEXT,
    recovery_set_at         TEXT,
    enrolled_at             TEXT NOT NULL,
    removal_requested_at    TEXT,
    protection_alerted_at   TEXT,
    usage_access            INTEGER,
    hold                    TEXT CHECK (hold IN ('pause', 'lock')),
    hold_at                 TEXT,
    parent_secret           TEXT,
    screen_time_off_until   TEXT,
    location_sharing        INTEGER NOT NULL DEFAULT 0,
    location_unlocked       INTEGER NOT NULL DEFAULT 0,
    locate_requested_ms     INTEGER,
    last_wait_ms            INTEGER NOT NULL DEFAULT 0,
    debugging_until         TEXT,
    safety_scan             INTEGER NOT NULL DEFAULT 0,
    safety_changed_ms       INTEGER,
    safety_alerted_at       TEXT,
    safety_acknowledged_at  TEXT,
    safety_push_searches    INTEGER NOT NULL DEFAULT 0,
    checkins_alerted_at     TEXT
);

-- managed_locations: where each managed phone said it was, from its
-- check-ins while location sharing is on (internal #532,
-- services/phone_location.py). Kept 14 days, deleted when a parent turns
-- sharing off or management ends. Never in a backup, never on a child's
-- page; an admin reading it is an Events entry.
--   latitude_e7, longitude_e7: degrees times 10^7, as whole numbers.
--   accuracy_m: the fix's accuracy radius in metres.
--   fixed_at: when the phone took the fix (its clock, which the app keeps
--       automatic); received_at: when the box got it.
--   provider: Android's location provider name (fused, gps, network).
CREATE TABLE IF NOT EXISTS managed_locations (
    id                  INTEGER PRIMARY KEY,
    managed_device_id   INTEGER NOT NULL REFERENCES managed_devices(id) ON DELETE CASCADE,
    latitude_e7         INTEGER NOT NULL,
    longitude_e7        INTEGER NOT NULL,
    accuracy_m          INTEGER NOT NULL,
    fixed_at            TEXT NOT NULL,
    received_at         TEXT NOT NULL,
    provider            TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_managed_locations_device ON managed_locations(managed_device_id, fixed_at);
CREATE INDEX IF NOT EXISTS idx_managed_locations_received ON managed_locations(received_at);

-- managed_safety_alerts: what safety scanning found on a managed phone
-- (internal #534, #535, the internal design notes 7.2). Text and numbers
-- only: no row holds or points to a picture, and nothing ever writes a
-- file for a sexual-path alert. Kept 14 days, deleted with the phone's
-- management. Never in a backup, never on a child's page or the Kids
-- Dashboard; an admin opening one is an Events entry.
--   kind: sexual_path, other_flag, deleted_unscanned (gone before it could
--       be checked), queue_expired (an other-path file never reached the
--       box) or degraded (scanning was degraded too long).
--   category, confidence: what the scan found, as words ("possible",
--       never "found"); NULL for the kinds that aren't a finding.
--   record: the phone's text record (JSON): when, source, folder, type,
--       size, words read, a SHA-256 of the file, the model versions.
--   found_at: the phone's time; received_at: when the box got it.
--   state: new, reviewed, dismissed or talked (a parent talked to the
--       child); reviewed_by, reviewed_at: who changed it last, and when.
--   heard (internal #534 step 4d; migration 6): the categories its video's sound
--       was flagged for (JSON), never its words: those stay in the sealed
--       transcript.
CREATE TABLE IF NOT EXISTS managed_safety_alerts (
    id                  INTEGER PRIMARY KEY,
    managed_device_id   INTEGER NOT NULL REFERENCES managed_devices(id) ON DELETE CASCADE,
    kind                TEXT NOT NULL CHECK (kind IN
                            ('sexual_path', 'other_flag', 'deleted_unscanned', 'queue_expired', 'degraded')),
    category            TEXT,
    confidence          TEXT,
    record              TEXT NOT NULL,
    found_at            TEXT NOT NULL,
    received_at         TEXT NOT NULL,
    state               TEXT NOT NULL DEFAULT 'new' CHECK (state IN ('new', 'reviewed', 'dismissed', 'talked')),
    reviewed_by         TEXT,
    reviewed_at         TEXT
);
CREATE INDEX IF NOT EXISTS idx_managed_safety_alerts_device ON managed_safety_alerts(managed_device_id, received_at);
CREATE INDEX IF NOT EXISTS idx_managed_safety_alerts_received ON managed_safety_alerts(received_at);

-- managed_safety_categories: what a parent chose for one of a phone's
-- safety alert categories (internal #534 step 3, services/safety_categories.py).
-- No row: it pushes. Goes with the phone's management, and a phone
-- enrolled again starts without any.
--   handling: push, list (in the portal only) or off (the phone raises none).
CREATE TABLE IF NOT EXISTS managed_safety_categories (
    managed_device_id   INTEGER NOT NULL REFERENCES managed_devices(id) ON DELETE CASCADE,
    category            TEXT NOT NULL,
    handling            TEXT NOT NULL CHECK (handling IN ('push', 'list', 'off')),
    PRIMARY KEY (managed_device_id, category)
);

-- managed_safety_media: the photo of an alert flagged for weapons, drugs or
-- its words (internal #534, services/safety_media.py). No key and no picture:
-- those are on two volumes of their own (services/safety_vault.py). Goes
-- with its alert. Never in a backup or a deploy copy.
--   token: the photo's name in the vault; NULL once it was destroyed. The
--       row stays until its alert goes, so a photo is taken once.
--   sha256: what the phone announced, until the photo is complete.
--   rotation: how the portal turns it (1 to 8, as EXIF counts).
--   next_part: the part expected next; stored_at: when it was complete.
--   transcript (a video's, internal #534 step 4d; migration 6): NULL until the
--       worker has it, then working, done (sealed beside the video, with
--       its key), none (no sound) or failed; transcript_tries: jobs left.
CREATE TABLE IF NOT EXISTS managed_safety_media (
    alert_id        INTEGER PRIMARY KEY REFERENCES managed_safety_alerts(id) ON DELETE CASCADE,
    token           TEXT UNIQUE,
    size_bytes      INTEGER NOT NULL,
    sha256          TEXT,
    rotation        INTEGER NOT NULL,
    content_type    TEXT,
    next_part       INTEGER NOT NULL DEFAULT 0,
    started_at      TEXT NOT NULL,
    stored_at       TEXT,
    destroyed_at    TEXT
);

-- managed_bypasses: emergency bypasses a parent turned on in a managed
-- phone's Parent options while the box was down (services/phone_bypass.py),
-- as the phone reports them in its heartbeats; one row per start, kept a
-- year, never in a backup.
--   started_ms, until_ms, ended_ms: the phone's clock; until_ms NULL is
--       until the box answers again, ended_ms NULL while it's on.
--   code: which code opened Parent options; ending: how it ended.
--   restore_requested_ms: a parent asked on the dashboard to end it.
CREATE TABLE IF NOT EXISTS managed_bypasses (
    id                      INTEGER PRIMARY KEY,
    managed_device_id       INTEGER NOT NULL REFERENCES managed_devices(id) ON DELETE CASCADE,
    started_ms              INTEGER NOT NULL,
    until_ms                INTEGER,
    code                    TEXT NOT NULL CHECK (code IN ('parent_code', 'recovery_code')),
    ended_ms                INTEGER,
    ending                  TEXT CHECK (ending IN ('box_back', 'time_up', 'phone', 'dashboard', 'removed', 'superseded')),
    restore_requested_ms    INTEGER,
    heard_at                TEXT NOT NULL,
    UNIQUE (managed_device_id, started_ms)
);

-- managed_single_apps: single-app mode, the phone's owner pinning it to
-- one app for a younger child (internal #716, services/phone_single_app.py), as
-- the phone reports it in its heartbeats; one row per start, kept a year,
-- never in a backup.
--   started_ms, ended_ms: the phone's clock; ended_ms NULL while it's on.
--   ending: how it ended; end_requested_ms: a parent asked on the
--       dashboard to end it.
CREATE TABLE IF NOT EXISTS managed_single_apps (
    id                  INTEGER PRIMARY KEY,
    managed_device_id   INTEGER NOT NULL REFERENCES managed_devices(id) ON DELETE CASCADE,
    package             TEXT NOT NULL,
    started_ms          INTEGER NOT NULL,
    ended_ms            INTEGER,
    ending              TEXT CHECK (ending IN ('phone', 'parent', 'dashboard', 'paused', 'stopped', 'removed',
                                               'superseded')),
    end_requested_ms    INTEGER,
    heard_at            TEXT NOT NULL,
    UNIQUE (managed_device_id, started_ms)
);

-- managed_messages: messages a parent sent to a managed phone (internal #532,
-- services/phone_messages.py). One row per phone; rows sent together
-- share `batch`. Kept 30 days for the parents' log, never in a backup.
--   sent_ms: when it was sent, in milliseconds: the held connection's mark.
--   delivered_at: the phone showed it; opened_at: the child opened or
--       dismissed it; blocked_at: the phone couldn't show it, its
--       notifications are off (it stays in the app's Messages card).
CREATE TABLE IF NOT EXISTS managed_messages (
    id                  INTEGER PRIMARY KEY,
    managed_device_id   INTEGER NOT NULL REFERENCES managed_devices(id) ON DELETE CASCADE,
    batch               TEXT NOT NULL,
    sender              TEXT NOT NULL,
    body                TEXT NOT NULL,
    sent_at             TEXT NOT NULL,
    sent_ms             INTEGER NOT NULL,
    delivered_at        TEXT,
    opened_at           TEXT,
    blocked_at          TEXT
);
CREATE INDEX IF NOT EXISTS idx_managed_messages_device ON managed_messages(managed_device_id, id);
CREATE INDEX IF NOT EXISTS idx_managed_messages_sent ON managed_messages(sent_at);

-- managed_app: the OptiGate app release managed phones are offered (GH
-- #214 Phase 2 slice 2, dashboard/services/managed_app.py). One row; the
-- APK itself is managed-app/optigate.apk next to this database.
--   version_code, version_name: read from the APK's manifest; an upload
--       must be newer than the last.
--   sha256, size: of the APK, so a phone can check its download.
--   signer_sha256: the signing certificate's SHA-256, kept from the first
--       upload; a later upload signed with another key is refused.
--   Not in a backup: the APK isn't either, so a restored box asks for
--   it again.
CREATE TABLE IF NOT EXISTS managed_app (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    version_code    INTEGER NOT NULL,
    version_name    TEXT NOT NULL,
    sha256          TEXT NOT NULL,
    size            INTEGER NOT NULL,
    signer_sha256   TEXT NOT NULL,
    uploaded_at     TEXT NOT NULL
);

-- app_approvals: each person's list of apps a parent approved or turned
-- down for their managed phones (internal #214 Phase 2 slice 3, dashboard/
-- services/app_approvals.py). The only source of truth: a phone keeps a
-- copy. An app on none of the person's rows waits for a parent.
--   label: the app's name as the phone last reported it.
CREATE TABLE IF NOT EXISTS app_approvals (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    package     TEXT NOT NULL,
    label       TEXT NOT NULL,
    decision    TEXT NOT NULL CHECK (decision IN ('approved', 'not_approved')),
    decided_at  TEXT NOT NULL,
    UNIQUE (user_id, package)
);

-- managed_device_apps: the launchable apps each managed phone last
-- reported (internal #214 Phase 2 slice 3). Live state, never in a backup.
--   preloaded: came with the phone, so turning it down hides it instead
--       of uninstalling it.
--   pausable: Android lets the app pause it; an app it can't (the
--       launcher, the dialer, Play's installer) is always allowed.
--   first_seen_at: when the phone first reported it.
--   alerted_at: when the parents were told it waits for them.
--   review: 1 for an app from the phone's first report, which a parent
--       goes through on the device page instead of an alert for each.
CREATE TABLE IF NOT EXISTS managed_device_apps (
    managed_device_id   INTEGER NOT NULL REFERENCES managed_devices(id) ON DELETE CASCADE,
    package             TEXT NOT NULL,
    label               TEXT NOT NULL,
    preloaded           INTEGER NOT NULL,
    pausable            INTEGER NOT NULL,
    first_seen_at       TEXT NOT NULL,
    alerted_at          TEXT,
    review              INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (managed_device_id, package)
);

-- schedule_apps: the apps a non-lockout schedule pauses on the managed
-- phones it reaches while it is in effect (internal #214 Phase 2 slice 4,
-- services/screen_time.py), or with schedules.app_mode 'only' the only
-- ones that work then (internal #718). A full lockout pauses every app instead.
CREATE TABLE IF NOT EXISTS schedule_apps (
    schedule_id  INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    package      TEXT NOT NULL,
    label        TEXT NOT NULL,
    PRIMARY KEY (schedule_id, package)
);

-- bedtime_apps: each person's apps that keep working on their managed
-- phones during a full lockout, beside the phone's own dialer, texting
-- app and clock (internal #214 Phase 2 slice 4).
CREATE TABLE IF NOT EXISTS bedtime_apps (
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    package  TEXT NOT NULL,
    label    TEXT NOT NULL,
    PRIMARY KEY (user_id, package)
);

-- daily_limits: each person's minutes of phone time a day on their
-- managed phones, by day of the week (internal #214 Phase 2 slice 5, services/
-- screen_limits.py). weekday 0 is Monday; a day without a row has no
-- limit. A holiday counts as the day of the week it is set to.
CREATE TABLE IF NOT EXISTS daily_limits (
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    weekday  INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    minutes  INTEGER NOT NULL CHECK (minutes BETWEEN 0 AND 1440),
    PRIMARY KEY (user_id, weekday)
);

-- app_limits: each person's minutes a day in one app on their managed
-- phones (slice 5); that time counts toward the daily limit too.
CREATE TABLE IF NOT EXISTS app_limits (
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    package  TEXT NOT NULL,
    label    TEXT NOT NULL,
    minutes  INTEGER NOT NULL CHECK (minutes BETWEEN 0 AND 1440),
    PRIMARY KEY (user_id, package)
);

-- managed_device_usage: the minutes each managed phone counted in each
-- app on a household day (slice 5), so a person's limit covers all
-- their phones. Live state, never in a backup; only today and yesterday
-- are kept.
CREATE TABLE IF NOT EXISTS managed_device_usage (
    managed_device_id  INTEGER NOT NULL REFERENCES managed_devices(id) ON DELETE CASCADE,
    day                TEXT NOT NULL,
    package            TEXT NOT NULL,
    minutes            INTEGER NOT NULL,
    PRIMARY KEY (managed_device_id, day, package)
);

-- time_requests: a child's "Ask for more time" from a managed phone
-- (slice 5), for the whole phone (package NULL) or one app, on one
-- household day. Never in a backup; days older than 90 are pruned
-- (dashboard/dns_report_sync.py RetentionPruner, internal #463).
--   status: waiting, granted or declined; minutes: what was granted.
CREATE TABLE IF NOT EXISTS time_requests (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    device_id   INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    day         TEXT NOT NULL,
    package     TEXT,
    label       TEXT,
    status      TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'granted', 'declined')),
    minutes     INTEGER,
    created_at  TEXT NOT NULL,
    decided_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_time_requests_user_day ON time_requests(user_id, day);

-- extra_time: minutes a parent added to a person's limit for one
-- household day (slice 5), for the whole phone (package NULL) or one
-- app, answering a request or unasked. Never in a backup: it lasts a day.
-- Days older than 90 are pruned, like time_requests.
--   taken_back_at: a parent took the time back that day (internal #483); the
--       row stays so Today's answers can say so, but no longer counts.
--   added_on_phone: 1 when a parent added it on the phone itself, behind
--       the parent code (services/phone_overrides.py).
CREATE TABLE IF NOT EXISTS extra_time (
    id              INTEGER PRIMARY KEY,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day             TEXT NOT NULL,
    package         TEXT,
    minutes         INTEGER NOT NULL CHECK (minutes > 0),
    request_id      INTEGER REFERENCES time_requests(id) ON DELETE SET NULL,
    created_at      TEXT NOT NULL,
    taken_back_at   TEXT,
    added_on_phone  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_extra_time_user_day ON extra_time(user_id, day);

-- managed_overrides: what a parent did on a managed phone itself, by the id
-- the phone gave it, so a resend after a lost answer is acted on once
-- (services/phone_overrides.py). Live state, not in a backup.
CREATE TABLE IF NOT EXISTS managed_overrides (
    id                 INTEGER PRIMARY KEY,
    managed_device_id  INTEGER NOT NULL REFERENCES managed_devices(id) ON DELETE CASCADE,
    override_id        TEXT NOT NULL,
    kind               TEXT NOT NULL,
    received_at        TEXT NOT NULL,
    UNIQUE (managed_device_id, override_id)
);

-- enrolment_tokens: one-time codes a parent shows on a device's page to
-- put the OptiGate app on that phone (internal #214 Phase 2). Only a hash is
-- kept, each expires after 15 minutes, and a new code replaces the
-- device's older one. Never in a backup.
CREATE TABLE IF NOT EXISTS enrolment_tokens (
    id                  INTEGER PRIMARY KEY,
    device_id           INTEGER NOT NULL UNIQUE REFERENCES devices(id) ON DELETE CASCADE,
    token_hash          TEXT NOT NULL UNIQUE,
    expires_at          TEXT NOT NULL
);

-- internal #39: an Ignore/Bypass device's MAC confirmed at a new IP while it
-- still holds another, or any device's at an IP it held before. common/identity.py holds the move here instead of
-- applying it; controller/move_verifier.py then decides whether the old
-- IP still answers (spoofing -> spoof_quarantine) or not (a genuine
-- DHCP move, applied). One row per MAC.
CREATE TABLE IF NOT EXISTS binding_move_checks (
    mac_address TEXT PRIMARY KEY,
    device_id   INTEGER REFERENCES devices(id) ON DELETE CASCADE,
    old_ipv4    TEXT NOT NULL,
    new_ipv4    TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    nudged_at   TEXT
);

-- internal #39: an IP caught using a copy of an Ignore/Bypass device's MAC
-- while that device was live elsewhere, or one a device borrowed from
-- another, silent device (internal #823). Goes in the quarantine set
-- (intercepted, all traffic dropped) until the admin clears it on the
-- Devices page, or a different MAC is confirmed at that IP.
CREATE TABLE IF NOT EXISTS spoof_quarantine (
    ipv4_address TEXT PRIMARY KEY,
    mac_address  TEXT NOT NULL,
    device_id    INTEGER REFERENCES devices(id) ON DELETE SET NULL,
    detected_at  TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

-- Singleton row (see the CHECK) tracking the interception layer's own
-- runtime state: the generation the worker has confirmed, and whether
-- the system is currently degraded. Written by the controller (see
-- controller/health.py) and nftables-manager; read by the dashboard's
-- Health pages (services/health.py) and the DNS-pinning report's row
-- status (services/dns_pinning.py RowStatus).
--   still_intercepting: what a mode of 'fail_open' means for the devices:
--       1 = arp-worker keeps the last targets it was given, 0 = devices
--       go straight to the router, NULL = not known.
--   desired_policy_json: the DesiredPolicy blob, computed by
--       controller/policy_state.py from devices/device_bindings and
--       read directly by phase3/nftables-manager (Go) -- following
--       this project's own "one shared database, live reads" pattern
--       (see docs/project.md) instead of a new IPC protocol between
--       the two processes. NULL means "nothing computed yet",
--       distinct from an explicit empty policy.
--   nft_mode / nft_last_healthy_at / nft_fail_reason: nftables-manager's
--       OWN health, deliberately separate columns from mode/
--       last_healthy_at/fail_open_reason above (which track the
--       controller<->ARP-worker pipeline) so the two subsystems never
--       clobber each other's status in this shared singleton row.
--   sni_router_mode / sni_router_last_healthy_at / sni_router_fail_reason:
--       sni-router's (HAProxy's) own health, same separate-columns
--       reasoning as nft_mode above. HAProxy can't self-report here the
--       way nftables-manager's own Go process does -- these are written
--       by controller/sni_router_sync.py on its behalf (see
--       controller/health.py's report_sni_router_healthy()/
--       report_sni_router_fail_open()).
CREATE TABLE IF NOT EXISTS interception_runtime (
    singleton_id        INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    applied_generation   INTEGER NOT NULL DEFAULT 0,
    mode                 TEXT NOT NULL DEFAULT 'stopped' CHECK (mode IN ('stopped', 'running', 'repair_only', 'fail_open')),
    last_healthy_at      TEXT,
    fail_open_reason     TEXT,
    still_intercepting   INTEGER CHECK (still_intercepting IN (0, 1)),
    desired_policy_json  TEXT,
    nft_mode             TEXT NOT NULL DEFAULT 'stopped' CHECK (nft_mode IN ('stopped', 'running', 'fail_open')),
    nft_last_healthy_at  TEXT,
    nft_fail_reason      TEXT,
    sni_router_mode             TEXT NOT NULL DEFAULT 'stopped' CHECK (sni_router_mode IN ('stopped', 'running', 'fail_open')),
    sni_router_last_healthy_at  TEXT,
    sni_router_fail_reason      TEXT,
    -- Stamped on EVERY status report, healthy or not (internal #119): staleness
    -- is measured from these, so a process that crashed after reporting
    -- fail_open shows as stale instead of "running" forever.
    last_reported_at            TEXT,
    nft_last_reported_at        TEXT,
    sni_router_last_reported_at TEXT
);

-- Normalized network/identity-layer event log (device seen/lost, a
-- binding created or superseded by a MAC/IP conflict, etc.) -- distinct
-- from access_log, which is proxy-layer allow/deny decisions.
CREATE TABLE IF NOT EXISTS network_events (
    id           INTEGER PRIMARY KEY,
    event_type   TEXT NOT NULL,
    device_id    INTEGER REFERENCES devices(id) ON DELETE SET NULL,
    mac_address  TEXT,
    ipv4_address TEXT,
    source       TEXT NOT NULL,
    observed_at  TEXT NOT NULL,
    payload_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_network_events_observed ON network_events(observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_network_events_device ON network_events(device_id);

-- Operational event trail, giving an admin something to look at in the
-- dashboard besides `docker compose logs`: every long-running periodic
-- sync/discovery loop in controller/main.py reports its own failures
-- via a PeriodicTask on_error callback (otherwise only visible in
-- container stdout via SSH/Docker CLI). This table gives those same
-- failures (and the failure->success "recovery" transition, via
-- PeriodicTask's on_success hook) a persistent, admin-visible home.
-- Deliberately NOT a firehose: only real failures and recoveries are
-- recorded here, not every routine successful cycle, which would make
-- this table pure noise within hours. See common/system_events.py.
--   'info' -- deliberately narrow, NOT a general-purpose severity for
--     routine success: only for (a) an admin's own one-off manual
--     action actually completing (e.g. network_sweep.py's manual "Run
--     now" trigger), and (b) discovery genuinely recording a brand-new
--     device for the first time (common/identity.py's record_binding(),
--     its own auto-create branch) -- both are rare, meaningful,
--     admin-relevant events, not a routine automatic cycle succeeding,
--     so this doesn't reopen the "not a firehose" decision above.
CREATE TABLE IF NOT EXISTS system_events (
    id       INTEGER PRIMARY KEY,
    ts       TEXT NOT NULL,
    source   TEXT NOT NULL,   -- which loop/component, e.g. 'technitium_sync', 'category_fetch'
    severity TEXT NOT NULL CHECK (severity IN ('error', 'recovery', 'info')),
    message  TEXT NOT NULL,
    detail   TEXT             -- optional longer context, e.g. the exception's own str()
);

CREATE INDEX IF NOT EXISTS idx_system_events_ts ON system_events(ts DESC);

CREATE TABLE IF NOT EXISTS access_log (
    id          INTEGER PRIMARY KEY,
    ts          TEXT NOT NULL,
    user_id     INTEGER,
    -- Which `devices` row made this request, when known. Lets the
    -- Report page filter/act on a row by device or group even when it has
    -- no user_id at all (a group- or device-assigned identity). No
    -- REFERENCES clause, matching user_id's own existing convention on
    -- this table.
    device_id   INTEGER,
    username    TEXT NOT NULL,
    domain      TEXT NOT NULL,
    path        TEXT,
    series_id   TEXT,
    series_name TEXT,
    allowed     INTEGER NOT NULL,
    reason      TEXT,
    -- Set when the kid-facing /blocked page's "Request approval" button is
    -- used against this row; cleared again once an admin acts on it via
    -- approve_from_report(). NULL = no outstanding request.
    approval_requested_at TEXT,
    -- The raw source IP, captured independently of device_id -- a row
    -- for a genuinely never-seen device (device_id NULL, no
    -- device_bindings match at request time) otherwise gives an admin
    -- nothing to track it down by, which is exactly the case where "add
    -- it or keep it offline" matters most. Populated best-effort (see
    -- common/logging_util.py's log_access() -- optional kwarg, every
    -- existing caller keeps working unchanged). Every writer passes it
    -- today (block_page_server.py, dns_report_sync.py,
    -- proxy/authz_helper.py, proxy/sni_helper.py); still NULL for rows
    -- written before this column existed.
    ip_address  TEXT,
    -- Human-readable name of whichever list caused a dns_category_deny/
    -- dns_native_filter_deny row (a category name like "Games", or a
    -- filter list's name like "AdGuard DNS filter") -- see
    -- dashboard/dns_report_sync.py's ReportRowWriter. NULL for every other
    -- reason.
    block_source TEXT,
    -- 1 = written by the Kids Dashboard for a site a child asked about
    -- without visiting it (internal #174, dashboard/services/kid_home.py). The
    -- reason is the rule that blocks the site, so Approve works as for a
    -- visited one.
    asked_from_kids INTEGER NOT NULL DEFAULT 0,
    -- How a parent answered the request, 'approved' or 'dismissed', and
    -- when: approval_requested_at is cleared at that moment, and the
    -- child's Requests screen still has to say what happened.
    approval_answer      TEXT,
    approval_answered_at TEXT
);

-- The Report's period-wide counts (totals, chart, top domains) read only
-- this index, never the table: about 7 times faster on a month (internal #360).
-- It took over from idx_access_log_ts (ts DESC), which _migrate() drops.
CREATE INDEX IF NOT EXISTS idx_access_log_period ON access_log(ts, reason, allowed, domain);

-- DNS lookups counted per UTC hour, device and kind (internal #145), for the
-- Report's unwanted-traffic and own-rules figures: access_log keeps one
-- row per 5 minutes for a repeat and only a sample of allowed lookups, so
-- it can't give real counts. Written by dashboard/dns_report_sync.py
-- (dashboard/traffic_counts.py), read by
-- dashboard/services/traffic_figures.py. Kept a year.
CREATE TABLE IF NOT EXISTS traffic_counts (
    hour      TEXT NOT NULL,               -- 'YYYY-MM-DDTHH', UTC
    device_id INTEGER NOT NULL DEFAULT 0,  -- 0 = not a device OptiGate knows
    kind      TEXT NOT NULL,               -- allowed | unwanted | own_rule | system
    -- The category (own_rule) or filter list (unwanted); '' otherwise.
    name      TEXT NOT NULL DEFAULT '',
    count     INTEGER NOT NULL,
    PRIMARY KEY (hour, device_id, kind, name)
);
CREATE INDEX IF NOT EXISTS idx_access_log_dedupe ON access_log(username, domain, allowed, series_id, ts DESC);
-- Pending "Request approval" rows: counted on every dashboard page render
-- and listed on the Report. Partial, so it stays tiny however large
-- access_log grows (internal #78, #112).
CREATE INDEX IF NOT EXISTS idx_access_log_pending ON access_log(approval_requested_at)
    WHERE approval_requested_at IS NOT NULL;
-- The 30-day retention deletes and the controller's native-block scan
-- (by reason), and the Report's device and group filters. Affordable
-- since the helpers batch their inserts off the decision path (internal #166).
CREATE INDEX IF NOT EXISTS idx_access_log_reason_ts ON access_log(reason, ts);
CREATE INDEX IF NOT EXISTS idx_access_log_device_ts ON access_log(device_id, ts);

-- One row per discrete ARP-poisoning stall INCIDENT -- opened by
-- controller/arp_stall_detector.py when a target's per-target
-- sent_counters value (phase3/arp-worker/internal/worker/worker.go's
-- Worker.SentCounters, relayed every heartbeat via
-- HeartbeatAck.sent_counters) stops advancing for
-- ARP_STALL_THRESHOLD_SECONDS while that target is still in the
-- current desired-poisoning set; closed when the counter resumes (or,
-- rarer, when the target leaves the desired set while still stalled --
-- see `note`). One row per EVENT, never per heartbeat/tick, so this
-- stays tiny regardless of retention window (pruned time-based, see
-- arp_stall_detector.py, mirroring access_log's own retention
-- precedent rather than system_events' row-count cap since this is
-- genuinely one-row-per-event).
--   stalled_sent_count: the sent_counters value AT the moment the
--       stall was confirmed (i.e. it stopped changing at this value).
--   resumed_sent_count: the sent_counters value once it started
--       advancing again. NULL while ended_at IS NULL (still ongoing),
--       and also NULL when closed via the "left desired set" case (see
--       note) -- NULL here specifically means "we never confirmed the
--       counter actually resumed," not "we forgot to record it."
--   note: non-NULL only for the "target left the desired-poisoning set
--       while still stalled" closure case -- distinguishes that from a
--       genuine confirmed recovery, since counter-resumed and
--       target-removed are different findings for whoever reads this
--       table later.
-- A stalled counter is a confirmed sighting of an arp-worker-send-loop-
-- level cause; a NON-stalled counter during some OTHER reported outage
-- is not proof this bug didn't happen -- it only means the stall (if
-- any) happened downstream of arp-worker's own send loop (a wire-level
-- drop, or client ARP-cache behavior), which this mechanism cannot see.
CREATE TABLE IF NOT EXISTS arp_stall_incidents (
    id                 INTEGER PRIMARY KEY,
    target_ip          TEXT NOT NULL,
    target_mac         TEXT NOT NULL,
    device_id          INTEGER REFERENCES devices(id) ON DELETE SET NULL,
    device_label       TEXT,
    started_at         TEXT NOT NULL,
    ended_at           TEXT,
    stalled_sent_count INTEGER NOT NULL,
    resumed_sent_count INTEGER,
    note               TEXT
);

CREATE INDEX IF NOT EXISTS idx_arp_stall_incidents_started ON arp_stall_incidents(started_at DESC);

-- DNS-pinned connections (internal #134, the internal design notes):
-- web connections a device opened to an address DNS never gave it, as
-- last copied from nftables-manager's kernel set (dns_unpinned_v4), which
-- keeps each one for 24 hours after its latest attempt. nftables-manager
-- replaces the whole table about once a minute; nothing else writes it.
CREATE TABLE IF NOT EXISTS dns_unpinned (
    device_ip    TEXT NOT NULL,
    dst_ip       TEXT NOT NULL,
    proto        TEXT NOT NULL,   -- 'tcp' or 'udp'
    dport        INTEGER NOT NULL,
    attempts     INTEGER NOT NULL,
    expires_in_s INTEGER,         -- seconds until the kernel forgets it, as of observed_at
    observed_at  TEXT NOT NULL,
    PRIMARY KEY (device_ip, dst_ip, proto, dport)
);

-- Destinations that use built-in addresses on purpose (internal #134 phase 2):
-- never refused by DNS-pinned connections' blocking, and shown as
-- "expected" in its report. IPv4 networks in canonical form (network
-- address and prefix; a bare address for a /32), none overlapping another
-- (nft refuses overlapping intervals). Seeded once with the three the
-- report-only review found (_seed_dns_pin_expected); deleting one sticks.
CREATE TABLE IF NOT EXISTS dns_pin_expected (
    cidr        TEXT PRIMARY KEY,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);

-- Live network-card loss monitoring (internal #148, dashboard/nic_live_recorder.py):
-- one row per second while an admin has it on, from the host diagnostic
-- poller's log: packets received and lost (the card's rx_missed_errors and
-- rx_dropped). Kept 24 hours after its second, whether monitoring is on or
-- off. Nothing but the recorder writes it.
CREATE TABLE IF NOT EXISTS nic_live_samples (
    second      TEXT PRIMARY KEY,  -- UTC, db.now_iso()'s format
    rx_packets  INTEGER NOT NULL,
    rx_missed   INTEGER NOT NULL,
    rx_dropped  INTEGER NOT NULL
);

-- Admin sign-in sessions for the dashboard's SPA (the internal planning notes). Only a
-- SHA-256 of each session token is stored; the token itself lives only in
-- the admin's browser, in an HttpOnly cookie. Rows expire on their own
-- (idle 12 h, absolute 7 days) and are deleted on logout, on a password
-- change (all but the changer's own), and on a backup restore that
-- changes the admin login. Excluded from backups (common/backup.py).
--   admin_peer_id: the admin phone a session was started from over the
--       tunnel (internal #247), NULL for one started at home. Such a session
--       works only from that phone, has shorter limits (idle 30 min,
--       absolute 12 h) and goes when the phone is removed.
--   away_at: when such a session was first used away from home (the
--       phone connecting from outside the home network); the admin is
--       alerted then, once per session.
CREATE TABLE IF NOT EXISTS admin_sessions (
    token_hash    TEXT PRIMARY KEY,
    csrf_token    TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    expires_at    TEXT NOT NULL,
    client_ip     TEXT,
    user_agent    TEXT,
    admin_peer_id INTEGER REFERENCES admin_peers(id) ON DELETE CASCADE,
    away_at       TEXT
);
CREATE INDEX IF NOT EXISTS idx_admin_sessions_last_seen ON admin_sessions(last_seen_at);

-- ==========================================================
-- YOUTUBE INTEGRATION (the internal design notes, internal #139)
-- ==========================================================
-- Channels a parent approved. A row exists only while the channel is
-- approved for someone: everyone = 1, or at least one yt_channel_users/
-- _groups/_devices row. dashboard/services/youtube.py deletes the row
-- (cascading its scope rows) when the last approval goes.
--   uploads_playlist_id: the channel's "UU..." uploads playlist; the
--       catalogue sync (controller/yt_sync.py) reads its "UULF..."
--       (regular videos) and "UUSH..." (Shorts) variants.
--   sync_error: the last sync failure for this channel, shown to the
--       admin; NULL after a clean sync.
--   include_shorts: 1 = this channel's Shorts may be shown, to people
--       whose own Shorts option is on too. 0 (the default) = never.
CREATE TABLE IF NOT EXISTS yt_channels (
    channel_id          TEXT PRIMARY KEY,
    title               TEXT NOT NULL,
    handle              TEXT,
    thumbnail_url       TEXT,
    uploads_playlist_id TEXT,
    everyone            INTEGER NOT NULL DEFAULT 0,
    approved_at         TEXT NOT NULL,
    last_synced_at      TEXT,
    sync_error          TEXT,
    include_shorts      INTEGER NOT NULL DEFAULT 0,
    -- 1 (the default) = this channel's regular videos may be shown. 0
    -- with include_shorts = 1 is a channel approved for its Shorts only
    -- (owner request 2026-10-03).
    include_videos      INTEGER NOT NULL DEFAULT 1,
    -- The channel's banner picture for the Watch page's channel view
    -- (internal #156), always on yt3.ggpht.com. NULL = not looked up yet;
    -- '' = the channel has none.
    banner_url          TEXT,
    -- 1 = this channel's live streams are on for SOMEONE (internal #171, #310):
    -- what the catalogue sync and the frequent live check read to decide
    -- whether to load them. Who may watch them is yt_live_access below;
    -- dashboard/services/youtube.py keeps this column in step with it.
    include_live        INTEGER NOT NULL DEFAULT 0
);

-- Video metadata: both the approved-channel catalogue (filled by the
-- sync) and the play-time video -> channel lookup cache. A video is
-- DIRECTLY approved when everyone = 1 or it has a yt_video_users/
-- _groups/_devices row; every other row is just cached metadata.
--   is_short: 1 = a Short, 0 = a regular video, NULL = not yet known
--       (treated as a Short wherever Shorts are excluded: fail closed).
--   embeddable: 0 when the owner disabled embedding; such videos are
--       never shown on the Watch page (they'd only show error 150).
CREATE TABLE IF NOT EXISTS yt_videos (
    video_id         TEXT PRIMARY KEY,
    channel_id       TEXT NOT NULL,
    channel_title    TEXT,
    title            TEXT NOT NULL,
    thumbnail_url    TEXT,
    published_at     TEXT,
    duration_seconds INTEGER,
    embeddable       INTEGER NOT NULL DEFAULT 1,
    made_for_kids    INTEGER,
    is_short         INTEGER,
    everyone         INTEGER NOT NULL DEFAULT 0,
    approved_at      TEXT,
    last_synced_at   TEXT NOT NULL,
    -- The video's own description, shown under the Watch page's player.
    -- NULL = not fetched yet; '' = fetched and empty.
    description      TEXT,
    -- A live stream (internal #171): 'live' (on air now), 'upcoming' (scheduled,
    -- not started) or 'ended' (the recording of a past stream). NULL = an
    -- ordinary upload. A stream is never a Short.
    live_state       TEXT CHECK (live_state IN ('live', 'upcoming', 'ended')),
    -- When the stream started, or is scheduled to.
    live_starts_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_yt_videos_channel ON yt_videos(channel_id, published_at DESC);
-- Used only by a query that says everyone = 1 as a literal.
CREATE INDEX IF NOT EXISTS idx_yt_videos_everyone ON yt_videos(video_id) WHERE everyone = 1;
CREATE INDEX IF NOT EXISTS idx_yt_videos_synced ON yt_videos(last_synced_at);
-- idx_yt_videos_visible (the Watch page and the admin's channel counts)
-- is made in _migrate(): it names live_state and live_starts_at, which an
-- older database only has after its migration.

-- Channel / video approvals per user, group and device (the G4 scoping
-- pattern: same shape as user_domains/group_domains/device_domains).
CREATE TABLE IF NOT EXISTS yt_channel_users (
    id         INTEGER PRIMARY KEY,
    channel_id TEXT NOT NULL REFERENCES yt_channels(channel_id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(channel_id, user_id)
);

CREATE TABLE IF NOT EXISTS yt_channel_groups (
    id         INTEGER PRIMARY KEY,
    channel_id TEXT NOT NULL REFERENCES yt_channels(channel_id) ON DELETE CASCADE,
    group_id   INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    UNIQUE(channel_id, group_id)
);

CREATE TABLE IF NOT EXISTS yt_channel_devices (
    id         INTEGER PRIMARY KEY,
    channel_id TEXT NOT NULL REFERENCES yt_channels(channel_id) ON DELETE CASCADE,
    device_id  INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    UNIQUE(channel_id, device_id)
);

CREATE TABLE IF NOT EXISTS yt_video_users (
    id       INTEGER PRIMARY KEY,
    video_id TEXT NOT NULL REFERENCES yt_videos(video_id) ON DELETE CASCADE,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(video_id, user_id)
);

CREATE TABLE IF NOT EXISTS yt_video_groups (
    id       INTEGER PRIMARY KEY,
    video_id TEXT NOT NULL REFERENCES yt_videos(video_id) ON DELETE CASCADE,
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    UNIQUE(video_id, group_id)
);

CREATE TABLE IF NOT EXISTS yt_video_devices (
    id        INTEGER PRIMARY KEY,
    video_id  TEXT NOT NULL REFERENCES yt_videos(video_id) ON DELETE CASCADE,
    device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    UNIQUE(video_id, device_id)
);

-- Who an approved channel's live streams are on for (internal #310): the same
-- shape as the channel's own approval (everyone, people, groups,
-- devices). A stream plays only where BOTH the channel and its live
-- streams are on. No row = live off for everyone.
CREATE TABLE IF NOT EXISTS yt_live_access (
    channel_id  TEXT PRIMARY KEY REFERENCES yt_channels(channel_id) ON DELETE CASCADE,
    everyone    INTEGER NOT NULL DEFAULT 0,
    approved_at TEXT
);

CREATE TABLE IF NOT EXISTS yt_live_users (
    id         INTEGER PRIMARY KEY,
    channel_id TEXT NOT NULL REFERENCES yt_live_access(channel_id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(channel_id, user_id)
);

CREATE TABLE IF NOT EXISTS yt_live_groups (
    id         INTEGER PRIMARY KEY,
    channel_id TEXT NOT NULL REFERENCES yt_live_access(channel_id) ON DELETE CASCADE,
    group_id   INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    UNIQUE(channel_id, group_id)
);

CREATE TABLE IF NOT EXISTS yt_live_devices (
    id         INTEGER PRIMARY KEY,
    channel_id TEXT NOT NULL REFERENCES yt_live_access(channel_id) ON DELETE CASCADE,
    device_id  INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    UNIQUE(channel_id, device_id)
);

-- A kid's on-request look for a channel's live streams (internal #310): one
-- row per look, for the per-person daily cap. The answer itself is the
-- streams stored in yt_videos. Rows over two days old are deleted at
-- the next look (dashboard/services/youtube_watch.py live_streams()).
CREATE TABLE IF NOT EXISTS yt_live_checks (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER REFERENCES users(id) ON DELETE CASCADE,
    device_id  INTEGER REFERENCES devices(id) ON DELETE CASCADE,
    channel_id TEXT NOT NULL,
    checked_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_yt_live_checks ON yt_live_checks(channel_id, checked_at);

-- What a kid took off their own Watch page (dashboard/services/
-- youtube_audience.py): a tidy-up, not a restriction. kind 'channel' =
-- an approved channel, 'video' = a directly approved video. The approval
-- itself, other people's Watch pages and the proxy are unaffected.
CREATE TABLE IF NOT EXISTS yt_user_removed (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('video', 'channel')),
    target_id  TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, kind, target_id)
);

-- Approvals no switched-on person has on their Watch page any more.
--   since: when that became true (the row goes when someone has it again).
--   kept_at: the parent chose "Keep"; hidden from the admin page until
--       REMIND_DAYS later, then listed again.
-- The household's YouTube block list (owner request 2026-10-03): a
-- channel or video a parent blocked. It can't be played, approved or
-- asked for by anyone, and never shows in a search, until unblocked.
-- A blocked channel covers every video of it. title/channel_title are
-- display text from OptiGate's own tables or a YouTube lookup.
CREATE TABLE IF NOT EXISTS yt_blocked (
    kind          TEXT NOT NULL CHECK (kind IN ('video', 'channel')),
    target_id     TEXT NOT NULL,
    title         TEXT NOT NULL,
    channel_id    TEXT,
    channel_title TEXT,
    created_at    TEXT NOT NULL,
    PRIMARY KEY (kind, target_id)
);

-- Where the sync got to while loading a channel's older videos (internal #158),
-- one row per kind (0 = regular videos, 1 = Shorts). No row = not started.
-- page_token is YouTube's token for the next, older page.
CREATE TABLE IF NOT EXISTS yt_channel_backfill (
    channel_id TEXT NOT NULL REFERENCES yt_channels(channel_id) ON DELETE CASCADE,
    is_short   INTEGER NOT NULL CHECK (is_short IN (0, 1)),
    page_token TEXT,
    done       INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (channel_id, is_short)
);

-- A channel's live streams (internal #171): read from its "UULV..." playlist
-- only while include_live is on. page_token / done are the backfill's
-- place, as in yt_channel_backfill. streams = 1 once the playlist has
-- returned anything; only those channels get the frequent live check.
CREATE TABLE IF NOT EXISTS yt_channel_live (
    channel_id      TEXT PRIMARY KEY REFERENCES yt_channels(channel_id) ON DELETE CASCADE,
    page_token      TEXT,
    done            INTEGER NOT NULL DEFAULT 0,
    streams         INTEGER NOT NULL DEFAULT 0,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS yt_unwatched (
    kind      TEXT NOT NULL CHECK (kind IN ('video', 'channel')),
    target_id TEXT NOT NULL,
    since     TEXT NOT NULL,
    kept_at   TEXT,
    PRIMARY KEY (kind, target_id)
);

-- A kid's "Ask to watch" / "Ask for this channel" from the Watch page.
-- title/channel_title/thumbnail_url are copied from OptiGate's own
-- yt_search_items/yt_videos rows at request time, never from the
-- request body (dashboard/services/youtube_watch.py).
CREATE TABLE IF NOT EXISTS yt_requests (
    id            INTEGER PRIMARY KEY,
    user_id       INTEGER REFERENCES users(id) ON DELETE CASCADE,
    device_id     INTEGER REFERENCES devices(id) ON DELETE CASCADE,
    -- 'live' = all live streams from the channel in target_id (internal #310).
    kind          TEXT NOT NULL CHECK (kind IN ('video', 'channel', 'live')),
    target_id     TEXT NOT NULL,
    title         TEXT NOT NULL,
    channel_id    TEXT,
    channel_title TEXT,
    thumbnail_url TEXT,
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'declined')),
    parent_note   TEXT,
    created_at    TEXT NOT NULL,
    decided_at    TEXT,
    -- 1 = the kid dismissed this answered request from their "My
    -- requests" page; the parent's page is unaffected.
    kid_dismissed INTEGER NOT NULL DEFAULT 0,
    -- 1 = declined because a parent blocked the video or channel, not
    -- by answering this request (internal #170).
    declined_by_block INTEGER NOT NULL DEFAULT 0,
    -- A request for one stream (internal #310): its state and start time when
    -- asked ('live' or 'upcoming'; NULL for an ordinary video).
    live_state     TEXT,
    live_starts_at TEXT,
    -- 1 = an upcoming stream nobody answered lapsed a day after its
    -- start (status 'declined', no parent note).
    expired       INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_yt_requests_status ON yt_requests(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_yt_requests_target ON yt_requests(kind, target_id);

-- What the Watch page actually played (play/pause/end, a progress beat
-- every 30 s, and 'unapproved' from the page's self-check). Pruned after
-- 30 days by controller/yt_sync.py.
CREATE TABLE IF NOT EXISTS yt_watch_events (
    id               INTEGER PRIMARY KEY,
    ts               TEXT NOT NULL,
    device_id        INTEGER,
    user_id          INTEGER,
    video_id         TEXT NOT NULL,
    event            TEXT NOT NULL CHECK (event IN ('play', 'pause', 'end', 'progress', 'unapproved')),
    position_seconds REAL
);

CREATE INDEX IF NOT EXISTS idx_yt_watch_events_ts ON yt_watch_events(ts DESC);

-- Where each person got to in each video they played on the Watch page
-- (internal #160), so it carries on from there next time; also the kid's own
-- watch history (internal #157). One row per person and video, kept up to date
-- by the page's play/pause/progress/end reports.
--   position_seconds: where to carry on from; 0 = from the start.
--   finished: 1 = watched to the end (position is 0 again).
CREATE TABLE IF NOT EXISTS yt_watch_progress (
    user_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    video_id         TEXT NOT NULL,
    position_seconds REAL NOT NULL DEFAULT 0,
    finished         INTEGER NOT NULL DEFAULT 0,
    updated_at       TEXT NOT NULL,
    PRIMARY KEY (user_id, video_id)
);

CREATE INDEX IF NOT EXISTS idx_yt_watch_progress_recent ON yt_watch_progress(user_id, updated_at DESC);

-- A kid's own favorite videos on the Watch page (internal #157). Only shown
-- while the video is still approved for them.
CREATE TABLE IF NOT EXISTS yt_favorites (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    video_id   TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, video_id)
);

-- Every Watch-page YouTube search: who, what, and where the answer came
-- from ('live' = a Data API call, 'cache' = the same query within 24 h,
-- 'saved' = saved results while live search wasn't possible). Only
-- 'live' rows count against a user's daily cap. quota_day is the
-- Pacific-time day the Data API quota resets on (common/yt_api.py).
CREATE TABLE IF NOT EXISTS yt_searches (
    id               INTEGER PRIMARY KEY,
    ts               TEXT NOT NULL,
    quota_day        TEXT NOT NULL,
    user_id          INTEGER,
    device_id        INTEGER,
    query            TEXT NOT NULL,
    normalized_query TEXT NOT NULL,
    -- 'link': a video looked up for a link pasted on the Kids Check page.
    source           TEXT NOT NULL CHECK (source IN ('live', 'cache', 'saved', 'link')),
    result_count     INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_yt_searches_user_day ON yt_searches(user_id, quota_day, source);

-- Live search answers by normalized query, for 24 h (video_ids: a JSON
-- list, in YouTube's result order).
CREATE TABLE IF NOT EXISTS yt_search_cache (
    normalized_query TEXT PRIMARY KEY,
    video_ids        TEXT NOT NULL,
    fetched_at       TEXT NOT NULL
);

-- Every video that appeared in any live search result: the "saved
-- results" searched when live search isn't possible. Deleted
-- yt_search_retention_days after last_seen_at (controller/yt_sync.py).
CREATE TABLE IF NOT EXISTS yt_search_items (
    video_id      TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    channel_id    TEXT NOT NULL,
    channel_title TEXT,
    thumbnail_url TEXT,
    published_at  TEXT,
    last_seen_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_yt_search_items_seen ON yt_search_items(last_seen_at);

-- One row per YouTube Data API request (common/yt_api.py), for the
-- usage card and the quota guard. units = the quota the request cost
-- (0 when it never reached Google, or Google refused it for quota).
CREATE TABLE IF NOT EXISTS yt_api_calls (
    id        INTEGER PRIMARY KEY,
    ts        TEXT NOT NULL,
    quota_day TEXT NOT NULL,
    method    TEXT NOT NULL,
    units     INTEGER NOT NULL,
    purpose   TEXT NOT NULL CHECK (purpose IN ('search', 'approval', 'sync', 'resolve')),
    user_id   INTEGER,
    device_id INTEGER,
    outcome   TEXT NOT NULL,
    detail    TEXT
);

CREATE INDEX IF NOT EXISTS idx_yt_api_calls_day ON yt_api_calls(quota_day, purpose);

-- OptiGate's own copies of YouTube's IFrame Player API scripts
-- (dashboard/services/youtube_assets.py), so www.youtube.com never has
-- to be reachable from a Curated device.
CREATE TABLE IF NOT EXISTS yt_assets (
    name       TEXT PRIMARY KEY,
    body       BLOB NOT NULL,
    source_url TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

-- The household's ad and tracker filter lists (docs/features/filter-lists.md):
-- the AdGuard DNS filter and the uBlock Origin lists OptiGate builds in,
-- plus any the admin adds. The controller fetches and compiles each enabled
-- list (controller/filter_lists_sync.py); the OptiGate DNS App applies them
-- to every device after OptiGate's own rules. Unlike a category, a filter
-- list applies to everyone, may carry exception (@@) lines, and Always Allow
-- lifts it for a person.
--   url: fetched from here; NULL for a local list held in rules_text
--       (the household's Custom rules, and the list the move from AdGuard
--       made of the admin's custom rules), edited under Custom rules.
--   allowlist: every rule counts as an exception, whatever its syntax
--       (what adblock tools call an "allowlist").
--   builtin: seeded by defaults/seed_defaults.py; can be turned off, not
--       deleted. The one built-in without a url is Custom rules
--       (common/filter_lists.CustomRulesList), which a restore also keeps.
--   rules_version: random stamp replaced when the compiled rules change;
--       both compiled files' headers carry it.
--   skipped_by: the lines the compile skipped, counted by reason (a JSON
--       object, common/filter_lists.SkipCounts); skipped_count is their sum.
--   excluded_count: lines a !#if condition left out (not skips).
CREATE TABLE IF NOT EXISTS filter_lists (
    id             INTEGER PRIMARY KEY,
    name           TEXT UNIQUE NOT NULL,
    url            TEXT UNIQUE,
    rules_text     TEXT,
    enabled        INTEGER NOT NULL DEFAULT 1,
    allowlist      INTEGER NOT NULL DEFAULT 0,
    builtin        INTEGER NOT NULL DEFAULT 0,
    rule_count     INTEGER NOT NULL DEFAULT 0,
    skipped_count  INTEGER NOT NULL DEFAULT 0,
    skipped_by     TEXT NOT NULL DEFAULT '{}',
    excluded_count INTEGER NOT NULL DEFAULT 0,
    last_synced_at TEXT,
    last_error     TEXT,
    last_hash      TEXT,
    rules_version  INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL,
    CHECK (url IS NOT NULL OR rules_text IS NOT NULL)
);

-- Names OptiGate's DNS server answers itself for devices (docs/features/dns-filtering.md,
-- "Local names"): the admin's own records (a NAS, a printer), added in Settings -> Network.
--   name: an exact host, or "*.example.home" for every name under
--       example.home (not example.home itself); lower case, no trailing dot.
--   answer: an IPv4 address (an A answer) or a host name (a CNAME).
-- controller/dns_policy.py writes them into policy.json after OptiGate's own hostname.
CREATE TABLE IF NOT EXISTS dns_local_names (
    id         INTEGER PRIMARY KEY,
    name       TEXT UNIQUE NOT NULL,
    answer     TEXT NOT NULL,
    note       TEXT,
    created_at TEXT NOT NULL
);

-- The blocked-services catalog (common/service_catalog.py): downloaded by
-- the controller with the filter lists, replaced whole by each good
-- download, never backed up. rules_json is the service's rules as listed
-- (a JSON list of texts); ServiceRule reads them as category entries.
CREATE TABLE IF NOT EXISTS service_catalog (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    group_id   TEXT NOT NULL,
    rules_json TEXT NOT NULL
);
"""


# The WAL file is cut back to this size after a checkpoint; without a
# limit it stays at its high-water mark after a big list sync (internal #166).
JOURNAL_SIZE_LIMIT_BYTES = 64 * 1024 * 1024


def get_conn(durable: bool = False) -> sqlite3.Connection:
    """`durable` is for an admin's edits: every commit is synced to disk
    (synchronous=FULL). Everything else (logs, health stamps, discovery)
    uses NORMAL: a power cut can lose the last commits, never corrupt
    the database, and no commit waits on an fsync while it holds the
    write lock (internal #166)."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5.0, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA synchronous={'FULL' if durable else 'NORMAL'}")
    conn.execute(f"PRAGMA journal_size_limit={JOURNAL_SIZE_LIMIT_BYTES}")
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection | None = None) -> None:
    owns_conn = conn is None
    conn = conn or get_conn()
    try:
        conn.executescript(SCHEMA)
        # Each integration folder's own tables (common/integration_folders.py).
        for schema in integration_folders.FOLDERS.files("schema.sql"):
            conn.executescript(schema.read_text(encoding="utf-8"))
        _apply_migrations(conn)
        row = conn.execute("PRAGMA database_list").fetchone()
        if row and row[2]:
            _INITIALISED[row[2]] = conn.execute("PRAGMA schema_version").fetchone()[0]
    finally:
        if owns_conn:
            conn.close()


# Database files this process has already run init_db() on, with the
# schema_version SQLite reported right after: see init_db_once().
_INITIALISED: dict[str, int] = {}


def init_db_once(conn: sqlite3.Connection) -> None:
    """init_db(), skipped when this process already ran it on the same
    database file and its schema hasn't changed since.

    For the controller's background tasks: each opens its own connection
    and used to run init_db() on it, so a controller start ran it a dozen
    times at once (main() already runs it first). Every run takes the
    write lock for its migration checks on a large database, and the last
    in line waited past busy_timeout: "database is locked" warnings on
    every start, worse after a Docker update restarted every container at
    once (production, 2026-10-02). schema_version changes with any schema
    change, so a file that was recreated or changed by another process is
    set up again. A database with no file (":memory:") always is."""
    row = conn.execute("PRAGMA database_list").fetchone()
    path = row[2] if row else ""
    if path and _INITIALISED.get(path) == conn.execute("PRAGMA schema_version").fetchone()[0]:
        return
    init_db(conn)
    if path:
        _INITIALISED[path] = conn.execute("PRAGMA schema_version").fetchone()[0]


def _apply_migrations(conn: sqlite3.Connection) -> None:
    """Every migration this database hasn't had: the core schema's, then
    each integration folder's (its migrate.py's MIGRATIONS), then the
    policy-generation triggers if they aren't current. Nothing pending
    means nothing is written, so no write lock is taken."""
    MigrationRunner(MIGRATIONS, CoreVersion()).run(conn)

    for name, module in integration_folders.FOLDERS.modules("migrate"):
        MigrationRunner(module.MIGRATIONS, FolderVersion(name)).run(conn)

    if not _generation_triggers_current(conn):
        with transaction(conn):
            _ensure_generation_triggers(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    """Migration 1's checks in their own BEGIN IMMEDIATE, whatever the
    database's number: the migration tests run them on a database that
    is already past it."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        _migrate_locked(conn)
    except BaseException:
        conn.rollback()
        raise
    else:
        conn.commit()


def _migrate_locked(conn: sqlite3.Connection) -> None:
    """Migration 1: every schema change from before numbered migrations
    (internal #185). A database at number 0 can be of any age, so each check
    stays idempotent and order-free. Runs inside its caller's BEGIN
    IMMEDIATE. A new change is a new Migration in MIGRATIONS, not a
    line here."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(access_log)")}
    if "approval_requested_at" not in columns:
        conn.execute("ALTER TABLE access_log ADD COLUMN approval_requested_at TEXT")
    if "device_id" not in columns:
        conn.execute("ALTER TABLE access_log ADD COLUMN device_id INTEGER")
    if "ip_address" not in columns:
        conn.execute("ALTER TABLE access_log ADD COLUMN ip_address TEXT")

    device_columns = {row["name"] for row in conn.execute("PRAGMA table_info(devices)")}
    if "last_seen_at" not in device_columns:
        conn.execute("ALTER TABLE devices ADD COLUMN last_seen_at TEXT")
    if "quarantined_at" not in device_columns:
        conn.execute("ALTER TABLE devices ADD COLUMN quarantined_at TEXT")
    if "pending_dismissed_at" not in device_columns:
        # A "Dismiss" action for the "Devices awaiting login" card that
        # does nothing except hide that one device from the card until
        # it's genuinely active again (a new network binding or
        # captive-portal login attempt) -- deliberately not the same as
        # Bypass/ignore, which are real policy changes. See
        # dashboard.py's dismiss_pending_device() and the
        # pending_devices query in devices() for how this is read back.
        conn.execute("ALTER TABLE devices ADD COLUMN pending_dismissed_at TEXT")

    # interception_runtime is itself a newer table, so an existing older
    # database won't have it at all yet -- CREATE TABLE IF NOT EXISTS
    # above handles that case. This only covers columns added to
    # interception_runtime after ITS initial release, same idempotent
    # pattern as devices above. No CHECK constraint on the migrated
    # nft_mode column (SQLite's ADD COLUMN support for inline CHECK is
    # version-fragile) -- unlike a fresh database, an existing one won't
    # enforce it at the schema level; application code is still expected
    # to only write the three valid values.
    runtime_columns = {row["name"] for row in conn.execute("PRAGMA table_info(interception_runtime)")}
    if runtime_columns and "desired_policy_json" not in runtime_columns:
        conn.execute("ALTER TABLE interception_runtime ADD COLUMN desired_policy_json TEXT")
    if runtime_columns and "nft_mode" not in runtime_columns:
        conn.execute("ALTER TABLE interception_runtime ADD COLUMN nft_mode TEXT NOT NULL DEFAULT 'stopped'")
    if runtime_columns and "nft_last_healthy_at" not in runtime_columns:
        conn.execute("ALTER TABLE interception_runtime ADD COLUMN nft_last_healthy_at TEXT")
    if runtime_columns and "nft_fail_reason" not in runtime_columns:
        conn.execute("ALTER TABLE interception_runtime ADD COLUMN nft_fail_reason TEXT")
    if runtime_columns and "sni_router_mode" not in runtime_columns:
        conn.execute("ALTER TABLE interception_runtime ADD COLUMN sni_router_mode TEXT NOT NULL DEFAULT 'stopped'")
    if runtime_columns and "sni_router_last_healthy_at" not in runtime_columns:
        conn.execute("ALTER TABLE interception_runtime ADD COLUMN sni_router_last_healthy_at TEXT")
    if runtime_columns and "sni_router_fail_reason" not in runtime_columns:
        conn.execute("ALTER TABLE interception_runtime ADD COLUMN sni_router_fail_reason TEXT")
    for column in ("last_reported_at", "nft_last_reported_at", "sni_router_last_reported_at"):
        if runtime_columns and column not in runtime_columns:
            conn.execute(f"ALTER TABLE interception_runtime ADD COLUMN {column} TEXT")  # internal #119

    # internal #214, slice 3: the peer's forwarding, computed by the controller.
    peer_columns = {row["name"] for row in conn.execute("PRAGMA table_info(tunnel_peers)")}
    if peer_columns and "policy" not in peer_columns:
        conn.execute("ALTER TABLE tunnel_peers ADD COLUMN policy TEXT NOT NULL DEFAULT 'blocked'")
    if peer_columns and "alerted_at" not in peer_columns:
        conn.execute("ALTER TABLE tunnel_peers ADD COLUMN alerted_at TEXT")
    if peer_columns and "last_endpoint" not in peer_columns:
        conn.execute("ALTER TABLE tunnel_peers ADD COLUMN last_endpoint TEXT")
    if peer_columns and "acknowledged_at" not in peer_columns:
        conn.execute("ALTER TABLE tunnel_peers ADD COLUMN acknowledged_at TEXT")

    # internal #214 Phase 2: the alert that a managed phone's protection is off.
    managed_columns = {row["name"] for row in conn.execute("PRAGMA table_info(managed_devices)")}
    if managed_columns and "protection_alerted_at" not in managed_columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN protection_alerted_at TEXT")
    # Slice 5: whether the phone may count the time apps are open.
    if managed_columns and "usage_access" not in managed_columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN usage_access INTEGER")
    # internal #449/#448: a parent paused or locked the phone.
    if managed_columns and "hold" not in managed_columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN hold TEXT CHECK (hold IN ('pause', 'lock'))")
        conn.execute("ALTER TABLE managed_devices ADD COLUMN hold_at TEXT")
    # internal #484: the secret behind the phone's parent code.
    if managed_columns and "parent_secret" not in managed_columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN parent_secret TEXT")
    if managed_columns and "screen_time_off_until" not in managed_columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN screen_time_off_until TEXT")
    # internal #532: location sharing, per phone.
    if managed_columns and "location_sharing" not in managed_columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN location_sharing INTEGER NOT NULL DEFAULT 0")
        conn.execute("ALTER TABLE managed_devices ADD COLUMN location_unlocked INTEGER NOT NULL DEFAULT 0")
    # internal #532: Locate now and the held connection.
    if managed_columns and "locate_requested_ms" not in managed_columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN locate_requested_ms INTEGER")
        conn.execute("ALTER TABLE managed_devices ADD COLUMN last_wait_ms INTEGER NOT NULL DEFAULT 0")
    # internal #549: a parent opened USB debugging for an hour.
    if managed_columns and "debugging_until" not in managed_columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN debugging_until TEXT")
    # internal #483: a parent took added time back.
    extra_columns = {row["name"] for row in conn.execute("PRAGMA table_info(extra_time)")}
    if extra_columns and "taken_back_at" not in extra_columns:
        conn.execute("ALTER TABLE extra_time ADD COLUMN taken_back_at TEXT")
    # Time a parent added on the phone itself.
    if extra_columns and "added_on_phone" not in extra_columns:
        conn.execute("ALTER TABLE extra_time ADD COLUMN added_on_phone INTEGER NOT NULL DEFAULT 0")

    # schedule_overrides is itself a newer table, so CREATE TABLE IF NOT
    # EXISTS above already covers an existing older database. This only
    # covers the new column added to the pre-existing schedules table
    # alongside it.
    schedule_columns = {row["name"] for row in conn.execute("PRAGMA table_info(schedules)")}
    if schedule_columns and "is_fallback" not in schedule_columns:
        conn.execute("ALTER TABLE schedules ADD COLUMN is_fallback INTEGER NOT NULL DEFAULT 0")
    if "days_of_week" in schedule_columns:
        # internal #29: each schedule's one window moves into schedule_windows,
        # so every existing schedule keeps its exact meaning. DROP COLUMN
        # (SQLite 3.35+, every image here has 3.40) rather than a table
        # rebuild: dropping and recreating `schedules` would cascade-delete
        # every schedule_* child row under foreign_keys=ON.
        conn.execute(
            "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
            "SELECT id, days_of_week, start_time, end_time FROM schedules"
        )
        for column in ("days_of_week", "start_time", "end_time"):
            conn.execute(f"ALTER TABLE schedules DROP COLUMN {column}")

    group_columns = {row["name"] for row in conn.execute("PRAGMA table_info(groups)")}
    if group_columns and "ignored" not in group_columns:
        conn.execute("ALTER TABLE groups ADD COLUMN ignored INTEGER NOT NULL DEFAULT 0")
    if group_columns and "bypass_login" not in group_columns:
        conn.execute("ALTER TABLE groups ADD COLUMN bypass_login INTEGER NOT NULL DEFAULT 0")

    binding_columns = {row["name"] for row in conn.execute("PRAGMA table_info(device_bindings)")}
    if binding_columns and "hostname" not in binding_columns:
        # controller/mdns_lookup.py's best-effort mDNS reverse-PTR
        # result -- see this column's own schema comment above for why
        # it's display-only.
        conn.execute("ALTER TABLE device_bindings ADD COLUMN hostname TEXT")
    if binding_columns and "last_confirmed_at" not in binding_columns:
        # See this column's own schema comment above (internal #39).
        conn.execute("ALTER TABLE device_bindings ADD COLUMN last_confirmed_at TEXT")

    category_columns = {row["name"] for row in conn.execute("PRAGMA table_info(categories)")}
    if category_columns and "last_subscription_hash" not in category_columns:
        # See this column's own schema comment above.
        conn.execute("ALTER TABLE categories ADD COLUMN last_subscription_hash TEXT")
    if category_columns and "domains_version" not in category_columns:
        # See this column's own schema comment above. Every existing list gets
        # a stamp, so the first export writes it.
        conn.execute("ALTER TABLE categories ADD COLUMN domains_version INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE categories SET domains_version = (random() & 9223372036854775807)")
    if category_columns and "service_id" not in category_columns:
        # See these columns' own schema comments above.
        conn.execute("ALTER TABLE categories ADD COLUMN service_id TEXT")
    if category_columns and "service_enabled" not in category_columns:
        conn.execute("ALTER TABLE categories ADD COLUMN service_enabled INTEGER NOT NULL DEFAULT 1")
    if category_columns:
        # Here, not in SCHEMA: SCHEMA runs before an upgraded database has the column. NULLs are
        # distinct, so every ordinary category fits; a second category for one service is refused.
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_categories_service ON categories(service_id)")

    domain_columns = {row["name"] for row in conn.execute("PRAGMA table_info(domains)")}
    if domain_columns and "protected" not in domain_columns:
        # See this column's own schema comment above. Existing rows
        # default to 0 (unprotected) -- defaults/seed_defaults.py's
        # seed() backfills 1 onto its own known infrastructure patterns
        # the next time the proxy container starts, the same way it
        # already owns those patterns' notes.
        conn.execute("ALTER TABLE domains ADD COLUMN protected INTEGER NOT NULL DEFAULT 0")

    user_columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
    if user_columns and "paused_at" not in user_columns:
        # See this column's own schema comment above (internal #42).
        conn.execute("ALTER TABLE users ADD COLUMN paused_at TEXT")

    access_log_columns = {row["name"] for row in conn.execute("PRAGMA table_info(access_log)")}
    if access_log_columns and "block_source" not in access_log_columns:
        # See this column's own schema comment above.
        conn.execute("ALTER TABLE access_log ADD COLUMN block_source TEXT")
    if access_log_columns and "asked_from_kids" not in access_log_columns:
        conn.execute("ALTER TABLE access_log ADD COLUMN asked_from_kids INTEGER NOT NULL DEFAULT 0")
        conn.execute("ALTER TABLE access_log ADD COLUMN approval_answer TEXT")
        conn.execute("ALTER TABLE access_log ADD COLUMN approval_answered_at TEXT")

    # YouTube integration (the internal design notes, internal #139). See
    # these columns' own schema comments above.
    user_columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
    if user_columns:
        if "youtube_stage" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN youtube_stage TEXT")
        if "yt_include_shorts" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN yt_include_shorts INTEGER NOT NULL DEFAULT 0")
        if "yt_search_enabled" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN yt_search_enabled INTEGER NOT NULL DEFAULT 0")
        if "yt_search_daily_limit" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN yt_search_daily_limit INTEGER NOT NULL DEFAULT 10")
        if "yt_search_bonus" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN yt_search_bonus INTEGER NOT NULL DEFAULT 0")
        if "yt_search_bonus_day" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN yt_search_bonus_day TEXT")
        if "kids_alerts" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN kids_alerts INTEGER NOT NULL DEFAULT 0")
        if "dns_pin_enforce" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN dns_pin_enforce INTEGER NOT NULL DEFAULT 0")
        if "app_approvals" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN app_approvals INTEGER NOT NULL DEFAULT 1")

    # Per-person SafeSearch (see the column's schema comment). Existing rows start NULL (inherit),
    # which the CHECK accepts; SQLite enforces it on every later write.
    user_columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
    if user_columns and "safesearch" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN safesearch TEXT CHECK (safesearch IN ('on', 'off'))")

    # Each filter list's skipped lines by reason and its lines left out by !#if (see the columns' schema
    # comment). Existing rows read as none until the controller next compiles them, at its start.
    filter_list_columns = {row["name"] for row in conn.execute("PRAGMA table_info(filter_lists)")}
    if filter_list_columns and "skipped_by" not in filter_list_columns:
        conn.execute("ALTER TABLE filter_lists ADD COLUMN skipped_by TEXT NOT NULL DEFAULT '{}'")
    if filter_list_columns and "excluded_count" not in filter_list_columns:
        conn.execute("ALTER TABLE filter_lists ADD COLUMN excluded_count INTEGER NOT NULL DEFAULT 0")
    channel_columns = {row["name"] for row in conn.execute("PRAGMA table_info(yt_channels)")}
    if channel_columns and "include_shorts" not in channel_columns:
        conn.execute("ALTER TABLE yt_channels ADD COLUMN include_shorts INTEGER NOT NULL DEFAULT 0")
    if channel_columns and "include_videos" not in channel_columns:
        conn.execute("ALTER TABLE yt_channels ADD COLUMN include_videos INTEGER NOT NULL DEFAULT 1")
    if channel_columns and "banner_url" not in channel_columns:
        conn.execute("ALTER TABLE yt_channels ADD COLUMN banner_url TEXT")
    if channel_columns and "include_live" not in channel_columns:
        conn.execute("ALTER TABLE yt_channels ADD COLUMN include_live INTEGER NOT NULL DEFAULT 0")
    video_columns = {row["name"] for row in conn.execute("PRAGMA table_info(yt_videos)")}
    if video_columns and "description" not in video_columns:
        conn.execute("ALTER TABLE yt_videos ADD COLUMN description TEXT")
    if video_columns and "live_state" not in video_columns:
        conn.execute(
            "ALTER TABLE yt_videos ADD COLUMN live_state TEXT CHECK (live_state IN ('live', 'upcoming', 'ended'))"
        )
    if video_columns and "live_starts_at" not in video_columns:
        conn.execute("ALTER TABLE yt_videos ADD COLUMN live_starts_at TEXT")
    request_columns = {row["name"] for row in conn.execute("PRAGMA table_info(yt_requests)")}
    if request_columns and "kid_dismissed" not in request_columns:
        conn.execute("ALTER TABLE yt_requests ADD COLUMN kid_dismissed INTEGER NOT NULL DEFAULT 0")
    if request_columns and "declined_by_block" not in request_columns:
        conn.execute("ALTER TABLE yt_requests ADD COLUMN declined_by_block INTEGER NOT NULL DEFAULT 0")
    _migrate_yt_live_requests(conn)
    _migrate_yt_live_access(conn)
    _migrate_yt_search_links(conn)
    _migrate_covering_indexes(conn)
    _migrate_retired_columns(conn)
    device_columns = {row["name"] for row in conn.execute("PRAGMA table_info(devices)")}
    if device_columns and "dns_pin_enforce" not in device_columns:
        conn.execute("ALTER TABLE devices ADD COLUMN dns_pin_enforce INTEGER NOT NULL DEFAULT 0")
    _seed_dns_pin_expected(conn)

    # system_events.severity gains 'info': the app-level
    # _VALID_SEVERITIES check in common/system_events.py runs before the
    # INSERT, but the old CHECK would still refuse it on a database made
    # before this migration.
    _widen_check(conn, "system_events", "'info'")

    # defaults/seed_defaults.py's CRUNCHYROLL_PATHS dropped its two
    # blanket domain_paths rules (`^/playback/v[0-9]+/`,
    # `^/content/v[0-9]+/`) -- see that list's own long comment for the
    # full writeup: they blanket-allow any request under either prefix
    # that common/cr_urls.py's classifier doesn't specifically
    # recognize, regardless of show ownership. But seed_defaults.seed()'s
    # own INSERT OR IGNORE is additive-only (deliberately never touches a
    # row an earlier run already inserted, see that module's docstring)
    # (the proxy entrypoint runs it on every start, but it never removes a
    # row) -- so an existing database keeps both
    # dangerous rows forever unless something removes them. This does
    # that here, in the one place that DOES run automatically on every
    # startup: deletes ONLY those two exact literal patterns (never a
    # fuzzy/prefix match, so a genuinely different admin-added rule that
    # happens to share a substring is untouched) off the Crunchyroll
    # domain specifically, then seeds the two narrower replacements via
    # the same INSERT OR IGNORE idiom. Idempotent -- safe on every
    # startup, on any existing database, in any order relative to the
    # other checks in this function.
    cr_domain = conn.execute("SELECT id FROM domains WHERE pattern = 'crunchyroll\\.com'").fetchone()
    if cr_domain:
        conn.execute(
            "DELETE FROM domain_paths WHERE domain_id = ? AND pattern IN (?, ?)",
            (cr_domain["id"], r"^/playback/v[0-9]+/", r"^/content/v[0-9]+/"),
        )
        for pattern in (
            r"^/content/v[0-9]+/discover/(?!up_next/)",
            r"^/content/v[0-9]+/[^/]+/watchlist",
        ):
            conn.execute(
                "INSERT OR IGNORE INTO domain_paths (domain_id, pattern) VALUES (?, ?)",
                (cr_domain["id"], pattern),
            )

    # Day-one seed for the Categories page's "Add category from catalog"
    # picker (category_catalog table, see its own schema comment above)
    # -- only fires when the table is genuinely empty, so a fresh
    # install has something to search immediately without waiting for
    # common/category_catalog_sync.py's own periodic background refresh
    # to complete first. Never re-seeds over already-live-refreshed data
    # (an "empty" table only happens once, before that first successful
    # sync) -- this is a one-time bootstrap, not a standing source of
    # truth the live sync has to fight.
    catalog_count = conn.execute("SELECT COUNT(*) AS c FROM category_catalog").fetchone()["c"]
    if catalog_count == 0:
        snapshot_path = Path(__file__).resolve().parent / "data" / "v2fly_category_catalog.tsv"
        try:
            snapshot_text = snapshot_path.read_text(encoding="utf-8")
        except OSError:
            snapshot_text = ""
        now = now_iso()
        rows = []
        for line in snapshot_text.splitlines():
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            slug, display_name, file_path = parts[0], parts[1], parts[2]
            region = parts[3] if len(parts) > 3 and parts[3] else None
            rows.append((slug, display_name, file_path, region, now))
        if rows:
            conn.executemany(
                "INSERT OR IGNORE INTO category_catalog (slug, display_name, file_path, region, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                rows,
            )

    # Backfills is_authenticated=1 for any device assigned to a user/group
    # before that assignment started implying authentication -- no code
    # path in this app assigns a user/group while leaving
    # is_authenticated=0, so once every pre-fix row is caught up this
    # becomes a permanent no-op. Never overwrites an admin's later choice
    # to actually un-assign (clears user_id/group_id) or ignore/bypass a
    # device.
    conn.execute(
        "UPDATE devices SET is_authenticated = 1 "
        "WHERE is_authenticated = 0 AND (user_id IS NOT NULL OR group_id IS NOT NULL)"
    )

    # category_overrides is retired as an admin-facing approval mechanism
    # (2026-09-18) -- controller/dns_rules.py's CategoryExceptions
    # now consults adguard_allowlist directly instead, which works across
    # every category a domain happens to be in, not just the one an
    # override was manually added to (the exact "add it to 5 different
    # categories by hand" workflow an override required). This ports any
    # pre-existing override into an equivalent global adguard_allowlist row
    # -- category_overrides never had any per-user/group/device scoping of
    # its own, so is_global is the only faithful equivalent -- then clears
    # the table so it stops being a second, silently-inert copy of the same
    # decision. `INSERT OR IGNORE` against adguard_allowlist's own UNIQUE
    # pattern: a domain already separately approved keeps its existing row
    # untouched. re.escape() matches the exact convention
    # dashboard.py's approve_from_report() already uses for every other
    # adguard_allowlist insert -- category_overrides.pattern is stored as
    # whatever an admin typed into the (now-removed) "Add exception" form,
    # a plain domain, never pre-escaped (see dns_rules.CategoryCoverage's
    # own docstring on this exact distinction). Only ever does real work
    # once, the first startup after this migration ships -- nothing writes
    # to category_overrides anymore, so the table stays empty afterward and
    # this becomes a permanent no-op, same as every other migration here.
    for row in conn.execute("SELECT category_id, pattern, note, created_at FROM category_overrides").fetchall():
        conn.execute(
            "INSERT OR IGNORE INTO adguard_allowlist (pattern, is_global, note, created_at) VALUES (?, 1, ?, ?)",
            (re.escape(row["pattern"]), row["note"] or "Migrated from a category exception", row["created_at"]),
        )
        # The entry this override hid is back in the category's list.
        bump_category_domains_version(conn, row["category_id"])
    conn.execute("DELETE FROM category_overrides")

    allowlist_columns = {row["name"] for row in conn.execute("PRAGMA table_info(adguard_allowlist)")}
    if "allowlist_group_id" not in allowlist_columns:
        conn.execute(
            "ALTER TABLE adguard_allowlist ADD COLUMN allowlist_group_id INTEGER "
            "REFERENCES allowlist_groups(id) ON DELETE SET NULL"
        )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_adguard_allowlist_group ON adguard_allowlist(allowlist_group_id)"
    )
    session_columns = {row["name"] for row in conn.execute("PRAGMA table_info(admin_sessions)")}
    if "admin_peer_id" not in session_columns:
        # See this column's own schema comment above (internal #247).
        conn.execute(
            "ALTER TABLE admin_sessions ADD COLUMN admin_peer_id INTEGER "
            "REFERENCES admin_peers(id) ON DELETE CASCADE"
        )
    if "away_at" not in session_columns:
        conn.execute("ALTER TABLE admin_sessions ADD COLUMN away_at TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_admin_sessions_peer ON admin_sessions(admin_peer_id)")
    _migrate_allowlist_notes_to_groups(conn)
    _migrate_curated_allowlist_grants(conn)
    escape_legacy_dot_patterns(conn)
    anchor_bare_root_path_rules(conn)
    _adopt_crunchyroll_switch(conn)
    _gather_planner_statistics_once(conn)
    _delete_retired_dns_settings(conn)


# The core schema's migrations, numbered from 1 (internal #185). Append only:
# a number, once released, never changes meaning.
def _add_safety_scan(conn: sqlite3.Connection) -> None:
    """internal #534: safety scanning, per phone. Also for a database that took
    migration 1 before these columns were part of it."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(managed_devices)")}

    if columns and "safety_scan" not in columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN safety_scan INTEGER NOT NULL DEFAULT 0")

    if columns and "safety_changed_ms" not in columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN safety_changed_ms INTEGER")


def _add_safety_alert(conn: sqlite3.Connection) -> None:
    """internal #534: the parents' alert that safety scanning can't fully work."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(managed_devices)")}

    for column in ("safety_alerted_at", "safety_acknowledged_at"):
        if columns and column not in columns:
            conn.execute(f"ALTER TABLE managed_devices ADD COLUMN {column} TEXT")


def _add_safety_findings(conn: sqlite3.Connection) -> None:
    """internal #534 slice 2e: the phone's own id for each alert, so one sent
    twice is kept once; the parent's false-alarm mark; when it was first
    opened (the banner shows unopened new alerts); whether a deletion was
    pushed yet, and when deletions were last pushed (at most one push an
    hour per phone)."""
    alerts = {row["name"] for row in conn.execute("PRAGMA table_info(managed_safety_alerts)")}

    if alerts:
        for column, kind in (("phone_alert_id", "TEXT"), ("false_alarm", "INTEGER NOT NULL DEFAULT 0"),
                             ("opened_at", "TEXT"), ("pushed", "INTEGER NOT NULL DEFAULT 0")):
            if column not in alerts:
                conn.execute(f"ALTER TABLE managed_safety_alerts ADD COLUMN {column} {kind}")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_managed_safety_alerts_phone_id "
            "ON managed_safety_alerts(managed_device_id, phone_alert_id)",
        )

    devices = {row["name"] for row in conn.execute("PRAGMA table_info(managed_devices)")}

    if devices and "safety_deletions_pushed_at" not in devices:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN safety_deletions_pushed_at TEXT")


def _add_quiet_safety_alerts(conn: sqlite3.Connection) -> None:
    """internal #534 step 3: an alert of a category a parent has listed only."""
    alerts = {row["name"] for row in conn.execute("PRAGMA table_info(managed_safety_alerts)")}

    if alerts and "quiet" not in alerts:
        conn.execute("ALTER TABLE managed_safety_alerts ADD COLUMN quiet INTEGER NOT NULL DEFAULT 0")


def _add_safety_transcripts(conn: sqlite3.Connection) -> None:
    """internal #534 step 4d: where a stored video's transcript is, how many times
    the worker tried it, and what an alert's video was heard to say."""
    media = {row["name"] for row in conn.execute("PRAGMA table_info(managed_safety_media)")}

    if media:
        for column, kind in (("transcript", "TEXT"), ("transcript_tries", "INTEGER NOT NULL DEFAULT 0")):
            if column not in media:
                conn.execute(f"ALTER TABLE managed_safety_media ADD COLUMN {column} {kind}")

    alerts = {row["name"] for row in conn.execute("PRAGMA table_info(managed_safety_alerts)")}

    if alerts and "heard" not in alerts:
        conn.execute("ALTER TABLE managed_safety_alerts ADD COLUMN heard TEXT")


def _add_search_push(conn: sqlite3.Connection) -> None:
    """internal #535: whether a phone's search alerts push."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(managed_devices)")}

    if columns and "safety_push_searches" not in columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN safety_push_searches INTEGER NOT NULL DEFAULT 0")


def _add_schedule_app_mode(conn: sqlite3.Connection) -> None:
    """internal #718: whether a schedule's phone apps are paused or the only ones that work."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(schedules)")}

    if columns and "app_mode" not in columns:
        conn.execute("ALTER TABLE schedules ADD COLUMN app_mode TEXT NOT NULL DEFAULT 'pause' "
                     "CHECK (app_mode IN ('pause', 'only'))")


def _add_checkins_alert(conn: sqlite3.Connection) -> None:
    """The alert that a managed phone stopped checking in (controller/managed_checkins.py)."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(managed_devices)")}

    if columns and "checkins_alerted_at" not in columns:
        conn.execute("ALTER TABLE managed_devices ADD COLUMN checkins_alerted_at TEXT")


def _add_still_intercepting(conn: sqlite3.Connection) -> None:
    """internal #771: whether devices are still intercepted while the controller reports fail_open."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(interception_runtime)")}

    if columns and "still_intercepting" not in columns:
        conn.execute("ALTER TABLE interception_runtime ADD COLUMN still_intercepting INTEGER "
                     "CHECK (still_intercepting IN (0, 1))")


def _add_needs_owner(conn: sqlite3.Connection) -> None:
    """internal #771: whether a device lost its child or group and nobody has said whose it is since."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(devices)")}

    if columns and "needs_owner" not in columns:
        conn.execute("ALTER TABLE devices ADD COLUMN needs_owner INTEGER NOT NULL DEFAULT 0")


def _add_access_log_lookups(conn: sqlite3.Connection) -> None:
    """internal #463: indexes for the access_log lookups that read the whole
    table. The Kids Dashboard asks for each recent block whether a parent
    said no in the last week, every 60 s per device, and the Report names
    a show on every row with its id. Both partial, so they hold only the
    answered rows and the rows with a show."""
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_access_log_answered ON access_log(approval_answered_at) "
        "WHERE approval_answer IS NOT NULL"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_access_log_series ON access_log(series_id) WHERE series_id IS NOT NULL"
    )


class IdsNeverReused:
    """Rebuilds a table whose id tables without a foreign key keep after
    its row is deleted: SQLite gave the highest deleted id to the next new
    row, which then took over the old one's history. The counter starts
    past every id still named in a `reference` column."""

    def __init__(self, table: str, reference: str) -> None:
        self._table = table
        self._reference = reference

    def apply(self, conn: sqlite3.Connection) -> None:
        stored = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (self._table,)).fetchone()
        if "AUTOINCREMENT" in stored["sql"]:
            return

        TableRebuild(self._table, table_create_sql(self._table)).apply(conn)

        conn.execute("DELETE FROM sqlite_sequence WHERE name = ?", (self._table,))
        conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (self._table, self._highest_used(conn)))

    def _highest_used(self, conn: sqlite3.Connection) -> int:
        highest = conn.execute(f"SELECT COALESCE(MAX(id), 0) FROM {self._table}").fetchone()[0]
        naming = conn.execute(
            "SELECT m.name FROM sqlite_master m, pragma_table_info(m.name) c "
            "WHERE m.type = 'table' AND c.name = ?", (self._reference,)
        ).fetchall()

        for (table,) in naming:
            named = conn.execute(f'SELECT COALESCE(MAX({self._reference}), 0) FROM "{table}"').fetchone()[0]
            highest = max(highest, named)

        return highest


def _never_reuse_ids(conn: sqlite3.Connection) -> None:
    IdsNeverReused("users", "user_id").apply(conn)
    IdsNeverReused("devices", "device_id").apply(conn)


def _add_own_rule(conn: sqlite3.Connection) -> None:
    """internal #823: the parent's own rule for a site an integration is using (common/own_rule.py)."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(domains)")}

    if columns and "own_rule" not in columns:
        conn.execute("ALTER TABLE domains ADD COLUMN own_rule TEXT")


MIGRATIONS = (
    Migration(1, "every schema change from before numbered migrations", _migrate_locked),
    Migration(2, "managed_devices gains safety_scan and safety_changed_ms", _add_safety_scan),
    Migration(3, "managed_devices gains safety_alerted_at and safety_acknowledged_at", _add_safety_alert),
    Migration(4, "managed_safety_alerts gains the phone's id, false_alarm and opened_at; deletion pushes",
              _add_safety_findings),
    Migration(5, "managed_safety_alerts gains quiet", _add_quiet_safety_alerts),
    Migration(6, "managed_safety_media gains its transcript; managed_safety_alerts gains heard",
              _add_safety_transcripts),
    Migration(7, "managed_devices gains safety_push_searches", _add_search_push),
    Migration(8, "access_log gains indexes for answered requests and shows", _add_access_log_lookups),
    Migration(9, "schedules gains app_mode", _add_schedule_app_mode),
    Migration(10, "managed_devices gains checkins_alerted_at", _add_checkins_alert),
    Migration(11, "interception_runtime gains still_intercepting", _add_still_intercepting),
    Migration(12, "devices gains needs_owner", _add_needs_owner),
    Migration(13, "users and devices never use an id twice", _never_reuse_ids, rebuilds_parent=True),
    Migration(14, "domains gains own_rule", _add_own_rule),
)


# The tables common/policy_snapshot.py reads, and the settings it reads.
# Never a bulk table (category_domains, the logs, device_bindings,
# yt_videos): a trigger fires once per row.
GENERATION_TABLES = (
    "domains", "domain_paths", "user_domains", "group_domains", "device_domains",
    "adguard_allowlist", "user_adguard_allowlist", "group_adguard_allowlist", "device_adguard_allowlist",
    "category_users", "category_groups", "category_devices",
    "schedules", "schedule_categories", "schedule_users", "schedule_groups", "schedule_devices",
)
GENERATION_SETTINGS = ("local_network", "block_page_mode")

_GENERATION_BUMP = "UPDATE config_generation SET generation = generation + 1 WHERE singleton_id = 1;"


def _generation_trigger_sql() -> dict[str, str]:
    """Each trigger's name and its CREATE statement, as sqlite_master stores it."""
    triggers = {}

    for table in GENERATION_TABLES:
        for event in ("INSERT", "UPDATE", "DELETE"):
            name = f"{table}_generation_{event.lower()}"
            triggers[name] = f"CREATE TRIGGER {name} AFTER {event} ON {table} BEGIN {_GENERATION_BUMP} END"

    keys = ", ".join(f"'{key}'" for key in GENERATION_SETTINGS)
    conditions = {
        "INSERT": f"NEW.key IN ({keys})",
        "UPDATE": f"OLD.key IN ({keys}) OR NEW.key IN ({keys})",
        "DELETE": f"OLD.key IN ({keys})",
    }
    for event, condition in conditions.items():
        name = f"settings_generation_{event.lower()}"
        triggers[name] = (
            f"CREATE TRIGGER {name} AFTER {event} ON settings WHEN {condition} BEGIN {_GENERATION_BUMP} END"
        )

    return triggers


def _stored_generation_triggers(conn: sqlite3.Connection) -> dict[str, str]:
    return {
        row["name"]: row["sql"]
        for row in conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE '%_generation_%'")
    }


def _generation_triggers_current(conn: sqlite3.Connection) -> bool:
    """Read only: the config_generation row exists and every trigger reads
    as today's. Checked on every start, so a rebuilt table or a changed
    GENERATION_TABLES gets its triggers back without a migration."""
    row = conn.execute("SELECT 1 FROM config_generation WHERE singleton_id = 1").fetchone()
    stored = _stored_generation_triggers(conn)
    return row is not None and all(stored.get(name) == sql for name, sql in _generation_trigger_sql().items())


def _ensure_generation_triggers(conn: sqlite3.Connection) -> None:
    """The config_generation row and its triggers (internal #184), inside the
    caller's transaction. A trigger whose stored text differs from
    today's is replaced."""
    conn.execute(
        "INSERT OR IGNORE INTO config_generation (singleton_id, token, generation) "
        "VALUES (1, lower(hex(randomblob(8))), 0)"
    )
    stored = _stored_generation_triggers(conn)

    for name, sql in _generation_trigger_sql().items():
        if stored.get(name) == sql:
            continue
        conn.execute(f"DROP TRIGGER IF EXISTS {name}")
        conn.execute(sql)


def _adopt_crunchyroll_switch(conn: sqlite3.Connection) -> None:
    """Gives Crunchyroll's household switch its first value (internal #172). It
    used to be always on: every proxy start seeded its domain row. An
    install that has that row, or any approved show, is using it, so it
    is switched on, for every person (owner decision 2026-10-09): before
    the switch existed it restricted everyone, and a person left switched
    off would no longer be refused anything. Any other install starts
    with it off. Runs once: afterwards the setting exists and the admin's
    choices stand."""
    if conn.execute("SELECT 1 FROM settings WHERE key = 'crunchyroll_enabled'").fetchone() is not None:
        return
    in_use = conn.execute(
        "SELECT EXISTS(SELECT 1 FROM domains WHERE kind = 'crunchyroll') "
        "OR EXISTS(SELECT 1 FROM user_shows) AS used"
    ).fetchone()["used"]
    conn.execute("INSERT INTO settings (key, value) VALUES ('crunchyroll_enabled', ?)", ("1" if in_use else "0",))
    if in_use:
        conn.execute(
            "INSERT OR IGNORE INTO integration_people (integration, user_id) "
            "SELECT 'crunchyroll', id FROM users"
        )


def _gather_planner_statistics_once(conn: sqlite3.Connection) -> None:
    """One approximate ANALYZE for a database that has no statistics yet,
    so the planner stops guessing between indexes (internal #166). optimize()
    keeps them current afterwards."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_stat1'").fetchone() is not None:
        return

    conn.execute("PRAGMA analysis_limit=400")
    conn.execute("ANALYZE")


def optimize(conn: sqlite3.Connection) -> None:
    """Refreshes the planner statistics of tables that changed a lot.
    Cheap when nothing did; meant for an hourly background loop."""
    conn.execute("PRAGMA analysis_limit=400")
    conn.execute("PRAGMA optimize")


HOUSEHOLD_PAUSED_SETTING = "household_paused_at"
# The device that clicked "Pause the whole house", kept online so the admin
# can still reach the dashboard (and its Resume button) (internal #76).
HOUSEHOLD_PAUSE_EXEMPT_SETTING = "household_pause_exempt_device_id"


def household_paused(conn: sqlite3.Connection) -> bool:
    """Whether "Pause the whole house" is in effect. Stored as a setting,
    not only as each device's quarantined_at, so a device that appears
    during the pause is paused too (internal #42)."""
    return bool(get_setting(conn, HOUSEHOLD_PAUSED_SETTING, ""))


def bump_category_domains_version(conn: sqlite3.Connection, category_id: int | None = None) -> None:
    """Marks one category's entries (every category's, for None) as changed, so
    controller/dns_sets.py re-exports the DNS plugin's copy. Call it in the same transaction as
    the change; tests/test_category_domains_version.py fails for a writer that doesn't."""
    # Masked rather than abs(): random() can return -2**63, whose abs() overflows.
    if category_id is None:
        conn.execute("UPDATE categories SET domains_version = (random() & 9223372036854775807)")
    else:
        conn.execute("UPDATE categories SET domains_version = (random() & 9223372036854775807) WHERE id = ?", (category_id,))


@contextlib.contextmanager
def transaction(conn: sqlite3.Connection):
    """One all-or-nothing write: BEGIN IMMEDIATE, then COMMIT, or ROLLBACK
    if the block raises. get_conn() opens connections with
    isolation_level=None, so without this every statement autocommits on
    its own -- a multi-statement save that failed half-way left its
    delete-then-reinsert partly applied (internal #75)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def delete_in_chunks(
    conn: sqlite3.Connection, table: str, where: str, params: tuple = (), *, chunk_rows: int = 5000
) -> int:
    """`DELETE FROM table WHERE where`, `chunk_rows` at a time, each chunk
    its own commit, so a big delete never holds the write lock for long
    (internal #166). Returns the number of rows deleted. `table` and `where`
    are code, never user input; values go in `params`."""
    deleted = 0
    while True:
        removed = conn.execute(
            f"DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE {where} LIMIT ?)",
            (*params, chunk_rows),
        ).rowcount
        deleted += removed
        if removed < chunk_rows:
            return deleted


def relink_orphaned_bindings(conn: sqlite3.Connection) -> int:
    """Re-attaches every device_bindings row whose device_id is NULL to the
    `devices` row with the same MAC, if one exists. Returns how many rows
    were re-linked.

    device_bindings.device_id is ON DELETE SET NULL, so deleting a device
    orphans its bindings -- including every binding in the house on a
    backup restore, which deletes and re-inserts `devices`. Nothing re-linked
    them when a device with that MAC came back, so every intercepted IP was
    classified PREAUTH (portal for the whole household) and resolve_device()'s
    self-heal crashed on UNIQUE(mac_address) (internal #40)."""
    return conn.execute(
        """
        UPDATE device_bindings
        SET device_id = (SELECT d.id FROM devices d WHERE d.mac_address = device_bindings.mac_address)
        WHERE device_id IS NULL
          AND EXISTS (SELECT 1 FROM devices d WHERE d.mac_address = device_bindings.mac_address)
        """
    ).rowcount


def anchor_bare_root_path_rules(conn: sqlite3.Connection) -> None:
    """Rewrites path rules stored as `^/` to `^/$`. Approving a site's
    homepage stored `^/` before the dashboard's path_to_pattern() got its
    bare-root exception (2026-09-19), and `^/` matches the start of every
    path, so the rule opened the whole site: found live 2026-09-25, when
    asurascans.com let a kid read every comic. The fix only covered new
    rules. Idempotent, so it runs every startup and after a backup restore.
    If the domain already has `^/$`, the stale row is deleted instead."""
    for row in conn.execute("SELECT id FROM domain_paths WHERE pattern = '^/'").fetchall():
        try:
            conn.execute("UPDATE domain_paths SET pattern = '^/$' WHERE id = ?", (row["id"],))
        except sqlite3.IntegrityError:
            conn.execute("DELETE FROM domain_paths WHERE id = ?", (row["id"],))


def escape_legacy_dot_patterns(conn: sqlite3.Connection) -> None:
    """Rewrites admin-typed domain patterns stored before wildcard input
    (internal #26) with bare dots -- a regex "any character" -- to escaped
    ones (matching.escape_legacy_dots()), so what's enforced is exactly
    what the dashboard shows: `[a-z0-9-]*.fbcdn.net` also matched
    evilfbcdn.net while displaying as *.fbcdn.net. Only ever narrows a
    pattern to lookalike-free matching. Idempotent, so it runs every
    startup and after a backup restore (older backups carry old
    patterns). A pattern whose escaped form already exists as another row
    is left as it is; the dashboard shows it as a regex."""
    import matching  # not at module level: db.py is imported everywhere, matching is heavier

    for table, where in (
        ("domains", ""),
        ("adguard_allowlist", ""),
        ("category_domains", " WHERE source = 'manual'"),
    ):
        for row in conn.execute(f"SELECT id, pattern FROM {table}{where}").fetchall():
            escaped = matching.escape_legacy_dots(row["pattern"])
            if escaped is None:
                continue
            try:
                conn.execute(f"UPDATE {table} SET pattern = ? WHERE id = ?", (escaped, row["id"]))
            except sqlite3.IntegrityError:
                continue
            if table == "category_domains":
                category = conn.execute(
                    "SELECT category_id FROM category_domains WHERE id = ?", (row["id"],)
                ).fetchone()
                bump_category_domains_version(conn, category["category_id"])


def _allowlist_scope(conn: sqlite3.Connection, allowlist_id: int) -> tuple:
    """(is_global, user ids, group ids, device ids) of one adguard_allowlist
    entry, as comparable frozensets."""
    return (
        conn.execute("SELECT is_global FROM adguard_allowlist WHERE id = ?", (allowlist_id,)).fetchone()[0],
        frozenset(r[0] for r in conn.execute("SELECT user_id FROM user_adguard_allowlist WHERE allowlist_id = ?", (allowlist_id,))),
        frozenset(r[0] for r in conn.execute("SELECT group_id FROM group_adguard_allowlist WHERE allowlist_id = ?", (allowlist_id,))),
        frozenset(r[0] for r in conn.execute("SELECT device_id FROM device_adguard_allowlist WHERE allowlist_id = ?", (allowlist_id,))),
    )


CURATED_ALLOWLIST_MIGRATION_MARKER = "migration_gh45_curated_allowlist_grants"


def table_create_sql(table: str) -> str:
    """SCHEMA's CREATE TABLE statement for `table`."""
    columns = SCHEMA.split(f"CREATE TABLE IF NOT EXISTS {table} (", 1)[1].split("\n);", 1)[0]
    return f"CREATE TABLE {table} ({columns}\n)"


def _widen_check(conn: sqlite3.Connection, table: str, marker: str) -> None:
    """Rebuilds `table` to SCHEMA's definition when its stored CREATE text
    lacks `marker`, a value one of its CHECKs now accepts: SQLite can't
    widen a CHECK in place (no ALTER TABLE ... MODIFY CONSTRAINT).
    Detected from the stored text, so it runs once, and never on a
    database made from the schema above. SCHEMA's indexes for the table
    are made too, if the old table lacked any. Only for a table nothing
    references: this runs with foreign keys on (TableRebuild refuses
    otherwise). `table` is this module's name, never input."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
    if row is None or marker in row["sql"]:
        return

    TableRebuild(table, table_create_sql(table)).apply(conn)
    for index in re.findall(rf"CREATE (?:UNIQUE )?INDEX IF NOT EXISTS \w+ ON {table}\b[^;]*", SCHEMA):
        conn.execute(index)


def _migrate_yt_live_requests(conn: sqlite3.Connection) -> None:
    """yt_requests.kind gains 'live' (internal #310); the new columns come with
    the rebuild."""
    _widen_check(conn, "yt_requests", "'live'")


def _migrate_covering_indexes(conn: sqlite3.Connection) -> None:
    """Indexes that answer the busiest dashboard queries on their own
    (internal #360). idx_yt_videos_visible holds every column the Watch page
    filters and sorts on, and the admin's per-channel counts: about 30
    times faster for the channel list, 4 times for the Watch counts. The
    Report's idx_access_log_period (in the schema) replaces
    idx_access_log_ts."""
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_yt_videos_visible ON yt_videos"
        "(channel_id, is_short, live_state, embeddable, video_id, published_at, live_starts_at)"
    )
    conn.execute("DROP INDEX IF EXISTS idx_access_log_ts")


# The allow-list's starting entries (owner, 2026-10-01), from the
# report-only review: hit by devices, never resolved through DNS.
DNS_PIN_EXPECTED_SEED = (
    ("89.106.19.0/24", "Most likely the Bark parental app"),
    ("23.246.0.0/18", "Netflix video servers"),
    ("45.57.0.0/17", "Netflix video servers"),
)
DNS_PIN_EXPECTED_SEEDED_SETTING = "dns_pin_expected_seeded"


def _seed_dns_pin_expected(conn: sqlite3.Connection) -> None:
    """Once per database, so an entry the admin deletes stays deleted."""
    if conn.execute("SELECT 1 FROM settings WHERE key = ?", (DNS_PIN_EXPECTED_SEEDED_SETTING,)).fetchone():
        return
    now = now_iso()
    conn.executemany("INSERT OR IGNORE INTO dns_pin_expected (cidr, note, created_at) VALUES (?, ?, ?)",
                     [(cidr, note, now) for cidr, note in DNS_PIN_EXPECTED_SEED])
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, '1')", (DNS_PIN_EXPECTED_SEEDED_SETTING,))


# Columns nothing reads or writes any more (internal #360), dropped from an
# existing database. common/backup.py strips them from older backups.
# Only a column no older image writes goes here: an older controller or
# dashboard still running against the new schema would fail its write.
RETIRED_COLUMNS: dict[str, tuple[str, ...]] = {
    "devices": ("last_known_ip", "youtube_stage"),
    "schedules": ("is_mode",),
    "interception_runtime": ("desired_generation",),
}


def _migrate_retired_columns(conn: sqlite3.Connection) -> None:
    for table, retired in RETIRED_COLUMNS.items():
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for column in retired:
            if column in columns:
                conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")


def _migrate_yt_search_links(conn: sqlite3.Connection) -> None:
    """yt_searches.source gains 'link': a link pasted on the Kids Check
    page whose video had to be looked up."""
    _widen_check(conn, "yt_searches", "'link'")


def _migrate_yt_live_access(conn: sqlite3.Connection) -> None:
    """Live streams become per person (internal #310). Runs once; see
    live_access_from_include_live()."""
    if conn.execute("SELECT 1 FROM settings WHERE key = 'yt_live_access_migrated'").fetchone():
        return

    live_access_from_include_live(conn)
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('yt_live_access_migrated', '1')")


def live_access_from_include_live(conn: sqlite3.Connection) -> None:
    """A channel whose live streams were on (yt_channels.include_live)
    keeps them on for exactly who has the channel now: its approval is
    copied into the live tables (internal #310). Also run by common/backup.py
    for a backup from before live was per person."""
    conn.execute(
        "INSERT OR IGNORE INTO yt_live_access (channel_id, everyone, approved_at) "
        "SELECT channel_id, everyone, approved_at FROM yt_channels WHERE include_live = 1"
    )
    for axis, column in (("users", "user_id"), ("groups", "group_id"), ("devices", "device_id")):
        conn.execute(
            f"INSERT OR IGNORE INTO yt_live_{axis} (channel_id, {column}) "
            f"SELECT x.channel_id, x.{column} FROM yt_channel_{axis} x "
            f"JOIN yt_channels c ON c.channel_id = x.channel_id WHERE c.include_live = 1"
        )


def _migrate_curated_allowlist_grants(conn: sqlite3.Connection) -> None:
    """internal #45: an Always Allow entry no longer excepts anyone from a
    curated site's deny (a site with its own `domains` row); that row's
    grants decide on both tiers. Copies each such entry's grants onto the
    domain, once, so nobody loses access they had. The entries stay (they
    just stop mattering for that site). Runs once (a settings marker), so
    a grant the admin later removes on the Domains page stays removed."""
    marker = CURATED_ALLOWLIST_MIGRATION_MARKER
    if conn.execute("SELECT 1 FROM settings WHERE key = ?", (marker,)).fetchone() is not None:
        return
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?)", (marker, now_iso()))
    domains = {row["pattern"].replace("\\", ""): row["id"] for row in conn.execute("SELECT id, pattern FROM domains")}
    if not domains:
        return
    for entry in conn.execute("SELECT id, pattern, is_global FROM adguard_allowlist").fetchall():
        domain_id = domains.get(entry["pattern"].replace("\\", ""))
        if domain_id is None:
            continue
        if entry["is_global"]:
            conn.execute("UPDATE domains SET is_global = 1 WHERE id = ?", (domain_id,))
        for table, column in (("user", "user_id"), ("group", "group_id"), ("device", "device_id")):
            conn.execute(
                f"INSERT OR IGNORE INTO {table}_domains ({column}, domain_id) "
                f"SELECT {column}, ? FROM {table}_adguard_allowlist WHERE allowlist_id = ?",
                (domain_id, entry["id"]),
            )


def _migrate_allowlist_notes_to_groups(conn: sqlite3.Connection) -> None:
    """One-time (internal #27): Global Allow notes were already being used as
    group names ("Required for Kids Messenger" on all nine Messenger Kids
    domains), so each distinct note becomes a group -- but only when every
    entry sharing it applies to exactly the same people, since a group
    owns one "applies to" for all its members. Membership and scope carry
    over unchanged, so nobody's access changes; the note is cleared on
    grouped entries (it now IS the group name). Entries whose note is
    shared with a different scope stay ungrouped, note intact. Runs once
    (settings marker), so an admin later ungrouping an entry that still
    has a note doesn't get it regrouped on the next startup."""
    if conn.execute("SELECT 1 FROM settings WHERE key = 'allowlist_groups_migrated'").fetchone():
        return
    by_note: dict[str, list] = {}
    for row in conn.execute(
        "SELECT id, TRIM(note) AS note FROM adguard_allowlist "
        "WHERE allowlist_group_id IS NULL AND note IS NOT NULL AND TRIM(note) != '' ORDER BY id"
    ).fetchall():
        by_note.setdefault(row["note"].lower(), []).append((row["id"], row["note"]))
    for members in by_note.values():
        scopes = {_allowlist_scope(conn, entry_id) for entry_id, _ in members}
        if len(scopes) != 1:
            continue
        is_global, user_ids, group_ids, device_ids = scopes.pop()
        name = members[0][1]
        if conn.execute("SELECT 1 FROM allowlist_groups WHERE name = ?", (name,)).fetchone():
            continue
        cur = conn.execute(
            "INSERT INTO allowlist_groups (name, is_global, created_at) VALUES (?, ?, ?)",
            (name, is_global, now_iso()),
        )
        group = cur.lastrowid
        for uid in user_ids:
            conn.execute("INSERT INTO user_allowlist_groups (user_id, allowlist_group_id) VALUES (?, ?)", (uid, group))
        for gid in group_ids:
            conn.execute("INSERT INTO group_allowlist_groups (group_id, allowlist_group_id) VALUES (?, ?)", (gid, group))
        for did in device_ids:
            conn.execute("INSERT INTO device_allowlist_groups (device_id, allowlist_group_id) VALUES (?, ?)", (did, group))
        for entry_id, _ in members:
            conn.execute(
                "UPDATE adguard_allowlist SET allowlist_group_id = ?, note = NULL WHERE id = ?", (group, entry_id)
            )
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('allowlist_groups_migrated', '1')")


# Settings rows nothing reads since the move from AdGuard: the old DNS
# server's API address and login, the hostname rewrite it carried, the
# Report back-fill position, the one-time import's report, and which of
# the two DNS servers answered devices while both ran.
_RETIRED_DNS_SETTINGS = (
    "adguard_url",
    "adguard_username",
    "adguard_password",
    "optigate_rewrite_managed",
    "adguard_report_sync_watermark",
    "adguard_import_report",
    "adguard_imported_at",
    "adguard_import_dismissed_at",
    "dns_server",
    "dns_server_applied",
    "dns_server_changed",
)
RETIRED_DNS_SETTINGS_MIGRATION_MARKER = "migration_retired_dns_settings"


def _delete_retired_dns_settings(conn: sqlite3.Connection) -> None:
    """Deletes _RETIRED_DNS_SETTINGS once (a settings marker), so the old
    DNS server's password doesn't outlive it in the database. Once is
    enough: no code writes these keys, and a restore applies only
    backup.SETTINGS_ALLOWLIST keys, which don't include them."""
    marker = RETIRED_DNS_SETTINGS_MIGRATION_MARKER
    if conn.execute("SELECT 1 FROM settings WHERE key = ?", (marker,)).fetchone() is not None:
        return
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?)", (marker, now_iso()))
    placeholders = ", ".join("?" for _ in _RETIRED_DNS_SETTINGS)
    conn.execute(f"DELETE FROM settings WHERE key IN ({placeholders})", _RETIRED_DNS_SETTINGS)


# ==========================================================
# SETTINGS
# ==========================================================

def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Writes only a value that differs from the stored one: the loops
    that re-save the same counter or marker every cycle then never take
    the write lock (internal #166)."""
    if get_setting(conn, key) == value:
        return

    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def set_setting_if_absent(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO NOTHING",
        (key, value),
    )


_DELETED_CATEGORY_NAMES_SETTING_KEY = "deleted_category_names"


def get_deleted_category_names(conn: sqlite3.Connection) -> list[str]:
    """Category names an admin has explicitly deleted from the dashboard
    (dashboard.py's delete_category()/bulk_delete_categories()) --
    defaults/seed_defaults.py's seed() checks this before re-inserting
    any of its DEFAULT_CATEGORIES starter rows (e.g. "Weapons"), which
    otherwise runs on every proxy container start/restart and has no
    way to tell "never created yet" apart from "an admin removed this
    on purpose". Stored as one JSON list under a single settings key,
    same convention as the other Health baselines."""
    raw = get_setting(conn, _DELETED_CATEGORY_NAMES_SETTING_KEY, "[]")
    try:
        names = json.loads(raw)
    except ValueError:
        return []
    return names if isinstance(names, list) else []


def add_deleted_category_name(conn: sqlite3.Connection, name: str) -> None:
    """Records `name` as explicitly deleted -- see
    get_deleted_category_names() above for why. Harmless to call for a
    category name that was never one of the starters: seed() only ever
    checks its own DEFAULT_CATEGORIES names against this list, so an
    unrelated name sitting here is simply never consulted, not a source
    of bugs. Idempotent -- deleting the same name twice (e.g. delete,
    manually re-add under the same name, delete again) just re-records
    the same entry."""
    names = set(get_deleted_category_names(conn))
    names.add(name)
    set_setting(conn, _DELETED_CATEGORY_NAMES_SETTING_KEY, json.dumps(sorted(names)))


# The memorable-URL feature: a device that's already connected to the
# WiFi but lost real internet access (or just wants to self-check) can
# visit this hostname to see its own Label/User-or-Group/IP/MAC -- see
# dashboard/block_page_server.py for the page itself and
# controller/dns_policy.py's local names for the DNS answer that makes the
# hostname resolve to this box. Lives here (common/), not in either of
# those two -- both dashboard.py's own Settings-page route and the policy
# compiler need the
# exact same "what's the current full hostname" answer, and they're
# separate container images (see common/category_fetch.py's own docstring
# for why a shared helper belongs in common/ rather than being duplicated
# or cross-imported between controller/ and dashboard/).
OPTIGATE_HOSTNAME_SUFFIX = ".home"
DEFAULT_OPTIGATE_HOSTNAME_PREFIX = "optigate"
# One DNS label: the prefix reaches squid.conf and certificate names, so
# nothing else may pass (internal #463).
OPTIGATE_PREFIX_RE = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")

# arp_stall_incidents.note for an incident the detector found still open
# when it started: its end was never seen (the detector's "is this target
# stalled" state lives in memory and died with the old controller), so
# ended_at is only when the new controller closed it. Written by
# controller/arp_stall_detector.py, recognised by the dashboard's Health.
ARP_STALL_RESTART_NOTE = "end not seen: the controller restarted while this was open"


def optigate_hostname(conn: sqlite3.Connection) -> str:
    """The full current hostname (e.g. "optigate.home"). The `.home`
    suffix is hardcoded, never stored or admin-editable -- only the
    prefix (`optigate_hostname_prefix` setting) is customizable, from the
    dashboard's Settings page. A stored prefix that isn't one DNS label
    reads as the default."""
    prefix = get_setting(conn, "optigate_hostname_prefix", DEFAULT_OPTIGATE_HOSTNAME_PREFIX) or ""
    if not OPTIGATE_PREFIX_RE.fullmatch(prefix):
        prefix = DEFAULT_OPTIGATE_HOSTNAME_PREFIX
    return f"{prefix}{OPTIGATE_HOSTNAME_SUFFIX}"


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + "Z"


def iso_secs_ago(seconds: float) -> str:
    """UTC ISO-8601 timestamp `seconds` in the past, same format as now_iso().
    Comparable lexicographically against now_iso() values (fixed-width UTC)."""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - seconds)) + "Z"
