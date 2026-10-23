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

DB_PATH = Path(os.environ.get("OG_DB_PATH", "/config/optigate.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- users.youtube_stage (YouTube integration, the internal design notes):
-- 'off' / 'kids' / 'curated' / 'app', NULL = not managed (no YouTube rules
-- at all). yt_include_shorts / yt_search_enabled / yt_search_daily_limit:
-- this person's Watch-page options (common/yt_policy.py).
-- yt_search_bonus / yt_search_bonus_day: extra live searches a parent
-- granted for one quota day (the Pacific-time day in yt_search_bonus_day);
-- ignored on any other day.
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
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
    yt_search_bonus_day   TEXT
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
CREATE TABLE IF NOT EXISTS domains (
    id         INTEGER PRIMARY KEY,
    pattern    TEXT UNIQUE NOT NULL,
    mode       TEXT NOT NULL CHECK (mode IN ('splice', 'bump', 'trusted')),
    kind       TEXT NOT NULL DEFAULT 'generic' CHECK (kind IN ('generic', 'crunchyroll')),
    is_global  INTEGER NOT NULL DEFAULT 0,
    protected  INTEGER NOT NULL DEFAULT 0,
    note       TEXT,
    created_at TEXT NOT NULL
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
--       controller/adguard_sync.py's _fetch_eligible_devices()) must
--       LEFT JOIN groups and account for this column too, not just
--       devices.ignored alone, or a device sitting in an ignored group
--       would still get poisoned/filtered/blocked as if it weren't.
--   bypass_login: group-level equivalent of `devices.bypass_login` --
--       every device in the group skips the login page but is still
--       filtered for the group. Additive in the same way as `ignored`:
--       a device's EFFECTIVE bypass_login is its own OR its group's.
--       Read (as an OR) by controller/policy_state.py,
--       controller/adguard_sync.py, the dashboard's pending-login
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
--   pending_dismissed_at: the "Dismiss" action on the "Devices awaiting
--       login" card (dashboard.py's dismiss_pending_device()) -- purely
--       a display suppression, not a policy change. NULL means never
--       dismissed. A non-NULL value stops hiding the device again on
--       its own once something newer happens (a fresh device_bindings
--       row or captive-portal login attempt) -- devices()'s
--       pending_devices query compares timestamps to decide this
--       live, nothing ever writes this column back to NULL.
--   youtube_stage: overrides the device's user's (same values); NULL
--       = use the user's. Network rules are per device, so a shared
--       device gets its own stage here.
CREATE TABLE IF NOT EXISTS devices (
    id                    INTEGER PRIMARY KEY,
    mac_address           TEXT UNIQUE NOT NULL,
    label                 TEXT,
    user_id               INTEGER REFERENCES users(id) ON DELETE SET NULL,
    group_id              INTEGER REFERENCES groups(id) ON DELETE SET NULL,
    ignored               INTEGER NOT NULL DEFAULT 0,
    last_known_ip         TEXT,
    last_seen_at          TEXT,
    bump_enabled          INTEGER NOT NULL DEFAULT 0,
    bypass_login          INTEGER NOT NULL DEFAULT 0,
    is_authenticated      INTEGER NOT NULL DEFAULT 1,
    quarantined_at        TEXT,
    pending_dismissed_at  TEXT,
    created_at            TEXT NOT NULL,
    youtube_stage         TEXT,
    CHECK (user_id IS NULL OR group_id IS NULL)
);

CREATE INDEX IF NOT EXISTS idx_devices_user ON devices(user_id);
CREATE INDEX IF NOT EXISTS idx_devices_group ON devices(group_id);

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
--       (controller/category_fetch.py), or NULL for a purely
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
    last_subscription_hash TEXT
);

-- A category's resolved domain list. `source` distinguishes a
-- subscription-fetched row from an admin's manual addition so a re-sync
-- (controller/category_fetch.py) can replace only 'subscription' rows for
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

-- A domain that must never be blocked by ANY AdGuard-side mechanism --
-- this project's own hard-deny rules, an over-threshold category's native
-- AdGuard filter subscription, AdGuard's own built-in default filter, or
-- the curated uBlockOrigin extras. Distinct from `domains` on purpose:
-- a `domains` row is a content-permission decision (splice/bump/trusted,
-- path rules, Crunchyroll show approval); a row here is a narrower,
-- different claim that a specific hostname is never AdGuard-denied for
-- its audience, regardless of which list would otherwise catch it.
-- controller/adguard_sync.py's build_adguard_allow_rules() turns each row
-- into an AdGuard `@@` (allowlist) rule, which AdGuard evaluates with
-- priority over any blocklist match no matter which list produced it.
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
-- (matching.device_allowlist_reason(), controller/adguard_sync.py) reads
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
-- allow). A category over controller/adguard_sync.py's per-target rule-
-- count threshold can only ever be `categories.is_global` -- see that
-- module's docstring for why (AdGuard Home has no way to scope a large
-- subscribed list to a subset of clients).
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
--   is_mode: VESTIGIAL as of 2026-09-17, no longer read by anything --
--       used to gate whether a schedule could be manually forced active/
--       inactive by a schedule_overrides row (0 = a standing rule no
--       override could touch). Removed as a gate because the owner
--       concluded there's no real distinction worth keeping: EVERY
--       schedule is now override-aware unconditionally, the same way
--       lockout_all schedules always were -- see
--       common/schedule_eval.py's schedule_is_active_for_device(). Column
--       kept (not dropped/migrated) since nothing reads it anymore and a
--       DROP COLUMN needs a table rebuild in SQLite for no behavioral
--       benefit; safe to remove in a future cleanup pass if it ever
--       becomes worth the migration.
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
    is_mode      INTEGER NOT NULL DEFAULT 0,
    is_fallback  INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL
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
-- adguard_sync.py in that case.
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
--       schedule is eligible now (see schedules.is_mode above) -- not
--       just ones once flagged is_mode.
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
--       (DNS query-log correlation, confirms active IP usage),
--       'bettercap' (optional enrichment only, never load-bearing --
--       see the v2 roadmap notes), 'active_scan' (rate-limited direct
--       ARP probe, only for stale/onboarding devices).
--   confidence: 1.0 for a direct observation (rtnetlink/snapshot);
--       lower for inferred/enrichment-only sources. Not consumed by
--       anything yet -- reserved for when multiple simultaneous
--       "active" bindings for one device need to be ranked.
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

-- internal #39: an Ignore/Bypass device's MAC confirmed at a new IP while it
-- still holds another. common/identity.py holds the move here instead of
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
-- while that device was live elsewhere. Goes in the quarantine set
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
-- runtime state: what generation the controller wants applied vs what
-- the worker has actually confirmed, and whether the system is
-- currently degraded. Written by the controller (see
-- controller/health.py); read by the dashboard for an eventual
-- "interception health" view (nothing reads it yet).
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
    desired_generation   INTEGER NOT NULL DEFAULT 0,
    applied_generation   INTEGER NOT NULL DEFAULT 0,
    mode                 TEXT NOT NULL DEFAULT 'stopped' CHECK (mode IN ('stopped', 'running', 'repair_only', 'fail_open')),
    last_healthy_at      TEXT,
    fail_open_reason     TEXT,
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
    source   TEXT NOT NULL,   -- which loop/component, e.g. 'adguard_sync', 'category_fetch'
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
    -- today (block_page_server.py, adguard_report_sync.py,
    -- proxy/authz_helper.py, proxy/sni_helper.py); still NULL for rows
    -- written before this column existed.
    ip_address  TEXT,
    -- Human-readable name of whichever AdGuard-side list caused a
    -- dns_category_deny/dns_native_filter_deny row (a category name like
    -- "Games", or a native AdGuard filter's own name like "AdGuard DNS
    -- filter") -- see dashboard/adguard_report_sync.py's reason=="Filtered*"
    -- branch. NULL for every other reason.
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

CREATE INDEX IF NOT EXISTS idx_access_log_ts ON access_log(ts DESC);

-- DNS lookups counted per UTC hour, device and kind (internal #145), for the
-- Report's unwanted-traffic and own-rules figures: access_log keeps one
-- row per 5 minutes for a repeat and only a sample of allowed lookups, so
-- it can't give real counts. Written by dashboard/adguard_report_sync.py
-- (dashboard/traffic_counts.py), read by
-- dashboard/services/traffic_figures.py. Kept a year.
CREATE TABLE IF NOT EXISTS traffic_counts (
    hour      TEXT NOT NULL,               -- 'YYYY-MM-DDTHH', UTC
    device_id INTEGER NOT NULL DEFAULT 0,  -- 0 = not a device OptiGate knows
    kind      TEXT NOT NULL,               -- allowed | unwanted | own_rule | system
    -- The category (own_rule) or AdGuard list (unwanted); '' otherwise.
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

-- Admin sign-in sessions for the dashboard's SPA (the internal planning notes). Only a
-- SHA-256 of each session token is stored; the token itself lives only in
-- the admin's browser, in an HttpOnly cookie. Rows expire on their own
-- (idle 12 h, absolute 7 days) and are deleted on logout, on a password
-- change (all but the changer's own), and on a backup restore that
-- changes the admin login. Excluded from backups (common/backup.py).
CREATE TABLE IF NOT EXISTS admin_sessions (
    token_hash    TEXT PRIMARY KEY,
    csrf_token    TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    expires_at    TEXT NOT NULL,
    client_ip     TEXT,
    user_agent    TEXT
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
    -- 1 = this channel's live streams (live now, upcoming, and recordings
    -- of past ones) may be shown (internal #171). 0 (the default) = never;
    -- approving a channel doesn't turn it on.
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
    kind          TEXT NOT NULL CHECK (kind IN ('video', 'channel')),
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
    declined_by_block INTEGER NOT NULL DEFAULT 0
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
    source           TEXT NOT NULL CHECK (source IN ('live', 'cache', 'saved')),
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
        _migrate(conn)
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


def _migrate(conn: sqlite3.Connection) -> None:
    """Schema changes made after the initial release, applied to databases
    that already exist -- the `CREATE TABLE IF NOT EXISTS` statements above
    only cover a brand-new database, SQLite has no `ALTER TABLE ... ADD
    COLUMN IF NOT EXISTS`, and this project has no versioned migration
    system. Each check here is independently idempotent (safe to run on
    every startup, on any existing database, in any order).

    Wrapped in an explicit transaction for the same reason
    common/identity.py's record_binding() is: without this, every
    `PRAGMA table_info` + `ALTER TABLE` pair below would run as two
    independent autocommit statements (common/db.py opens connections
    with isolation_level=None), so init_db() calls racing across
    processes or threads -- every container, plus every periodic
    task's own lazily-opened connection, calls init_db() once at its
    own startup -- could each read "column not present" before either
    had actually run its own ALTER, and the loser would crash with
    `sqlite3.OperationalError: duplicate column name` (confirmed live
    2026-09-20 on the smoke-test VM: optigate-proxy's seed_defaults.py
    lost this exact race against another container adding
    categories.last_subscription_hash a few milliseconds earlier; it
    self-healed via Docker's restart policy that time, but nothing
    guaranteed that). `BEGIN IMMEDIATE` acquires SQLite's write lock up
    front, so a second concurrent caller blocks for this whole
    check-then-act sequence rather than racing it -- relying on
    db.get_conn()'s own `busy_timeout=5000` to wait rather than fail
    outright -- and by the time it gets the lock, the first caller's
    commit means its own checks correctly see the up-to-date schema."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        _migrate_locked(conn)
    except BaseException:
        conn.rollback()
        raise
    else:
        conn.commit()


def _migrate_locked(conn: sqlite3.Connection) -> None:
    """The actual body of _migrate() -- assumed to already be running
    inside the BEGIN IMMEDIATE transaction that function opens."""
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

    # schedule_overrides is itself a newer table, so CREATE TABLE IF NOT
    # EXISTS above already covers an existing older database. This only
    # covers the new column added to the pre-existing schedules table
    # alongside it.
    schedule_columns = {row["name"] for row in conn.execute("PRAGMA table_info(schedules)")}
    if schedule_columns and "is_mode" not in schedule_columns:
        conn.execute("ALTER TABLE schedules ADD COLUMN is_mode INTEGER NOT NULL DEFAULT 0")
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
    device_columns = {row["name"] for row in conn.execute("PRAGMA table_info(devices)")}
    if device_columns and "youtube_stage" not in device_columns:
        conn.execute("ALTER TABLE devices ADD COLUMN youtube_stage TEXT")

    # system_events.severity's CHECK constraint can't be widened with a
    # plain ALTER TABLE the way every migration above is -- SQLite has
    # no ALTER TABLE ... DROP/MODIFY CONSTRAINT, and 'info' genuinely
    # needs to be accepted by SQLite itself: the app-level
    # _VALID_SEVERITIES check in common/system_events.py runs BEFORE the
    # INSERT, but the OLD constraint would still reject that INSERT
    # outright on an un-migrated existing database, a hard failure
    # app-level discipline can't route around. Rebuilds the table
    # (rename, recreate with the new constraint, copy every row across,
    # drop the renamed original) -- the standard SQLite pattern for
    # widening a CHECK, and the only one available. Detected via
    # sqlite_master's own stored CREATE TABLE text rather than a
    # separate "have we migrated" flag: cheap, and inherently idempotent
    # (a fresh database created from the schema above already has
    # 'info' in its text, so this rebuild correctly never runs for it,
    # only for a database created before this migration existed).
    events_sql_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'system_events'"
    ).fetchone()
    if events_sql_row and "'info'" not in events_sql_row["sql"]:
        conn.executescript(
            """
            ALTER TABLE system_events RENAME TO system_events_pre_info_migration;
            CREATE TABLE system_events (
                id       INTEGER PRIMARY KEY,
                ts       TEXT NOT NULL,
                source   TEXT NOT NULL,
                severity TEXT NOT NULL CHECK (severity IN ('error', 'recovery', 'info')),
                message  TEXT NOT NULL,
                detail   TEXT
            );
            INSERT INTO system_events (id, ts, source, severity, message, detail)
                SELECT id, ts, source, severity, message, detail FROM system_events_pre_info_migration;
            DROP TABLE system_events_pre_info_migration;
            CREATE INDEX IF NOT EXISTS idx_system_events_ts ON system_events(ts DESC);
            """
        )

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
    # (2026-09-18) -- controller/adguard_sync.py's build_category_deny_rules()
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
    # a plain domain, never pre-escaped (see _category_domain_patterns()'s
    # own docstring on this exact distinction). Only ever does real work
    # once, the first startup after this migration ships -- nothing writes
    # to category_overrides anymore, so the table stays empty afterward and
    # this becomes a permanent no-op, same as every other migration here.
    for row in conn.execute("SELECT pattern, note, created_at FROM category_overrides").fetchall():
        conn.execute(
            "INSERT OR IGNORE INTO adguard_allowlist (pattern, is_global, note, created_at) VALUES (?, 1, ?, ?)",
            (re.escape(row["pattern"]), row["note"] or "Migrated from a category exception", row["created_at"]),
        )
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
    _migrate_allowlist_notes_to_groups(conn)
    _migrate_curated_allowlist_grants(conn)
    escape_legacy_dot_patterns(conn)
    anchor_bare_root_path_rules(conn)
    _adopt_crunchyroll_switch(conn)
    _gather_planner_statistics_once(conn)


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
                pass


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
    same convention as the AdGuard recompile-latency card's baseline."""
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
# controller/adguard_sync.py's sync_optigate_rewrite() for the AdGuard
# DNS-rewrite that makes the hostname actually resolve to this box.
# Lives here (common/), not in either of those two -- both
# dashboard.py's own Settings-page route and adguard_sync.py need the
# exact same "what's the current full hostname" answer, and they're
# separate container images (see common/category_fetch.py's own docstring
# for why a shared helper belongs in common/ rather than being duplicated
# or cross-imported between controller/ and dashboard/).
OPTIGATE_HOSTNAME_SUFFIX = ".home"
DEFAULT_OPTIGATE_HOSTNAME_PREFIX = "optigate"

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
    dashboard's Settings page."""
    prefix = get_setting(conn, "optigate_hostname_prefix", DEFAULT_OPTIGATE_HOSTNAME_PREFIX)
    return f"{prefix or DEFAULT_OPTIGATE_HOSTNAME_PREFIX}{OPTIGATE_HOSTNAME_SUFFIX}"


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + "Z"


def iso_secs_ago(seconds: float) -> str:
    """UTC ISO-8601 timestamp `seconds` in the past, same format as now_iso().
    Comparable lexicographically against now_iso() values (fixed-width UTC)."""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - seconds)) + "Z"
