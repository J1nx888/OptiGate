# Database schema

The single SQLite database every OptiGate component shares: where it lives, how connections and migrations work, every table and column, every `settings` key, the enumerations, the canonical access-log reason codes, and what backup/restore carries. Read it before adding a table, a column, a setting or a reason code, or before writing SQL against a table you haven't touched.

**Source:** `common/db.py` (the `SCHEMA` string, `get_conn()`, `init_db()`, `init_db_once()`, `_migrate()`, settings helpers), `common/backup.py`, `defaults/seed_defaults.py`, `phase3/nftables-manager/internal/dbsource/` (the Go reader/writer), `common/logging_util.py` and every `log_access()` caller, `dashboard/services/report.py` (reason labels and Approve rules)

**Related:** [SQL review, 2026-10-04](sql-review.md) (internal #166) · [Common library](../backend/common-library.md) · [Seed data](../backend/seed-data.md) · [Design decisions](../architecture/design-decisions.md) · [Dashboard services](../dashboard/services.md) · [YouTube](../features/youtube.md) · [Interception daemons](../server/interception.md)

## At a glance

- **One file:** `/config/optigate.db` (env `OG_DB_PATH`, read once into `db.DB_PATH`) on the `optigate_config` Docker volume, mounted by `proxy`, `dashboard`, `controller` and `nftables-manager`. WAL mode, so `optigate.db-wal` and `optigate.db-shm` sit beside it.
- **64 tables and 28 named indexes, all in `common/db.py`** (`SCHEMA`, plus one index `_migrate_locked()` creates). No ORM, no schema-version table, no migration files: `init_db()` runs `SCHEMA` (all `CREATE ... IF NOT EXISTS`) and then the idempotent `_migrate()`.
- **Every Python connection comes from `db.get_conn()`:** autocommit (`isolation_level=None`), `journal_mode=WAL`, `busy_timeout=5000`, `foreign_keys=ON`, `synchronous=NORMAL` (`FULL` with `durable=True`, used for an admin's edits), `journal_size_limit` 64 MB, `sqlite3.Row` rows. Multi-statement writes use `db.transaction(conn)` (`BEGIN IMMEDIATE`).
- **The Go `nftables-manager` is the only non-Python client:** it reads `interception_runtime.desired_policy_json` and three `settings` keys, and writes its own `nft_*` health columns, `dns_unpinned` and `settings.dns_pinning_status`.
- **No caching layer:** the Squid helpers re-query on every request, so a dashboard edit takes effect on the next connection.
- **Conventions:** timestamps are TEXT `YYYY-MM-DDTHH:MM:SSZ` UTC from `db.now_iso()`, compared as strings; booleans are INTEGER 0/1; domain `pattern` columns hold anchored regex bodies, not hostnames; ids are `INTEGER PRIMARY KEY` rowids except the YouTube tables, which key on YouTube's own ids.
- **Foreign keys are enforced** (`foreign_keys=ON` on every Python connection). Deleting a root row cascades through every grant table, which is why rebuilding a parent table is never safe.
- **Backups** (`common/backup.py`, format version 8) carry configuration tables only, chosen by explicit lists. `tests/test_backup.py` fails on any table or settings key that isn't classified. Credentials are never in the readable `config.json` (internal #176).
- **`access_log.reason` is free text with no CHECK.** The canonical list is [Access-log reason values](#access-log-reason-values) below.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add a table | `SCHEMA` in `common/db.py` (a new `CREATE TABLE IF NOT EXISTS` reaches existing databases on its own) | `common/backup.py` (a table tuple, or `EXCLUDED_TABLES` with a reason); a `tests/test_db_<topic>.py`; this doc |
| Add a column to an existing table | The table's `CREATE TABLE` in `SCHEMA` **and** a `PRAGMA table_info` + `ALTER TABLE ... ADD COLUMN` check in `db._migrate_locked()` | `tests/test_db_<topic>_migration.py` (fresh DB, existing DB keeps rows, idempotent); this doc. Backup picks it up automatically |
| Drop or rename a column | `ALTER TABLE ... DROP COLUMN` / `RENAME COLUMN` in `_migrate_locked()`, never a table rebuild | Same tests; check `common/backup.py` restore of older backups that still carry it |
| Widen a CHECK constraint | Only a childless table may be rebuilt (the `system_events` rebuild in `_migrate_locked()` is the template); otherwise validate in code instead | A migration test like `tests/test_system_events.py::test_migrate_widens_an_existing_pre_info_table_without_losing_data` |
| Repair existing rows on upgrade | `_migrate_locked()` (idempotent, every start) or a one-time function guarded by a `settings` marker | Add the marker to `EXCLUDED_SETTINGS` in `common/backup.py`; call it from `backup.restore_config()` too if restored data can carry the old shape |
| Add a settings key | Name it in a `*_SETTING` / `*_KEY` constant or a literal `get_setting(conn, "key")` call | `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS` in `common/backup.py` (`tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`); [the settings table](#the-settings-table) |
| Change a setting's default | Every reader's `get_setting(..., default)` and any seeding in `dashboard.bootstrap_admin()` or `proxy/entrypoint.sh` | [The settings table](#the-settings-table) |
| Add an access-log reason | The emitting `logging_util.log_access(...)` call | `ACCESS_LOG_REASON_LABELS` (and `UNAPPROVABLE_REASONS` if no grant fixes it) in `dashboard/services/report.py`; `spa/src/i18n/locales/en/report.json` `reasons` / `unapprovable` (`tests/test_i18n_server_codes.py`); [the reason table](#access-log-reason-values) |
| Change log retention | `dashboard/adguard_report_sync.py` (`_ALLOWED_RETENTION_DAYS`, `_NATIVE_BLOCK_RETENTION_DAYS`, `_ACCESS_LOG_RETENTION_DAYS`, `_NETWORK_EVENT_RETENTION_DAYS`), `controller/yt_sync.py` (`HISTORY_DAYS`), `controller/arp_stall_detector.py` (`retention_days`), `common/system_events.py` (`_MAX_STORED_EVENTS`) | This doc's table notes |
| Change what a backup carries | `common/backup.py` (`FORMAT_VERSION`, `_READABLE_VERSIONS`, `_tables_for()`, the table tuples, `restore_config()`) | `tests/test_backup.py`, `tests/test_backup_youtube.py`; [Backup and restore](#backup-and-restore) |
| Add or change seed rows | `defaults/seed_defaults.py` (list items go through `_seed_new_items()`) | `tests/test_seed_idempotent.py`; [Seed data](../backend/seed-data.md) |
| Let `nftables-manager` read something | `phase3/nftables-manager/internal/dbsource/` (read-only DSN) | Its Go tests, which create their own minimal tables rather than using `SCHEMA` |
| Change connection behavior | `db.get_conn()` | The Go DSNs in `dbsource` (`_busy_timeout=5000`) |

## Storage and connections

The file path defaults to `/config/optigate.db`. `docker-compose.yml` sets `OG_DB_PATH` for the dashboard and passes `--db-path=/config/optigate.db` / `-db-path=/config/optigate.db` to the controller and `nftables-manager`; `proxy/entrypoint.sh` exports `OG_DB_PATH` itself. The controller overwrites `db.DB_PATH` from `--db-path` in `_build_db_backed_provider()`. `proxy/entrypoint.sh` runs `chown -R proxy:proxy /config` before anything opens the file, because the proxy helpers and the dashboard both run as user `proxy` and a root-owned file or WAL sidecar gives "attempt to write a readonly database". The dev server (`dashboard/dev_server.py`) and tests point `OG_DB_PATH` / `db.DB_PATH` at throwaway files.

### Connection settings

| Setting | Value | Where | Why |
|---|---|---|---|
| `timeout` (connect) | 5.0 s | `db.get_conn()` | Python's own busy wait |
| `isolation_level` | `None` (autocommit) | `db.get_conn()` | Every statement commits unless inside an explicit `BEGIN`; multi-statement saves use `db.transaction()` (internal #75) |
| `PRAGMA journal_mode` | `WAL` | `db.get_conn()` | Readers never block the writer; the mode is persistent in the file, so the Go side inherits it |
| `PRAGMA busy_timeout` | 5000 ms | `db.get_conn()`; Go DSN `_busy_timeout=5000` | Wait for another process's write lock instead of failing |
| `PRAGMA foreign_keys` | `ON` | `db.get_conn()` only | Enforces every `REFERENCES ... ON DELETE` clause; the Go side touches no FK tables and doesn't set it |
| `PRAGMA synchronous` | `NORMAL`; `FULL` for `db.get_conn(durable=True)` | `db.get_conn()` | `NORMAL`: no commit waits on an fsync while holding the write lock; a power cut can lose the last commits, never corrupt the file. `FULL` for an admin's edits: `get_db()` and `webapi.context.conn()` (internal #166) |
| `PRAGMA journal_size_limit` | 64 MB (`JOURNAL_SIZE_LIMIT_BYTES`) | `db.get_conn()` | The `-wal` file is cut back after a checkpoint instead of staying at its high-water mark after a list sync |
| Planner statistics | one `ANALYZE` (`analysis_limit=400`) when `sqlite_stat1` is missing; `PRAGMA optimize` hourly | `_gather_planner_statistics_once()`; `db.optimize()` from `adguard_report_sync`'s retention pass | The planner stops guessing between indexes |
| `row_factory` | `sqlite3.Row` | `db.get_conn()` | Column access by name (`row["pattern"]`) everywhere |

### Who opens connections

| Process | How it connects | Schema setup | Writes |
|---|---|---|---|
| `proxy` entrypoint | `defaults/seed_defaults.py` `main()`, then an inline Python block in `proxy/entrypoint.sh` | `init_db()` + `seed()`, then `init_db()` again and `set_setting_if_absent` for `local_network` and `block_page_mode` | Seed rows, two settings |
| Squid helpers (`proxy/sni_helper.py`, `proxy/authz_helper.py`) | One `db.get_conn()` per helper process, in `common/squid_helper.run()` | None (internal #64: the entrypoint already did it; a helper holding the migration lock stalls answers) | `access_log`, `series_cache`, `settings.cr_resolver_last_error`, `yt_videos` / `yt_api_calls` (play-time video lookups), `devices` / `device_bindings` (orphan self-heal in `resolve_device()`) |
| `dashboard` (Flask, `dashboard/dashboard.py`) | `get_db()` = `db.get_conn()` per request; `g.api_conn` in `dashboard/webapi/context.py`; `g.watch_conn` in `dashboard/watch_page.py` | `db.init_db()` once at import, then `bootstrap_admin()` | Everything an admin configures; Watch-page state |
| Dashboard side threads | Each opens its own: `adguard_report_sync.start()` and `category_catalog_sync.start()` (with `init_db()`), `block_page_server`, `captive_portal_server` (fresh connection per request), `device_performance`, `dashboard_tls`, `diagnostic_poller_status`, `host_tuning_status`, `ipv6_watch`, `schedule_coverage` | As noted | `access_log`, `traffic_counts`, `network_events` (pruning), `category_catalog`, `system_events`, `devices` |
| `controller` | `_build_db_backed_provider()` opens the main connection and runs `init_db()`; every periodic task opens a lazy connection on its own thread and calls `init_db_once()` | As noted | Discovery, policy, health, categories, YouTube catalogue |
| `nftables-manager` (Go, `modernc.org/sqlite`) | A new handle per call: `file:<path>?mode=ro&_busy_timeout=5000` for `ReadDesiredPolicy`, `ReadSNATSettings`, `ReadPinningMode`; `<path>?_busy_timeout=5000` for `WriteHealth`, `WritePinningReport` | Never (relies on Python having created the tables) | `interception_runtime.nft_*`, `dns_unpinned`, `settings.dns_pinning_status` |

`arp-worker`, `sni-router`, `adguard` and `dashboard-tls` never open the database; `dashboard-tls` doesn't even mount the volume.

### Concurrency rules

- **Check-then-write sequences take the write lock first.** `BEGIN IMMEDIATE` (via `db.transaction()` or by hand) is used by `_migrate()`, `identity.record_binding()`, `device_identity.resolve_device()`'s self-heal, `backup.restore_config()`, `category_fetch.fetch_and_sync_category()` and `category_catalog_sync.sync_category_catalog()`, so two processes can't both read "absent" and both insert.
- **Connections are thread-affine** (`check_same_thread=True`). Every background loop opens its own connection lazily on its own thread; never pass one between threads.
- **Logging never changes or delays a verdict.** A Squid helper answers first, then queues its rows; each helper process's `AccessLogWriter` commits them in batches on its own connection and thread (internal #64, internal #166). The dashboard's `logging_util.log_access()` drops its row with a warning on `sqlite3.OperationalError`.
- **`system_events` writers swallow their own failures.** The callbacks from `system_events.failure_recovery_callbacks()` log a failed write through stdlib `logging` instead of killing the loop thread.
- **`executescript()` commits first.** Python's `executescript()` issues a `COMMIT` for any open transaction before it runs, so never call `init_db()` (or any `executescript`) inside `db.transaction()`.

## Schema lifecycle

### init_db and init_db_once

`init_db(conn=None)` runs `conn.executescript(SCHEMA)` and then `_migrate(conn)`, and records the file's `PRAGMA schema_version` in the module-level `_INITIALISED` dict. It is idempotent and safe on every start.

`init_db_once(conn)` skips the work when this process already ran `init_db()` on the same file and `PRAGMA schema_version` hasn't changed since. A file another process changed, a recreated file, or an in-memory database (no path) is set up again. The controller's periodic tasks use it because a dozen simultaneous `init_db()` calls at every controller start each took the write lock and the last waited past `busy_timeout` ("database is locked" on every start). Guard: `tests/test_db_init_once.py::test_skips_a_database_this_process_already_set_up`, `tests/test_db_init_once.py::test_runs_again_when_the_schema_changed`.

### How a migration is written

There is no migration list. `_migrate()` opens `BEGIN IMMEDIATE`, runs `_migrate_locked()`, and commits (or rolls back and re-raises). Every check inside is independently idempotent and order-free:

- **New table:** nothing in `_migrate_locked()`; the `CREATE TABLE IF NOT EXISTS` in `SCHEMA` creates it on any existing database.
- **New column:** `cols = {row["name"] for row in conn.execute("PRAGMA table_info(t)")}` then `if cols and "x" not in cols: ALTER TABLE t ADD COLUMN x ...`. SQLite's `ADD COLUMN` needs a `DEFAULT` for `NOT NULL`, can't add a `PRIMARY KEY`/`UNIQUE` column, and a `REFERENCES` column must default to NULL (`adguard_allowlist.allowlist_group_id` is the example). An inline `CHECK` is deliberately left off migrated columns, so an upgraded database doesn't enforce the CHECK a fresh one has.
- **Dropped columns:** `ALTER TABLE ... DROP COLUMN` (SQLite 3.35+; every image ships 3.40), as the internal #29 `schedules` window move does.
- **Data repairs:** plain idempotent `UPDATE`/`DELETE`/`INSERT OR IGNORE` statements, or a one-time function guarded by a `settings` marker.

The `_migrate()` transaction exists because two processes racing a `PRAGMA table_info` + `ALTER TABLE` pair in autocommit both saw "column missing" and the loser crashed with `duplicate column name`. Guard: `tests/test_db_migration_concurrency.py::test_migrate_begin_immediate_blocks_a_concurrent_caller`, `tests/test_db_migration_concurrency.py::test_two_connections_racing_the_same_missing_column_never_crash`.

### Table rebuilds

SQLite can't alter a constraint in place, so changing a `CHECK` means rename, recreate, copy, drop. With `foreign_keys=ON`, dropping or recreating a **parent** table cascade-deletes every child row: rebuilding `domains` (for example to widen `kind`) deletes every `user_domains`, `group_domains`, `device_domains` and `domain_paths` row; rebuilding `schedules` deletes every `schedule_*` row. The only rebuild in `_migrate_locked()` is `system_events` (widening `severity` to allow `'info'`), safe because nothing references it; it detects the old shape from the `CREATE TABLE` text in `sqlite_master`. Guard: `tests/test_system_events.py::test_migrate_widens_an_existing_pre_info_table_without_losing_data`, `tests/test_db_schedule_windows_migration.py::test_migration_moves_each_window_and_keeps_child_rows`.

### What `_migrate_locked()` does

| Change | Kind | Guard test |
|---|---|---|
| `access_log` gains `asked_from_kids`, `approval_answer`, `approval_answered_at` (internal #174) | Add column | `tests/test_kid_home.py::test_a_database_from_before_the_request_answers_gains_the_columns` |
| `access_log` gains `approval_requested_at`, `device_id`, `ip_address`, `block_source` | Add column | `tests/test_db_adguard_allowlist_migration.py::test_migrate_adds_block_source_to_a_pre_existing_database_without_losing_data` |
| `devices` gains `last_seen_at`, `quarantined_at`, `pending_dismissed_at`, `youtube_stage` | Add column | `tests/test_db_devices_and_curated_grants_migrations.py::test_devices_migration_adds_last_seen_at_to_an_existing_database` |
| `interception_runtime` gains `desired_policy_json`, `nft_mode`, `nft_last_healthy_at`, `nft_fail_reason`, `sni_router_mode`, `sni_router_last_healthy_at`, `sni_router_fail_reason`, `last_reported_at`, `nft_last_reported_at`, `sni_router_last_reported_at` | Add column (no CHECK) | `tests/test_db_sni_router_health_columns_migration.py::test_migrate_adds_sni_router_columns_to_a_pre_existing_database_without_losing_data` |
| `schedules` gains `is_mode`, `is_fallback`; its `days_of_week`/`start_time`/`end_time` move into `schedule_windows` and are dropped | Add column, data move, `DROP COLUMN` | `tests/test_db_schedule_windows_migration.py::test_migration_moves_each_window_and_keeps_child_rows` |
| `groups` gains `ignored`, `bypass_login` | Add column | `tests/test_db_schedule_windows_migration.py::test_migration_adds_groups_bypass_login` |
| `device_bindings` gains `hostname`, `last_confirmed_at` | Add column | `tests/test_db_device_bindings_hostname_migration.py::test_migrate_adds_hostname_to_a_pre_existing_database_without_losing_data`, `tests/test_mac_spoof_guard.py::test_migration_adds_last_confirmed_at_to_an_older_database` |
| `categories` gains `last_subscription_hash` | Add column | `tests/test_db_category_subscription_hash_migration.py::test_migrate_adds_last_subscription_hash_to_a_pre_existing_database_without_losing_data` |
| `domains` gains `protected` (seed backfills 1 on its own rows) | Add column | `tests/test_db_domains_protected_migration.py::test_migrate_adds_protected_to_a_pre_existing_database_without_losing_data` |
| `users` gains `paused_at`, `youtube_stage`, `yt_include_shorts`, `yt_search_enabled`, `yt_search_daily_limit`, `yt_search_bonus`, `yt_search_bonus_day` | Add column | `tests/test_db_youtube_schema.py::test_migrate_adds_the_youtube_columns_to_an_older_database_without_losing_rows` |
| `yt_channels` gains `include_shorts`, `include_videos`, `banner_url`, `include_live`; `yt_videos` gains `description`, `live_state`, `live_starts_at`; `yt_requests` gains `kid_dismissed`, `declined_by_block` | Add column | `tests/test_db_youtube_schema.py::test_migrate_is_idempotent_for_the_youtube_columns` |
| `system_events.severity` CHECK widened to include `'info'` | Table rebuild | `tests/test_system_events.py::test_migrate_widens_an_existing_pre_info_table_without_losing_data` |
| Crunchyroll `domain_paths`: delete the two blanket rules `^/playback/v[0-9]+/` and `^/content/v[0-9]+/`, insert the two narrow replacements | Data repair, every start | `tests/test_db_crunchyroll_paths_migration.py::test_migrate_removes_the_stale_blanket_rules_and_seeds_the_narrow_replacements` |
| `category_catalog` filled from `common/data/v2fly_category_catalog.tsv` when empty | One-time bootstrap | — |
| `devices.is_authenticated = 1` for any device already assigned to a user or group | Data repair, every start | `tests/test_db_device_authentication_backfill.py::test_migrate_authenticates_a_device_assigned_to_a_user_before_the_fix` |
| Every `category_overrides` row becomes a global `adguard_allowlist` row (pattern `re.escape()`d), then the table is emptied | Data repair, every start | `tests/test_db_adguard_allowlist_migration.py::test_migrate_ports_a_pre_existing_category_override_into_adguard_allowlist` |
| `adguard_allowlist` gains `allowlist_group_id`; index `idx_adguard_allowlist_group` | Add column + index | `tests/test_db_adguard_allowlist_migration.py::test_fresh_database_already_has_the_new_tables_and_column` |
| `_migrate_allowlist_notes_to_groups()`: each shared note with one common scope becomes an `allowlist_groups` row (internal #27) | One-time, marker `allowlist_groups_migrated` | `tests/test_allowlist_groups.py::test_notes_become_groups_with_nobodys_access_changing`, `tests/test_allowlist_groups.py::test_the_migration_runs_once` |
| `_migrate_curated_allowlist_grants()`: an Always Allow entry matching a `domains` row has its grants copied onto the domain (internal #45) | One-time, marker `migration_gh45_curated_allowlist_grants` | `tests/test_db_devices_and_curated_grants_migrations.py::test_migration_copies_always_allow_grants_on_a_curated_site_once` |
| `escape_legacy_dot_patterns()`: bare dots in `domains`, `adguard_allowlist` and manual `category_domains` patterns become `\.` (internal #26) | Data repair, every start and after restore | `tests/test_wildcard_patterns.py::test_the_startup_migration_escapes_legacy_patterns` |
| `anchor_bare_root_path_rules()`: a `domain_paths` pattern `^/` becomes `^/$` (or is deleted if `^/$` exists) | Data repair, every start and after restore | `tests/test_wildcard_patterns.py::test_the_startup_migration_anchors_a_stale_homepage_path_rule` |

### How settings defaults get in

`init_db()` inserts no settings. Defaults come from three places:

1. **`dashboard.bootstrap_admin()`** at dashboard start: `admin_username` and `admin_password_hash` when missing (from `DASHBOARD_USER` / `DASHBOARD_PASSWORD`, or a generated password printed once to the container log), then `set_setting_if_absent` for `local_network`, `secret_key`, `adguard_url`, `adguard_username`, `adguard_password`, `household_time_zone` (only if `HOUSEHOLD_TIME_ZONE` is set), `safesearch_enabled`, `arp_stall_detector_enabled`, `snat_enabled`.
2. **`proxy/entrypoint.sh`**: `set_setting_if_absent` for `local_network` and `block_page_mode`.
3. **Reader defaults:** most keys are never seeded; each reader passes its default to `db.get_setting(conn, key, default)`. That default is the real default, so changing it means changing every reader. [The settings table](#the-settings-table) lists them.

`db.set_setting()` upserts, and skips the write when the stored value is already the same (internal #166); `db.set_setting_if_absent()` inserts only when the key is missing; `db.get_setting()` returns the stored string or the default. Values are always TEXT.

## Entity relationships

Parents on the left; each arrow lists the child columns and the `ON DELETE` action. Deleting any root row (users, groups, devices, domains, categories, schedules) silently removes every grant that names it.

```text
users ─────────┬─< devices.user_id ......................................... SET NULL
               └─< user_domains, user_shows, user_adguard_allowlist,
                   user_allowlist_groups, category_users, schedule_users,
                   schedule_overrides.user_id, yt_channel_users,
                   yt_video_users, yt_user_removed, yt_requests.user_id,
                   yt_watch_progress, yt_favorites .......................... CASCADE
groups ────────┬─< devices.group_id ........................................ SET NULL
               └─< group_domains, group_adguard_allowlist,
                   group_allowlist_groups, category_groups, schedule_groups,
                   schedule_overrides.group_id, yt_channel_groups,
                   yt_video_groups .......................................... CASCADE
devices ───────┬─< device_bindings.device_id, spoof_quarantine.device_id,
               │   network_events.device_id, arp_stall_incidents.device_id .. SET NULL
               └─< device_domains, device_adguard_allowlist,
                   device_allowlist_groups, category_devices,
                   schedule_devices, schedule_overrides.device_id,
                   binding_move_checks.device_id, yt_channel_devices,
                   yt_video_devices, yt_requests.device_id .................. CASCADE
domains ─────────< user_domains, group_domains, device_domains, domain_paths  CASCADE
categories ──────< category_domains, category_overrides, category_users,
                   category_groups, category_devices, schedule_categories .. CASCADE
schedules ───────< schedule_windows, schedule_categories, schedule_users,
                   schedule_groups, schedule_devices, schedule_overrides ... CASCADE
adguard_allowlist ─< user_/group_/device_adguard_allowlist ................. CASCADE
allowlist_groups ┬─< adguard_allowlist.allowlist_group_id .................. SET NULL
                 └─< user_/group_/device_allowlist_groups .................. CASCADE
yt_channels ─────< yt_channel_users, yt_channel_groups, yt_channel_devices,
                   yt_channel_backfill, yt_channel_live ..................... CASCADE
yt_videos ───────< yt_video_users, yt_video_groups, yt_video_devices ....... CASCADE
```

**Soft references (no `REFERENCES` clause, on purpose):**

- `access_log.user_id` / `device_id`, and `user_id` / `device_id` in `yt_watch_events`, `yt_searches` and `yt_api_calls`: history must survive the user or device being deleted.
- `access_log.domain` / `series_id` hold the observed hostname and show or video id, not keys: most rows describe things that are not configured.
- `device_bindings.mac_address` matches `devices.mac_address` by value; `db.relink_orphaned_bindings()` uses it to re-attach orphaned bindings.
- `yt_videos.channel_id` is not a key into `yt_channels`: cached videos of unapproved channels are normal. `yt_watch_progress.video_id`, `yt_favorites.video_id`, `yt_user_removed.target_id`, `yt_blocked`, `yt_unwatched` and `yt_requests.target_id` name YouTube ids, not rows.
- `series_cache.series_id` is compared as a string with `user_shows.series_id`.
- Standalone: `settings`, `admin_sessions`, `interception_runtime`, `system_events`, `dns_unpinned`, `category_catalog`, `yt_search_cache`, `yt_search_items`, `yt_assets`.

## Table index

| Group | Table | Holds | Backup |
|---|---|---|---|
| People and devices | [`users`](#users) | One row per person (kid) | yes |
| | [`groups`](#groups) | Named sets of shared devices | yes |
| | [`devices`](#devices) | One row per MAC address | yes |
| Domains and access | [`domains`](#domains) | Sites OptiGate knows, with mode/kind/global | yes |
| | [`domain_paths`](#domain_paths) | Allowed path regexes of a bump domain | yes |
| | [`user_domains`, `group_domains`, `device_domains`](#domain-grants) | Who a non-global domain is allowed for | yes |
| | [`adguard_allowlist`](#adguard_allowlist) | Always Allow entries (never AdGuard-denied) | yes (v2+) |
| | [`user_adguard_allowlist`, `group_adguard_allowlist`, `device_adguard_allowlist`](#always-allow-grants) | Who a non-global entry applies to | yes (v2+) |
| | [`allowlist_groups`](#allowlist_groups) | Named sets of Always Allow entries | yes (v2+) |
| | [`user_allowlist_groups`, `group_allowlist_groups`, `device_allowlist_groups`](#always-allow-group-scope) | Who a group applies to | yes (v2+) |
| Categories and schedules | [`categories`](#categories) | Block categories and their subscription URL | yes |
| | [`category_domains`](#category_domains) | A category's domain list | manual rows only |
| | [`category_overrides`](#category_overrides) | Retired per-category exceptions (always emptied) | yes |
| | [`category_users`, `category_groups`, `category_devices`](#category-assignments) | Who a category blocks | yes |
| | [`schedules`](#schedules) | Time-boxed block policies | yes |
| | [`schedule_windows`](#schedule_windows) | When a schedule is active | yes (v3+) |
| | [`schedule_categories`](#schedule_categories) | What a schedule blocks | yes |
| | [`schedule_users`, `schedule_groups`, `schedule_devices`](#schedule-assignments) | Who a schedule applies to | yes |
| | [`schedule_overrides`](#schedule_overrides) | "Shift mode now" forced schedules | yes |
| Report and logging | [`access_log`](#access_log) | Every allow/deny decision (the Report) | no |
| | [`traffic_counts`](#traffic_counts) | DNS lookups counted per hour, device and kind (Report traffic figures) | no |
| | [`network_events`](#network_events) | MAC/IP identity changes | no |
| Interception and discovery | [`device_bindings`](#device_bindings) | Observed MAC to IPv4 pairings | no |
| | [`binding_move_checks`](#binding_move_checks) | Held moves of Ignore/Bypass MACs | no |
| | [`spoof_quarantine`](#spoof_quarantine) | IPs caught using a copied MAC | no |
| | [`interception_runtime`](#interception_runtime) | Singleton: desired policy and component health | no |
| | [`dns_unpinned`](#dns_unpinned) | DNS-pinning report snapshot | no |
| Health and events | [`system_events`](#system_events) | The Events page | no |
| | [`arp_stall_incidents`](#arp_stall_incidents) | ARP send-counter stalls | no |
| Crunchyroll | [`user_shows`](#user_shows) | Approved shows per person | yes |
| Integrations | [`integration_people`](#integration_people) | Who each integration is switched on for | yes (format 8, internal #172) |
| | [`integration_stash`](#integration_stash) | A switched-off integration's domain rows | yes (format 8, internal #172), as readable JSON |
| | [`integration_news`](#integration_news) | The kids' "New for you" list (internal #224) | no |
| | [`integration_removed`](#integration_removed) | What a child took off their own approved list (internal #226) | no |
| | [`integration_unwatched`](#integration_unwatched) | Approvals nobody has on their list (internal #226) | no |
| | [`series_cache`](#series_cache) | CMS object id to series id cache | no |
| YouTube | [`yt_channels`](#yt_channels) | Approved channels | yes (v4+) |
| | [`yt_videos`](#yt_videos) | Catalogue and lookup cache; direct approvals | approved rows only (v4+) |
| | [`yt_channel_*`, `yt_video_*`](#youtube-approval-scope) | Who a channel or video is approved for | yes (v4+) |
| | [`yt_channel_backfill`](#yt_channel_backfill) | How far the sync has loaded each channel's older videos | no |
| | [`yt_channel_live`](#yt_channel_live) | How far the sync has loaded each channel's live streams | no |
| | [`yt_blocked`](#yt_blocked) | Household block list | yes (v5) |
| | [`yt_user_removed`](#yt_user_removed) | What a kid took off their Watch page | no |
| | [`yt_unwatched`](#yt_unwatched) | Approvals nobody has on their page | no |
| | [`yt_requests`](#yt_requests) | Kids' "ask to watch" requests | no |
| | [`yt_watch_events`](#yt_watch_events) | Player events from the Watch page | no |
| | [`yt_watch_progress`](#yt_watch_progress) | Resume position and history | no |
| | [`yt_favorites`](#yt_favorites) | Kids' favorite videos | no |
| | [`yt_searches`](#yt_searches) | Every Watch-page search | no |
| | [`yt_search_cache`](#yt_search_cache) | Live search answers for 24 h | no |
| | [`yt_search_items`](#yt_search_items) | Saved search results | no |
| | [`yt_api_calls`](#yt_api_calls) | Data API usage log | no |
| | [`yt_assets`](#yt_assets) | Local copies of the IFrame API scripts | no |
| Admin | [`settings`](#the-settings-table) | Key/value configuration and state | allowlisted keys |
| | [`admin_sessions`](#admin_sessions) | SPA admin sign-in sessions | no |
| Caches | [`category_catalog`](#category_catalog) | "Add category from catalog" picker entries | no |

## People and devices

How people, groups and devices combine into a policy is in [Devices and identity](../features/devices-and-identity.md). This section is the storage.

### users

One row per person (usually a kid). The dashboard admin login is not here; it lives in `settings`.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `username` | TEXT | no | | UNIQUE. `[A-Za-z0-9_.-]+` (`services/users.USERNAME_RE`). The captive-portal login name and `access_log.username` |
| `display_name` | TEXT | no | | |
| `password_hash` | TEXT | no | | PBKDF2 from `common/auth.py`; checked by the captive portal's kid login |
| `created_at` | TEXT | no | | |
| `paused_at` | TEXT | yes | NULL | Set by Pause, cleared by Resume. Every device of a paused user is quarantined by `controller/policy_state.py`, including one that logs in later, and the captive portal refuses their login (internal #42) |
| `youtube_stage` | TEXT | yes | NULL | `curated` = YouTube integration switched on for this person; anything else (including leftover `off`/`kids`/`app`) is treated as NULL by `yt_policy.normalize_stage()`. No CHECK |
| `yt_include_shorts` | INTEGER | no | 0 | Watch page may show Shorts (only from channels whose `include_shorts` is on) |
| `yt_search_enabled` | INTEGER | no | 0 | "Search YouTube" on the Watch page |
| `yt_search_daily_limit` | INTEGER | no | 10 | Live searches per quota day |
| `yt_search_bonus` | INTEGER | no | 0 | Extra live searches a parent granted for one day |
| `yt_search_bonus_day` | TEXT | yes | NULL | The Pacific-time quota day the bonus applies to; ignored on any other day |

- **Writers:** `dashboard/services/users.py` (`add_user`, `reset_password`, `delete_user`, `bulk_delete_users`), `dashboard/services/pausing.py` (`set_user_pause`), `dashboard/services/devices.py` (`resume_all`), `dashboard/services/youtube.py` (`update_person`, `add_search_bonus`).
- **Readers:** `common/device_identity.py` (`resolve_user_for_device`), `dashboard/captive_portal_server.py` (login), `controller/policy_state.py` (`compute_desired_policy`, for `paused_at`), `controller/adguard_sync.py` (`_fetch_eligible_devices`, for `youtube_stage`), `common/yt_policy.py` (`effective_stage`, `user_options`, `sync_embed_domain`), the dashboard services.
- Deleting a user cascades to every `user_*` grant, `category_users`, `schedule_users`, `schedule_overrides`, the YouTube per-user rows, and sets `devices.user_id` to NULL.

### groups

A named set of shared devices ("TVs", "IoT") with its own grants. Parallel to `users`, not a kind of user.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `name` | TEXT | no | | UNIQUE |
| `ignored` | INTEGER | no | 0 | Group-level Ignore: a member's effective ignore is `devices.ignored OR groups.ignored` |
| `bypass_login` | INTEGER | no | 0 | Group-level Skip login: effective `bypass_login` is the device's OR the group's |
| `created_at` | TEXT | no | | |

- **Writers:** `dashboard/services/groups.py` (`add_group`, `delete_group`, `set_ignored`, `set_bypass_login`).
- **Readers:** every policy query that classifies devices must `LEFT JOIN groups` and OR in both flags: `controller/policy_state.py`, `controller/desired_state.py`, `controller/adguard_sync.py` (`_fetch_eligible_devices`), `common/identity.py` (`_hold_privileged_move`), `controller/mdns_lookup.py` (`select_pending_targets`), the dashboard's pending-login queries.
- Turning a group's flag off never touches its members' own `devices.ignored` / `bypass_login` bits.

### devices

One physical device, keyed by MAC address. A device belongs to a person, to a group, or to neither; `ignored` is a separate, stronger state.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `mac_address` | TEXT | no | | UNIQUE. Lowercase, colon-separated (`services/devices.normalize_mac`), e.g. `aa:bb:cc:dd:ee:ff` |
| `label` | TEXT | yes | NULL | Display name; also the synthetic `access_log.username` for a device with no person |
| `user_id` | INTEGER | yes | NULL | FK `users(id)` ON DELETE SET NULL |
| `group_id` | INTEGER | yes | NULL | FK `groups(id)` ON DELETE SET NULL |
| `ignored` | INTEGER | no | 0 | Never touched by OptiGate at all (BYPASS policy class) |
| `last_known_ip` | TEXT | yes | NULL | Never written by anything |
| `last_seen_at` | TEXT | yes | NULL | Never written by anything; real "last seen" is `MAX(device_bindings.last_seen_at)` for the MAC |
| `bump_enabled` | INTEGER | no | 0 | Admin opt-in to SSL-Bump; only honored for an AUTHENTICATED device (`policy_class.bump_eligible()`) |
| `bypass_login` | INTEGER | no | 0 | Skips the captive-portal login but stays filtered |
| `is_authenticated` | INTEGER | no | 1 | Captive-portal flag. 1 for admin-created devices (the admin vouches); `identity.create_pending_device()` inserts 0 for an auto-discovered MAC (PREAUTH) |
| `quarantined_at` | TEXT | yes | NULL | Pause (QUARANTINE). Set and cleared by `services/pausing.set_quarantine()` |
| `pending_dismissed_at` | TEXT | yes | NULL | "Dismiss" on the Devices awaiting login card; display only, never reset (newer activity simply outranks it) |
| `created_at` | TEXT | no | | |
| `youtube_stage` | TEXT | yes | NULL | Not read by anything; the integration is per person (`yt_policy.effective_stage()`) |

- **Constraint:** `CHECK (user_id IS NULL OR group_id IS NULL)`.
- **Indexes:** `idx_devices_user (user_id)`, `idx_devices_group (group_id)`.
- **Writers:** `dashboard/services/devices.py` (`add_device`, `import_csv`, `update_device`, `batch_assign_devices_to_group`, `bulk_set_ignored`, `bypass_login`, `dismiss_pending`, `delete_device`, `bulk_delete`), `dashboard/services/groups.py` (`remove_device`), `dashboard/services/pausing.py` (`set_quarantine`), `dashboard/services/settings.py` (`cleanup_stale_devices`), `common/identity.py` (`create_pending_device`), `dashboard/captive_portal_server.py` (login sets `is_authenticated`, `user_id`, `label`), `controller/main.py` (`_purge_offlan_discovery_junk` deletes Docker-bridge junk rows), `db._migrate_locked()` (authentication backfill).
- **Readers:** `common/device_identity.py` (`resolve_device`), the controller's policy computation through `common/policy_class.py`, `common/yt_policy.py`, `controller/arp_stall_detector.py`, `controller/move_verifier.py`, every dashboard device view.
- Deleting a device cascades its grants and sets `device_bindings.device_id` to NULL (the binding history survives). `db.relink_orphaned_bindings()` re-attaches bindings when a device with that MAC is added again.

## Domains and access

What these grants mean at the DNS and proxy tiers is in [DNS filtering](../features/dns-filtering.md) and [Proxy helpers](../backend/proxy-helpers.md). `domains` and its grants are an allow-list; categories (next section) are the opposite polarity.

### domains

Every site OptiGate knows and how to treat it.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key; also the match order (`matching.find_domain()` scans `ORDER BY id`, first match wins) |
| `pattern` | TEXT | no | | UNIQUE. A regex body matched as `(?:^\|\.)(?:PATTERN)$` (the domain itself or any subdomain, never a substring), case-insensitive (`matching.domain_suffix_regex_body()`). Admins type wildcards; `matching.wildcard_to_pattern()` stores e.g. `[a-z0-9_-]*\.example\.com` |
| `mode` | TEXT | no | | CHECK `splice`, `bump`, `trusted` ([enumeration](#domain-modes-and-kinds)) |
| `kind` | TEXT | no | `generic` | CHECK `generic`, `crunchyroll` |
| `is_global` | INTEGER | no | 0 | 1 = allowed for everyone without a grant row |
| `protected` | INTEGER | no | 0 | 1 = infrastructure (seeded Crunchyroll dependencies, the YouTube embed row): not deletable, hidden from the Domains page, shown on its integration page |
| `note` | TEXT | yes | NULL | Admin-facing text |
| `created_at` | TEXT | no | | |

- **Writers:** `dashboard/services/domains.py` (`add_domain`, `update_domain`, `replace_domain_access`, `approve_page`, `delete_domain`, `bulk_delete`), `dashboard/services/report.py` (`_approve_domain` creates a `splice` row noted "Auto-added from report approval"), `common/yt_policy.py` (`ensure_embed_domain`, `sync_embed_domain`), `defaults/seed_defaults.py` (`seed`), `db._migrate_curated_allowlist_grants()`, `db.escape_legacy_dot_patterns()`.
- **Readers:** `common/matching.py` (`find_domain`, `device_domain_reason`), `controller/adguard_sync.py` (`_build_domain_deny_rules`, `build_adguard_allow_rules`, `build_category_deny_rules`, `build_ech_strip_rules`), `controller/sni_router_sync.py` (`_fetch_bump_or_splice_patterns`), the dashboard services.
- `kind = 'crunchyroll'` and `protected = 1` rows are refused by `delete_domain()` and skipped by `bulk_delete()`. The YouTube embed row (`www\.youtube-nocookie\.com`, `bump`, `generic`, global, protected) exists only while the integration is on and at least one person is switched on.

### domain_paths

Allowed URL paths for a `bump` domain. Global per domain, not per person.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `domain_id` | INTEGER | no | | FK `domains(id)` ON DELETE CASCADE |
| `pattern` | TEXT | no | | Regex searched against the request path; not auto-anchored. `services/patterns.path_to_pattern()` builds `^`-anchored, escaped patterns, with `^/$` for the homepage |

- **Constraint:** `UNIQUE(domain_id, pattern)`.
- **Writers:** `dashboard/services/domains.py` (`add_path`, `delete_path`, `approve_page`), `common/integration_switch.py` (Crunchyroll's default rules; stash and restore), `db._migrate_locked()`, `db.anchor_bare_root_path_rules()`.
- **Readers:** `common/matching.py` (`path_allowed`), `proxy/authz_helper.py` (`_has_any_path_rules`).
- A bump domain with **zero** rows allows only `/` (`authz_helper._path_allowed_or_bare_root()`); once it has one rule, only its rules count. A stored `^/` matches every path, which is why the startup repair rewrites it to `^/$`.

### Domain grants

`user_domains`, `group_domains` and `device_domains` share one shape: a row grants that user, group or device access to a non-global domain.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `user_id` / `group_id` / `device_id` | INTEGER | no | | FK `users(id)` / `groups(id)` / `devices(id)` ON DELETE CASCADE |
| `domain_id` | INTEGER | no | | FK `domains(id)` ON DELETE CASCADE |

- **Constraints:** `UNIQUE(user_id, domain_id)`, `UNIQUE(group_id, domain_id)`, `UNIQUE(device_id, domain_id)`.
- **Writers:** `dashboard/services/domains.py` (`add_domain`, `replace_domain_access`, `approve_page`), `dashboard/services/report.py` (`_approve_domain`), `db._migrate_curated_allowlist_grants()`.
- **Readers:** `common/matching.py` (`user_has_domain`, `group_has_domain`, `device_has_domain`, combined by `device_domain_reason()` in the order global, user, group, device), the dashboard detail pages.

### adguard_allowlist

Always Allow: a hostname pattern that no AdGuard-side mechanism may deny for its audience (this project's hard-deny rules, a native category subscription, AdGuard's built-in filter, the uBlock extras). `controller/adguard_sync.py`'s `build_adguard_allow_rules()` turns each row into an `@@` rule. Distinct from `domains`, which is a content-permission decision.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `pattern` | TEXT | no | | UNIQUE. Same regex-body convention as `domains.pattern` |
| `note` | TEXT | yes | NULL | Cleared on grouped entries (the group name replaces it) |
| `is_global` | INTEGER | no | 0 | 1 = applies to everyone |
| `created_at` | TEXT | no | | |
| `allowlist_group_id` | INTEGER | yes | NULL | FK `allowlist_groups(id)` ON DELETE SET NULL |

- **Index:** `idx_adguard_allowlist_group (allowlist_group_id)`, created by `_migrate_locked()` rather than `SCHEMA`.
- **Writers:** `dashboard/services/allowlist.py` (`add_entry`, `update_entry`, `delete_entry`), `common/allowlist_groups.py` (`write_entry_scope`, `add_to_group`, `remove_from_group`, `delete_group_and_entries`), `dashboard/services/report.py` (`_approve_always_allow`, note "Auto-added from report approval"), `db._migrate_locked()` (ports `category_overrides`), `db._migrate_allowlist_notes_to_groups()`, `db.escape_legacy_dot_patterns()`.
- **Readers:** `controller/adguard_sync.py` (`build_adguard_allow_rules`, `_load_allowlist_by_pattern`), `common/yt_block.py` (`_allowlisted`), `common/matching.py` (`device_allowlist_reason`), the dashboard.
- An entry for a site that has its own `domains` row no longer excepts anyone from that site's deny; the domain's grants decide on both tiers (internal #45).

### Always Allow grants

`user_adguard_allowlist`, `group_adguard_allowlist` and `device_adguard_allowlist`: who a non-global `adguard_allowlist` entry applies to.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `user_id` / `group_id` / `device_id` | INTEGER | no | | FK to `users` / `groups` / `devices`, ON DELETE CASCADE |
| `allowlist_id` | INTEGER | no | | FK `adguard_allowlist(id)` ON DELETE CASCADE |

- **Constraints:** `UNIQUE(<target>_id, allowlist_id)`.
- **Writers:** `common/allowlist_groups.py` (`write_entry_scope`, through `_grant()`), `dashboard/services/report.py` (`_approve_always_allow`).
- **Readers:** `common/matching.py` (`user_has_allowlist_entry`, `group_has_allowlist_entry`, `device_has_allowlist_entry`, combined by `device_allowlist_reason()`), `common/allowlist_groups.py` (`entry_scope`), `db._allowlist_scope()`, `dashboard/services/allowlist.py` (`scope_json`).

### allowlist_groups

A named set of Always Allow entries for one app or purpose, which owns who the whole set applies to (internal #27). Write-through: `common/allowlist_groups.set_group_scope()` copies the group's `is_global` and scope rows onto every member's own `is_global` and per-entry grant rows, so enforcement only ever reads the per-entry rows.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `name` | TEXT | no | | UNIQUE COLLATE NOCASE |
| `is_global` | INTEGER | no | 0 | |
| `created_at` | TEXT | no | | |

- **Writers:** `common/allowlist_groups.py` (`create_group`, `set_group_scope`, `delete_group_and_entries`), `dashboard/services/allowlist.py` (`rename_group`, `_drop_group_if_empty` deletes a group with its last member), `db._migrate_allowlist_notes_to_groups()`.
- **Readers:** `common/allowlist_groups.py` (`group_scope`, `find_group`), `dashboard/services/allowlist.py`, `dashboard/services/report.py` (`_approve_always_allow` sends the admin to the group instead of granting one member).

### Always Allow group scope

`user_allowlist_groups`, `group_allowlist_groups` and `device_allowlist_groups`: who an `allowlist_groups` row applies to.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `user_id` / `group_id` / `device_id` | INTEGER | no | | FK to `users` / `groups` / `devices`, ON DELETE CASCADE |
| `allowlist_group_id` | INTEGER | no | | FK `allowlist_groups(id)` ON DELETE CASCADE |

- **Constraints:** `UNIQUE(<target>_id, allowlist_group_id)`.
- **Writers:** `common/allowlist_groups.py` (`set_group_scope`), `db._migrate_allowlist_notes_to_groups()`. **Readers:** `common/allowlist_groups.py` (`group_scope`), `dashboard/services/allowlist.py` (`scope_json`).

## Categories and schedules

Categories are a **block** list (the opposite polarity from `domains`): assigning one to a user, group or device, or making it global, blocks its domains at the DNS tier. Schedules switch category blocks (or a full lockout) on during time windows. Behavior is in [DNS filtering](../features/dns-filtering.md).

### categories

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `name` | TEXT | no | | UNIQUE |
| `subscription_url` | TEXT | yes | NULL | Where `common/category_fetch.py` fetches the list; NULL = manual-only (e.g. the seeded "Weapons") |
| `last_synced_at` | TEXT | yes | NULL | Last successful fetch; reset to NULL when the URL changes |
| `is_global` | INTEGER | no | 0 | 1 = blocked for everyone |
| `created_at` | TEXT | no | | |
| `last_subscription_hash` | TEXT | yes | NULL | SHA-256 of the last applied **parsed** domain list (sorted, newline-joined). A re-sync with an unchanged list skips the delete-and-reinsert |

- **Writers:** `dashboard/services/categories.py` (`add_category`, `update_subscription`, `replace_category_access`, `delete_category`, `bulk_delete`; the two deletes also call `db.add_deleted_category_name()`), `common/category_fetch.py` (`fetch_and_sync_category`), `defaults/seed_defaults.py` (`seed`).
- **Readers:** `common/matching.py` (`find_categories_for_hostname`), `controller/adguard_sync.py` (`build_category_deny_rules`, `sync_category_subscriptions`), `common/yt_block.py` (`_category_block`), `dashboard/adguard_report_sync.py` (`native_block_source` matches a native filter's URL to `subscription_url`), `dashboard/services/report.py` (`covering_category_parents`).
- A category with more than `matching.MAX_SCOPED_CATEGORY_DOMAINS` (5000) domains can only be global: `services/categories.py` refuses a scoped assignment, and `controller/adguard_sync.py` pushes it to AdGuard as a native filter subscription instead of per-client rules.

### category_domains

A category's resolved domain list.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `category_id` | INTEGER | no | | FK `categories(id)` ON DELETE CASCADE |
| `pattern` | TEXT | no | | Regex body; manual rows are `re.escape()`d, subscription rows keep the upstream list's own escaping (compare with `matching.normalize_domain_pattern()`) |
| `source` | TEXT | no | | CHECK `subscription`, `manual` |
| `created_at` | TEXT | no | | |

- **Constraint:** `UNIQUE(category_id, pattern)`. **Indexes:** `idx_category_domains_manual (category_id, pattern) WHERE source = 'manual'`, for the slow path and every other manual-rows-only read (a query must say `source = 'manual'` as a literal to use it; internal #166), and `idx_category_domains_pattern (pattern)`, for `find_categories_for_hostname()`'s exact-pattern fast path across all categories (the UNIQUE index leads with `category_id`, useless for that lookup).
- **Writers:** `common/category_fetch.py` (`fetch_and_sync_category`: in one `BEGIN IMMEDIATE`, deletes this category's `subscription` rows and inserts the new list; never touches `manual` rows), `dashboard/services/categories.py` (`add_domain`, `bulk_add_domains`, `delete_domain`; `update_subscription` deletes the old source's `subscription` rows), `defaults/seed_defaults.py` (the AI category's manual starter rows), `db.escape_legacy_dot_patterns()` (manual rows only).
- **Readers:** `common/matching.py` (`find_categories_for_hostname`), `controller/adguard_sync.py` (`_category_domain_patterns`, `build_category_deny_rules`, `sync_category_subscriptions`), `dashboard/services/categories.py`, `dashboard/services/report.py` (`covering_category_parents`), `common/backup.py` (manual rows only).
- The largest subscription lists run to roughly 950,000 rows, which is why backups skip `subscription` rows and why the hash skip exists.

### category_overrides

Retired per-category allow-exceptions. Nothing writes it any more: on every start `_migrate_locked()` copies each row into a global `adguard_allowlist` entry (pattern `re.escape()`d, `INSERT OR IGNORE`) and empties the table.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `category_id` | INTEGER | no | | FK `categories(id)` ON DELETE CASCADE |
| `pattern` | TEXT | no | | As typed (plain domain, not escaped) |
| `note` | TEXT | yes | NULL | |
| `created_at` | TEXT | no | | |

- **Constraint:** `UNIQUE(category_id, pattern)`.
- **Readers (still, always empty in steady state):** `common/matching.py` (`find_categories_for_hostname`), `controller/adguard_sync.py` (`_category_domain_patterns`). Still listed in `common/backup.py`'s `_CHILD_TABLES`, so an old backup can refill it until the next process start ports it again.

### Category assignments

`category_users`, `category_groups` and `category_devices`: who a non-global category blocks. Same shape as the domain grants, opposite meaning.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `category_id` | INTEGER | no | | FK `categories(id)` ON DELETE CASCADE |
| `user_id` / `group_id` / `device_id` | INTEGER | no | | FK to `users` / `groups` / `devices`, ON DELETE CASCADE |

- **Constraints:** `UNIQUE(category_id, <target>_id)`.
- **Writers:** `dashboard/services/categories.py` (`replace_category_access`). **Readers:** `common/matching.py` (`category_applies_to_device`), `controller/adguard_sync.py` (`_category_is_assigned`), `dashboard/services/categories.py`.

### schedules

A policy that applies while any of its windows is open: either a category block (`schedule_categories`) or a full lockout.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `name` | TEXT | no | | UNIQUE (`services/schedules.unique_schedule_name()` makes "Copy of X (2)") |
| `time_zone` | TEXT | no | | IANA name stored per schedule (new schedules start from `household_time_zone`), so changing the household default never moves an existing schedule |
| `lockout_all` | INTEGER | no | 0 | 1 = no internet at all for the targets while active (nftables QUARANTINE via `controller/policy_state.py`); `schedule_categories` unused |
| `is_global` | INTEGER | no | 0 | 1 = applies to everyone |
| `is_mode` | INTEGER | no | 0 | Vestigial: never written (stays 0) and read by nothing; every schedule is override-aware. Kept because dropping it buys nothing |
| `is_fallback` | INTEGER | no | 0 | 1 = active only while none of the target's regular schedules is active, inside its own windows |
| `created_at` | TEXT | no | | |

- **Writers:** `dashboard/services/schedules.py` (`add_schedule`, `update_schedule`, `copy_schedule`, `replace_schedule_access`, `delete_schedule`, `bulk_delete`).
- **Readers:** `common/schedule_eval.py` (`active_schedules_for_target`, `is_full_lockout_active`, `_regular_schedule_active`), `controller/adguard_sync.py` (`build_category_deny_rules`, `sync_category_subscriptions`), `common/yt_block.py` (`_category_block`), `dashboard/schedule_coverage.py` (`coverage`), `dashboard/services/overrides.py`, `dashboard/services/schedules.py`.

### schedule_windows

When a schedule is active (internal #29): while any window is open. The dashboard never saves a schedule without one.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `schedule_id` | INTEGER | no | | FK `schedules(id)` ON DELETE CASCADE |
| `days_of_week` | TEXT | no | | Comma list of `mon`..`sun`, e.g. `mon,tue,wed,thu,fri`, in the schedule's `time_zone` |
| `start_time` | TEXT | no | | `HH:MM` |
| `end_time` | TEXT | no | | `HH:MM`. Earlier than `start_time` = overnight window starting on each listed day; equal = all day |

- **Index:** `idx_schedule_windows_schedule (schedule_id)`.
- **Writers:** `dashboard/services/schedules.py` (`replace_schedule_windows`, `copy_schedule`), `db._migrate_locked()` (the internal #29 move). **Readers:** `common/schedule_eval.py` (`windows_for`, used by `schedule_is_active()`).

### schedule_categories

Which categories a non-lockout schedule blocks while active.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `schedule_id` | INTEGER | no | | FK `schedules(id)` ON DELETE CASCADE |
| `category_id` | INTEGER | no | | FK `categories(id)` ON DELETE CASCADE |

- **Constraint:** `UNIQUE(schedule_id, category_id)`.
- **Writers:** `dashboard/services/schedules.py` (`update_schedule`, `copy_schedule`). **Readers:** `controller/adguard_sync.py` (`build_category_deny_rules`, `sync_category_subscriptions`, `_category_is_assigned`), `common/yt_block.py` (`_category_block`), `dashboard/services/schedules.py`.

### Schedule assignments

`schedule_users`, `schedule_groups` and `schedule_devices`: who a non-global schedule applies to.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `schedule_id` | INTEGER | no | | FK `schedules(id)` ON DELETE CASCADE |
| `user_id` / `group_id` / `device_id` | INTEGER | no | | FK to `users` / `groups` / `devices`, ON DELETE CASCADE |

- **Constraints:** `UNIQUE(schedule_id, <target>_id)`.
- **Writers:** `dashboard/services/schedules.py` (`replace_schedule_access`, `copy_schedule`). **Readers:** `common/matching.py` (`schedule_applies_to_target`), `dashboard/services/overrides.py` (`schedule_targets_selection`), `dashboard/services/schedules.py` (`schedules_reaching_user`), `dashboard/schedule_coverage.py` (`_targets`).

### schedule_overrides

"Shift mode now": force one schedule active for one target until `expires_at`. While an override is live for a target, the named schedule is active and every other schedule reaching that target is inactive, whatever the clock says (`schedule_eval.schedule_is_active_for_target()`).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `schedule_id` | INTEGER | no | | FK `schedules(id)` ON DELETE CASCADE. Must already reach the target (checked by `services/overrides.add_override()`) |
| `user_id` | INTEGER | yes | NULL | FK `users(id)` ON DELETE CASCADE |
| `group_id` | INTEGER | yes | NULL | FK `groups(id)` ON DELETE CASCADE |
| `device_id` | INTEGER | yes | NULL | FK `devices(id)` ON DELETE CASCADE |
| `created_at` | TEXT | no | | |
| `expires_at` | TEXT | no | | Compared as a string against "now" |

- **Index:** `idx_schedule_overrides_expires (expires_at)`.
- Exactly one of the three target columns is set; enforced by `services/overrides.add_override()`, not a CHECK.
- **Writers:** `dashboard/services/overrides.py` (`add_override`, which first calls `clear_overrides_for_target()`; `cancel_override`). **Readers:** `common/schedule_eval.py` (`active_override_for_target`: device beats user beats group), `dashboard/services/schedules.py` (`active_overrides`), the user, group and schedule detail views.
- Expired rows are inert and never pruned; a new override for the same target deletes the old one.

## Report and logging

### access_log

Every allow/deny decision worth showing: the Report page, its Approve workflow, and the kid's "Request approval" button. Rows are inserted only through `logging_util.log_access()` (apart from the end-to-end test fixtures in `dashboard/e2e_server.py`).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `ts` | TEXT | no | | Decision time; a back-filled DNS row carries the query's own time |
| `user_id` | INTEGER | yes | NULL | Soft reference to `users.id` |
| `device_id` | INTEGER | yes | NULL | Soft reference to `devices.id`; lets the Report filter a person-less device or a group |
| `username` | TEXT | no | | The user's `username`; else the device's label or MAC; else `(unauthenticated)` (`device_identity.log_identity_fields()`) |
| `domain` | TEXT | no | | The observed hostname (SNI, Host header or DNS name), not the matching pattern. `dns_tier_allowed` rows store the last two labels (`adguard_report_sync._dedupe_site_key()`) |
| `path` | TEXT | yes | NULL | NULL at the SNI and DNS layers; the request path at the HTTP layer |
| `series_id` | TEXT | yes | NULL | Crunchyroll series id; for `yt_*` rows the YouTube video id |
| `series_name` | TEXT | yes | NULL | Show or video title when known; `services/report.resolve_series_names()` back-fills it |
| `allowed` | INTEGER | no | | 1 allowed, 0 denied |
| `reason` | TEXT | yes | NULL | See [Access-log reason values](#access-log-reason-values). No CHECK |
| `approval_requested_at` | TEXT | yes | NULL | Set by the `/blocked` page's Request approval and by the Kids Dashboard's Ask a parent; cleared when an admin approves or dismisses |
| `asked_from_kids` | INTEGER | no | 0 | 1 = written by the Kids Dashboard for a site a child asked about without visiting it; `reason` is the rule that blocks the site (internal #174) |
| `approval_answer` | TEXT | yes | NULL | How a parent answered a request: `approved` (only when something was granted) or `dismissed`. The child's Requests screen reads it |
| `approval_answered_at` | TEXT | yes | NULL | When that answer was given |
| `ip_address` | TEXT | yes | NULL | Raw source IP, independent of whether a device resolved |
| `block_source` | TEXT | yes | NULL | List name for `dns_category_deny` (a category name) and `dns_native_filter_deny` (an AdGuard filter name, or `AdGuard`) |

- **Indexes:** `idx_access_log_ts (ts DESC)`; `idx_access_log_dedupe (username, domain, allowed, series_id, ts DESC)`; `idx_access_log_pending (approval_requested_at) WHERE approval_requested_at IS NOT NULL` (partial, so the pending count on every page stays cheap; internal #78, #112).
- **Writers:** `common/logging_util.py` (`write_access`, the only INSERT: for the Squid helpers through `common/access_log_writer.py`'s batches, and called directly from `dashboard/block_page_server.py`, `dashboard/adguard_report_sync.py`, `dashboard/services/youtube_watch.py`); `dashboard/dashboard.py` (`request_approval` sets `approval_requested_at` on a denied row from the same IP); `dashboard/services/kid_home.py` (`KidRequests`: sets `approval_requested_at`, and inserts the `asked_from_kids` row for a typed site, the one INSERT outside `write_access`: it must not be deduplicated away); `dashboard/services/report.py` (`approve`, `dismiss_request`, `_keep_pending`, `resolve_series_names`); `dashboard/adguard_report_sync.py` (`prune_allowed_rows`, `prune_old_rows`).
- **Readers:** `dashboard/services/report.py` (activity, pending requests, totals, charts, `approve`), `dashboard/services/health.py` (`pending_approval_count`), `dashboard/dashboard.py` (`blocked`: the newest denied row with a `user_id` from this IP in the last 30 s), `controller/adguard_sync.py` (`_native_block_allow_rules` reads 30 days of `dns_native_filter_deny` hosts).
- **Indexes** added for internal #166: `idx_access_log_reason_ts (reason, ts)` (the 30-day retention deletes, the controller's native-block scan) and `idx_access_log_device_ts (device_id, ts)` (the Report's device and group filters).
- **Dedupe** (`logging_util.write_access()`): one row per (`username`, `domain`, `allowed`, `series_id`, `path` without its query string) per 5 minutes (`DEDUPE_WINDOW_SECONDS`); for a back-filled row the window is centered on its own `ts`. `device_id`, `ip_address` and `block_source` are not part of the key. Guard: `tests/test_logging_dedupe.py::test_path_differing_only_by_query_string_is_deduped`.
- **Retention** (hourly, in `adguard_report_sync.start()`'s loop, deleted 5,000 rows per commit): `dns_tier_allowed` after 30 days; `dns_native_filter_deny` after 30 days; everything else after 365 days; a row with a pending `approval_requested_at` is never pruned.
- The Report's group filter is `device_id IN (SELECT id FROM devices WHERE group_id = ?)`, so it follows a device's current group, not the group it was in when logged.

### traffic_counts

DNS lookups counted per UTC hour, device and kind (internal #145), for the Report's traffic figures. `access_log` can't give real counts: it keeps one row per 5 minutes for a repeat and only a sample of allowed lookups.

| Column | Type | Notes |
|---|---|---|
| `hour` | TEXT | `YYYY-MM-DDTHH`, UTC |
| `device_id` | INTEGER | `0` = not a device OptiGate knows. No foreign key: a deleted device's counts stay in the household totals |
| `kind` | TEXT | `allowed`, `unwanted` (AdGuard's own lists), `own_rule` (a category or a Domains-page site), `system` (AdGuard's custom-rules list: anti-DoH, ECH strip, hand-typed rules) |
| `name` | TEXT | The category (`own_rule`) or AdGuard list (`unwanted`); `''` otherwise |
| `count` | INTEGER | Lookups in that bucket |

- **Primary key:** `(hour, device_id, kind, name)`.
- **Written by:** `correlate_once()` in `dashboard/adguard_report_sync.py`, through `traffic_counts.Tally`, in the same transaction as the query-log watermark, so a poll that is rolled back and read again is not counted twice.
- **Read by:** `dashboard/services/traffic_figures.py`.
- **Retention:** 365 days (`traffic_counts.prune()`, run with the other prunes).
- **Not backed up** (`EXCLUDED_TABLES`), like `access_log`: counting starts again after a restore.
- **Not counted:** lookups past the query-log pages one poll reads (`_QUERYLOG_MAX_PAGES` x `_QUERYLOG_LIMIT` per 15 s), and anything from before the version that added the table.

### network_events

The identity layer's change log (a binding superseded, a device auto-created). Distinct from `access_log` (decisions) and `system_events` (operational failures).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `event_type` | TEXT | no | | See [network event types](#event-sources-and-types) |
| `device_id` | INTEGER | yes | NULL | FK `devices(id)` ON DELETE SET NULL |
| `mac_address` | TEXT | yes | NULL | |
| `ipv4_address` | TEXT | yes | NULL | |
| `source` | TEXT | no | | The observation's source (`rtnetlink`, `snapshot`, `active_scan`, ...) |
| `observed_at` | TEXT | no | | |
| `payload_json` | TEXT | yes | NULL | e.g. `{"new_mac_address": ...}`, `{"new_ipv4_address": ...}` |

- **Indexes:** `idx_network_events_observed (observed_at DESC)`, `idx_network_events_device (device_id)`.
- **Writers:** `common/identity.py` (`_record_event`, from `record_binding()`, `_hold_privileged_move()` and the public `record_network_event()`); `dashboard/adguard_report_sync.py` (`prune_old_rows` deletes rows older than 90 days).
- **Readers:** none in the application; it exists for diagnosis with a SQLite shell. The admin-visible counterpart is `system_events` (`device_discovery`).

## Interception and discovery

How these feed ARP spoofing and nftables is in [Controller](../backend/controller.md) and [Interception daemons](../server/interception.md). Unseen-sender detection (internal #131) and the ARP lease live only in the kernel (`unseen_v4` set) and in process memory; they have no tables.

### device_bindings

Every observed MAC to IPv4 pairing. History is kept; `active` marks the binding to trust now.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `device_id` | INTEGER | yes | NULL | FK `devices(id)` ON DELETE SET NULL. NULL = orphaned (device deleted) or pending association |
| `mac_address` | TEXT | no | | |
| `ipv4_address` | TEXT | no | | |
| `first_seen_at` | TEXT | no | | |
| `last_seen_at` | TEXT | no | | Refreshed by any sighting, including kernel STALE entries |
| `source` | TEXT | no | | CHECK `rtnetlink`, `snapshot`, `adguard`, `bettercap`, `active_scan` |
| `confidence` | REAL | no | 1.0 | Reserved; nothing reads it |
| `active` | INTEGER | no | 1 | At most one active binding per IP and per MAC is maintained by `record_binding()` |
| `hostname` | TEXT | yes | NULL | Best-effort mDNS reverse-PTR name (`controller/mdns_lookup.py`); display only, never used to match devices |
| `last_confirmed_at` | TEXT | yes | NULL | Last kernel-verified sighting (REACHABLE/PERMANENT/NOARP); `controller/move_verifier.py` uses it (internal #39) |

- **Constraint:** `UNIQUE(mac_address, ipv4_address)`. **Indexes:** `idx_device_bindings_device (device_id)`, `idx_device_bindings_ip_active (ipv4_address, active)`.
- **Writers:** `common/identity.py` (`record_binding` → `_record_binding_locked`, called by `controller/discovery.py` with `snapshot`, `controller/rtnetlink_listener.py` with `rtnetlink`, `controller/move_verifier.py` with `active_scan`; `touch_binding_by_ip`, called by `controller/adguard_discovery.py`, only refreshes `last_seen_at` and sets `source = 'adguard'`), `common/device_identity.py` (`resolve_device` repoints an orphaned binding), `db.relink_orphaned_bindings()`, `controller/mdns_lookup.py` (`lookup_once`), `controller/main.py` (`_purge_offlan_discovery_junk`). `bettercap` is allowed by the CHECK but never written.
- **Readers:** `common/device_identity.py` (`resolve_device`: the newest active binding for an IP), `controller/desired_state.py`, `controller/policy_state.py`, `controller/adguard_sync.py` (`_fetch_eligible_devices`), `controller/active_scan.py` (`select_stale_bindings`), `controller/arp_stall_detector.py`, `controller/move_verifier.py`, `controller/mdns_lookup.py`, `dashboard/services/devices.py`, `dashboard/services/health.py` (`dns_pinning_view`).
- `record_binding()` drops IPs outside `local_network`, auto-creates a PREAUTH `devices` row only for a MAC never seen in any binding, and never lets an unconfirmed (STALE) sighting take an IP or MAC from another active binding (internal #61). It runs under `BEGIN IMMEDIATE` so two observers can't leave two active rows for one IP.

### binding_move_checks

One row per MAC: an Ignore/Bypass device's MAC confirmed at a new IP while still holding another. `common/identity.py` holds the move here instead of applying it; `controller/move_verifier.py` waits `SETTLE_SECONDS` (60), nudges the old IP, waits `ANSWER_SECONDS` (10), then either applies the move or quarantines the new IP (internal #39).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `mac_address` | TEXT | no | | Primary key |
| `device_id` | INTEGER | yes | NULL | FK `devices(id)` ON DELETE CASCADE |
| `old_ipv4` | TEXT | no | | |
| `new_ipv4` | TEXT | no | | |
| `detected_at` | TEXT | no | | |
| `nudged_at` | TEXT | yes | NULL | When the old address was nudged |

- **Writers and readers:** `common/identity.py` (`_hold_privileged_move`, an upsert), `controller/move_verifier.py` (`check_once`).

### spoof_quarantine

An IP caught using a copy of an Ignore/Bypass device's MAC while that device was live elsewhere. It goes in the QUARANTINE set and the ARP target list, so its traffic is intercepted and dropped.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `ipv4_address` | TEXT | no | | Primary key |
| `mac_address` | TEXT | no | | The copied MAC; never bound to this IP |
| `device_id` | INTEGER | yes | NULL | FK `devices(id)` ON DELETE SET NULL |
| `detected_at` | TEXT | no | | |
| `last_seen_at` | TEXT | no | | |

- **Writers:** `controller/move_verifier.py` (`_quarantine`), `common/identity.py` (`_record_binding_locked` refreshes `last_seen_at`, and deletes the row when a different MAC is confirmed at that IP), `dashboard/services/devices.py` (`clear_spoof_quarantine`, the Devices page's Clear).
- **Readers:** `controller/policy_state.py`, `controller/desired_state.py`, `dashboard/services/devices.py` (`list_view`).

### interception_runtime

A singleton row (`CHECK (singleton_id = 1)`) shared by the controller, `nftables-manager` and the dashboard: the desired nftables policy plus each component's health, in separate columns so the writers never clobber each other. There is no seed row; the first writer upserts it.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `singleton_id` | INTEGER | no | | Primary key, always 1 |
| `desired_generation` | INTEGER | no | 0 | Not written or read by anything |
| `applied_generation` | INTEGER | no | 0 | Last ARP-worker generation confirmed (`controller/health.report_healthy()`) |
| `mode` | TEXT | no | `stopped` | Controller/ARP pipeline: CHECK `stopped`, `running`, `repair_only`, `fail_open` |
| `last_healthy_at` | TEXT | yes | NULL | Only advanced on a healthy report |
| `fail_open_reason` | TEXT | yes | NULL | |
| `desired_policy_json` | TEXT | yes | NULL | JSON object with sorted IPv4 lists under `authenticated`, `unauthenticated`, `bypass`, `quarantine`, `bump`, written by `controller/policy_state.write_desired_policy()`. NULL = not computed yet |
| `nft_mode` | TEXT | no | `stopped` | `nftables-manager`: `stopped`, `running`, `fail_open` (CHECK only on a fresh database) |
| `nft_last_healthy_at` | TEXT | yes | NULL | Never advanced by a `fail_open` report |
| `nft_fail_reason` | TEXT | yes | NULL | Also set on a `running` row for an SNAT-only problem, prefixed `snat:` (internal #91) |
| `sni_router_mode` | TEXT | no | `stopped` | sni-router (HAProxy), reported by `controller/sni_router_sync.py`: `stopped`, `running`, `fail_open` |
| `sni_router_last_healthy_at` | TEXT | yes | NULL | |
| `sni_router_fail_reason` | TEXT | yes | NULL | |
| `last_reported_at` | TEXT | yes | NULL | Stamped on every controller report, healthy or not (internal #119) |
| `nft_last_reported_at` | TEXT | yes | NULL | Stamped on every `nftables-manager` report |
| `sni_router_last_reported_at` | TEXT | yes | NULL | Stamped on every sni-router report |

- **Writers:** `controller/health.py` (`report_healthy`, `report_fail_open`, `report_repair_only`, `report_sni_router_healthy`, `report_sni_router_fail_open`, each through `_safe_write()`), `controller/policy_state.py` (`write_desired_policy`), `nftables-manager` (`dbsource.WriteHealth`).
- **Readers:** `dashboard/services/health.py` (`get_runtime_row`: the Health page, sidebar alarm and staleness checks use the `*_last_reported_at` columns), `nftables-manager` (`dbsource.ReadDesiredPolicy`).
- A missing row or NULL `desired_policy_json` makes `ReadDesiredPolicy` return `ErrNoDesiredPolicy`, and `nftables-manager` holds the kernel state instead of applying an empty policy. Guard: `phase3/nftables-manager/internal/dbsource/sqlite_test.go` `TestReadDesiredPolicy_NoRowReturnsErrNoDesiredPolicy`, `TestReadDesiredPolicy_NullColumnReturnsErrNoDesiredPolicy`, `TestReadDesiredPolicy_PopulatesBumpField`.

### dns_unpinned

The DNS-pinned-connections report (internal #134, design): web connections a device opened to an address DNS never gave it, copied from `nftables-manager`'s kernel set `dns_unpinned_v4` (which keeps each for 24 hours after its latest attempt).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `device_ip` | TEXT | no | | |
| `dst_ip` | TEXT | no | | |
| `proto` | TEXT | no | | `tcp` or `udp` |
| `dport` | INTEGER | no | | |
| `attempts` | INTEGER | no | | |
| `expires_in_s` | INTEGER | yes | NULL | Seconds until the kernel forgets it, as of `observed_at` |
| `observed_at` | TEXT | no | | |

- **Primary key:** `(device_ip, dst_ip, proto, dport)`.
- **Writer:** `nftables-manager` only (`dbsource.WritePinningReport`, about once a minute): deletes and refills the table in one transaction, together with `settings.dns_pinning_status`; a failed kernel read keeps the previous rows and updates only the status.
- **Reader:** `dashboard/services/health.py` (`dns_pinning_view`). Guard: `TestWritePinningReport_AFailedReadKeepsTheLastSnapshot` in `phase3/nftables-manager/internal/dbsource/pinning_test.go`.

## Health and events

### system_events

The admin-visible Events page: failures, the recovery that ends a run of failures, and a narrow set of `info` events. Deliberately not a log of routine success.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `ts` | TEXT | no | | |
| `source` | TEXT | no | | Which loop or component ([list](#event-sources-and-types)) |
| `severity` | TEXT | no | | CHECK `error`, `recovery`, `info` |
| `message` | TEXT | no | | |
| `detail` | TEXT | yes | NULL | Optional context: the device's MAC for `captive_portal_login` errors (looked up by `services/devices.failed_login_attempts()`), the missing rules for `sni_router_ech_check` |

- **Index:** `idx_system_events_ts (ts DESC)`.
- **Writer:** `common/system_events.py` (`log_event`, the only INSERT; also `failure_recovery_callbacks()` for periodic loops). After every insert it deletes everything but the newest `_MAX_STORED_EVENTS` (5000) rows, because failed logins make writes partly attacker-controlled; an identical `error` (same source and message) within 600 s is skipped (internal #97). Guards: `tests/test_system_events.py::test_log_event_prunes_back_down_to_the_cap`, `tests/test_system_events.py::test_an_identical_repeated_error_is_logged_once_per_window`.
- **Readers:** `dashboard/services/events.py` (`recent_events`), `dashboard/services/devices.py` (`failed_login_attempts`, `list_view`).

### arp_stall_incidents

One row per ARP-poisoning stall incident: a target's arp-worker send counter stopped advancing for the threshold (`--arp-stall-threshold-seconds`, default 60) while the target was still in the desired set.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `target_ip` | TEXT | no | | |
| `target_mac` | TEXT | no | | |
| `device_id` | INTEGER | yes | NULL | FK `devices(id)` ON DELETE SET NULL |
| `device_label` | TEXT | yes | NULL | Label at open time, so the row stays readable after a rename or delete |
| `started_at` | TEXT | no | | |
| `ended_at` | TEXT | yes | NULL | NULL = ongoing |
| `stalled_sent_count` | INTEGER | no | | Counter value when the stall was confirmed |
| `resumed_sent_count` | INTEGER | yes | NULL | Counter value once it advanced again; NULL while ongoing or when closed without a confirmed resume |
| `note` | TEXT | yes | NULL | NULL for a confirmed resume; a "target left the desired-poisoning set while still stalled" text; or `db.ARP_STALL_RESTART_NOTE` for an incident the controller found still open when it started |

- **Index:** `idx_arp_stall_incidents_started (started_at DESC)`.
- **Writers:** `controller/arp_stall_detector.py` (`_open_incident`, `_close_incident`, `close_left_open`, `prune`: closed incidents older than 30 days). Each open and resume is also a `system_events` row with source `arp_stall`.
- **Reader:** `dashboard/services/health.py` (`recent_arp_stall_incidents`). The detector runs only while `settings.arp_stall_detector_enabled` is `1`.
- A row proves a stall in arp-worker's own send loop; no row during an outage proves nothing about drops downstream of it.

## Integrations

The household switch of each integration is a setting (`yt_enabled`, `crunchyroll_enabled`). Design: integration switches.

### integration_people

The people an integration is switched on for (internal #172). Crunchyroll uses it; YouTube still uses `users.youtube_stage`, and `common/integration_registry.py` hides the difference.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `integration` | TEXT | no | | Registry key, for example `crunchyroll` |
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |

- **Constraint:** `PRIMARY KEY (integration, user_id)`. **Index:** `idx_integration_people_user (user_id)`.
- **Writers:** `integration_switch.set_person()` (from `services/integrations.set_person()` and every show approval for a specific person), `db._adopt_crunchyroll_switch()` (once, on upgrade: every person), a backup restore (format 8: the backup's rows; older: `integration_switch.adopt_restored_rows()`).
- **Readers:** `integration_registry.enabled_for_user()`, `people_switched_on()`; `proxy/authz_helper.py` through the first.
- A row has no effect while the household switch is off, and is kept so the same people are managed when it is switched on again.

### integration_stash

What a switched-off integration had in `domains`, `domain_paths` and the `*_domains` tables, as one JSON document.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `integration` | TEXT | no | | Primary key; registry key |
| `data` | TEXT | no | | `{"version": 1, "domains": [{pattern, mode, kind, is_global, protected, note, created_at, paths: [...], users: [usernames], groups: [names], devices: [MACs]}]}` |
| `stashed_at` | TEXT | no | | ISO timestamp |

- **Writer and reader:** `common/integration_switch.py` only (`_stash`, `_restore`).
- A row exists exactly while the integration is off and has been on before. Its domain rows are then in no other table. Assignments are stored by username, group name and MAC, not by id, so the stash survives a restore.

### integration_news

What a parent newly approved for a person, shown on the Kids Dashboard's "New for you" list (design).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `integration` | TEXT | no | | Registry key |
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |
| `kind` | TEXT | no | | `channel`, `video`, `show` |
| `target_id` | TEXT | no | | The approved thing's id |
| `title` | TEXT | no | | Shown as text |
| `thumbnail_url` | TEXT | yes | | Only `https` from the integration's `image_hosts` |
| `note` | TEXT | yes | | The parent's note, on the asker's own entry |
| `created_at` | TEXT | no | | When it was approved |
| `seen_at` | TEXT | yes | | When the person opened the list |

- Unique on (`integration`, `user_id`, `kind`, `target_id`); approving again resets `created_at` and clears `seen_at`. Index on (`user_id`, `created_at`).
- **Writers:** `IntegrationNews.record()` and `add_note()`, from YouTube's `_apply_access()` and `decide_request()` and Crunchyroll's `grant_show()`; `mark_seen()` and `clear()` from the Kids Dashboard.
- **Reader:** `IntegrationNews(conn, user_id)`, only for integrations switched on for the person.
- Seen rows go 30 days after `created_at`. Not backed up (`EXCLUDED_TABLES`).

### integration_removed

What a child took off their own Kids Dashboard list of approvals (design), for every integration but YouTube, which keeps [`yt_user_removed`](#yt_user_removed). A tidy-up, not a restriction: the approval and what a device may reach are unchanged.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `integration` | TEXT | no | | Registry key |
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |
| `kind` | TEXT | no | | e.g. `show` |
| `target_id` | TEXT | no | | The approved thing's id |
| `created_at` | TEXT | no | | |

- Primary key (`integration`, `user_id`, `kind`, `target_id`).
- **Writer and reader:** `dashboard/services/integration_audience.py` `IntegrationAudience`, from the Kids Dashboard's remove and put-back. A row whose approval the person no longer has is dropped.
- Not backed up (`EXCLUDED_TABLES`): restoring a backup puts removed shows back on the child's list.

### integration_unwatched

Approvals no switched-on person still has on their list, for the parent's "Nobody is watching these" card; the same meaning as [`yt_unwatched`](#yt_unwatched).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `integration` | TEXT | no | | Registry key |
| `kind` | TEXT | no | | |
| `target_id` | TEXT | no | | |
| `since` | TEXT | no | | When nobody had it any more |
| `kept_at` | TEXT | yes | | The parent chose Keep; listed again 30 days later |

- Primary key (`integration`, `kind`, `target_id`). Rebuilt by `IntegrationAudience.reconcile()`; nothing is written while the household switch is off. Not backed up.

## Crunchyroll

Show-level filtering end to end is in [Crunchyroll](../features/crunchyroll.md).

### user_shows

Approved Crunchyroll series per person. There is no group or device equivalent, which is why a person-less device gets `show_requires_user`.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |
| `series_id` | TEXT | no | | Upper-cased Crunchyroll series id |
| `series_name` | TEXT | no | | Display title; refreshed on re-approve (`ON CONFLICT ... DO UPDATE SET series_name`) |

- **Constraint:** `UNIQUE(user_id, series_id)`.
- **Writers:** `dashboard/services/users.py` (`approve_show`, `remove_show`), `dashboard/services/integrations.py` (`approve_for_users`, `remove_from_all`, `remove_from_one`), `dashboard/services/report.py` (`_approve_show`; "for everyone" inserts a row for every existing user).
- **Readers:** `common/matching.py` (`user_has_show`, which upper-cases the id), `proxy/authz_helper.py` (`_series_name`), `dashboard/services/report.py` (`resolve_series_names`), `dashboard/services/integrations.py` (`crunchyroll_view`).

### series_cache

Crunchyroll CMS object id to parent series id, managed entirely by `common/series_resolve.py`.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `object_id` | TEXT | no | | Primary key, upper-cased |
| `series_id` | TEXT | yes | NULL | Upper-cased series id, or the sentinel `__missing__` for a negative result (the code always writes one of the two) |
| `expires_at` | REAL | no | | Unix epoch seconds (`time.time()`), unlike every other timestamp in the schema |

- **Writer:** `series_resolve._cache_put()` (upsert). **Reader:** `series_resolve._cache_get()`.
- Positive entries live `POSITIVE_TTL_SECONDS` (30 days) and are still served past expiry when the live lookup fails (`allow_stale`), so the expired row must stay until the re-resolve succeeds. Negative entries live `NEGATIVE_TTL_SECONDS` (1 hour) and are never served stale. Nothing prunes the table. Guard: `tests/test_series_resolve.py::test_resolver_failure_with_stale_positive_cache_serves_stale`.

## YouTube

The optional YouTube integration (internal #139) end to end is in [YouTube](../features/youtube.md); the Watch page backend is in [Watch backend](../dashboard/watch-backend.md). While `settings.yt_enabled` isn't `1`, none of these tables affects any decision. The per-person switches live on [`users`](#users) (`youtube_stage`, `yt_*` columns); `devices.youtube_stage` is unused.

### yt_channels

Channels a parent approved.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `channel_id` | TEXT | no | | Primary key, `UC` + 22 characters |
| `title` | TEXT | no | | |
| `handle` | TEXT | yes | NULL | |
| `thumbnail_url` | TEXT | yes | NULL | |
| `uploads_playlist_id` | TEXT | yes | NULL | The `UU...` playlist; the sync reads its `UULF...` (regular), `UUSH...` (Shorts) and `UULV...` (live streams) variants |
| `everyone` | INTEGER | no | 0 | 1 = approved for everyone |
| `approved_at` | TEXT | no | | |
| `last_synced_at` | TEXT | yes | NULL | |
| `sync_error` | TEXT | yes | NULL | Last sync failure for this channel; NULL after a clean sync |
| `include_shorts` | INTEGER | no | 0 | 1 = its Shorts may be shown, to people whose own `yt_include_shorts` is on |
| `include_videos` | INTEGER | no | 1 | 0 with `include_shorts` 1 = approved for its Shorts only |
| `banner_url` | TEXT | yes | NULL | Banner on `yt3.ggpht.com` for the Watch page's channel view (internal #156); NULL = not looked up, `''` = none |
| `include_live` | INTEGER | no | 0 | 1 = its live streams (on air, upcoming, recordings) may be shown (internal #171); approving never turns it on |

- **Writers:** `dashboard/services/youtube.py` (`add_channel` upsert, `_apply_access`, `set_channel_shorts`, `set_channel_content`, `set_channel_live`, `remove_channel`, `remove_approvals`, `block` deletes a blocked channel), `controller/yt_sync.py` (`sync_channel`, `sync_once` sets `sync_error`), `dashboard/services/youtube_watch.py` (`channel_videos` fills `banner_url`), `common/backup.py` (`restore_config`).
- **Readers:** `common/yt_policy.py` (`approved_for`, `approved_ids`, `channel_content`, `channel_includes_shorts`), `controller/yt_sync.py` (`sync_once`, `refresh_stale`, `prune`), `dashboard/services/youtube.py`, `dashboard/services/youtube_audience.py`, `dashboard/services/youtube_watch.py`.
- Saving an approval needs a non-empty scope (`services/youtube._require_scope()`) and Remove deletes the row with its scope rows. A channel can still end up approved for nobody (its only person deleted); `yt_unwatched` then lists it.

### yt_videos

Video metadata: the approved-channel catalogue the sync fills, the play-time video-to-channel lookup cache, and direct video approvals. A video is **directly approved** when `everyone = 1` or it has a `yt_video_*` row; every other row is cache.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `video_id` | TEXT | no | | Primary key, 11 characters |
| `channel_id` | TEXT | no | | Not a foreign key |
| `channel_title` | TEXT | yes | NULL | |
| `title` | TEXT | no | | |
| `thumbnail_url` | TEXT | yes | NULL | |
| `published_at` | TEXT | yes | NULL | |
| `duration_seconds` | INTEGER | yes | NULL | |
| `embeddable` | INTEGER | no | 1 | 0 = owner disabled embedding, or YouTube no longer returns it; never shown on the Watch page |
| `made_for_kids` | INTEGER | yes | NULL | |
| `is_short` | INTEGER | yes | NULL | 1 Short, 0 regular, NULL unknown (treated as a Short wherever Shorts are excluded) |
| `everyone` | INTEGER | no | 0 | Direct approval for everyone |
| `approved_at` | TEXT | yes | NULL | Set by a direct approval, cleared when it's removed |
| `last_synced_at` | TEXT | no | | |
| `description` | TEXT | yes | NULL | Shown under the player; NULL = not fetched, `''` = empty |
| `live_state` | TEXT | yes | NULL | CHECK `live`, `upcoming` or `ended` (a past stream's recording); NULL = an ordinary upload (internal #171). A stream always has `is_short = 0` |
| `live_starts_at` | TEXT | yes | NULL | When the stream started, or is scheduled to |

- **Indexes:** `idx_yt_videos_channel (channel_id, published_at DESC)`; `idx_yt_videos_everyone (video_id) WHERE everyone = 1` (a query must say `everyone = 1` as a literal); `idx_yt_videos_synced (last_synced_at)`, for the prune (internal #166).
- **Writers:** `common/yt_api.py` (`upsert_video`: never touches `everyone`/`approved_at`, keeps a known `is_short` and `description`), `controller/yt_sync.py` (`sync_channel`, `refresh_stale` marks vanished videos `embeddable = 0`, `prune`), `dashboard/services/youtube.py` (`_apply_access`, `remove_video`, `_unapprove_video`, `remove_approvals`), `dashboard/services/youtube_watch.py` (`video_description`), `common/backup.py` (`restore_config`).
- **Readers:** `common/yt_policy.py` (`decide_video`), `common/yt_api.py` (`resolve_video`), `controller/yt_sync.py`, `dashboard/services/youtube.py`, `dashboard/services/youtube_audience.py`, `dashboard/services/youtube_watch.py`.
- `yt_sync.prune()` deletes a row only when it isn't directly approved, its channel isn't approved, and it wasn't synced for 30 days.

### YouTube approval scope

`yt_channel_users`, `yt_channel_groups`, `yt_channel_devices`, `yt_video_users`, `yt_video_groups` and `yt_video_devices`: who a channel or a directly approved video is for. Same four-axis shape as the domain grants (`yt_policy.SCOPE_TABLES` maps them).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `channel_id` / `video_id` | TEXT | no | | FK `yt_channels(channel_id)` / `yt_videos(video_id)` ON DELETE CASCADE |
| `user_id` / `group_id` / `device_id` | INTEGER | no | | FK to `users` / `groups` / `devices`, ON DELETE CASCADE |

- **Constraints:** `UNIQUE(channel_id, <target>_id)` and `UNIQUE(video_id, <target>_id)`.
- **Writers:** `dashboard/services/youtube.py` (`_apply_access` replaces a target's scope), `common/backup.py` (`restore_config`). **Readers:** `common/yt_policy.py` (`approved_for`, `approved_ids`), `dashboard/services/youtube.py` (`_access_map`), `dashboard/services/youtube_audience.py`, `controller/yt_sync.py` (the `_DIRECT_VIDEOS` subquery), `common/backup.py`.
- Guard: `tests/test_db_youtube_schema.py::test_deleting_a_channel_cascades_its_scope_rows`.

### yt_channel_backfill

Where the catalogue sync got to while loading an approved channel's older videos (internal #158), one row per kind. No row means loading hasn't started; channels approved before this table existed start on their next sync.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `channel_id` | TEXT | no | | FK `yt_channels(channel_id)` ON DELETE CASCADE |
| `is_short` | INTEGER | no | | CHECK `0` (regular videos) or `1` (Shorts) |
| `page_token` | TEXT | yes | NULL | YouTube's token for the next, older playlist page |
| `done` | INTEGER | no | 0 | 1 once the playlist has no older page |
| `updated_at` | TEXT | no | | |

- **Primary key:** `(channel_id, is_short)`.
- **Writer:** `controller/yt_sync.py` `_backfill()` (one row per page loaded, so a restart carries on from there; a token YouTube rejects deletes the row, restarting that kind from the newest page). **Reader:** `controller/yt_sync.py` (`sync_channel` reads the cursor), `dashboard/services/youtube.py` `view()` (`older_videos`: `complete`, `limit` or `loading`).
- Not backed up (`EXCLUDED_TABLES`): loading starts again after a restore.

### yt_channel_live

A channel's live streams (internal #171), read from its `UULV...` playlist only while `yt_channels.include_live` is on. One row per channel; no row means loading hasn't started.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `channel_id` | TEXT | no | | Primary key; FK `yt_channels(channel_id)` ON DELETE CASCADE |
| `page_token` | TEXT | yes | NULL | YouTube's token for the next, older playlist page |
| `done` | INTEGER | no | 0 | 1 once the playlist has no older page |
| `streams` | INTEGER | no | 0 | 1 once the channel has any stream stored; only those channels get the frequent live check |
| `updated_at` | TEXT | no | | |

- **Writer:** `controller/yt_sync.py` (`PlaylistKind.save()` / `reset()` for `LIVE`, `sync_channel` sets `streams`). **Reader:** `controller/yt_sync.py`, `controller/yt_live.py` (`LiveCheck._streaming_channels`).
- Not backed up (`EXCLUDED_TABLES`): loading starts again after a restore.

### yt_blocked

The household block list: a channel or video nobody can play, be approved for or ask for, and that never appears in a search. A blocked channel covers all its videos. The block list beats every approval.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `kind` | TEXT | no | | CHECK `video`, `channel` |
| `target_id` | TEXT | no | | Video or channel id |
| `title` | TEXT | no | | Display text from OptiGate's own tables or one lookup (the id when YouTube is unreachable) |
| `channel_id` | TEXT | yes | NULL | |
| `channel_title` | TEXT | yes | NULL | |
| `created_at` | TEXT | no | | |

- **Primary key:** `(kind, target_id)`.
- **Writers:** `dashboard/services/youtube.py` (`block`: also deletes a blocked channel's approval, unapproves blocked videos and declines pending requests for them; `unblock`), `common/backup.py` (`restore_config`, format 5 only).
- **Readers:** `common/yt_policy.py` (`blocked_ids`, `blocked_by_parent`, `NOT_BLOCKED_SQL` used by the Watch-page queries), `dashboard/services/youtube.py` (`view`).

### yt_user_removed

What a kid took off their own Watch page: a tidy-up, not a restriction. The approval, other people's pages and the proxy are unaffected.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |
| `kind` | TEXT | no | | CHECK `video`, `channel`. `channel` = an approved channel; `video` = a directly approved video, or one video of an approved channel (internal #155) |
| `target_id` | TEXT | no | | |
| `created_at` | TEXT | no | | |

- **Primary key:** `(user_id, kind, target_id)`.
- **Writers:** `dashboard/services/youtube_audience.py` (`remove_for`, `restore_for`; `_reconcile` drops rows whose approval no longer exists). **Readers:** `dashboard/services/youtube_audience.py` (`removed_ids`, `unwatched`), `dashboard/services/youtube_watch.py`.

### yt_unwatched

Approvals no switched-on person has on their Watch page any more, so the admin page can offer to remove them.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `kind` | TEXT | no | | CHECK `video`, `channel` |
| `target_id` | TEXT | no | | |
| `since` | TEXT | no | | When it lost its last watcher; the row goes when someone has it again |
| `kept_at` | TEXT | yes | NULL | The parent chose Keep; hidden until `REMIND_DAYS` (30) later |

- **Primary key:** `(kind, target_id)`.
- **Writers and readers:** `dashboard/services/youtube_audience.py` (`_reconcile`, `keep`, `unwatched`), reached through `dashboard/services/youtube.py` (`keep_unwatched`).

### yt_requests

A kid's "Ask to watch" / "Ask for this channel" from the Watch page.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `user_id` | INTEGER | yes | NULL | FK `users(id)` ON DELETE CASCADE |
| `device_id` | INTEGER | yes | NULL | FK `devices(id)` ON DELETE CASCADE |
| `kind` | TEXT | no | | CHECK `video`, `channel` |
| `target_id` | TEXT | no | | |
| `title` | TEXT | no | | Copied from `yt_search_items` / `yt_videos` at request time (`youtube_watch._request_target()`), never from the request body; same for the channel and thumbnail columns |
| `channel_id` | TEXT | yes | NULL | |
| `channel_title` | TEXT | yes | NULL | |
| `thumbnail_url` | TEXT | yes | NULL | |
| `status` | TEXT | no | `pending` | CHECK `pending`, `approved`, `declined` |
| `parent_note` | TEXT | yes | NULL | |
| `created_at` | TEXT | no | | |
| `decided_at` | TEXT | yes | NULL | |
| `kid_dismissed` | INTEGER | no | 0 | 1 = the kid cleared this answered request from their own list |
| `declined_by_block` | INTEGER | no | 0 | 1 = declined because a parent blocked the video or channel, not by answering the request (internal #170) |

- **Index:** `idx_yt_requests_status (status, created_at DESC)`.
- **Writers:** `dashboard/services/youtube_watch.py` (`create_request`, `cancel_request` deletes a pending one, `dismiss_request`, `dismiss_answered`), `dashboard/services/youtube.py` (`decide_request`, `block`), `controller/yt_sync.py` (`prune` deletes decided requests after 30 days).
- **Readers:** `dashboard/services/youtube.py` (`view`, `pending_request_count`, `decide_request`), `dashboard/services/youtube_watch.py` (`list_requests`, `_pending`, `_own_request`).

### yt_watch_events

What the Watch page played.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `ts` | TEXT | no | | |
| `device_id` | INTEGER | yes | NULL | Soft reference |
| `user_id` | INTEGER | yes | NULL | Soft reference |
| `video_id` | TEXT | no | | |
| `event` | TEXT | no | | CHECK `play`, `pause`, `end`, `progress` (every 30 s), `unapproved` (the page's own self-check) |
| `position_seconds` | REAL | yes | NULL | |

- **Index:** `idx_yt_watch_events_ts (ts DESC)`.
- **Writer:** `dashboard/services/youtube_watch.py` (`record_event`, which also updates `yt_watch_progress` and, for `unapproved`, logs `yt_unapproved_play`). Pruned after 30 days by `controller/yt_sync.py` (`prune`). Nothing reads it in the application.

### yt_watch_progress

Where each person got to in each video (internal #160) and their watch history (internal #157).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |
| `video_id` | TEXT | no | | |
| `position_seconds` | REAL | no | 0 | Where to resume; 0 = from the start |
| `finished` | INTEGER | no | 0 | 1 = watched to the end (position is 0 again) |
| `updated_at` | TEXT | no | | |

- **Primary key:** `(user_id, video_id)`. **Index:** `idx_yt_watch_progress_recent (user_id, updated_at DESC)`.
- **Writer:** `dashboard/services/youtube_watch.py` (`_save_progress`, an upsert from `record_event`). **Readers:** `dashboard/services/youtube_watch.py` (`_add_progress`, `_history`). Not pruned.

### yt_favorites

A kid's favorite videos (internal #157), listed only while the video is still playable for them.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |
| `video_id` | TEXT | no | | |
| `created_at` | TEXT | no | | |

- **Primary key:** `(user_id, video_id)`.
- **Writer:** `dashboard/services/youtube_watch.py` (`set_favorite`). **Readers:** `dashboard/services/youtube_watch.py` (`_favorites`, `_add_progress`).

### yt_searches

Every Watch-page search. Only `live` rows count against a person's daily cap.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `ts` | TEXT | no | | |
| `quota_day` | TEXT | no | | Pacific-time date the Data API quota resets on (`yt_api.quota_day()`), `YYYY-MM-DD` |
| `user_id` | INTEGER | yes | NULL | Soft reference |
| `device_id` | INTEGER | yes | NULL | Soft reference |
| `query` | TEXT | no | | As typed, cut to `MAX_QUERY_LEN` (100) |
| `normalized_query` | TEXT | no | | |
| `source` | TEXT | no | | CHECK `live` (a Data API call), `cache` (same query within 24 h), `saved` (saved results while live search isn't possible) |
| `result_count` | INTEGER | no | 0 | |

- **Index:** `idx_yt_searches_user_day (user_id, quota_day, source)`.
- **Writer:** `dashboard/services/youtube_watch.py` (`youtube_search`). **Readers:** `dashboard/services/youtube_watch.py` (`live_searches_today`, `todays_searches`), `dashboard/services/youtube.py` (`_people`). Pruned after 30 days.

### yt_search_cache

Live search answers by normalized query, reused for 24 hours.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `normalized_query` | TEXT | no | | Primary key |
| `video_ids` | TEXT | no | | JSON list in YouTube's result order |
| `fetched_at` | TEXT | no | | |

- **Writer:** `dashboard/services/youtube_watch.py` (`_store_results`). **Reader:** `dashboard/services/youtube_watch.py` (`youtube_search`). Pruned after 24 hours by `controller/yt_sync.py` (`prune`).

### yt_search_items

Every video that appeared in a live search: the saved results searched when live search isn't possible, and the display source for requests.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `video_id` | TEXT | no | | Primary key |
| `title` | TEXT | no | | |
| `channel_id` | TEXT | no | | |
| `channel_title` | TEXT | yes | NULL | |
| `thumbnail_url` | TEXT | yes | NULL | |
| `published_at` | TEXT | yes | NULL | |
| `last_seen_at` | TEXT | no | | |

- **Index:** `idx_yt_search_items_seen (last_seen_at)`.
- **Writer:** `dashboard/services/youtube_watch.py` (`_store_results`, upsert). **Readers:** `dashboard/services/youtube_watch.py` (`_items`, `_saved_results`, `_request_target`), `dashboard/services/youtube.py` (`_known_channel`, `_known_video`). Deleted `yt_search_retention_days` after `last_seen_at`.

### yt_api_calls

One row per YouTube Data API request: the usage card and the quota guard.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `ts` | TEXT | no | | |
| `quota_day` | TEXT | no | | Pacific-time date |
| `method` | TEXT | no | | `search`, `videos`, `channels`, `playlistItems` (`yt_api.COSTS`) |
| `units` | INTEGER | no | | Quota cost; 0 when the request never reached Google or Google refused it for quota |
| `purpose` | TEXT | no | | CHECK `search`, `approval`, `sync`, `resolve` |
| `user_id` | INTEGER | yes | NULL | Soft reference (searches) |
| `device_id` | INTEGER | yes | NULL | Soft reference |
| `outcome` | TEXT | no | | `ok`, `quota_exceeded`, `http_<status>`, `network_error` |
| `detail` | TEXT | yes | NULL | Google's error reason or the exception type |

- **Index:** `idx_yt_api_calls_day (quota_day, purpose)`.
- **Writer:** `common/yt_api.py` (`_record`, from `call()`). **Readers:** `common/yt_api.py` (`units_used` sums non-search units, `searches_used` sums search units), `dashboard/services/youtube.py` (`usage`). Pruned after 30 days.

### yt_assets

OptiGate's own copies of YouTube's IFrame Player API scripts, served from `/watch/yt/<name>`, so `www.youtube.com` never has to be reachable from a Curated device.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `name` | TEXT | no | | Primary key: `iframe_api.js` or `www-widgetapi.js` |
| `body` | BLOB | no | | The script; the loader is rewritten to point at the local widget |
| `source_url` | TEXT | no | | |
| `fetched_at` | TEXT | no | | Refetched when older than 24 hours |

- **Writer:** `dashboard/services/youtube_assets.py` (`refresh`). **Reader:** `dashboard/services/youtube_assets.py` (`get`).

## Admin

### admin_sessions

Sign-in sessions for the SPA admin interface (`dashboard/admin_sessions.py`). The browser holds a random token in the HttpOnly `og_session` cookie; the table holds only its SHA-256, so a copy of the table can't be replayed. See [Security](../security/overview.md).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `token_hash` | TEXT | no | | Primary key, hex SHA-256 of the cookie token |
| `csrf_token` | TEXT | no | | Required as `X-CSRF-Token` on every API write |
| `created_at` | TEXT | no | | |
| `last_seen_at` | TEXT | no | | Refreshed at most once a minute (`TOUCH_INTERVAL`); idle timeout 12 h (`IDLE_TIMEOUT`) |
| `expires_at` | TEXT | no | | Absolute lifetime 7 days (`ABSOLUTE_LIFETIME`) |
| `client_ip` | TEXT | yes | NULL | Informational |
| `user_agent` | TEXT | yes | NULL | Cut to 200 characters |

- **Index:** `idx_admin_sessions_last_seen (last_seen_at)`.
- **Writers:** `dashboard/admin_sessions.py` (`create` deletes expired rows and keeps the newest `MAX_SESSIONS` (50); `lookup` deletes an expired row and touches `last_seen_at`; `revoke`; `revoke_all`). `dashboard/services/settings.py` calls `revoke_all()` on an admin password change (keeping the changer's session) and on a restore that changes the admin login (all sessions).
- **Reader:** `dashboard/admin_sessions.py` (`lookup`), called by `dashboard/dashboard.py` (`_current_admin_session()` for the JSON API).

## Caches

Tables whose rows rebuild themselves. `series_cache`, `yt_search_cache`, `yt_search_items` and `yt_assets` are documented with their features above; none is backed up.

### category_catalog

The Categories page's "Add category from catalog" picker: ready-made subscription sources from v2fly/domain-list-community. Not itself a category: picking a row only pre-fills the add form; nothing references it.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `slug` | TEXT | no | | UNIQUE. The v2fly file name without `category-` (e.g. `games-!cn`); never shown |
| `display_name` | TEXT | no | | |
| `file_path` | TEXT | no | | The v2fly `data/` file name; `category_catalog_sync.resolve_subscription_url()` builds the URL at pick time |
| `region` | TEXT | yes | NULL | NULL = shown by default; a region code (e.g. `cn`, `ru`, `ir`) = shown only when `settings.show_region_specific_categories` is `1`. No CHECK, the live refresh may add codes |
| `updated_at` | TEXT | no | | |

- **Writers:** `common/category_catalog_sync.py` (`sync_category_catalog` replaces the whole table in one `BEGIN IMMEDIATE`; run daily by the dashboard's `category_catalog_sync.start()` thread and on demand by `services/settings.refresh_catalog()`), `db._migrate_locked()` (bootstrap from `common/data/v2fly_category_catalog.tsv`, 116 rows, only while the table is empty).
- **Readers:** `dashboard/services/categories.py` (`catalog_combo`), `dashboard/services/settings.py` (`settings_view`).

## The settings table

Configuration plus a little live state, read with `db.get_setting(conn, key, default)` and written with `db.set_setting()` (upsert) / `db.set_setting_if_absent()`. A few writers delete a key to mean "unset" (`resume_all()`, `clear_api_key()`, `_clear_resolver_error()`, `_record_relay_problem()`, `yt_sync.sync_once()`).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `key` | TEXT | no | | Primary key |
| `value` | TEXT | no | | Always text: booleans are `"0"`/`"1"`, lists are JSON |

Every key the code uses is listed below; `common/backup.py` decides per key whether a backup carries it (`SETTINGS_ALLOWLIST`, else `EXCLUDED_SETTINGS`). "Default" is what readers assume when the row is absent; "seeded" means a row is inserted at startup.

### Configuration keys (backed up)

| Key | Default | Format | Meaning | Written by | Read by |
|---|---|---|---|---|---|
| `admin_username` | seeded from `DASHBOARD_USER`, else `admin` | text | Dashboard admin login name | `dashboard.bootstrap_admin()`, `services/settings.update_admin()` | `dashboard._check_admin_auth()`, `webapi/auth_routes.py` |
| `admin_password_hash` | seeded from `DASHBOARD_PASSWORD`, else a generated password printed once to the log | PBKDF2 hash (`common/auth.py`) | Admin password | same | same; `services/settings.ensure_separate_adguard_account()` |
| `adguard_url` | seeded from `ADGUARD_URL` (`""`) | URL | AdGuard Home admin API base | `bootstrap_admin()`, `services/settings.update_filtering()` | `controller/main.py`, `dashboard/adguard_report_sync.py`, settings view |
| `adguard_username` | seeded from `ADGUARD_USERNAME` (`admin`) | text | AdGuard API account; switched to `optigate-api` by `ensure_separate_adguard_account()` (internal #81) | same, `ensure_separate_adguard_account()` | `controller/main.py`, `adguard_report_sync.py` |
| `adguard_password` | seeded from `ADGUARD_PASSWORD` (`""`) | `enc:v1:...`, encrypted by `common/stored_secrets.py` (secret) | AdGuard API password; replaced by a generated one when it equals the admin password | same | same |
| `local_network` | seeded from `LOCAL_NETWORK` (`192.168.1.0/24`) by both `bootstrap_admin()` and `proxy/entrypoint.sh` | space-separated IPv4 CIDRs, normalized by `services/settings.parse_local_network()`; `""` disables the LAN check | The LAN | `services/settings.update_network()` | `matching.ip_in_configured_lan()`, `identity.record_binding()`, `controller/network_sweep.py`, `controller/main.py`, `services/devices.py`, `nftables-manager` `ReadSNATSettings` (SNAT scope and the unseen-sender LAN set) |
| `block_page_mode` | seeded `terminate` by `proxy/entrypoint.sh` | `terminate` or `redirect` | Whether a denied splice connection is bumped to show a block page | `services/settings.update_filtering()` | `sni_helper.handle_block_page()` |
| `safesearch_enabled` | seeded `0` | `0`/`1` | SafeSearch / Restricted Mode at AdGuard | `update_filtering()` | `controller/adguard_sync.sync_safesearch()` |
| `household_time_zone` | `UTC` (seeded only when `HOUSEHOLD_TIME_ZONE` is set) | IANA name | Display zone and the zone new schedules start with | `services/settings.update_household()` | `services/timefmt.household_tz()`, `webapi/meta.py`, `dashboard/schedule_coverage.py` |
| `optigate_hostname_prefix` | `optigate` | DNS label | First label of the troubleshooting address; `.home` is fixed (`db.optigate_hostname()`) | `update_household()` | `db.optigate_hostname()`, `common/optigate_rewrite.py`, `dashboard/block_page_server.py`, `yt_policy.canonical_watch_origin()` |
| `device_stale_days` | `""` (off) | integer days ≥ 1 or `""` | Threshold for the outdated-device cleanup | `services/settings.set_device_stale_days()` | `services/settings.cleanup_stale_devices()` |
| `cert_banner_dismissed` | `""` | `1` when dismissed | Hides the CA-certificate banner | `services/users.dismiss_cert_banner()` | `services/users.cert_banner_dismissed()` |
| `network_sweep_enabled` | `1` | `0`/`1` | Active subnet discovery sweep on/off | `update_network()` | `controller/network_sweep.py` (`_enabled`) |
| `network_sweep_interval_minutes` | `60` | integer ≥ 1 | Sweep interval | `update_network()` | `controller/network_sweep.py` (`_interval_seconds`) |
| `arp_stall_detector_enabled` | seeded `1` | `0`/`1` | ARP stall detector on/off | `update_network()` | `controller/arp_stall_detector.py`, `services/health.py` |
| `snat_enabled` | seeded `0` | exactly `1` = on | Masquerade intercepted LAN-to-WAN traffic | `update_network()` | `nftables-manager` `ReadSNATSettings` |
| `show_region_specific_categories` | `0` | `0`/`1` | Show region-specific `category_catalog` entries | `services/settings.set_region_specific()` | `services/categories.py` |
| `deleted_category_names` | `[]` | JSON list of names | Starter categories the admin deleted, so seeding doesn't bring them back | `db.add_deleted_category_name()` | `db.get_deleted_category_names()` (`seed_defaults.seed()`) |
| `dns_pinning_mode` | `off` | `off` or `report` | DNS-pinned connections reporting (internal #134) | `services/health.set_dns_pinning_mode()` | `nftables-manager` `ReadPinningMode`, `services/health.dns_pinning_view()` |
| `ui_default` | — | `legacy` or `spa` | **Retired** (internal #135): chose the classic or new interface until the classic one was removed in SPA step 20c (2026-10-15). An older database may still hold the row; nothing reads it and backups leave it out (`EXCLUDED_SETTINGS`) | — | — |
| `yt_enabled` | absent (off) | `1` = on | YouTube integration household switch | `services/youtube.set_enabled()` | `integration_registry.enabled()` |
| `crunchyroll_enabled` | `0` on a fresh install; `1` on an upgrade that already used Crunchyroll (`db._adopt_crunchyroll_switch()`) | `1` = on | Crunchyroll integration household switch (internal #172) | `integration_switch.set_enabled()`, `adopt_restored_rows()` | `integration_registry.enabled()` |
| `yt_api_key` | absent | `enc:v1:...`, encrypted by `common/stored_secrets.py` (secret; never sent to a browser) | YouTube Data API key | `services/youtube.set_api_key()`, `clear_api_key()` | `yt_api.api_key()` |
| `yt_quota_daily_limit` | `10000` (100..1,000,000) | integer | Daily API units for everything but searches | `services/youtube.update_settings()` | `yt_policy.int_setting()` |
| `yt_search_quota_daily` | `100` (1..100,000) | integer | Daily search allowance | same | same |
| `yt_sync_interval_hours` | `3` (1..24) | integer | Catalogue sync interval | same | `controller/yt_sync.py` |
| `yt_search_retention_days` | `5` (1..30) | integer | How long saved search results are kept | same | `controller/yt_sync.prune()` |
| `yt_channel_video_limit` | `5000` (200..20,000) | integer | Most videos of one kind (regular or Shorts) the sync loads from a channel's back catalogue; new uploads still arrive past it | same | `controller/yt_sync._video_limit()`, `services/youtube.view()` |

### State keys (not backed up)

| Key | Format | Meaning | Written by | Read by |
|---|---|---|---|---|
| `secret_key` | hex, seeded `secrets.token_hex(32)` | Flask's session-signing key for this install | `bootstrap_admin()` | `dashboard.py` at import |
| `dns_pinning_status` | JSON (`mode`, `learner_alive`, `replies`, `addresses`, `failures`, `snapshot_error`, `at`) | `nftables-manager`'s pinning status | `dbsource.WritePinningReport` | `services/health.dns_pinning_view()` |
| `household_paused_at` | timestamp | "Pause the whole house" is on, so new devices are paused too (internal #42) | `services/devices.pause_all()`; deleted by `resume_all()` | `db.household_paused()` (`controller/policy_state.py`, captive portal), `services/devices.py` |
| `household_pause_exempt_device_id` | device id or `""` | The device that clicked Pause stays online (internal #76) | `pause_all()`; deleted by `resume_all()` | `controller/policy_state.py` |
| `migration_gh45_curated_allowlist_grants` | timestamp | One-time migration marker | `db._migrate_curated_allowlist_grants()`; deleted and re-run by `restore_config()` | same |
| `allowlist_groups_migrated` | `1` | One-time migration marker | `db._migrate_allowlist_notes_to_groups()` | same |
| `optigate_rewrite_managed` | `<domain> <ip>` | The AdGuard DNS rewrite this install last added | `optigate_rewrite.sync_optigate_rewrite()` | same |
| `seeded_crunchyroll_paths` | JSON list | Crunchyroll path rules this install has been given (internal #63) | `integration_switch._ensure_defaults()` | same |
| `seeded_ai_site_domains` | JSON list | AI-category domains already seeded (internal #63) | same | same |
| `cr_resolver_last_error` | `<timestamp> <error>`, max 500 chars | Last Crunchyroll resolver failure, shown on the Report | `series_resolve._record_resolver_error()`; deleted by `_clear_resolver_error()` | `services/report.py` |
| `network_sweep_last_run_at` | timestamp | Sweep status | `controller/network_sweep.py` | `services/settings.py` |
| `network_sweep_last_host_count` | integer | Sweep status | same | same |
| `network_sweep_run_now_requested_at` | timestamp | The Settings page's Run now press | `services/settings.run_network_sweep()` | `controller/network_sweep.py` |
| `adguard_report_sync_watermark` | normalized querylog time | Newest AdGuard querylog entry already scanned | `adguard_report_sync.correlate_once()` | same |
| `nic_health_baseline` | JSON | The Health page's counter reset point | `services/health.reset_nic_baseline()` | `services/health.get_nic_baseline()` |
| `access_log_dropped_rows` | integer | Report rows the helpers' log writers dropped (full queue or a failed batch); every helper process adds to it | `common/access_log_writer.AccessLogWriter` | `services/health.py` |
| `access_log_dropped_at` | ISO time | When a row was last dropped | same | same |
| `sni_router_stat_squid_backend` | integer | HAProxy session counter for the Squid backend | `controller/sni_router_sync._capture_backend_stats()` | `services/health.py` |
| `sni_router_stat_direct_backend` | integer | HAProxy session counter for the direct backend | same | same |
| `sni_router_relay_problem` | text | Why sni-router can't relay to Squid; deleted when fixed | `sni_router_sync._record_relay_problem()` | `services/health.py`, `dashboard.py` |
| `yt_quota_exhausted_day` | Pacific date | Google refused for quota today; no non-search calls until the reset | `yt_api.mark_exhausted()` | `yt_api.is_exhausted()` |
| `yt_search_exhausted_day` | Pacific date | Same for searches | `yt_api.mark_exhausted(search=True)` | `yt_api.is_search_exhausted()` |
| `yt_quota_alert_level` | `<quota day>:<flags>` (`s`, `u`) | Which quota warnings were already logged today | `controller/yt_sync.check_quota_alerts()` | same |
| `yt_sync_run_now_requested_at` | timestamp | A requested catalogue sync | `services/youtube._request_sync()`, `request_sync()` | `controller/yt_sync.py` |
| `yt_last_sync_at` | timestamp | Last catalogue sync | `yt_sync.sync_once()` | `services/youtube.py` |
| `yt_last_sync_error` | text, max 300 chars | First error of the last sync; deleted after a clean one | `yt_sync.sync_once()` | `services/youtube.py` |

## Enumerations

Values stored in TEXT or INTEGER columns. "CHECK" means SQLite enforces it on a fresh database; everything else is a code convention.

### Domain modes and kinds

| Column | Value | Meaning |
|---|---|---|
| `domains.mode` (CHECK) | `splice` | Host-only check from the TLS SNI (`sni_helper.handle_splice()`); never decrypted; logged at the SNI layer |
| | `bump` | Decrypted for bump-eligible devices; path and show rules apply in `authz_helper.decide()`. Other devices get domain-level treatment at DNS |
| | `trusted` | Always spliced, never checked, never logged (bulk CDN traffic whose decision happened upstream) |
| `domains.kind` (CHECK) | `generic` | Default. The YouTube embed row stays `generic`: YouTube is routed by hostname (`yt_policy.EMBED_HOST`), not kind |
| | `crunchyroll` | Adds the show-level layer (`authz_helper._decide_crunchyroll()`); undeletable |
| `category_domains.source` (CHECK) | `subscription` | Fetched from `categories.subscription_url`; each sync applies the difference from the stored list in 5,000-row transactions (`common/category_list_store.py`, internal #166) |
| | `manual` | Added by an admin or the seed; never touched by a sync |
| `device_bindings.source` (CHECK) | `rtnetlink` | Kernel neighbor events (`controller/rtnetlink_listener.py`) |
| | `snapshot` | Periodic neighbor-table poll (`controller/discovery.py`) |
| | `adguard` | AdGuard querylog activity refreshing an existing binding (`identity.touch_binding_by_ip()`) |
| | `active_scan` | A confirmed move applied by `controller/move_verifier.py` |
| | `bettercap` | Allowed, never written |

### Policy classes

Not stored: `common/policy_class.classify_device()` derives each device's class from its row (plus its group's `ignored`), and `controller/policy_state.py` writes the result into `interception_runtime.desired_policy_json`. Precedence is top to bottom.

| Class | JSON key / nftables set | Condition |
|---|---|---|
| `BYPASS` | `bypass` | `devices.ignored` or `groups.ignored` |
| `QUARANTINE` | `quarantine` | `devices.quarantined_at` set. `compute_desired_policy()` also moves any non-BYPASS device here when its person is paused, during a household pause (except `household_pause_exempt_device_id`), or while a `lockout_all` schedule targets it; every `spoof_quarantine` IP is added too |
| `AUTHENTICATED` | `authenticated` | `is_authenticated` or effective `bypass_login` |
| `PREAUTH` | `unauthenticated` | Anything else (captive portal) |
| bump (separate axis) | `bump` | `devices.bump_enabled` and class `AUTHENTICATED` (`policy_class.bump_eligible()`) |

Component health modes in `interception_runtime`: `mode` is CHECK `stopped`, `running`, `repair_only`, `fail_open`; `nft_mode` and `sni_router_mode` are `stopped`, `running`, `fail_open` (no CHECK on an upgraded database).

### Schedule kinds

| Shape | Columns | Effect while active |
|---|---|---|
| Category schedule | `lockout_all = 0`, rows in `schedule_categories` | Blocks those categories at DNS for its targets (`controller/adguard_sync.build_category_deny_rules()`) |
| Lockout schedule | `lockout_all = 1` | No internet at all for its targets (QUARANTINE overlay in `controller/policy_state.py`) |
| Fallback | `is_fallback = 1` | Active only inside its windows while none of the target's regular schedules is active (`schedule_eval.schedule_is_active_for_target()`) |
| Global | `is_global = 1` | Applies to everyone; otherwise `schedule_users` / `schedule_groups` / `schedule_devices` |
| Override | a `schedule_overrides` row | The named schedule is forced active for that target until `expires_at`; the target's other schedules are forced inactive |

An over-threshold (native subscription) category in a schedule can only be switched household-wide, so `sync_category_subscriptions()` follows the bare clock and ignores per-target overrides.

### Event sources and types

`system_events.severity` (CHECK): `error` (one row per failure occurrence, identical repeats suppressed for 600 s), `recovery` (the first success after a run of failures), `info` (rare one-off events only).

| `system_events.source` | Written by | Severities |
|---|---|---|
| `discovery`, `rtnetlink_listener`, `adguard_sync`, `adguard_discovery`, `sni_router_sync`, `move_verifier`, `active_scan`, `category_fetch`, `network_sweep`, `yt_sync`, `gateway_keepalive`, `mdns_lookup`, `arp_stall_detector` | `controller/main.py` (`_events()` around each periodic loop, via `system_events.failure_recovery_callbacks()`) | error, recovery (`rtnetlink_listener` reports errors only) |
| `adguard_sync` | `controller/main.py` (no AdGuard password configured) | error |
| `controller_heartbeat` | `controller/main.py` (`_on_heartbeat_error`) | error |
| `arp_stall` | `controller/arp_stall_detector.py` | error, recovery |
| `mac_spoof` | `controller/move_verifier.py` (error); `dashboard/services/devices.py` `clear_spoof_quarantine()` (recovery) | error, recovery |
| `sni_router_ech_check` | `controller/sni_router_sync.py` (expected ECH-strip rules missing from AdGuard; `detail` lists them) | error |
| `sni_router_relay` | `controller/sni_router_sync.py` (`_record_relay_problem`) | error, recovery |
| `network_sweep` | `controller/network_sweep.py` (manual sweep finished) | info |
| `yt_sync` | `controller/yt_sync.py` (manual sync finished) | info |
| `yt_quota` | `common/yt_api.py` `mark_exhausted()` (error); `controller/yt_sync.py` `check_quota_alerts()` (info) | error, info |
| `device_discovery` | `common/identity.py` (new device; device moved to a new IP) | info |
| `captive_portal_login` | `dashboard/captive_portal_server.py` (failed login, `detail` = MAC; successful login) | error, info |
| `dashboard_admin_login` | `dashboard/dashboard.py` (failed admin login) | error |
| `adguard_account` | `dashboard/services/settings.py` `ensure_separate_adguard_account()` | info |
| `device_health` | `dashboard/device_performance.py` | error, info, recovery |
| `diagnostic_poller` | `dashboard/diagnostic_poller_status.py` | error, recovery |
| `host_tuning` | `dashboard/host_tuning_status.py` | error, recovery |
| `ipv6_watch` | `dashboard/ipv6_watch.py` | error, info, recovery |
| `schedule_coverage` | `dashboard/schedule_coverage.py` | error, recovery |

`network_events.event_type` (all from `common/identity.py`):

| Type | Meaning | `payload_json` |
|---|---|---|
| `ip_reassigned` | An IP actively bound to another MAC was taken by a new MAC; the old binding is deactivated | `{"new_mac_address": ...}` |
| `ip_changed` | A MAC moved to a new IP; its old binding is deactivated | `{"new_ipv4_address": ...}` |
| `device_auto_created` | A never-seen MAC got a PREAUTH `devices` row | NULL |
| `binding_pending_association` | A binding was recorded with no device | NULL |
| `move_held` | An Ignore/Bypass device's move was held for `move_verifier` (internal #39) | `{"new_ipv4_address": ...}` |

### YouTube values

| Column | Values |
|---|---|
| `users.youtube_stage` | `curated` or NULL; any other stored value means NULL (`yt_policy.STAGES`) |
| `yt_user_removed.kind`, `yt_blocked.kind`, `yt_unwatched.kind`, `yt_requests.kind` (CHECK) | `video`, `channel` |
| `yt_requests.status` (CHECK) | `pending`, `approved`, `declined` |
| `yt_watch_events.event` (CHECK) | `play`, `pause`, `end`, `progress`, `unapproved` |
| `yt_searches.source` (CHECK) | `live`, `cache`, `saved` |
| `yt_api_calls.purpose` (CHECK) | `search`, `approval`, `sync`, `resolve` |
| `yt_api_calls.method` | `search`, `videos`, `channels`, `playlistItems` |
| `yt_api_calls.outcome` | `ok`, `quota_exceeded`, `http_<status>`, `network_error` |
| `yt_videos.is_short` | 1, 0, NULL (unknown, treated as a Short where Shorts are excluded) |

## Access-log reason values

Every `access_log.reason` string written anywhere, with the emitting function. "Approve" says whether the Report offers its Approve button on a denied row and what approving does; the rules are in `dashboard/services/report.py` (`UNAPPROVABLE_REASONS`, `DNS_REASONS`, `approve()`). Allowed rows never get Approve.

| Reason | Allowed | Emitted by | Meaning | Approve |
|---|---|---|---|---|
| `global_domain` | 1 | `proxy/sni_helper.py` `handle_splice()`; `proxy/authz_helper.py` `decide()` | The domain row is `is_global` (reason from `matching.device_domain_reason()`) | — |
| `user_domain` | 1 | same | Granted to the device's person (`user_domains`) | — |
| `group_domain` | 1 | same | Granted to the device's group (`group_domains`) | — |
| `device_domain` | 1 | same | Granted to the device itself (`device_domains`) | — |
| `unconfigured_domain` | 1 | `sni_helper.handle_splice()`; `authz_helper.decide()` (plain HTTP) | No `domains` row: allowed by default, as at the DNS tier | — |
| `show_approved` | 1 | `authz_helper._decide_crunchyroll()` | The show being watched is in the person's `user_shows` | — |
| `yt_video_approved` | 1 | `authz_helper._decide_youtube()` via `yt_policy.decide_video()` | Video directly approved for this device | — |
| `yt_channel_approved` | 1 | same | Video's channel approved, and its kind (Short or regular) included | — |
| `yt_unapproved_play` | 1 | `authz_helper._decide_youtube()` (player stats requests); `dashboard/services/youtube_watch.py` `record_event()` (the page's `unapproved` self-check) | An unapproved video was seen playing; the request itself is let through | — |
| `yt_search` | 1 | `dashboard/services/youtube_watch.py` `youtube_search()` | A Watch-page search (`domain` `www.youtube.com`, `path` `/results?search_query=...`) | — |
| `dns_tier_allowed` | 1 | `dashboard/adguard_report_sync.py` `correlate_once()` | Sampled successful DNS lookup by a tracked device; `domain` is the last two labels. Hidden unless the Report's `show_routine` is on; kept 30 days | — |
| `outside_lan` | 0 | `sni_helper.handle_splice()`; `authz_helper.decide()` | Source IP outside `local_network` | No (unapprovable) |
| `not_authenticated` | 0 | `sni_helper.handle_splice()` | No active binding for the source IP; logged as `(unauthenticated)` | No button: the row has no user or device. Not in `UNAPPROVABLE_REASONS` or the label map, so it shows raw |
| `domain_not_assigned` | 0 | `sni_helper.handle_splice()`; `authz_helper.decide()` | The domain has a row but no grant reaches this device | Yes: a domain grant for the person, device, group or everyone (`_approve_domain()`) |
| `address_mismatch` | 0 | `authz_helper.decide()` (plain HTTP) | The connection goes to an address that isn't the Host header's site (`common/destination_check.py`, internal #68) | No (unapprovable) |
| `address_unverified` | 0 | same | The destination couldn't be checked (no DNS answer); fails closed | No (unapprovable) |
| `path_not_allowed` | 0 | `authz_helper.decide()` (generic bump domain); `authz_helper._decide_crunchyroll()` (unrecognized request shape) | No `domain_paths` rule matches (or the domain has none and the path isn't `/`) | Yes: opens a path-rule review prefilled with the path (no "everyone" form) |
| `show_requires_user` | 0 | `authz_helper.decide()` | Crunchyroll allowed through a group or device grant, but the device has no person, and shows are per person | No (unapprovable) |
| `blocked_shape` | 0 | `authz_helper._decide_crunchyroll()` | `cr_urls.classify()` returned `BLOCKED_SHAPE` | No (unapprovable) |
| `resolution_failed` | 0 | `authz_helper._decide_crunchyroll()` | Episode/object ids couldn't be resolved to a series and no usable cache entry exists; fails closed | No (unapprovable) |
| `show_not_approved` | 0 | `authz_helper._decide_crunchyroll()` | The resolved series isn't in the person's `user_shows` (`series_id` / `series_name` set) | Yes: approves the show for that person, or everyone (`_approve_show()`) |
| `yt_not_approved` | 0 | `authz_helper._decide_youtube()` via `decide_video()` | Neither the video nor its channel is approved for this device | No (approve on Integrations > YouTube) |
| `yt_short_not_included` | 0 | same | A Short, and Shorts aren't included for this person or this channel | No (unapprovable) |
| `yt_video_not_included` | 0 | same | A regular video from a channel approved for its Shorts only | No (unapprovable) |
| `yt_bad_referer` | 0 | `authz_helper._decide_youtube()` | The embedded player wasn't opened from a Watch-page origin | No (unapprovable) |
| `yt_resolution_failed` | 0 | via `decide_video()` | Looking up an uncached video failed (quota or network) | No (unapprovable) |
| `yt_blocked_shape` | 0 | `authz_helper._decide_youtube()`; `decide_video()` (malformed id) | A player request that could play other videos | No (unapprovable) |
| `yt_blocked_by_parent` | 0 | via `decide_video()` | The video or its channel is on `yt_blocked` | No (unapprovable) |
| `dns_tier_denied` | 0 | `dashboard/block_page_server.py` `_BlockPageHandler._log_block()` | Plain-HTTP request reached the block page for a host OptiGate itself blocks (internal #121) | Yes: an Always Allow entry; a domain grant instead when the site has its own `splice`/`trusted` `domains` row; refused for a `bump` site (internal #41, #45) |
| `dns_hard_deny` | 0 | `adguard_report_sync.correlate_once()` | AdGuard answered a managed domain or category name with the block-page IP (HTTPS, so the block page never loaded) | Yes, as `dns_tier_denied` |
| `dns_category_deny` | 0 | `adguard_report_sync.correlate_once()` via `native_block_source()` | AdGuard's native filter for one of the household's own categories blocked it; `block_source` = category name | Yes, as `dns_tier_denied`; may first ask to widen the allow to a parent domain a category lists (internal #44) |
| `dns_native_filter_deny` | 0 | same | AdGuard's built-in or uBlock list blocked it; `block_source` = list name. Hidden unless `show_native_blocks` is on; kept 30 days | Yes, as `dns_tier_denied` |
| `unknown_domain` | 0 | none (old rows only) | Old wording for a request with no `domains` row | Yes per code (domain grant) |
| `not_bump_mode` | 0 | none (old rows only) | Old wording for a non-bump domain at the HTTP layer | Yes per code (domain grant) |

- **When the button appears:** `allowed = 0`, reason not in `UNAPPROVABLE_REASONS`, and the row has a `user_id` (approve for the person) or a `device_id` (approve for the device). `row_json()` sends this as `approvable`; `approve()` re-checks and refuses an unapprovable reason before clearing the pending request (internal #115). The pending-requests card also offers "for everyone".
- **What approve picks:** a row with `series_id` approves the show; `path_not_allowed` goes to path review; a `DNS_REASONS` row (`dns_category_deny`, `dns_native_filter_deny`, `dns_hard_deny`, `dns_tier_denied`) goes to Always Allow; everything else gets a domain grant, creating a `splice` row when the domain has none.
- **Never logged:** `trusted` domains; Crunchyroll metadata and browsing shapes (`CMS_OBJECTS`, `SERIES_PAGE`, `UP_NEXT`); YouTube player code and API requests (`STATIC`, `PLAYER_API`); embed requests while YouTube isn't switched on for the person; a plain-HTTP request from an IP with no device (`authz_helper.decide()` denies it unlogged).
- **Labels:** `ACCESS_LOG_REASON_LABELS` (the canonical list, English labels from the classic pages) and `spa/src/i18n/locales/en/report.json` (`reasons`, `unapprovable`) must cover every code above; an unknown code is shown raw. Guards: `tests/test_i18n_server_codes.py::test_every_report_reason_has_an_english_label`, `tests/test_api_report.py::test_unapprovable_keeps_the_request_pending`.

## Backup and restore

`common/backup.py` builds and applies the configuration snapshot; `dashboard/services/settings.py` (`backup_zip`, `restore_backup`) wraps it in a zip with `config.json` plus, in a full backup, the encrypted `secrets.enc` (uploads capped at `BACKUP_UPLOAD_MAX_BYTES`, 50 MB). Operator steps are in [Deployment](../server/deployment.md).

### Format

`config.json` is `{"format_version": 8, "settings": {key: value}, "secrets": {"included": bool, "names": [...]}, "<table>": [row, ...], ...}`. Rows are `SELECT *` dicts, so a new column on an included table is exported and restored with no code change. `FORMAT_VERSION = 8`; `_READABLE_VERSIONS = (1, 2, 3, 4, 5, 6, 7, 8)`.

| Version | Sections added |
|---|---|
| 1 | `users`, `groups`, `devices`, `domains`, `categories`, `schedules`; `user_domains`, `domain_paths`, `user_shows`, `group_domains`, `device_domains`, `category_overrides`, `category_users`, `category_groups`, `category_devices`, `schedule_categories`, `schedule_users`, `schedule_groups`, `schedule_devices`, `schedule_overrides`; `category_domains` (`manual` rows only) |
| 2 | Always Allow: `allowlist_groups`, `adguard_allowlist`, `user_/group_/device_adguard_allowlist`, `user_/group_/device_allowlist_groups` |
| 3 | `schedule_windows` (versions 1 and 2 kept one window in the `schedules` row; `_split_legacy_windows()` converts it) |
| 4 | YouTube approvals: `yt_channels`, directly approved `yt_videos` only (`_APPROVED_VIDEOS_SQL`), the six `yt_channel_*` / `yt_video_*` scope tables |
| 5 | `yt_blocked` |
| 6 | What the kids did on the Watch page: `yt_favorites`, `yt_user_removed`, `yt_requests` |
| 7 | No new section. `adguard_username`, `adguard_password` and `yt_api_key` left `settings` (internal #176); a `secrets` note lists which secrets exist |
| 8 | Integration switches (internal #172): the setting `crunchyroll_enabled`, `integration_people`, and `integration_stash` with each stash's `data` as a JSON object, not a string |

Settings travel key by key: only `SETTINGS_ALLOWLIST` (the configuration keys in [the settings table](#the-settings-table)). `admin_password_hash` (`HASHED_SETTINGS`) stays in `config.json`; `ENCRYPTED_SETTINGS` (`adguard_username`, `adguard_password`, `yt_api_key`) are returned separately by `export_secrets()` and reach a backup only inside a full backup's encrypted `secrets.enc`, with the CA pair ([Backup secrets and encryption](../security/backup-encryption.md)). The users' and devices' YouTube columns travel with their rows.

### Excluded tables

| Table | Why (`EXCLUDED_TABLES`) |
|---|---|
| `settings` | Handled key by key |
| `access_log`, `system_events`, `network_events`, `arp_stall_incidents` | History, not configuration |
| `device_bindings`, `binding_move_checks`, `spoof_quarantine` | Network-observed state tied to live addresses; discovery rebuilds it |
| `interception_runtime`, `dns_unpinned` | Live state of the running services |
| `series_cache`, `category_catalog` | Caches that rebuild themselves |
| `admin_sessions` | Sign-ins belong to one install |
| `yt_requests`, `yt_favorites`, `yt_user_removed`, `yt_unwatched` | Live state decided on this install |
| `yt_channel_backfill` | How far the sync has loaded each channel's older videos; it starts again after a restore |
| `yt_channel_live` | How far the sync has loaded each channel's live streams; it starts again after a restore |
| `yt_watch_events`, `yt_watch_progress`, `yt_searches`, `yt_api_calls` | History |
| `yt_search_cache`, `yt_search_items`, `yt_assets` | Caches |
| `category_domains` (`subscription` rows) | Re-fetched from the URL; can be hundreds of thousands of rows |
| `yt_videos` (rows not directly approved) | Catalogue cache; the sync refills it |

### Restore rules

`backup.restore_config(conn, data)` is a full replace, not a merge:

1. **Validate before writing** (`_validate()`): a known version, every section that version must have (as a list), a `settings` dict, a valid IANA `time_zone` for every schedule and valid `HH:MM` times for every window (internal #51). Any problem raises `RestoreError` with the database untouched.
2. **One `BEGIN IMMEDIATE` transaction.** For a section the backup predates (Always Allow before v2, YouTube before v4), the current per-user/group/device scope rows are saved with the username, group name or MAC they belong to.
3. **Delete** the six root tables (cascading every child, both `category_domains` sources included); the Always Allow tables (v2+); `yt_blocked` (v5); `yt_channels` and every video approval (`everyone = 0`, `approved_at = NULL`), plus the backup's own `yt_videos` rows so they are replaced whole (v4+).
4. **Insert every section with its original ids**, so foreign keys line up with no remapping. Column names come from the file, so each must be a real column (`PRAGMA table_info`), or the restore aborts and rolls back (internal #109).
5. **Re-attach the saved scope rows** to whichever restored user, group or device has the same username, group name or MAC; never by id.
6. **Repair:** `db.escape_legacy_dot_patterns()`, `db.anchor_bare_root_path_rules()`, delete the internal #45 marker and re-run `db._migrate_curated_allowlist_grants()`, then `db.relink_orphaned_bindings()` (deleting `devices` orphaned every binding, internal #40).
7. **Upsert allowlisted settings only**; every other key keeps its current value.
8. **Integration switches** (internal #172). Format 8: `integration_stash` is replaced by the backup's (each stash checked by `integration_switch.check_stash()` during validation; rows for an unknown integration dropped), a managed switch the backup does not name is set off, then `integration_switch.reconcile_all()` makes every integration's rows match its switch. Older formats: `integration_switch.adopt_restored_rows()` runs before step 7, so the switch follows whether the backup holds the integration's rows, and the people switched on here are kept by username.

`backup.switch_changes(conn, data)` returns the household and person switches a restore would flip, without writing. The restore preview uses it (`services/settings.preview_restore()`).

After the commit, `services/settings.restore_backup()` records each household switch the restore flipped on the Events page, swaps in the CA pair (if valid and different), revokes every admin session when the admin login changed, pushes changed AdGuard credentials, and runs `ensure_separate_adguard_account()`. `access_log`, `system_events`, `network_events` and all excluded tables are left as they are.

Guards: `tests/test_backup.py::test_every_table_is_backed_up_or_deliberately_excluded`, `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`, `tests/test_backup.py::test_restore_rejects_wrong_format_version_without_touching_data`, `tests/test_backup.py::test_restore_leaves_operational_tables_untouched`, `tests/test_backup.py::test_restore_relinks_device_bindings_to_the_restored_devices`, `tests/test_backup.py::test_a_version_1_backup_keeps_grants_with_the_same_person_not_the_same_id`, `tests/test_backup.py::test_restore_rejects_a_column_name_that_is_not_a_real_column`, `tests/test_backup_youtube.py::test_export_carries_channels_scopes_and_only_directly_approved_videos`, `tests/test_backup_youtube.py::test_a_version_3_backup_keeps_current_youtube_approvals_reattached_by_username`, `tests/test_backup_youtube.py::test_a_version_4_backup_leaves_the_current_block_list_alone`.

## Seed data

`defaults/seed_defaults.py` runs on every proxy container start (`proxy/entrypoint.sh`); the full lists and their rationale are in [Seed data](../backend/seed-data.md). Nothing of an integration's is seeded: Crunchyroll's 22 `domains` rows and 33 path rules exist only while it is switched on (`common/integration_switch.py`, internal #172). What the seed writes:

| Rows | Table | Shape |
|---|---|---|
| 10 `DEFAULT_CATEGORIES` | `categories` | Not global, no assignments, no subscription rows until the first sync; "Weapons" has no URL |
| 1,195 `AI_SITE_DOMAINS` | `category_domains` | `manual` rows of the AI category |

- Inserts are `INSERT OR IGNORE`, except the infrastructure domains, which use `ON CONFLICT(pattern) DO UPDATE SET protected = 1` to backfill the flag without touching an admin's edits.
- Path rules and AI domains go through `_seed_new_items()`, which records what was seeded in `seeded_crunchyroll_paths` / `seeded_ai_site_domains`, so an item the admin deleted never comes back but an item new to the list is still added once (internal #63).
- A starter category named in `deleted_category_names` is skipped.
- Seeding never removes a row. A dangerous row that older versions seeded must be removed by a `_migrate_locked()` repair (the Crunchyroll blanket paths are the example).
- `category_catalog`'s day-one rows come from `common/data/v2fly_category_catalog.tsv` through `_migrate_locked()`, not from the seed script.

Guards: `tests/test_seed_idempotent.py::test_seed_is_idempotent_on_row_counts`, `tests/test_seed_idempotent.py::test_seed_does_not_resurrect_an_explicitly_deleted_default_category`, `tests/test_seed_idempotent.py::test_seed_does_not_resurrect_a_deleted_ai_domain_or_crunchyroll_path`, `tests/test_seed_idempotent.py::test_seed_backfills_protected_onto_a_pre_existing_infrastructure_domain`.

## How to add a table or column

1. **Schema.** Add the `CREATE TABLE IF NOT EXISTS` (and any `CREATE INDEX IF NOT EXISTS`) to `SCHEMA` in `common/db.py`, with a short comment on purpose and invariants. A new table needs nothing else to reach existing databases.
2. **New column on an existing table.** Add it to the table's `CREATE TABLE` in `SCHEMA` and add a check to `_migrate_locked()`:

   ```python
   columns = {row["name"] for row in conn.execute("PRAGMA table_info(widgets)")}
   if columns and "colour" not in columns:
       conn.execute("ALTER TABLE widgets ADD COLUMN colour TEXT")
   ```

   Give a `NOT NULL` column a `DEFAULT`; leave the inline `CHECK` off the `ALTER` and validate in code. Never rebuild a table that other tables reference; use `DROP COLUMN` / `RENAME COLUMN` instead.
3. **Foreign keys.** Pick `ON DELETE CASCADE` for grants and per-entity state, `SET NULL` for observations that must outlive the entity, and no `REFERENCES` at all for history (`access_log`'s convention).
4. **Backup.** Either add the table to the right tuple in `common/backup.py` (bump `FORMAT_VERSION`, extend `_READABLE_VERSIONS` and `_tables_for()`, export it, delete and re-insert it in `restore_config()`, and decide what an older backup leaves in place), or add it to `EXCLUDED_TABLES` with a reason. `tests/test_backup.py::test_every_table_is_backed_up_or_deliberately_excluded` fails until you do. A new settings key goes in `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS`; name its constant `*_SETTING` / `*_KEY` so the test's scan finds it.
5. **The Go reader.** If `nftables-manager` needs the data, add the query to `phase3/nftables-manager/internal/dbsource/` with the read-only DSN (`file:<path>?mode=ro&_busy_timeout=5000`) and create the minimal table inside its Go test; the Go side never runs migrations.
6. **Tests.** Add `tests/test_db_<topic>_migration.py` with three cases, as in `tests/test_db_domains_protected_migration.py`: a fresh database already has it, a pre-existing database gains it without losing rows, and running `_migrate()` twice doesn't raise.
7. **Docs.** Update this file (table, index row, backup table, settings or enumerations as relevant) and the feature or service doc that uses it.
8. **Images.** `common/db.py` is copied into the `proxy`, `dashboard` and `controller` images; rebuild all three.

## Gotchas

- **Rebuilding a referenced table deletes its children.** With `foreign_keys=ON`, the rename-recreate-copy pattern cascade-deletes every grant row (widening `domains.kind` would wipe `user_domains`, `group_domains`, `device_domains` and `domain_paths`). Use `DROP COLUMN`, or validate in code. Guard: `tests/test_db_schedule_windows_migration.py::test_migration_moves_each_window_and_keeps_child_rows`.
- **A migrated column has no CHECK.** `interception_runtime.nft_mode` and `sni_router_mode` only have their CHECK on a fresh database, and `users.youtube_stage` has none at all, so code must write valid values and normalize on read (`yt_policy.normalize_stage()`).
- **`executescript()` commits any open transaction.** `init_db()` uses it, so never call `init_db()` inside `db.transaction()`. The `system_events` rebuild inside `_migrate_locked()` uses it too, which ends `_migrate()`'s `BEGIN IMMEDIATE` early on the one startup that rebuilds that table.
- **The Squid helpers never run `init_db()`.** `proxy/entrypoint.sh` migrates before Squid starts; a helper running the migration would hold or wait for the write lock while Squid waits for its answer (internal #64). No test covers this.
- **Logging never denies or delays.** The helpers queue their rows after answering; a database busy for long enough can lose Report rows (counted in `access_log_dropped_rows`, shown on the Health page) but never flips or holds up a verdict. Guard: `tests/test_access_log_writer.py`.
- **Deleting a device orphans its bindings rather than deleting them.** Anything that recreates devices must re-link by MAC (`db.relink_orphaned_bindings()`), or every intercepted IP falls to PREAUTH. Guards: `tests/test_backup.py::test_restore_relinks_device_bindings_to_the_restored_devices`, `tests/test_device_identity.py::test_resolve_device_attaches_an_orphaned_binding_to_a_re_added_device_with_its_mac`.
- **Timestamps compare as strings.** Every writer must use `db.now_iso()`'s fixed-width UTC format (`nowISO()` in Go matches; AdGuard times go through `adguard_client.normalize_query_log_time()`). The exceptions are `series_cache.expires_at` (epoch REAL) and the Pacific-date day values (`quota_day`, `users.yt_search_bonus_day`, the `yt_*_exhausted_day` settings).
- **`interception_runtime` has no seed row.** A missing row or NULL `desired_policy_json` means "nothing computed yet" and `nftables-manager` holds the kernel state; never write an empty policy to mean "unknown". Guard: `TestReadDesiredPolicy_NoRowReturnsErrNoDesiredPolicy` in `phase3/nftables-manager/internal/dbsource/sqlite_test.go`.
- **Seeding is additive only.** Removing a row an older release seeded takes a `_migrate_locked()` repair, and a repair that should also fix restored data must be called from `restore_config()` too. Guard: `tests/test_db_crunchyroll_paths_migration.py::test_migrate_removes_the_stale_blanket_rules_and_seeds_the_narrow_replacements`.
- **`^/` in `domain_paths` opens the whole site.** It matches the start of every path; homepage approval stores `^/$`, and the startup repair rewrites stale rows. Guard: `tests/test_wildcard_patterns.py::test_the_startup_migration_anchors_a_stale_homepage_path_rule`.
- **Pattern columns hold regex bodies.** A bare `.` is "any character"; legacy patterns are escaped at every start and after restore, and the same domain can exist in two spellings, so compare with `services/patterns.find_duplicate_pattern()` or `matching.normalize_domain_pattern()`. Guard: `tests/test_wildcard_patterns.py::test_the_startup_migration_escapes_legacy_patterns`.
- **`category_overrides` is retired.** It is emptied into `adguard_allowlist` at every start; don't build on it. Guard: `tests/test_db_adguard_allowlist_migration.py::test_migrate_ports_a_pre_existing_category_override_into_adguard_allowlist`.
- **Some `SCHEMA` comments are stale.** The `users.youtube_stage` comment lists `off`/`kids`/`app` and the `devices.youtube_stage` comment describes a per-device override; the code only reads `users.youtube_stage = 'curated'`. The `yt_unwatched` comment sits above `yt_blocked`. The code wins.
- **`devices.last_seen_at` and `last_known_ip` are never written.** Use `device_bindings` (`MAX(last_seen_at)` by MAC) for "last seen" and the current IP.
- **History references are soft.** `access_log.user_id` / `device_id` survive deletes, and the Report's group filter joins through the device's current `group_id`. A restore from another install reuses that install's ids, so old rows can point at different people afterwards.
- **A new table or settings key must be classified for backup.** Guards: `tests/test_backup.py::test_every_table_is_backed_up_or_deliberately_excluded`, `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`.
- **`init_db_once()` caches per process.** It re-runs only when the file's `schema_version` changes; a test or tool that edits the schema behind its back gets set up again, an in-memory database every time. Guard: `tests/test_db_init_once.py::test_runs_again_when_the_schema_changed`.
