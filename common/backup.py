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
  And each integration folder's own tables and settings (internal #152), in
  a section of their own: see FolderBackup below.
  And (format version 9, internal #276) holidays: holidays, holiday_dates and
  their user/group/device scope tables. A version 1-8 backup leaves the
  current holidays in place, re-attached the same way as Global Always
  Allow above.
  And (format version 10, internal #310) who each channel's live streams are
  on for: yt_live_access and its user/group/device tables. A version 4-9
  backup's channels only say whether live was on (include_live); the
  restore turns it on for whoever has the channel, as the upgrade did.
  And (format version 11, internal #265) alerts on the children's devices:
  push_subscriptions. Their signing key is an encrypted setting, so a
  configuration-only backup's subscriptions cannot be sent to. A version
  1-10 backup restores none (its devices replace the current ones), and
  each device turns alerts on again.
  And (format version 12, the Technitium work) the household's filter
  lists, filter_lists: a restore asks the controller to compile them
  again within a minute, because the compiled files on this box may
  belong to other rows. A version 1-11 backup leaves the current filter
  lists as they are. Also from format version 12: the admin's local DNS
  names, dns_local_names. A version 1-11 backup leaves the current local
  names as they are.
  And (format version 13, internal #214) the devices protected away from home:
  tunnel_peers, without the heartbeat and status columns (_TUNNEL_COLUMNS),
  so a restored box keeps every phone's tunnel without a new QR code. A
  version 1-12 backup keeps the current peers, re-attached to the restored
  device with the same MAC.
  And (format version 14, internal #134 phase 2) DNS-pinned connections'
  allow-list, dns_pin_expected; the blocking switches themselves are
  columns of users and devices. A version 1-13 backup leaves the current
  allow-list as it is.
  And (format version 15, internal #214 Phase 2) the phones the OptiGate app
  manages: managed_devices, without the last heartbeat (_MANAGED_COLUMNS).
  Only public keys; last_request_ms comes along so a request captured
  before the backup can't be replayed after a restore. A version 1-14
  backup keeps the current rows, re-attached to the restored device with
  the same MAC. Whatever the version, a restore on the box the phones
  belong to leaves the ones it manages now as they are (internal #819,
  common/kept_phones.py): their keys, tunnel address and live settings,
  which the file never holds.
  And (format version 16, internal #214 Phase 2 slice 3) each person's install
  approvals: app_approvals, the apps a parent approved or turned down
  (the switch itself is users.app_approvals). A version 1-15 backup keeps
  the current rows, re-attached to the restored person with the same
  username.
  And (format version 17, internal #214 Phase 2 slice 4) screen time on managed
  phones: schedule_apps, the apps each non-lockout schedule pauses, and
  bedtime_apps, each person's apps that keep working at bedtime. A
  version 1-16 backup keeps the current rows, re-attached to the restored
  schedule with the same name and the restored person with the same
  username.
  And (format version 18, internal #214 Phase 2 slice 5) limits on managed
  phones: daily_limits, each person's minutes a day by day of the week,
  and app_limits, their minutes a day in one app. A version 1-17 backup
  keeps the current rows, re-attached to the restored person with the
  same username.
  Format version 19 (filter lists, includes and skip reasons) adds no
  table: its filter_lists rows also carry skipped_by and excluded_count,
  which an older backup's rows lack; they restore with their defaults
  until the restore's compile fills them in. A restore that replaces the
  filter lists keeps the household's own Custom rules list: a backup from
  before it existed gets an empty one. Its categories rows also carry
  service_id and service_enabled (blocked services); a backup without
  them restores every category as an ordinary one.
- EXCLUDED: `category_domains` where source='subscription' -- these are
  mechanically re-fetched from the category's own `subscription_url`
  (category_fetch.py), not admin-authored; a real subscription category
  can hold 900,000+ rows (the Adult category alone, see
  idx_category_domains_pattern's own comment in db.py), so including
  them would make an ordinary backup file enormous for zero benefit --
  the categories row itself (with its subscription_url intact) is all a
  restore needs. A restore empties every downloaded list, so it asks the
  controller to download them all again within about a minute
  (category_fetch.request_sync(), internal #356); category blocking is
  incomplete until that finishes, which the restore notice and Health say.
  A blocked service's category has no subscription_url: its rows come back
  from the stored service catalog at the controller's next list update,
  which the restore also asks for (filter_lists_run_now_requested_at).
  Also excluded entirely: `service_catalog` (downloaded, replaced whole by
  each download), `series_cache` (a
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
- encrypted: a secret OptiGate needs in the clear, to present to another
  service or to use as a key (the YouTube API key, the tunnel key).
  Never in export_config()'s output; export_secrets() returns them
  separately, and the dashboard puts
  them in the backup only inside a passphrase-encrypted envelope
  (common/secret_envelope.py), or leaves them out ("configuration only").
  restore_config() takes them back through its `secrets` argument; without
  it, this install's current values stay.

Backups up to version 6 carry those settings in plain text. They still
restore; has_unprotected_secrets() lets the dashboard say so.

The CA certificate/private key files are NOT part of this module's own
job (they're not database rows) -- dashboard/services/settings_backup.py handles
those, with the private key inside the same encrypted envelope.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any

import category_fetch
import db
import filter_lists
import integration_folders
import integration_registry
import integration_switch
import parent_secrets
import stored_secrets
import tunnel
from kept_phones import KeptPhones, PhoneOutcome
from own_rule import OwnRule

FORMAT_VERSION = 19
# The first version whose config carries no usable secret (internal #176).
_SECRETS_SPLIT_VERSION = 7
# A setting named like this in an old config is a password in plain text
# (admin_password_hash ends otherwise).
_PLAIN_PASSWORD_SUFFIX = "_password"
# Older versions this install can still restore -- see restore_config().
_READABLE_VERSIONS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19)
# The first version that carries the integration switches (internal #172).
_SWITCHES_VERSION = 8
# The first version that carries holidays (internal #276).
_HOLIDAYS_VERSION = 9
# The first version that says who each channel's live streams are on for (internal #310).
_LIVE_ACCESS_VERSION = 10
# The first version that carries alerts on the children's devices (internal #265).
_ALERTS_VERSION = 11
# The first version that carries the household's filter lists and local DNS
# names (the Technitium work; 9, 10 and 11 were taken by main first).
_FILTER_LISTS_VERSION = 12
# The first version that carries the devices protected away from home (internal #214).
_TUNNEL_VERSION = 13
# The first version that carries DNS-pinned connections' allow-list (internal #134).
_PIN_EXPECTED_VERSION = 14
# The first version that carries the phones the OptiGate app manages (internal #214 Phase 2).
_MANAGED_VERSION = 15
# The first version that carries each person's install approvals (internal #214 Phase 2 slice 3).
_APPROVALS_VERSION = 16
# The first version that carries screen time on managed phones (internal #214 Phase 2 slice 4).
_SCREEN_TIME_VERSION = 17
# The first version that carries limits on managed phones (internal #214 Phase 2 slice 5).
_LIMITS_VERSION = 18
# The Technitium work branch wrote its filter lists (and local names) as
# format 9, then 11, until main took each number first: such a file has
# filter lists and lacks the table main's version brings. Version: (that
# table, what it holds).
_WORK_BRANCH_CLASHES = {
    _HOLIDAYS_VERSION: ("holidays", "holidays"),
    _ALERTS_VERSION: ("push_subscriptions", "alerts"),
}
# The values a backup's table rows may hold: what SQLite columns store.
_CELL_TYPES = (str, int, float, type(None))
# A version 1/2 schedule's own window columns (internal #29).
_LEGACY_WINDOW_COLUMNS = ("days_of_week", "start_time", "end_time")

# Deliberately an ALLOWLIST, not "the whole settings table" -- a few keys
# are internal/generated, not something a human configured, and must
# never round-trip through a backup:
#   secret_key             Flask's old session-cookie signing key. No longer
#                           made or read (internal #463), but installs from before
#                           still hold the row: it never leaves the box.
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
    "local_network",
    "block_page_mode",
    "safesearch_enabled",
    "safesearch_engines",               # SafeSearch's engines (common/safesearch_table.py)
    "household_time_zone",
    "optigate_hostname_prefix",
    "device_stale_days",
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
    # Technitium's upstream resolver (common/dns_resolver.py): forward or
    # recursive, the forwarders and their protocol, DNSSEC validation, and
    # the backup resolver the DNS App asks when Technitium's lookup fails.
    "dns_upstream_mode",
    "dns_forwarders",
    "dns_forwarder_protocol",
    "dns_dnssec_validation",
    "dns_backup_resolver",
    # YouTube integration (internal #139). The API key is a secret: see
    # ENCRYPTED_SETTINGS.
    "yt_enabled",
    "yt_api_key",
    "yt_quota_daily_limit",
    "yt_search_quota_daily",
    "yt_sync_interval_hours",
    "yt_search_retention_days",
    "yt_channel_video_limit",
    # The categories a parent unticked for YouTube's Watch page (a JSON
    # list of category ids, which a restore keeps: ids are restored).
    "yt_category_skips",
    # Crunchyroll's household switch (internal #172, format version 8). Who it is
    # on for and its stashed rows are tables: _SWITCH_TABLES.
    "crunchyroll_enabled",
    # Alerts on the children's devices (internal #265, format version 11). The
    # signing key is a secret: see ENCRYPTED_SETTINGS.
    "kids_alerts",
    "kids_alerts_text",
    "kids_alerts_vapid_key",
    # DNS protections (Settings > Filtering > DNS protections), compiled
    # into policy.json by the controller.
    "dns_aaaa_filter",
    "dns_rebinding_protection",
    "dns_rebinding_allowed",
    # Protection away from home (internal #214, common/tunnel.py). The peers
    # themselves are a table: _TUNNEL_TABLES. The box's private key is a
    # secret: see ENCRYPTED_SETTINGS.
    "tunnel_enabled",
    "tunnel_range",
    "tunnel_box_key",
    "tunnel_not_seen_minutes",
    "tunnel_asleep_minutes",
    "tunnel_endpoint",
    # Push alerts to the parents (common/ntfy_sender.py, internal #214). The
    # topic and token let anyone read or post the alerts: see
    # ENCRYPTED_SETTINGS.
    "ntfy_server",
    "ntfy_topic",
    "ntfy_token",
    # Keeps the endpoint's name on deSEC up to date (common/ddns.py). The
    # token can change the household's DNS: see ENCRYPTED_SETTINGS.
    "ddns_token",
    # Whose filter-list custom answers apply: the household's own lists or
    # every list (common/filter_lists.py, REWRITE_SCOPE_SETTING).
    "filter_lists_rewrite_scope",
    "update_check_enabled",             # Settings > General > Updates (internal #749)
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
# hashed. Never in export_config(); see export_secrets().
ENCRYPTED_SETTINGS = (
    "yt_api_key", "kids_alerts_vapid_key", "tunnel_box_key",
    "ntfy_topic", "ntfy_token", "ddns_token",
)
# Readable settings that say where a secret is sent. A restore with no
# encrypted envelope keeps this install's secrets, so it keeps these too:
# otherwise a backup could send them to its own server (internal #463).
SECRET_DESTINATION_SETTINGS = ("ntfy_server",)

# Every other setting key the code uses, and why it isn't configuration.
# tests/test_backup.py fails on any key found in the code that's in
# neither list, so a new setting forces a decision instead of silently
# going unbacked-up.
EXCLUDED_SETTINGS = {
    "secret_key": "this install's own session-signing key (see above)",
    "ddns_status": "status, not configuration",
    "home_address_status": "status, not configuration",
    "safety_alert_last_number": "the highest safety alert number used (internal #534): a restore must not set it back",
    "access_log_dropped_rows": "a running count of Report rows this install dropped",
    "access_log_dropped_at": "when this install last dropped a Report row",
    "dns_pinning_status": "nftables-manager's live DNS-pinning status (internal #134)",
    "household_paused_at": "a live pause, not configuration (resume it, don't restore it)",
    "migration_gh45_curated_allowlist_grants": "one-time migration marker for this database",
    "migration_retired_dns_settings": "one-time migration marker for this database",
    "household_pause_exempt_device_id": "part of the live pause above",
    "admin_tunnel_enabled": "remote admin's switch (internal #247): a restore must never open a way in",
    "interception_off": "interception turned off from the dashboard: live, not configuration (internal #142)",
    "seeded_crunchyroll_paths": "which seed items this install already inserted",
    "seeded_ai_site_domains": "which seed items this install already inserted",
    "cr_resolver_last_error": "diagnostic only",
    "network_sweep_last_run_at": "status, not configuration",
    "network_sweep_last_host_count": "status, not configuration",
    "network_sweep_run_now_requested_at": "a one-off button press",
    "nic_health_baseline": "this box's own NIC counters",
    "nic_live_until": "when live network-card monitoring switches itself off (internal #148)",
    "dns_pin_expected_seeded": "this database's one-time seed marker for the DNS-pinning allow-list (internal #134)",
    "nic_live_started_at": "when live network-card monitoring was last turned on (internal #148)",
    "sni_router_stat_squid_backend": "live counter",
    "sni_router_stat_direct_backend": "live counter",
    "sni_router_relay_problem": "live health of sni-router's relay",
    "sni_router_left_out_rules": "live health of sni-router's list",
    "allowlist_groups_migrated": "one-time migration marker",
    "yt_live_access_migrated": "one-time migration marker (internal #310)",
    "yt_quota_exhausted_day": "live YouTube quota state for one day",
    "yt_search_exhausted_day": "live YouTube search-allowance state for one day",
    "update_check_status": "the last check for a new OptiGate version (internal #749): status, not configuration",
    "update_job_seen": "which upgrade outcome the Events page already has (internal #749)",
    "yt_quota_alert_level": "which YouTube quota warning was last logged",
    "yt_sync_run_now_requested_at": "a one-off button press",
    "yt_last_sync_at": "status, not configuration",
    "yt_last_sync_error": "status, not configuration",
    "yt_key_check": "whether the Google key in use worked last time: status, not configuration",
    "dns_policy_version": "controller's last written DNS policy version (live state)",
    "filter_lists_run_now_requested_at": "a one-off button press",
    "category_fetch_run_now_requested_at": "a one-off request (a restore makes its own)",
    "category_fetch_run_now_answered": "status, not configuration",
    "yt_live_checked_at": "status, not configuration",
    "yt_live_check_requested_at": "a one-off request from the Watch page",
    # Was configuration (internal #135) until the classic interface was retired
    # (the internal planning notes). Nothing reads it now; an older backup that carries it
    # still restores, because restore only writes allowlisted keys.
    "ui_default": "retired classic/new interface switch",
    "technitium_versions": "the Technitium releases the controller last read from GitHub",
    "technitium_versions_checked_at": "status, not configuration",
    "technitium_versions_error": "status, not configuration",
    "technitium_versions_check_requested_at": "a one-off button press",
    "technitium_version_requested": "a switch request; the selected version lives on this box's versions volume",
    "technitium_version_status": "what this box's versions volume holds, mirrored by the controller",
    "technitium_version_hashes": "checksums this box recorded at a release's first download",
    "dns_server_alert": "the live Technitium-trouble alert",
    "service_catalog_updated_at": "status, not configuration (the blocked-services catalog's last download)",
    "service_catalog_error": "status, not configuration (the blocked-services catalog's last download)",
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
_V8_TABLES = _V6_TABLES + _SWITCH_TABLES
# Holidays (format version 9, internal #276). Not children of the root tables, so
# restore clears `holidays` explicitly; its dates and scope tables cascade.
_HOLIDAY_TABLES = ("holidays", "holiday_dates")
_HOLIDAY_SCOPE_TABLES = ("holiday_users", "holiday_groups", "holiday_devices")
_V9_TABLES = _V8_TABLES + _HOLIDAY_TABLES + _HOLIDAY_SCOPE_TABLES
# Who each channel's live streams are on for (format version 10, internal #310).
# They hang from yt_channels, so they come after it.
_LIVE_TABLES = ("yt_live_access", "yt_live_users", "yt_live_groups", "yt_live_devices")
_V10_TABLES = _V9_TABLES + _LIVE_TABLES
# Alerts on the children's devices (format version 11, internal #265). Each row
# hangs from a device, which keeps its id across a restore.
_ALERT_TABLES = ("push_subscriptions",)
_V11_TABLES = _V10_TABLES + _ALERT_TABLES
# The household's filter lists (format version 12). No foreign keys.
_FILTER_TABLES = ("filter_lists",)
# Local DNS names (format version 12, with filter_lists). No foreign keys.
_LOCAL_NAME_TABLES = ("dns_local_names",)
_V12_TABLES = _V11_TABLES + _FILTER_TABLES + _LOCAL_NAME_TABLES
# The devices protected away from home (format version 13, internal #214). Each
# row hangs from a device, which keeps its id across a restore. Only the
# configuration columns: the heartbeat and status are live.
_TUNNEL_TABLES = ("tunnel_peers",)
_TUNNEL_COLUMNS = ("id", "device_id", "address", "public_key", "created_at")
_V13_TABLES = _V12_TABLES + _TUNNEL_TABLES
# DNS-pinned connections' allow-list (format version 14, internal #134 phase 2).
# No foreign keys. An older backup leaves this box's list as it is.
_PIN_TABLES = ("dns_pin_expected",)
_V14_TABLES = _V13_TABLES + _PIN_TABLES
# The phones the OptiGate app manages (format version 15, internal #214 Phase 2).
# Each row hangs from a device. Not the last heartbeat: it is live.
_MANAGED_TABLES = ("managed_devices",)
_MANAGED_COLUMNS = ("id", "device_id", "signing_key", "app_version", "last_request_ms", "recovery_set_at",
                    "enrolled_at", "removal_requested_at")
_V15_TABLES = _V14_TABLES + _MANAGED_TABLES
# Each person's install approvals (format version 16, internal #214 Phase 2
# slice 3). Each row hangs from a user, which keeps its id across a restore.
_APPROVAL_TABLES = ("app_approvals",)
_V16_TABLES = _V15_TABLES + _APPROVAL_TABLES
# Screen time on managed phones (format version 17, internal #214 Phase 2 slice
# 4): rows hang from a schedule or a user, which keep their ids.
_SCREEN_TIME_TABLES = ("schedule_apps", "bedtime_apps")
_V17_TABLES = _V16_TABLES + _SCREEN_TIME_TABLES
# Limits on managed phones (format version 18, internal #214 Phase 2 slice 5):
# rows hang from a user, which keeps its id.
_LIMIT_TABLES = ("daily_limits", "app_limits")
_ALL_TABLES = _V17_TABLES + _LIMIT_TABLES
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
    if version < _HOLIDAYS_VERSION:
        return _V8_TABLES
    if version < _LIVE_ACCESS_VERSION:
        return _V9_TABLES
    if version < _ALERTS_VERSION:
        return _V10_TABLES
    if version < _FILTER_LISTS_VERSION:
        return _V11_TABLES
    if version < _TUNNEL_VERSION:
        return _V12_TABLES
    if version < _PIN_EXPECTED_VERSION:
        return _V13_TABLES
    if version < _MANAGED_VERSION:
        return _V14_TABLES
    if version < _APPROVALS_VERSION:
        return _V15_TABLES
    if version < _SCREEN_TIME_VERSION:
        return _V16_TABLES
    if version < _LIMITS_VERSION:
        return _V17_TABLES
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
    "config_generation": "counts this database's policy edits (internal #184); a restore's own writes bump it",
    "integration_schema_versions": "which migrations each integration folder's tables have had (internal #185): a property of this database file",
    "series_cache": "Crunchyroll title cache; rebuilds itself",
    "category_catalog": "catalog synced from v2fly; re-syncs on its own",
    "service_catalog": "the blocked-services catalog, downloaded by the controller; re-downloads on its own",
    "dns_unpinned": "live copy of nftables-manager's report-only findings (internal #134)",
    "nic_live_samples": "live network-card loss samples, kept 24 hours (internal #148)",
    "tunnel_status_history": "protected devices' status changes, kept 14 days (internal #214)",
    "admin_sessions": "live sign-in sessions for this install; never carried to another one",
    "admin_peers": "the admin's phones for managing from away (internal #247): a way in, never carried by a file",
    "managed_app": "the OptiGate app release for managed phones (internal #214 Phase 2): the APK isn't in a backup, so it is uploaded again",
    "managed_device_apps": "the apps each managed phone last reported (internal #214 Phase 2 slice 3): live state, each phone reports again",
    "managed_locations": "where managed phones were (internal #532): a child's movements, kept 14 days and never copied off the box",
    "managed_bypasses": "emergency bypasses managed phones reported: a log, not configuration",
    "managed_single_apps": "single-app mode managed phones reported (internal #716): a log, not configuration",
    "managed_messages": "messages parents sent to managed phones (internal #532): a 30-day log, not configuration",
    "managed_safety_alerts": "what safety scanning found on managed phones (internal #534): about a child, kept 14 days and never copied off the box",
    "managed_safety_categories": "which safety alerts push (internal #534): set with safety scanning, which a restore on another box leaves off",
    "managed_safety_media": "which photos safety scanning stored (internal #534): about a child, and the photos themselves never leave the box",
    "managed_device_usage": "the minutes each managed phone counted today and yesterday (internal #214 Phase 2 slice 5): live state",
    "time_requests": "children's requests for more time (internal #214 Phase 2 slice 5): each lasts a day",
    "extra_time": "time a parent added for one day (internal #214 Phase 2 slice 5): it lasts a day",
    "enrolment_tokens": "one-time enrolment codes, 15 minutes each (internal #214 Phase 2): a way in, never carried by a file",
    "yt_watch_events": "watch history",
    "yt_watch_progress": "where each person got to in each video: watch history",
    "yt_channel_backfill": "how far the sync has loaded each channel's older videos; it starts again after a restore",
    "yt_channel_live": "how far the sync has loaded each channel's live streams; it starts again after a restore",
    "yt_live_checks": "kids' looks for live streams, for a daily cap (internal #310)",
    "yt_unwatched": "derived from approvals and removals; rebuilt on the next look",
    "yt_searches": "search history",
    "yt_search_cache": "saved search answers; expire on their own",
    "yt_search_items": "saved search results; expire on their own",
    "yt_api_calls": "YouTube API usage log",
    "yt_assets": "OptiGate's copies of YouTube's player scripts; re-fetched",
    "integration_news": "the kids' \"New for you\" list (internal #224); low value, owner's choice",
    "integration_removed": "a child's tidy-up of their own Kids Dashboard list (internal #226); low value",
    "integration_unwatched": "derived from approvals and removals; rebuilt on the next look",
    "managed_overrides": "which of a phone's on-phone changes the box already has; live state",
}


# ---- integration folders (internal #152, docs/architecture/integration-folders.md) ----

@dataclass(frozen=True)
class FolderBackup:
    """What one integration folder puts in a backup, from its backup.py.
    Every name below is optional there; the lists mean what this module's
    own lists of the same name mean.

    TABLES              its tables a backup carries, parents first
    SETTINGS            its settings a backup carries (an allowlist)
    HASHED_SETTINGS     of those, one-way hashes
    ENCRYPTED_SETTINGS  of those, the ones only the encrypted envelope
                        carries (export_secrets())
    SECRET_SETTINGS     the ones stored encrypted on the box
                        (common/stored_secrets.py): each is also in
                        ENCRYPTED_SETTINGS, or in EXCLUDED_SETTINGS when a
                        backup leaves it out
    EXCLUDED_TABLES / EXCLUDED_SETTINGS
                        {name: why it isn't configuration}

    The backup holds them in data["integrations"][name]: {"name": its
    display name, "settings": {...}, "tables": {table: [rows]}}. Restoring
    a section replaces the folder's tables and settings whole, like the
    rest of a restore; a folder the backup has no section for is left as
    it is. A section for a folder this install doesn't have is skipped,
    and skipped_integrations() names it: the rest still restores."""

    name: str
    title: str
    tables: tuple[str, ...] = ()
    settings: tuple[str, ...] = ()
    hashed: tuple[str, ...] = ()
    encrypted: tuple[str, ...] = ()
    secret: tuple[str, ...] = ()
    excluded_tables: tuple[tuple[str, str], ...] = ()
    excluded_settings: tuple[tuple[str, str], ...] = ()

    @classmethod
    def from_module(cls, name: str, module: Any) -> FolderBackup:
        part = cls(
            name=name,
            title=next((e.name for e in integration_registry.all_integrations() if e.key == name), name),
            tables=tuple(getattr(module, "TABLES", ())),
            settings=tuple(getattr(module, "SETTINGS", ())),
            hashed=tuple(getattr(module, "HASHED_SETTINGS", ())),
            encrypted=tuple(getattr(module, "ENCRYPTED_SETTINGS", ())),
            secret=tuple(getattr(module, "SECRET_SETTINGS", ())),
            excluded_tables=tuple(dict(getattr(module, "EXCLUDED_TABLES", {})).items()),
            excluded_settings=tuple(dict(getattr(module, "EXCLUDED_SETTINGS", {})).items()),
        )
        problems = [
            ("HASHED_SETTINGS", set(part.hashed) - set(part.settings), "must be in SETTINGS"),
            ("ENCRYPTED_SETTINGS", set(part.encrypted) - set(part.settings), "must be in SETTINGS"),
            ("SECRET_SETTINGS", set(part.secret) - set(part.encrypted) - {k for k, _ in part.excluded_settings},
             "must be in ENCRYPTED_SETTINGS or EXCLUDED_SETTINGS"),
            ("HASHED_SETTINGS", set(part.hashed) & set(part.encrypted), "can't also be encrypted"),
            ("EXCLUDED_TABLES", set(part.tables) & {t for t, _ in part.excluded_tables}, "are backed up"),
            ("EXCLUDED_SETTINGS", set(part.settings) & {k for k, _ in part.excluded_settings}, "are backed up"),
        ]
        for label, names, why in problems:
            if names:
                raise ValueError(f"integration folder {name!r}: {label} {sorted(names)} {why}")
        return part

    @property
    def readable_settings(self) -> tuple[str, ...]:
        """The settings the readable config carries."""
        return tuple(key for key in self.settings if key not in self.encrypted)

    def export(self, conn: sqlite3.Connection) -> dict[str, Any]:
        settings = {}
        for key in self.readable_settings:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            if row is not None:
                settings[key] = row["value"]
        tables = {table: [dict(row) for row in conn.execute(f"SELECT * FROM {table}")] for table in self.tables}
        return {"name": self.title, "settings": settings, "tables": tables}

    def check(self, section: Any) -> None:
        """Raises RestoreError for a section restore() couldn't apply."""
        if not isinstance(section, dict) or not isinstance(section.get("settings"), dict) \
                or not isinstance(section.get("tables"), dict):
            raise RestoreError(f"Backup's section for {self.title} is malformed.")
        for table in self.tables:
            rows = section["tables"].get(table, [])
            if not isinstance(rows, list):
                raise RestoreError(f"Backup's '{table}' section for {self.title} is malformed.")
            _check_rows(f"'{table}' section for {self.title}", rows)
        _check_settings(f"settings for {self.title}", section["settings"])

    def restore(self, conn: sqlite3.Connection, section: dict[str, Any]) -> None:
        """Replaces this folder's tables and readable settings with the
        section's. A table the section doesn't have (a backup made before
        the folder added it) is left as it is."""
        carried = [table for table in self.tables if table in section["tables"]]
        for table in reversed(carried):
            conn.execute(f"DELETE FROM {table}")
        for table in carried:
            _insert_rows(conn, table, section["tables"][table])
        keys = self.readable_settings
        if keys:
            conn.execute(f"DELETE FROM settings WHERE key IN ({', '.join('?' for _ in keys)})", keys)
        for key in keys:
            if key in section["settings"]:
                conn.execute("INSERT INTO settings (key, value) VALUES (?, ?)",
                             (key, _stored_form(key, section["settings"][key])))


def _folder_backups(folders: integration_folders.IntegrationFolders) -> tuple[FolderBackup, ...]:
    """Each folder's FolderBackup. A table or setting it names that this
    module or another folder already decides is refused: one owner each."""
    parts = tuple(FolderBackup.from_module(name, module) for name, module in folders.modules("backup"))
    tables = set(_ALL_TABLES) | set(EXCLUDED_TABLES)
    settings = set(SETTINGS_ALLOWLIST) | set(EXCLUDED_SETTINGS)
    for part in parts:
        mine_tables = set(part.tables) | {t for t, _ in part.excluded_tables}
        mine_settings = set(part.settings) | {k for k, _ in part.excluded_settings}
        taken = sorted((mine_tables & tables) | (mine_settings & settings))
        if taken:
            raise ValueError(f"integration folder {part.name!r}: {taken} already decided elsewhere")
        tables |= mine_tables
        settings |= mine_settings
    return parts


FOLDER_BACKUPS = _folder_backups(integration_folders.FOLDERS)


def _folder_sections(data: dict[str, Any]) -> dict[str, Any]:
    """The backup's integration folder sections ({} before internal #152)."""
    sections = data.get("integrations", {})
    return sections if isinstance(sections, dict) else {}


def skipped_integrations(data: Any) -> list[str]:
    """The integrations a restore of `data` leaves out because this install
    doesn't have them, by display name: each folder section with no folder
    here, and each integration someone was switched on for that this
    install has no entry for."""
    if not isinstance(data, dict):
        return []
    present = {part.name for part in FOLDER_BACKUPS}
    known = {entry.key for entry in integration_registry.all_integrations()}
    names = {key: (section.get("name") if isinstance(section, dict) and isinstance(section.get("name"), str)
                   else key)
             for key, section in _folder_sections(data).items() if key not in present}
    for table in _SWITCH_TABLES:
        rows = data.get(table)
        for row in rows if isinstance(rows, list) else []:
            key = row.get("integration") if isinstance(row, dict) else None
            if isinstance(key, str) and key not in known:
                names.setdefault(key, key)
    return sorted(map(str, names.values()), key=str.lower)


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
                  + ("integration_people",) + _HOLIDAY_TABLES + _HOLIDAY_SCOPE_TABLES + _LIVE_TABLES
                  + _ALERT_TABLES + _FILTER_TABLES + _LOCAL_NAME_TABLES + _PIN_TABLES + _APPROVAL_TABLES
                  + _SCREEN_TIME_TABLES + _LIMIT_TABLES):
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
    data["tunnel_peers"] = [
        dict(row) for row in conn.execute(f"SELECT {', '.join(_TUNNEL_COLUMNS)} FROM tunnel_peers ORDER BY id")
    ]
    data["managed_devices"] = [
        dict(row) for row in conn.execute(f"SELECT {', '.join(_MANAGED_COLUMNS)} FROM managed_devices ORDER BY id")
    ]
    # Each integration folder's own section; none without a folder.
    sections = {part.name: part.export(conn) for part in FOLDER_BACKUPS}
    if sections:
        data["integrations"] = sections
    return data


def export_secrets(conn: sqlite3.Connection) -> dict[str, str]:
    """The ENCRYPTED_SETTINGS this install has, and each managed phone's
    parent-code secret (common/parent_secrets.py, internal #484). The caller must
    encrypt them before they leave the box
    (dashboard/services/settings_backup.py)."""
    secrets: dict[str, str] = {}
    for key in _encrypted_settings():
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            continue
        # The database keeps these encrypted under this install's own key
        # (common/stored_secrets.py); a backup carries the real value.
        secrets[key] = stored_secrets.get_secret(conn, key) if key in stored_secrets.SECRET_SETTINGS else row["value"]
    secrets.update(parent_secrets.export(conn))
    return secrets


def _encrypted_settings() -> tuple[str, ...]:
    """ENCRYPTED_SETTINGS and each integration folder's."""
    return ENCRYPTED_SETTINGS + tuple(key for part in FOLDER_BACKUPS for key in part.encrypted)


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
    plain text in its config: one of today's secrets, or a password of a
    service OptiGate no longer uses (a restore ignores that one, but the
    file still holds it)."""
    if not isinstance(data, dict) or not isinstance(data.get("settings"), dict):
        return False
    version = data.get("format_version")
    if not isinstance(version, int) or version >= _SECRETS_SPLIT_VERSION:
        return False
    settings = data["settings"]
    return any(settings.get(key) for key in ENCRYPTED_SETTINGS) or any(
        value for key, value in settings.items() if key.endswith(_PLAIN_PASSWORD_SUFFIX)
    )


class RestoreError(Exception):
    """A backup file that's structurally invalid or from an
    incompatible/future format -- never a partial-application state,
    since restore_config() only starts writing after this would have
    already been raised."""


def _validate(data: dict[str, Any]) -> dict[str, Any]:
    """Raises RestoreError for anything restore_config() can't apply;
    otherwise returns the data in this version's shape (see
    _split_legacy_windows()). A value of a shape no check below expected
    (a list where a name belongs) is still a bad file, never a 500 (internal #463)."""
    try:
        return _validated(data)
    except (TypeError, KeyError, AttributeError) as exc:
        raise RestoreError(f"Backup has a value of the wrong kind: {exc!r}") from exc


def _validated(data: dict[str, Any]) -> dict[str, Any]:
    """_validate() without the catch-all."""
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
    data = _without_retired_columns(data)
    clash = _WORK_BRANCH_CLASHES.get(version)
    if clash and clash[0] not in data and any(t in data for t in _FILTER_TABLES):
        raise RestoreError(
            f"This backup is from a test build of OptiGate's new DNS engine (format version {version} with filter "
            f"lists and no {clash[1]}), which this install can't read. Take a new backup."
        )
    for table in _tables_for(version):
        if table not in data or not isinstance(data[table], list):
            raise RestoreError(f"Backup is missing or has a malformed '{table}' section.")
    if not isinstance(data.get("settings"), dict):
        raise RestoreError("Backup is missing or has a malformed 'settings' section.")
    _check_settings("'settings' section", data["settings"])
    _validate_settings(data["settings"])
    if version >= _SWITCHES_VERSION:
        data = _checked_switch_sections(data)
    # After the stashes are back to text.
    for table in _tables_for(version):
        _check_rows(f"'{table}' section", data[table])
    if not isinstance(data.get("integrations", {}), dict):
        raise RestoreError("Backup has a malformed 'integrations' section.")
    sections = _folder_sections(data)
    for part in FOLDER_BACKUPS:
        if part.name in sections:
            part.check(sections[part.name])
    for domain in data["domains"]:
        _validate_own_rule(domain)
    names = {}
    for schedule in data["schedules"]:
        _validate_time_zone(schedule)
        names[schedule.get("id")] = schedule.get("name", "?")
    for window in data["schedule_windows"]:
        _validate_window(window, names)
    if version >= _HOLIDAYS_VERSION:
        _validate_holidays(data)
    return data


def _validate_own_rule(domain: dict[str, Any]) -> None:
    """Every process reads it with the rest of the policy, so a bad one has to fail the restore."""
    text = domain.get("own_rule")
    if text is None:
        return

    try:
        OwnRule.from_json(text)
    except (ValueError, TypeError) as exc:
        raise RestoreError(f"Backup has a rule put away for {domain.get('pattern')} that can't be read: {exc}") from exc


def _check_rows(where: str, rows: list[Any]) -> None:
    """Each row is an object of plain values, as export_config() writes
    them; anything else would fail deep inside the restore."""
    for row in rows:
        if not isinstance(row, dict) or not row:
            raise RestoreError(f"Backup's {where} has an entry that isn't an object with values.")
        if not all(isinstance(value, _CELL_TYPES) for value in row.values()):
            raise RestoreError(f"Backup's {where} has a value that isn't text or a number.")


def _check_settings(where: str, settings: dict[str, Any]) -> None:
    """Every setting is stored as text."""
    if not all(isinstance(value, str) for value in settings.values()):
        raise RestoreError(f"Backup's {where} has a value that isn't text.")


def _validate_settings(settings: dict[str, Any]) -> None:
    """The settings that reach generated configuration get the checks
    their Settings page applies (internal #463). Their readers also refuse a bad
    stored value, so this is about telling the admin, not the only guard."""
    prefix = settings.get("optigate_hostname_prefix", "")
    if prefix and not db.OPTIGATE_PREFIX_RE.fullmatch(prefix):
        raise RestoreError(f"Backup's household address {prefix!r} isn't a valid name.")
    tunnel_range = settings.get(tunnel.RANGE_SETTING, "")
    if tunnel_range:
        try:
            tunnel.parse_range(tunnel_range, settings.get("local_network", ""))
        except tunnel.TunnelError as exc:
            raise RestoreError(f"Backup's tunnel range can't be used: {exc}") from exc


def _without_retired_columns(data: dict[str, Any]) -> dict[str, Any]:
    """A backup taken before a column was dropped (db.RETIRED_COLUMNS, GH
    #360) still carries it, and _insert_rows() refuses a column the table
    doesn't have. Nothing read those columns, so they are left out. A
    malformed section is left for _validate() to report."""
    data = dict(data)
    for table, retired in db.RETIRED_COLUMNS.items():
        rows = data.get(table)
        if isinstance(rows, list) and all(isinstance(row, dict) for row in rows):
            data[table] = [{k: v for k, v in row.items() if k not in retired} for row in rows]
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
    raise, which would stop every DNS policy cycle and freeze the policy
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


def _validate_holidays(data: dict[str, Any]) -> None:
    """Same reasoning as _validate_time_zone(): a holiday whose day type
    or dates don't parse would make every schedule check raise."""
    from datetime import date

    import holiday_calendar

    holidays = {}
    for holiday in data["holidays"]:
        if not isinstance(holiday, dict):
            raise RestoreError("Backup's 'holidays' section has an entry that isn't an object.")
        holidays[holiday.get("id")] = holiday
    for dates in data["holiday_dates"]:
        if not isinstance(dates, dict):
            raise RestoreError("Backup's 'holiday_dates' section has an entry that isn't an object.")
        holiday = holidays.get(dates.get("holiday_id"), {})
        try:
            holiday_calendar.HolidayDates(
                holiday_id=0, name="", day_type=holiday.get("day_type"),
                start=date.fromisoformat(dates["start_date"]), end=date.fromisoformat(dates["end_date"]),
                yearly=bool(dates.get("yearly")),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise RestoreError(f"Backup has a holiday ({holiday.get('name', '?')!r}) with invalid dates: {exc}") from exc


def _scope_column(table: str) -> str:
    """user_adguard_allowlist -> user_id, group_allowlist_groups -> group_id,
    yt_video_devices -> device_id, holiday_users -> user_id."""
    if table.startswith(("yt_", "holiday_")):
        return {"users": "user_id", "groups": "group_id", "devices": "device_id"}[table.rsplit("_", 1)[1]]
    return table.split("_", 1)[0] + "_id"


@dataclass(frozen=True)
class KeptRows:
    """A table an older backup doesn't carry: this box's rows, saved with
    their owner's natural key (a username, group name, MAC or schedule
    name) before the restore deletes them, and put back for each owner the
    backup restores; a row whose owner it doesn't restore is dropped.
    `columns` are the ones kept besides the owner (None: all but `id`).
    Every name is this module's, never the file's."""

    table: str
    owner_column: str
    owner_table: str
    owner_key: str
    columns: tuple[str, ...] | None = None

    @classmethod
    def scope(cls, table: str) -> KeptRows:
        """A per-user, group or device grant table."""
        column = _scope_column(table)
        target, identity = _SCOPE_TARGETS[column]
        return cls(table, column, target, identity)

    def save(self, conn: sqlite3.Connection) -> list[dict[str, Any]]:
        columns = self._kept_columns(conn)
        return [dict(r) for r in conn.execute(
            f"SELECT {', '.join('t.' + c for c in columns)}, o.{self.owner_key} AS _identity "
            f"FROM {self.table} t JOIN {self.owner_table} o ON o.id = t.{self.owner_column}"
        )]

    def put_back(self, conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> None:
        for row in rows:
            columns = [c for c in row if c != "_identity"]
            conn.execute(
                f"INSERT OR IGNORE INTO {self.table} ({self.owner_column}, {', '.join(columns)}) "
                f"SELECT o.id, {', '.join('?' for _ in columns)} FROM {self.owner_table} o "
                f"WHERE o.{self.owner_key} = ?",
                [row[c] for c in columns] + [row["_identity"]],
            )

    def _kept_columns(self, conn: sqlite3.Connection) -> list[str]:
        if self.columns is not None:
            names = self.columns
        else:
            names = tuple(info["name"] for info in conn.execute(f"PRAGMA table_info({self.table})"))
        return [c for c in names if c not in ("id", self.owner_column)]


@dataclass(frozen=True)
class KeptColumn:
    """One column of a root table an older backup doesn't carry: this
    box's value, saved by the row's natural key before the restore and put
    back on the row of that name the backup restores. Same use as KeptRows."""

    table: str
    key: str
    column: str

    def save(self, conn: sqlite3.Connection) -> list[dict[str, Any]]:
        return [dict(r) for r in conn.execute(f"SELECT {self.key}, {self.column} FROM {self.table}")]

    def put_back(self, conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> None:
        conn.executemany(
            f"UPDATE {self.table} SET {self.column} = ? WHERE {self.key} = ?",
            [(row[self.column], row[self.key]) for row in rows],
        )


def _kept_rows(version: int) -> list[KeptRows | KeptColumn]:
    """The tables a backup of this format doesn't carry, whose rows this
    box keeps through the restore."""
    kept = [KeptRows.scope(table) for table in
            (() if version >= 2 else _ALLOWLIST_SCOPE_TABLES)
            + (() if version >= 4 else _YOUTUBE_SCOPE_TABLES)
            + (() if version >= _HOLIDAYS_VERSION else _HOLIDAY_SCOPE_TABLES)]
    # internal #214: no phone loses its tunnel or its way back to the box.
    if version < _TUNNEL_VERSION:
        kept.append(KeptRows("tunnel_peers", "device_id", "devices", "mac_address", _TUNNEL_COLUMNS))
    if version < _MANAGED_VERSION:
        kept.append(KeptRows("managed_devices", "device_id", "devices", "mac_address", _MANAGED_COLUMNS))
    # No child's install approvals, screen time or limits are lost.
    if version < _APPROVALS_VERSION:
        kept.append(KeptRows("app_approvals", "user_id", "users", "username",
                             ("package", "label", "decision", "decided_at")))
    if version < _SCREEN_TIME_VERSION:
        kept.append(KeptRows("schedule_apps", "schedule_id", "schedules", "name", ("package", "label")))
        # internal #718: a kept list keeps what it means, paused or the only ones that work.
        kept.append(KeptColumn("schedules", "name", "app_mode"))
        kept.append(KeptRows("bedtime_apps", "user_id", "users", "username", ("package", "label")))
    if version < _LIMITS_VERSION:
        kept.append(KeptRows("daily_limits", "user_id", "users", "username", ("weekday", "minutes")))
        kept.append(KeptRows("app_limits", "user_id", "users", "username", ("package", "label", "minutes")))
    return kept


def _insert_rows(conn: sqlite3.Connection, table: str, rows: list[dict[str, Any]]) -> None:
    """Inserts a backup's rows into `table`, a name from this module or a
    folder's backup.py, never from the file."""
    if not rows:
        return
    columns = list(rows[0].keys())
    # Column names come from the uploaded file and go into the SQL
    # text, so each must be a real column of this table (internal #109);
    # anything else aborts the restore (rolled back by the caller).
    known = {info["name"] for info in conn.execute(f"PRAGMA table_info({table})")}
    unknown = [c for c in columns if c not in known]
    if unknown:
        raise RestoreError(f"Backup's '{table}' section has unknown column(s): {', '.join(map(str, unknown))}")
    if any(set(row) != set(columns) for row in rows):
        raise RestoreError(f"Backup's '{table}' section has rows with different columns.")
    placeholders = ", ".join("?" for _ in columns)
    column_list = ", ".join(columns)
    conn.executemany(
        f"INSERT INTO {table} ({column_list}) VALUES ({placeholders})",
        [tuple(row[c] for c in columns) for row in rows],
    )


def _kept_phones(conn: sqlite3.Connection, data: dict[str, Any], secrets: dict[str, Any] | None) -> KeptPhones:
    """`data` is validated; only the tables its version carries count."""
    return KeptPhones(conn, {table: data[table] for table in _tables_for(data["format_version"])}, secrets)


def phone_outcomes(conn: sqlite3.Connection, data: dict[str, Any],
                   secrets: dict[str, Any] | None = None) -> list[PhoneOutcome]:
    """Every phone the OptiGate app manages now, and whether it keeps its
    enrolment through restore_config(data, secrets). Writes nothing. Raises
    RestoreError for a backup that can't be restored."""
    return _kept_phones(conn, _validate(data), secrets).survey()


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
    `secrets`, this install's current ones are left as they are.

    A format-12 backup replaces the filter lists and asks the controller to
    compile them again (filter_lists.RUN_NOW_SETTING). Every backup leaves
    the downloaded category lists empty, and asks the controller to
    download them again (category_fetch.request_sync(), internal #356)."""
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
    has_holidays = version >= _HOLIDAYS_VERSION
    has_filter_lists = version >= _FILTER_LISTS_VERSION
    has_local_names = version >= _FILTER_LISTS_VERSION
    has_pin_expected = version >= _PIN_EXPECTED_VERSION

    conn.execute("BEGIN IMMEDIATE")
    try:
        # Deleting the root tables below cascades away every scope table's
        # per-user/group/device rows, and the rows of the tables hanging
        # from them. For a table the backup doesn't carry, save them with
        # the username, group name, MAC or schedule name they belong to.
        kept = [(table, table.save(conn)) for table in _kept_rows(version)]

        # A backup from before format 8 doesn't carry the integration
        # switches (internal #172): remember who each is on for, by username.
        kept_people = [] if has_switches else [
            (r["integration"], r["username"]) for r in conn.execute(
                "SELECT p.integration, u.username FROM integration_people p JOIN users u ON u.id = p.user_id"
            )
        ]

        # internal #819: this box's managed phones wait on stand-in devices.
        phones = _kept_phones(conn, data, secrets)
        phones.detach()

        # Deleting the six root tables cascades to every child table
        # (including category_domains, both sources) via their own
        # ON DELETE CASCADE -- see this module's docstring. Only the
        # stand-ins have an id below 0.
        for table in _ROOT_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE id > 0")
        if has_allowlist:
            for table in _ALLOWLIST_TABLES:
                conn.execute(f"DELETE FROM {table}")
        if has_block_list:
            conn.execute("DELETE FROM yt_blocked")
        if has_filter_lists:
            conn.execute("DELETE FROM filter_lists")
        if has_local_names:
            conn.execute("DELETE FROM dns_local_names")
        if has_pin_expected:
            conn.execute("DELETE FROM dns_pin_expected")
        if has_switches:
            # integration_people went with `users` above.
            conn.execute("DELETE FROM integration_stash")
        if has_holidays:
            conn.execute("DELETE FROM holidays")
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
            _insert_rows(conn, table, phones.rows_beside(table, data))
        # Each integration folder the backup has a section for; one without
        # a folder here is skipped (skipped_integrations()).
        sections = _folder_sections(data)
        for part in FOLDER_BACKUPS:
            if part.name in sections:
                part.restore(conn, sections[part.name])

        # ...and put back every one whose owner the backup restores.
        for table, rows in kept:
            table.put_back(conn, rows)
        phones.reattach()

        if has_youtube and version < _LIVE_ACCESS_VERSION:
            # Its channels say only whether live streams were on: on for
            # whoever has the channel, as the upgrade does (internal #310).
            db.live_access_from_include_live(conn)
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
        # Every category's rows were replaced, whatever version the backup
        # carried: the DNS plugin's copies are re-exported.
        db.bump_category_domains_version(conn)
        # ...and every downloaded list went with them (the backup carries
        # only manual rows): the controller downloads them all again within
        # a minute, rather than at its next daily run (internal #356).
        category_fetch.request_sync(conn)
        if has_filter_lists:
            # The rows came back with another time's (or another box's) compile
            # state: the controller compiles every list again within a minute.
            db.set_setting(conn, filter_lists.RUN_NOW_SETTING, db.now_iso())
            # A backup from before the household's own rules list existed
            # doesn't hold it.
            filter_lists.CustomRulesList(conn).ensure(db.now_iso())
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
            and not (secrets is None and key in SECRET_DESTINATION_SETTINGS)
            and key not in phones.settings()
        }
        settings.update({key: value for key, value in (secrets or {}).items() if key in _encrypted_settings()})
        for key, value in settings.items():
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, _stored_form(key, value)),
            )
        # The managed phones are back: their parent-code secrets (internal #484).
        parent_secrets.restore(conn, secrets or {}, phones.with_own_parent_secret())
        if has_switches:
            # The backup's switches are in place now. One it doesn't name is
            # off; then every integration's rows are made to match.
            for key in integration_switch.managed_keys():
                setting = integration_registry.get(key).enabled_setting
                if setting not in settings:
                    db.set_setting(conn, setting, "0")
            integration_switch.reconcile_all(conn)
    except sqlite3.IntegrityError as exc:
        # A value the schema refuses (a NOT NULL, CHECK or foreign key):
        # the file is at fault, not this install.
        conn.execute("ROLLBACK")
        raise RestoreError(f"Backup has data this install's database refuses: {exc}") from exc
    except parent_secrets.ParentSecretError as exc:
        conn.execute("ROLLBACK")
        raise RestoreError(str(exc)) from exc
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


def _switches_after(data: dict[str, Any],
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
    folders = {part.name: part for part in FOLDER_BACKUPS}
    state = {}
    for entry in integration_registry.all_integrations():
        key = entry.key
        if key not in _PERSON_COLUMN and not integration_switch.manages_rows(key):
            # An integration folder's (internal #152).
            enabled, people = _folder_switch_after(entry, folders.get(key), data, now, usernames)
        elif not integration_switch.manages_rows(key):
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


def _folder_switch_after(entry: integration_registry.Integration, part: FolderBackup | None, data: dict[str, Any],
                         now: dict[str, tuple[bool, set[str]]], usernames: dict) -> tuple[bool, set[str]]:
    """_switches_after() for an integration folder's entry: its switch is
    whatever its section holds (left as it is without one), and the people
    are its integration_people rows, which go with `users` in a backup
    from before format 8."""
    section = _folder_sections(data).get(entry.key)
    if part is not None and section is not None and entry.enabled_setting in part.readable_settings:
        enabled = section["settings"].get(entry.enabled_setting) == "1"
    else:
        enabled = now[entry.key][0]
    if data["format_version"] < _SWITCHES_VERSION:
        return enabled, set()
    return enabled, {usernames.get(row.get("user_id")) for row in data["integration_people"]
                     if row.get("integration") == entry.key}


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
    after = _switches_after(data, now)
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
