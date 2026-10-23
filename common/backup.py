#!/usr/bin/env python3
"""Configuration export/import (backup/restore) -- lets an admin export
the whole household's configuration (e.g. before a risky change, or
when moving to new hardware) and restore it elsewhere without losing
anything or needing to re-trust a new CA certificate on every device.

Lives in common/ (not dashboard/), same reasoning category_fetch.py's
own docstring gives for its module -- purely a lower-level data
concern, kept separate from the HTTP/file-upload handling in
dashboard.py.

**What "configuration" means here, deliberately**: every table (or
column) a human actually decided, not runtime/observational state that
either doesn't matter after a restore or actively shouldn't survive one:

- INCLUDED: settings (an explicit allowlist, see SETTINGS_ALLOWLIST --
  not the whole table, see its own comment), users, domains,
  user_domains, domain_paths, user_shows, groups, group_domains,
  devices, device_domains, categories, category_domains (source='manual'
  only -- see below), category_overrides, category_users,
  category_groups, category_devices, schedules, schedule_windows,
  schedule_categories, schedule_users, schedule_groups, schedule_devices,
  schedule_overrides, and (format version 2, 2026-09-24) Global Always Allow:
  adguard_allowlist, allowlist_groups and their user_/group_/device_
  scope tables. Version 1 backups predate that and never contained
  Global Always Allow at all (a real gap: a restore silently dropped it).
  They still restore: Global Always Allow is left as it is rather than
  wiped, and its per-user/group/device grants are kept for every
  user/group/device the backup restores, matched by username, group
  name or MAC address -- see restore_config(). Versions 1 and 2 also
  predate schedule_windows (format version 3, internal #29): each of their
  schedules carries its one window as columns, converted on restore.
  And (format version 4, internal #139) YouTube approvals: yt_channels, the
  directly approved yt_videos rows, and their user/group/device scope
  tables. A version 1-3 backup leaves the current YouTube approvals in
  place, re-attached the same way as Global Always Allow above.
  And (format version 5) the YouTube block list, yt_blocked. A version
  1-4 backup leaves the current block list as it is: the block list
  beats every approval, so an approval such a backup brings back for
  something blocked since still doesn't play.
  And (format version 6) what the kids did on the Watch page that they
  would otherwise have to redo: their favorites (yt_favorites), what
  they hid from their own page (yt_user_removed) and their requests,
  waiting and answered (yt_requests). They belong to a user or device,
  so restoring ANY backup clears the current ones (the users and
  devices they hang from are replaced); only a version 6 backup brings
  its own back.
  And (format version 8, internal #172) the integration switches: each
  integration's household switch (a setting), who it is switched on for
  (integration_people) and what a switched-off integration has put away
  (integration_stash, as readable JSON: it holds no credential). After
  the restore each integration's rows are made to match its switch. A
  version 1-7 backup carries none of that: see adopt_restored_rows() in
  common/integration_switch.py for what its restore does instead.
  switch_changes() says, before anything is written, which switches a
  restore would flip.
- EXCLUDED: `category_domains` where source='subscription' -- these are
  mechanically re-fetched from the category's own `subscription_url`
  (category_fetch.py), not admin-authored; a real subscription category
  can hold 900,000+ rows (the Adult category alone, see
  idx_category_domains_pattern's own comment in db.py), so including
  them would make an ordinary backup file enormous for zero benefit --
  the categories row itself (with its subscription_url intact) is all a
  restore needs; the next sync (scheduled, or a manual "Sync now" click)
  repopulates the rest. Also excluded entirely: `series_cache` (a
  resolution cache, rebuilds itself), `device_bindings`/
  `interception_runtime`/`network_events` (network-observed/runtime
  state, self-healing via discovery), `system_events`/`access_log`
  (historical/audit records, not configuration, and access_log
  specifically can be large).

**Restore is a full replace, not a merge**: every included table is
cleared and reinserted from the backup, WITH THE ORIGINAL ROW IDS
preserved. This is deliberate -- every join table above (user_domains,
category_users, etc.) references its parent by that same original id,
so preserving ids means every foreign key just lines up naturally with
zero remapping logic, at the cost of restore being a genuine "return to
exactly this snapshot" operation rather than an incremental import.
`PRAGMA foreign_keys=ON` (common/db.py's own get_conn()) is what makes
deleting the six root tables below (users/groups/devices/domains/
categories/schedules) enough to clear every dependent join-table row
too -- every child table above uses `ON DELETE CASCADE` on its parent
references (device_bindings/network_events use `ON DELETE SET NULL`
instead, deliberately, so a restore doesn't destroy real
network-observation history sitting in those excluded-from-backup
tables; the deletes orphan every binding, and restore_config()
re-attaches each one to the restored device with the same MAC via
db.relink_orphaned_bindings(), internal #40). access_log and system_events have no REFERENCES
clause at all on purpose (see their own schema comments), so a restore
never touches Report-page history or the audit log either way.

**Secrets (format version 7, internal #176)**: the export carries no secret a
holder of the file could use. Each allowlisted setting is one of three
kinds -- see ENCRYPTED_SETTINGS and HASHED_SETTINGS below:

- plain: ordinary configuration, in the export as it is;
- hashed: a secret OptiGate only checks (the admin password). A one-way
  hash, in the export so a restore keeps the login working;
- encrypted: a secret OptiGate has to present to something else (the
  AdGuard API account, the YouTube API key). Never in export_config()'s
  output; export_secrets() returns them separately, and the dashboard puts
  them in the backup only inside a passphrase-encrypted envelope
  (common/secret_envelope.py), or leaves them out ("configuration only").
  restore_config() takes them back through its `secrets` argument; without
  it, this install's current values stay.

Backups up to version 6 carry those settings in plain text. They still
restore; has_unprotected_secrets() lets the dashboard say so.

The CA certificate/private key files are NOT part of this module's own
job (they're not database rows) -- dashboard/services/settings.py handles
those, with the private key inside the same encrypted envelope.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

import db
import integration_registry
import integration_switch
import stored_secrets

FORMAT_VERSION = 8
# The first version whose config carries no usable secret (internal #176).
_SECRETS_SPLIT_VERSION = 7
# Older versions this install can still restore -- see restore_config().
_READABLE_VERSIONS = (1, 2, 3, 4, 5, 6, 7, 8)
# The first version that carries the integration switches (internal #172).
_SWITCHES_VERSION = 8
# A version 1/2 schedule's own window columns (internal #29).
_LEGACY_WINDOW_COLUMNS = ("days_of_week", "start_time", "end_time")

# Deliberately an ALLOWLIST, not "the whole settings table" -- a few keys
# are internal/generated, not something a human configured, and must
# never round-trip through a backup:
#   secret_key             Flask's session-cookie signing key. Regenerating
#                           it is harmless (invalidates any in-flight flash
#                           message, nothing more) -- a restore should let a
#                           fresh install keep its own, not overwrite it with
#                           an old one from a different install.
#   cr_resolver_last_error Diagnostic-only (Crunchyroll resolver's own last
#                           failure), not configuration.
#   network_sweep_last_run_at / _last_host_count / _run_now_requested_at
#                           Diagnostic/transient-only (controller/
#                           network_sweep.py's own status, and the Settings
#                           page's "Run now" button trigger), same reasoning
#                           as cr_resolver_last_error above -- restoring a
#                           "last ran" timestamp, or a stale "run now"
#                           request, from a different box onto a fresh
#                           install would just be misleading, not useful.
#                           network_sweep_enabled/_interval_minutes (the
#                           actual admin configuration) ARE included, below.
# A NEW setting added later defaults to EXCLUDED unless deliberately added
# here -- safer than a denylist, which would silently include a future
# secret nobody thought to exclude.
SETTINGS_ALLOWLIST = (
    "admin_username",
    "admin_password_hash",
    "adguard_username",
    "adguard_password",
    "adguard_url",
    "local_network",
    "block_page_mode",
    "safesearch_enabled",
    "household_time_zone",
    "optigate_hostname_prefix",
    "device_stale_days",
    "cert_banner_dismissed",
    "network_sweep_enabled",
    "network_sweep_interval_minutes",
    # Added 2026-09-24's full audit of what an admin can configure:
    "arp_stall_detector_enabled",       # Health page's detector on/off
    "snat_enabled",                     # Settings > Network masquerade toggle
    "show_region_specific_categories",  # Categories page option
    "deleted_category_names",           # built-in categories the admin
                                        # deleted -- without it, startup
                                        # seeding would bring them back
    "dns_pinning_mode",                 # Health page's DNS-pinned connections mode (internal #134)
    # YouTube integration (internal #139). The API key is a secret: see
    # ENCRYPTED_SETTINGS.
    "yt_enabled",
    "yt_api_key",
    "yt_quota_daily_limit",
    "yt_search_quota_daily",
    "yt_sync_interval_hours",
    "yt_search_retention_days",
    "yt_channel_video_limit",
    # Crunchyroll's household switch (internal #172, format version 8). Who it is
    # on for and its stashed rows are tables: _SWITCH_TABLES.
    "crunchyroll_enabled",
)
# Secret handling (internal #176, and this module's docstring). Every allowlisted
# setting whose name looks like a credential must be in one of these two;
# tests/test_backup.py fails otherwise, so a future integration's key or
# token cannot be added without deciding how a backup protects it.
#
# One-way hashes: safe to carry in the readable config, and needed there so
# a restore keeps the login. (users.password_hash, a table column, is the
# same kind.)
HASHED_SETTINGS = ("admin_password_hash",)
# Secrets OptiGate must present to another service, so they cannot be
# hashed. Never in export_config(); see export_secrets(). adguard_username
# is not secret by itself, but it is half of one credential: restoring the
# name without its password would break a working AdGuard login.
ENCRYPTED_SETTINGS = ("adguard_username", "adguard_password", "yt_api_key")

# Every other setting key the code uses, and why it isn't configuration.
# tests/test_backup.py fails on any key found in the code that's in
# neither list, so a new setting forces a decision instead of silently
# going unbacked-up.
EXCLUDED_SETTINGS = {
    "secret_key": "this install's own session-signing key (see above)",
    "access_log_dropped_rows": "a running count of Report rows this install dropped",
    "access_log_dropped_at": "when this install last dropped a Report row",
    "dns_pinning_status": "nftables-manager's live DNS-pinning status (internal #134)",
    "household_paused_at": "a live pause, not configuration (resume it, don't restore it)",
    "migration_gh45_curated_allowlist_grants": "one-time migration marker for this database",
    "household_pause_exempt_device_id": "part of the live pause above",
    "optigate_rewrite_managed": "which AdGuard rewrite this install last added",
    "seeded_crunchyroll_paths": "which seed items this install already inserted",
    "seeded_ai_site_domains": "which seed items this install already inserted",
    "cr_resolver_last_error": "diagnostic only",
    "network_sweep_last_run_at": "status, not configuration",
    "network_sweep_last_host_count": "status, not configuration",
    "network_sweep_run_now_requested_at": "a one-off button press",
    "adguard_report_sync_watermark": "Report back-fill position",
    "nic_health_baseline": "this box's own NIC counters",
    "sni_router_stat_squid_backend": "live counter",
    "sni_router_stat_direct_backend": "live counter",
    "sni_router_relay_problem": "live health of sni-router's relay",
    "allowlist_groups_migrated": "one-time migration marker",
    "yt_quota_exhausted_day": "live YouTube quota state for one day",
    "yt_search_exhausted_day": "live YouTube search-allowance state for one day",
    "yt_quota_alert_level": "which YouTube quota warning was last logged",
    "yt_sync_run_now_requested_at": "a one-off button press",
    "yt_last_sync_at": "status, not configuration",
    "yt_last_sync_error": "status, not configuration",
    "yt_live_checked_at": "status, not configuration",
    "yt_live_check_requested_at": "a one-off request from the Watch page",
    # Was configuration (internal #135) until the classic interface was retired
    # (the internal planning notes). Nothing reads it now; an older backup that carries it
    # still restores, because restore only writes allowlisted keys.
    "ui_default": "retired classic/new interface switch",
}

# Ordered so every table is inserted only after whatever it references by
# foreign key -- the six "root" tables first (users/groups/devices/
# domains/categories/schedules, none of which reference each other via a
# blocking constraint -- devices.user_id/group_id are ON DELETE SET NULL,
# not a same-tier dependency), then every join/child table, in no
# particular order relative to each other since they only ever reference
# an already-inserted root.
_ROOT_TABLES = ("users", "groups", "devices", "domains", "categories", "schedules")
_CHILD_TABLES = (
    "user_domains", "domain_paths", "user_shows",
    "group_domains", "device_domains",
    "category_overrides", "category_users", "category_groups", "category_devices",
    "schedule_windows", "schedule_categories", "schedule_users", "schedule_groups", "schedule_devices",
    "schedule_overrides",
)
# Global Always Allow (format version 2). Not children of the root tables,
# so restore clears them explicitly (their scope tables cascade), and
# allowlist_groups goes in before adguard_allowlist, which references it.
_ALLOWLIST_TABLES = ("allowlist_groups", "adguard_allowlist")
_ALLOWLIST_SCOPE_TABLES = (
    "user_adguard_allowlist", "group_adguard_allowlist", "device_adguard_allowlist",
    "user_allowlist_groups", "group_allowlist_groups", "device_allowlist_groups",
)
# Which root table each scope column points at, and the unique column that
# identifies the same user/group/device across installs and snapshots --
# how a version 1 restore re-attaches the grants it keeps (see
# restore_config()). Never the numeric id: the backup's ids can belong to
# different people than this install's.
_SCOPE_TARGETS = {
    "user_id": ("users", "username"),
    "group_id": ("groups", "name"),
    "device_id": ("devices", "mac_address"),
}
# Every table above, in the exact order export walks them and restore
# re-inserts them -- category_domains is handled separately (see
# export_config/restore_config) since it needs the source='manual' filter.
_V1_TABLES = _ROOT_TABLES + _CHILD_TABLES + ("category_domains",)
_V3_TABLES = _V1_TABLES + _ALLOWLIST_TABLES + _ALLOWLIST_SCOPE_TABLES
# YouTube approvals (format version 4, internal #139). yt_videos is exported
# only for directly approved videos (_APPROVED_VIDEOS_SQL): the rest of
# that table is a cache the catalogue sync rebuilds.
_YOUTUBE_TABLES = ("yt_channels", "yt_videos")
_YOUTUBE_SCOPE_TABLES = (
    "yt_channel_users", "yt_channel_groups", "yt_channel_devices",
    "yt_video_users", "yt_video_groups", "yt_video_devices",
)
_V4_TABLES = _V3_TABLES + _YOUTUBE_TABLES + _YOUTUBE_SCOPE_TABLES
# The YouTube block list (format version 5). No foreign keys: its rows
# name YouTube IDs, not users or devices.
_BLOCK_TABLES = ("yt_blocked",)
_V5_TABLES = _V4_TABLES + _BLOCK_TABLES
# What the kids did on the Watch page (format version 6). Each row hangs
# from a user or device, which keep their ids across a restore.
_WATCH_STATE_TABLES = ("yt_favorites", "yt_user_removed", "yt_requests")
_V6_TABLES = _V5_TABLES + _WATCH_STATE_TABLES
# The integration switches (format version 8, internal #172): who each
# integration is on for, and what a switched-off one has put away. In the
# backup a stash's `data` is the JSON document itself, not a string.
_SWITCH_TABLES = ("integration_people", "integration_stash")
_ALL_TABLES = _V6_TABLES + _SWITCH_TABLES
_APPROVED_VIDEOS_SQL = (
    "SELECT * FROM yt_videos WHERE everyone = 1 OR video_id IN ("
    "SELECT video_id FROM yt_video_users UNION SELECT video_id FROM yt_video_groups "
    "UNION SELECT video_id FROM yt_video_devices)"
)


def _tables_for(version: int) -> tuple[str, ...]:
    """The sections a backup of this format version must contain, in
    restore order."""
    if version == 1:
        return _V1_TABLES
    if version < 4:
        return _V3_TABLES
    if version < 5:
        return _V4_TABLES
    if version < 6:
        return _V5_TABLES
    if version < _SWITCHES_VERSION:
        return _V6_TABLES
    return _ALL_TABLES

# Every other table, and why it isn't configuration. tests/test_backup.py
# fails on any table in common/db.py's schema that's in neither list.
EXCLUDED_TABLES = {
    "settings": "handled key by key via SETTINGS_ALLOWLIST",
    "access_log": "Report history",
    "traffic_counts": "Report history (counted DNS lookups)",
    "system_events": "Events log",
    "network_events": "network-observed history",
    "arp_stall_incidents": "diagnostic history",
    "device_bindings": "network-observed MAC/IP state; discovery rebuilds it",
    "binding_move_checks": "in-flight MAC-spoofing checks (internal #39); network-observed",
    "spoof_quarantine": "network-observed MAC-spoofing quarantine (internal #39); tied to live addresses",
    "interception_runtime": "live health of the running services",
    "series_cache": "Crunchyroll title cache; rebuilds itself",
    "category_catalog": "catalog synced from v2fly; re-syncs on its own",
    "dns_unpinned": "live copy of nftables-manager's report-only findings (internal #134)",
    "admin_sessions": "live sign-in sessions for this install; never carried to another one",
    "yt_watch_events": "watch history",
    "yt_watch_progress": "where each person got to in each video: watch history",
    "yt_channel_backfill": "how far the sync has loaded each channel's older videos; it starts again after a restore",
    "yt_channel_live": "how far the sync has loaded each channel's live streams; it starts again after a restore",
    "yt_unwatched": "derived from approvals and removals; rebuilt on the next look",
    "yt_searches": "search history",
    "yt_search_cache": "saved search answers; expire on their own",
    "yt_search_items": "saved search results; expire on their own",
    "yt_api_calls": "YouTube API usage log",
    "yt_assets": "OptiGate's copies of YouTube's player scripts; re-fetched",
    "integration_news": "the kids' \"New for you\" list (internal #224); low value, owner's choice",
    "integration_removed": "a child's tidy-up of their own Kids Dashboard list (internal #226); low value",
    "integration_unwatched": "derived from approvals and removals; rebuilt on the next look",
}


def export_config(conn: sqlite3.Connection) -> dict[str, Any]:
    """Builds the JSON-serializable snapshot. Column names are read from
    each table via `SELECT *` (not hardcoded here) so a future schema
    change (a new column) is picked up automatically without editing this
    module -- restore_config() below inserts by column name for the same
    reason, so the two never need to be kept in sync by hand.

    Never contains an ENCRYPTED_SETTINGS value (internal #176): those come from
    export_secrets()."""
    data: dict[str, Any] = {"format_version": FORMAT_VERSION}

    settings: dict[str, str] = {}
    for key in SETTINGS_ALLOWLIST:
        if key in ENCRYPTED_SETTINGS:
            continue
        value = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if value is not None:
            settings[key] = value["value"]
    data["settings"] = settings

    for table in (_ROOT_TABLES + _CHILD_TABLES + _ALLOWLIST_TABLES + _ALLOWLIST_SCOPE_TABLES
                  + ("yt_channels",) + _YOUTUBE_SCOPE_TABLES + _BLOCK_TABLES + _WATCH_STATE_TABLES
                  + ("integration_people",)):
        rows = conn.execute(f"SELECT * FROM {table}").fetchall()
        data[table] = [dict(row) for row in rows]
    # Readable in the file: a stash holds domain rows, never a credential.
    data["integration_stash"] = [
        {**dict(row), "data": json.loads(row["data"])}
        for row in conn.execute("SELECT * FROM integration_stash ORDER BY integration")
    ]

    # source='manual' only -- see this module's own docstring for why
    # subscription-sourced rows (potentially 900,000+ for one category)
    # are deliberately left out.
    data["category_domains"] = [
        dict(row) for row in conn.execute(
            "SELECT * FROM category_domains WHERE source = 'manual'"
        ).fetchall()
    ]
    # Directly approved videos only; the rest of yt_videos is a cache.
    data["yt_videos"] = [dict(row) for row in conn.execute(_APPROVED_VIDEOS_SQL).fetchall()]
    return data


def export_secrets(conn: sqlite3.Connection) -> dict[str, str]:
    """The ENCRYPTED_SETTINGS this install has. The caller must encrypt
    them before they leave the box (dashboard/services/settings.py)."""
    secrets: dict[str, str] = {}
    for key in ENCRYPTED_SETTINGS:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            continue
        # The database keeps these encrypted under this install's own key
        # (common/stored_secrets.py); a backup carries the real value.
        secrets[key] = stored_secrets.get_secret(conn, key) if key in stored_secrets.SECRET_SETTINGS else row["value"]
    return secrets


def _stored_form(key: str, value: str) -> str:
    """How a restored setting is written: a secret is encrypted under this
    install's key, or the restore fails rather than store it readable."""
    if key not in stored_secrets.SECRET_SETTINGS:
        return value
    try:
        return stored_secrets.protect(key, value)
    except stored_secrets.StoredSecretError as exc:
        raise RestoreError(f"This install can't store the backup's secrets safely: {exc}") from exc


def has_unprotected_secrets(data: Any) -> bool:
    """True for a backup from before version 7 that carries a credential in
    plain text in its config."""
    if not isinstance(data, dict) or not isinstance(data.get("settings"), dict):
        return False
    version = data.get("format_version")
    if not isinstance(version, int) or version >= _SECRETS_SPLIT_VERSION:
        return False
    return any(data["settings"].get(key) for key in ENCRYPTED_SETTINGS if key != "adguard_username")


class RestoreError(Exception):
    """A backup file that's structurally invalid or from an
    incompatible/future format -- never a partial-application state,
    since restore_config() only starts writing after this would have
    already been raised."""


def _validate(data: dict[str, Any]) -> dict[str, Any]:
    """Raises RestoreError for anything restore_config() can't apply;
    otherwise returns the data in this version's shape (see
    _split_legacy_windows())."""
    if not isinstance(data, dict):
        raise RestoreError("Not a valid backup file (expected a JSON object).")
    version = data.get("format_version")
    if version not in _READABLE_VERSIONS:
        raise RestoreError(
            f"This backup is format version {version!r}, but this install expects "
            f"version {FORMAT_VERSION}. Restore it on a matching OptiGate version instead."
        )
    if version < 3:
        data = _split_legacy_windows(data)
    for table in _tables_for(version):
        if table not in data or not isinstance(data[table], list):
            raise RestoreError(f"Backup is missing or has a malformed '{table}' section.")
    if not isinstance(data.get("settings"), dict):
        raise RestoreError("Backup is missing or has a malformed 'settings' section.")
    if version >= _SWITCHES_VERSION:
        data = _checked_switch_sections(data)
    names = {}
    for schedule in data["schedules"]:
        _validate_time_zone(schedule)
        names[schedule.get("id")] = schedule.get("name", "?")
    for window in data["schedule_windows"]:
        _validate_window(window, names)
    return data


def _checked_switch_sections(data: dict[str, Any]) -> dict[str, Any]:
    """The two integration sections in the shape the tables take: only
    integrations this version has (a row for another one is dropped), and
    each stash checked now and turned back into text. A stash is only read
    when its integration is switched on, which may be months later: a bad
    one has to fail the restore, not that click."""
    known = {entry.key for entry in integration_registry.all_integrations()}
    data = dict(data)
    for table in _SWITCH_TABLES:
        if not all(isinstance(row, dict) for row in data[table]):
            raise RestoreError(f"Backup's '{table}' section has an entry that isn't an object.")
        data[table] = [row for row in data[table] if row.get("integration") in known]
    stashes = []
    for row in data["integration_stash"]:
        key = row["integration"]
        try:
            if not integration_switch.manages_rows(key):
                raise ValueError("this integration keeps no stash")
            integration_switch.check_stash(row.get("data"))
        except ValueError as exc:
            raise RestoreError(f"Backup has settings put away for {key} that can't be read: {exc}") from exc
        stashes.append({**row, "data": json.dumps(row["data"], sort_keys=True)})
    data["integration_stash"] = stashes
    return data


def _split_legacy_windows(data: dict[str, Any]) -> dict[str, Any]:
    """A version 1/2 backup keeps each schedule's one window in the
    schedule row itself; move it into a schedule_windows section (internal #29).
    A malformed schedules section is left for _validate() to report."""
    schedules = data.get("schedules")
    if not isinstance(schedules, list) or not all(isinstance(s, dict) for s in schedules):
        return data
    data = dict(data)
    data["schedules"], data["schedule_windows"] = [], []
    for schedule in schedules:
        missing = [c for c in _LEGACY_WINDOW_COLUMNS if c not in schedule]
        if missing:
            raise RestoreError(f"Backup has a schedule ({schedule.get('name', '?')!r}) with no {missing[0]}.")
        data["schedules"].append({k: v for k, v in schedule.items() if k not in _LEGACY_WINDOW_COLUMNS})
        data["schedule_windows"].append(
            {"schedule_id": schedule.get("id"), **{c: schedule[c] for c in _LEGACY_WINDOW_COLUMNS}}
        )
    return data


def _validate_time_zone(schedule: Any) -> None:
    """A schedule whose time zone or times don't parse makes schedule_eval
    raise, which stopped every AdGuard sync cycle and froze its rules
    (internal #51). The dashboard's own forms reject these; a backup file is
    checked the same way before anything is written."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if not isinstance(schedule, dict):
        raise RestoreError("Backup's 'schedules' section has an entry that isn't an object.")
    try:
        ZoneInfo(schedule["time_zone"])
    except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError) as exc:
        raise RestoreError(
            f"Backup has a schedule ({schedule.get('name', '?')!r}) with an invalid time zone: {exc}"
        ) from exc


def _validate_window(window: Any, names: dict) -> None:
    """Same reasoning as _validate_time_zone(), for one window's days and times."""
    if not isinstance(window, dict):
        raise RestoreError("Backup's 'schedule_windows' section has an entry that isn't an object.")
    name = names.get(window.get("schedule_id"), "?")
    try:
        if not isinstance(window["days_of_week"], str):
            raise TypeError("days_of_week")
        for key in ("start_time", "end_time"):
            hour, sep, minute = window[key].partition(":")
            if not sep or not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
                raise ValueError(key)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise RestoreError(f"Backup has a schedule ({name!r}) with an invalid time: {exc}") from exc


def _scope_column(table: str) -> str:
    """user_adguard_allowlist -> user_id, group_allowlist_groups -> group_id,
    yt_video_devices -> device_id."""
    if table.startswith("yt_"):
        return {"users": "user_id", "groups": "group_id", "devices": "device_id"}[table.rsplit("_", 1)[1]]
    return table.split("_", 1)[0] + "_id"


def restore_config(conn: sqlite3.Connection, data: dict[str, Any], secrets: dict[str, Any] | None = None) -> None:
    """Full replace, in one transaction (see this module's own docstring
    for why preserving original row ids makes this safe under
    PRAGMA foreign_keys=ON). Raises RestoreError -- and leaves the
    database completely untouched -- if `data` fails validation; nothing
    is deleted until validation has already passed.

    A backup older than a section (Global Always Allow before version 2,
    YouTube approvals before version 4) leaves that section's current
    state in place: its per-user/group/device grants are saved first and
    re-attached afterwards, matched by username, group name or MAC.

    `secrets` is a decrypted envelope's settings (export_secrets()'s
    shape). From version 7 on they are the only source of an
    ENCRYPTED_SETTINGS value: one in the config itself is ignored. With no
    `secrets`, this install's current ones are left as they are."""
    data = _validate(data)
    version = data["format_version"]
    if secrets is not None and not (
        isinstance(secrets, dict) and all(isinstance(v, str) for v in secrets.values())
    ):
        raise RestoreError("Backup's encrypted secrets are malformed.")
    has_allowlist = version >= 2
    has_youtube = version >= 4
    has_block_list = version >= 5
    has_switches = version >= _SWITCHES_VERSION

    conn.execute("BEGIN IMMEDIATE")
    try:
        # Deleting the root tables below cascades away every scope table's
        # per-user/group/device rows. For a section the backup doesn't
        # carry, save them with the username/group name/MAC they belong to,
        # and put back every one whose user/group/device the backup restores.
        kept_tables = (() if has_allowlist else _ALLOWLIST_SCOPE_TABLES) + (
            () if has_youtube else _YOUTUBE_SCOPE_TABLES)
        kept_grants = {}
        for table in kept_tables:
            column = _scope_column(table)
            target, identity = _SCOPE_TARGETS[column]
            kept_grants[table] = [
                dict(r) for r in conn.execute(
                    f"SELECT s.*, t.{identity} AS _identity FROM {table} s JOIN {target} t ON t.id = s.{column}"
                )
            ]

        # A backup from before format 8 doesn't carry the integration
        # switches (internal #172): remember who each is on for, by username.
        kept_people = [] if has_switches else [
            (r["integration"], r["username"]) for r in conn.execute(
                "SELECT p.integration, u.username FROM integration_people p JOIN users u ON u.id = p.user_id"
            )
        ]

        # Deleting the six root tables cascades to every child table
        # (including category_domains, both sources) via their own
        # ON DELETE CASCADE -- see this module's docstring.
        for table in _ROOT_TABLES:
            conn.execute(f"DELETE FROM {table}")
        if has_allowlist:
            for table in _ALLOWLIST_TABLES:
                conn.execute(f"DELETE FROM {table}")
        if has_block_list:
            conn.execute("DELETE FROM yt_blocked")
        if has_switches:
            # integration_people went with `users` above.
            conn.execute("DELETE FROM integration_stash")
        if has_youtube:
            # Channels are approvals only; videos are also a cache, so only
            # their approval is cleared -- except the rows the backup
            # brings back, which are replaced whole.
            conn.execute("DELETE FROM yt_channels")
            conn.execute("UPDATE yt_videos SET everyone = 0, approved_at = NULL")
            conn.executemany(
                "DELETE FROM yt_videos WHERE video_id = ?",
                [(row.get("video_id"),) for row in data["yt_videos"]],
            )

        for table in _tables_for(version):
            rows = data[table]
            if not rows:
                continue
            columns = list(rows[0].keys())
            # Column names come from the uploaded file and go into the SQL
            # text, so each must be a real column of this table (internal #109);
            # anything else aborts the restore (rolled back below).
            known = {info["name"] for info in conn.execute(f"PRAGMA table_info({table})")}
            unknown = [c for c in columns if c not in known]
            if unknown:
                raise RestoreError(f"Backup's '{table}' section has unknown column(s): {', '.join(map(str, unknown))}")
            placeholders = ", ".join("?" for _ in columns)
            column_list = ", ".join(columns)
            conn.executemany(
                f"INSERT INTO {table} ({column_list}) VALUES ({placeholders})",
                [tuple(row[c] for c in columns) for row in rows],
            )

        for table, rows in kept_grants.items():
            column = _scope_column(table)
            target, identity = _SCOPE_TARGETS[column]
            for row in rows:
                others = [c for c in row if c not in ("id", column, "_identity")]
                conn.execute(
                    f"INSERT OR IGNORE INTO {table} ({column}, {', '.join(others)}) "
                    f"SELECT t.id, {', '.join('?' for _ in others)} FROM {target} t WHERE t.{identity} = ?",
                    [row[c] for c in others] + [row["_identity"]],
                )

        # A backup from before wildcard input carries bare-dot patterns.
        db.escape_legacy_dot_patterns(conn)
        # ...and possibly a homepage rule stored as `^/`, which opens the whole site.
        db.anchor_bare_root_path_rules(conn)
        # ...and Always Allow grants on curated sites, which only a domain
        # grant honors now (internal #45). Re-run the one-time copy for this data.
        conn.execute("DELETE FROM settings WHERE key = ?", (db.CURATED_ALLOWLIST_MIGRATION_MARKER,))
        db._migrate_curated_allowlist_grants(conn)
        # Deleting `devices` above orphaned every binding (ON DELETE SET
        # NULL); re-attach them to the restored rows by MAC (internal #40).
        db.relink_orphaned_bindings(conn)
        if not has_switches:
            # Each integration's switch follows what the backup holds, and
            # its rows are made to match (live while on, stashed while off).
            for key in integration_switch.managed_keys():
                kept = [
                    r["id"] for integration, username in kept_people if integration == key
                    for r in conn.execute("SELECT id FROM users WHERE username = ?", (username,))
                ]
                integration_switch.adopt_restored_rows(conn, key, kept)

        settings = {
            key: value for key, value in data["settings"].items()
            if key in SETTINGS_ALLOWLIST
            and not (version >= _SECRETS_SPLIT_VERSION and key in ENCRYPTED_SETTINGS)
        }
        settings.update({key: value for key, value in (secrets or {}).items() if key in ENCRYPTED_SETTINGS})
        for key, value in settings.items():
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, _stored_form(key, value)),
            )
        if has_switches:
            # The backup's switches are in place now. One it doesn't name is
            # off; then every integration's rows are made to match.
            for key in integration_switch.managed_keys():
                setting = integration_registry.get(key).enabled_setting
                if setting not in settings:
                    db.set_setting(conn, setting, "0")
            integration_switch.reconcile_all(conn)
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.commit()


# ---- which integration switches a restore would flip (internal #172) ----

# How a backup's own rows say who an integration is on for, for the ones
# that don't keep that in integration_people: (users column, value).
_PERSON_COLUMN = {integration_registry.YOUTUBE: ("youtube_stage", "curated")}


def _switches_now(conn: sqlite3.Connection) -> dict[str, tuple[bool, set[str]]]:
    """{integration: (household switch, usernames it is on for)}. The
    people are listed whether the household switch is on or off."""
    state = {}
    for entry in integration_registry.all_integrations():
        ids = [row["id"] for row in conn.execute(entry.people_sql)]
        marks = ", ".join("?" for _ in ids)
        names = {r["username"] for r in conn.execute(f"SELECT username FROM users WHERE id IN ({marks})", ids)}
        state[entry.key] = (integration_registry.enabled(conn, entry.key), names)
    return state


def _switches_after(conn: sqlite3.Connection, data: dict[str, Any],
                    now: dict[str, tuple[bool, set[str]]]) -> dict[str, tuple[bool, set[str]]]:
    """What _switches_now() would return after restore_config(data).
    `data` is validated. tests/test_backup.py holds this to what a restore
    really does."""
    import matching  # as db.escape_legacy_dot_patterns()

    version = data["format_version"]
    carried = {
        key: value for key, value in data["settings"].items()
        if key in SETTINGS_ALLOWLIST and not (version >= _SECRETS_SPLIT_VERSION and key in ENCRYPTED_SETTINGS)
    }
    usernames = {user.get("id"): user.get("username") for user in data["users"]}
    state = {}
    for entry in integration_registry.all_integrations():
        key = entry.key
        if not integration_switch.manages_rows(key):
            # The switch is an ordinary setting and the people are a column
            # of `users`: both are whatever the backup holds.
            column, value = _PERSON_COLUMN[key]
            enabled = carried.get(entry.enabled_setting, "1" if now[key][0] else "0") == "1"
            people = {user.get("username") for user in data["users"] if user.get(column) == value}
        elif version >= _SWITCHES_VERSION:
            enabled = carried.get(entry.enabled_setting) == "1"
            people = {usernames.get(row.get("user_id")) for row in data["integration_people"]
                      if row.get("integration") == key}
        else:
            # integration_switch.adopt_restored_rows(): on when the backup
            # holds the integration's rows; the people are those switched
            # on here who are still there, or everyone when there are none.
            owned = set(integration_switch.owned_patterns(key))
            enabled = any(
                row.get("protected") and (matching.escape_legacy_dots(row.get("pattern") or "") or row.get("pattern"))
                in owned for row in data["domains"]
            )
            people = now[key][1] & set(usernames.values())
            if enabled and not people:
                people = set(usernames.values())
        state[key] = (enabled, people - {None})
    return state


def carries_switches(data: Any) -> bool:
    """Whether a backup says for itself which integrations are on."""
    return isinstance(data, dict) and isinstance(data.get("format_version"), int) \
        and data["format_version"] >= _SWITCHES_VERSION


def switch_changes(conn: sqlite3.Connection, data: dict[str, Any]) -> list[dict[str, Any]]:
    """Every integration switch restore_config(data) would flip, without
    writing anything: {"integration", "name", "enabled", "person"}, where
    `person` is None for the household switch and a display name for one
    person's. Someone the backup brings in already switched on counts;
    someone it removes does not. Raises RestoreError for a backup that
    can't be restored."""
    data = _validate(data)
    now = _switches_now(conn)
    after = _switches_after(conn, data, now)
    display = {user.get("username"): user.get("display_name") or user.get("username") for user in data["users"]}
    changes = []
    for entry in integration_registry.all_integrations():
        was_on, were = now[entry.key]
        on, people = after[entry.key]
        if on != was_on:
            changes.append({"integration": entry.key, "name": entry.name, "enabled": on, "person": None})
        for username in sorted(people ^ (were & set(display)), key=lambda name: (str(display[name]).lower(), name)):
            changes.append({"integration": entry.key, "name": entry.name, "enabled": username in people,
                            "person": display[username]})
    return changes
