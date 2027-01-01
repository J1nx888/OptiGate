# Database schema

The single SQLite database every OptiGate component shares: where it lives, how connections and migrations work, every table and column, every `settings` key, the enumerations, the canonical access-log reason codes, and what backup/restore carries. Read it before adding a table, a column, a setting or a reason code, or before writing SQL against a table you haven't touched.

**Source:** `common/db.py` (the `SCHEMA` string, `get_conn()`, `init_db()`, `init_db_once()`, `_migrate()`, settings helpers), `common/backup.py`, `defaults/seed_defaults.py`, `phase3/nftables-manager/internal/dbsource/` (the Go reader/writer), `common/logging_util.py` and every `log_access()` caller, `dashboard/services/report.py` (reason labels and Approve rules)

**Related:** [Common library](../backend/common-library.md) · [Seed data](../backend/seed-data.md) · [Design decisions](../architecture/design-decisions.md) · [Dashboard services](../dashboard/services.md) · [YouTube](../features/youtube.md) · [Interception daemons](../server/interception.md)

## At a glance

- **One file:** `/config/optigate.db` (env `OG_DB_PATH`, read once into `db.DB_PATH`) on the `optigate_config` Docker volume, mounted by `proxy`, `dashboard`, `controller` and `nftables-manager`. WAL mode, so `optigate.db-wal` and `optigate.db-shm` sit beside it.
- **76 tables and 32 named indexes, all in `common/db.py`** (`SCHEMA`, plus one index `_migrate_locked()` creates). No ORM. `init_db()` runs `SCHEMA` (all `CREATE ... IF NOT EXISTS`) and then the numbered migrations the file hasn't had (`db.MIGRATIONS`, number in `PRAGMA user_version`). An up-to-date file is only read at start: no write lock.
- **Every Python connection comes from `db.get_conn()`:** autocommit (`isolation_level=None`), `journal_mode=WAL`, `busy_timeout=5000`, `foreign_keys=ON`, `synchronous=NORMAL` (`FULL` with `durable=True`, used for an admin's edits), `journal_size_limit` 64 MB, `sqlite3.Row` rows. Multi-statement writes use `db.transaction(conn)` (`BEGIN IMMEDIATE`).
- **The Go `nftables-manager` is the only non-Python client:** it reads `interception_runtime.desired_policy_json` and three `settings` keys, and writes its own `nft_*` health columns, `dns_unpinned` and `settings.dns_pinning_status`.
- **Policy snapshot:** the Squid helpers, the controller's DNS rules and the Watch page read the policy tables once per edit (`common/policy_snapshot.py`). Triggers bump [`config_generation`](#config_generation) on every write to those tables, so a dashboard edit still takes effect on the next connection.
- **Conventions:** timestamps are TEXT `YYYY-MM-DDTHH:MM:SSZ` UTC from `db.now_iso()`, compared as strings; booleans are INTEGER 0/1; domain `pattern` columns hold anchored regex bodies, not hostnames; ids are `INTEGER PRIMARY KEY` rowids (`AUTOINCREMENT` for `users` and `devices`) except the YouTube tables, which key on YouTube's own ids.
- **Foreign keys are enforced** (`foreign_keys=ON` on every Python connection). Deleting a root row cascades through every grant table, which is why rebuilding a parent table is never safe.
- **Backups** (`common/backup.py`, format version 19) carry configuration tables only, chosen by explicit lists. `tests/test_backup.py` fails on any table or settings key that isn't classified. Credentials are never in the readable `config.json`.
- **`access_log.reason` is free text with no CHECK.** The canonical list is [Access-log reason values](#access-log-reason-values) below.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add a table | `SCHEMA` in `common/db.py` (a new `CREATE TABLE IF NOT EXISTS` reaches existing databases on its own) | `common/backup.py` (a table tuple, or `EXCLUDED_TABLES` with a reason); a `tests/test_db_<topic>.py`; this doc |
| Add a column to an existing table | The table's `CREATE TABLE` in `SCHEMA` **and** a new `Migration` appended to `db.MIGRATIONS` with the `ALTER TABLE ... ADD COLUMN` | `tests/test_db_<topic>_migration.py` (fresh DB, a DB at the number before gains it and keeps rows); this doc. Backup picks it up automatically |
| Drop or rename a column | `ALTER TABLE ... DROP COLUMN` / `RENAME COLUMN` in a new `Migration` | Same tests; check `common/backup.py` restore of older backups that still carry it |
| Widen a CHECK constraint | A new `Migration(..., rebuilds_parent=True)` whose body is `schema_migrations.TableRebuild(table, new CREATE).apply` (see [Table rebuilds](#table-rebuilds)); back up first, and be there when a household's box is upgraded | A test like `tests/test_db_numbered_migration.py::test_rebuilding_domains_to_widen_its_kind_keeps_every_grant_path_index_and_trigger` |
| Repair existing rows on upgrade | A new `Migration` (runs once per database) | Call the repair from `backup.restore_config()` too if restored data can carry the old shape |
| Add a settings key | Name it in a `*_SETTING` / `*_KEY` constant or a literal `get_setting(conn, "key")` call | `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS` in `common/backup.py` (`tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`); [the settings table](#the-settings-table) |
| Change a setting's default | Every reader's `get_setting(..., default)` and any seeding in `dashboard.bootstrap_admin()` or `proxy/entrypoint.sh` | [The settings table](#the-settings-table) |
| Add an access-log reason | The emitting `logging_util.log_access(...)` call | `ACCESS_LOG_REASON_LABELS` (and `UNAPPROVABLE_REASONS` if no grant fixes it) in `dashboard/services/report.py`; `spa/src/i18n/locales/en/report.json` `reasons` / `unapprovable` (`tests/test_i18n_server_codes.py`); [the reason table](#access-log-reason-values) |
| Change log retention | `dashboard/dns_report_sync.py` (`ALLOWED_RETENTION_DAYS`, `NATIVE_BLOCK_RETENTION_DAYS`, `ACCESS_LOG_RETENTION_DAYS`, `_NETWORK_EVENT_RETENTION_DAYS`), `controller/yt_sync.py` (`HISTORY_DAYS`), `controller/arp_stall_detector.py` (`retention_days`), `common/system_events.py` (`_MAX_STORED_EVENTS`) | This doc's table notes |
| Change what a backup carries | `common/backup.py` (`FORMAT_VERSION`, `_READABLE_VERSIONS`, `_tables_for()`, the table tuples, `restore_config()`) | `tests/test_backup.py`, `tests/test_backup_youtube.py`; [Backup and restore](#backup-and-restore) |
| Add or change seed rows | `defaults/seed_defaults.py` (list items go through `_seed_new_items()`) | `tests/test_seed_idempotent.py`; [Seed data](../backend/seed-data.md) |
| Let `nftables-manager` read something | `phase3/nftables-manager/internal/dbsource/` (read-only DSN) | Its Go tests, which create their own minimal tables rather than using `SCHEMA` |
| Change connection behavior | `db.get_conn()` | The Go DSNs in `dbsource` (`_busy_timeout=5000`) |

## Storage and connections

The file path defaults to `/config/optigate.db`. `docker-compose.yml` sets `OG_DB_PATH` for the dashboard and passes `--db-path=/config/optigate.db` / `-db-path=/config/optigate.db` to the controller and `nftables-manager`; `proxy/entrypoint.sh` exports `OG_DB_PATH` itself. The controller overwrites `db.DB_PATH` from `--db-path` in `controller_startup.ControllerStartup._open_database()`. `proxy/entrypoint.sh` runs `chown -R proxy:proxy /config` before anything opens the file, because the proxy helpers and the dashboard both run as user `proxy` and a root-owned file or WAL sidecar gives "attempt to write a readonly database". The dev server (`dashboard/dev_server.py`) and tests point `OG_DB_PATH` / `db.DB_PATH` at throwaway files.

### Connection settings

| Setting | Value | Where | Why |
|---|---|---|---|
| `timeout` (connect) | 5.0 s | `db.get_conn()` | Python's own busy wait |
| `isolation_level` | `None` (autocommit) | `db.get_conn()` | Every statement commits unless inside an explicit `BEGIN`; multi-statement saves use `db.transaction()` |
| `PRAGMA journal_mode` | `WAL` | `db.get_conn()` | Readers never block the writer; the mode is persistent in the file, so the Go side inherits it |
| `PRAGMA busy_timeout` | 5000 ms | `db.get_conn()`; Go DSN `_busy_timeout=5000` | Wait for another process's write lock instead of failing |
| `PRAGMA foreign_keys` | `ON` | `db.get_conn()` only | Enforces every `REFERENCES ... ON DELETE` clause; the Go side touches no FK tables and doesn't set it |
| `PRAGMA synchronous` | `NORMAL`; `FULL` for `db.get_conn(durable=True)` | `db.get_conn()` | `NORMAL`: no commit waits on an fsync while holding the write lock; a power cut can lose the last commits, never corrupt the file. `FULL` for an admin's edits: `get_db()` and `webapi.context.conn()` |
| `PRAGMA journal_size_limit` | 64 MB (`JOURNAL_SIZE_LIMIT_BYTES`) | `db.get_conn()` | The `-wal` file is cut back after a checkpoint instead of staying at its high-water mark after a list sync |
| Planner statistics | one `ANALYZE` (`analysis_limit=400`) when `sqlite_stat1` is missing; `PRAGMA optimize` hourly | `_gather_planner_statistics_once()`; `db.optimize()` from `dns_report_sync`'s retention pass | The planner stops guessing between indexes |
| `row_factory` | `sqlite3.Row` | `db.get_conn()` | Column access by name (`row["pattern"]`) everywhere |

### Who opens connections

| Process | How it connects | Schema setup | Writes |
|---|---|---|---|
| `proxy` entrypoint | `defaults/seed_defaults.py` `main()`, then an inline Python block in `proxy/entrypoint.sh` | `init_db()` + `seed()`, then `init_db()` again and `set_setting_if_absent` for `local_network` and `block_page_mode` | Seed rows, two settings |
| Squid helpers (`proxy/sni_helper.py`, `proxy/authz_helper.py`) | One `db.get_conn()` per helper process, in `common/squid_helper.run()` | None (the entrypoint already did it; a helper holding the migration lock stalls answers) | `access_log`, `series_cache`, `settings.cr_resolver_last_error`, `yt_videos` / `yt_api_calls` (play-time video lookups), `devices` / `device_bindings` (orphan self-heal in `resolve_device()`) |
| `dashboard` (Flask, `dashboard/dashboard.py`) | One `webapi.context.RequestConnection` per request and surface: `g.api_conn` (the admin API), `g.kids_conn` (`kids_page.py`), `g.watch_conn` (`watch_page.py`), `g.managed_db` (`managed_api.py`); `get_db()` for `/blocked` | `db.init_db()` once at import, then `bootstrap_admin()` | Everything an admin configures; Watch-page state |
| Dashboard side threads | Each opens its own: the loops on `periodic.PeriodicTask.in_background()` (`category_catalog_sync`, `diagnostic_poller_status`, `nic_live_recorder`, `host_tuning_status`, `device_performance`, `ipv6_watch`, `schedule_coverage`, `alert_sender`, `safety_sweep`, `safety_transcriber`), `dns_report_sync.DnsReportLoop` (with `init_db_once()`), `block_page_server` and `captive_portal_server` (a fresh connection per request), `dashboard_tls` | As noted | `access_log`, `traffic_counts`, `network_events` (pruning), `category_catalog`, `system_events`, `devices`, the safety tables |
| `controller` | `controller_startup.ControllerStartup._open_database()` opens the main connection and runs `init_db()`; every periodic task opens its own connection on its own thread (`PeriodicTask.with_connection()`, which closes it when the loop stops) and calls `init_db_once()` | As noted | Discovery, policy, health, categories, YouTube catalogue |
| `nftables-manager` (Go, `modernc.org/sqlite`) | One `dbsource.Store` per poll cycle (`<path>?_busy_timeout=5000`, one connection) for `ReadPolicy`, `ReadSNATSettings`, `ReadPinningMode`, `WriteHealth`, `WritePinningReport`; the next cycle opens a new one, so a database file put back by hand is read within one poll | Never (relies on Python having created the tables) | `interception_runtime.nft_*`, `dns_unpinned`, `settings.dns_pinning_status` |
| `tunnel-manager` (Go, `away` profile) | `store.Store` opens through `gocommon/sqlitedb` each cycle: read-only for `Read()` (the switches, range, endpoint, peers and admin phones), read-write for `WriteHeartbeats()` | Never | `tunnel_peers` and `admin_peers` heartbeats and endpoints |

`arp-worker`, `sni-router`, `technitium`, `dashboard-tls`, `kids-tls` and `safety-worker` never open the database; none of them mounts `optigate_config`.

### Concurrency rules

- **Check-then-write sequences take the write lock first.** `BEGIN IMMEDIATE` (via `db.transaction()` or by hand) is used by `_migrate()`, `identity.record_binding()`, `device_identity.resolve_device()`'s self-heal, `backup.restore_config()`, `category_fetch.fetch_and_sync_category()`, `category_catalog_sync.sync_category_catalog()`, `screen_limits.TimeRequests.ask()` (looks for a waiting request before it adds one), `screen_limits.TimeRequests.answer()` (claims the waiting request and adds its time together) and `managed_app.AppReleases.upload()` (checks the current release, writes the row and swaps the file in), so two processes can't both read "absent" and both insert.
- **Connections are thread-affine** (`check_same_thread=True`). Every background loop opens its own connection lazily on its own thread; never pass one between threads.
- **Logging never changes or delays a verdict.** A Squid helper answers first, then queues its rows; each helper process's `AccessLogWriter` commits them in batches on its own connection and thread. The dashboard's `logging_util.log_access()` drops its row with a warning on `sqlite3.OperationalError`.
- **`system_events` writers swallow their own failures.** The callbacks from `system_events.failure_recovery_callbacks()` log a failed write through stdlib `logging` instead of killing the loop thread.
- **`executescript()` commits first.** Python's `executescript()` issues a `COMMIT` for any open transaction before it runs, so never call `init_db()` (or any `executescript`) inside `db.transaction()`.

## Schema lifecycle

### init_db and init_db_once

`init_db(conn=None)` runs `conn.executescript(SCHEMA)` and each integration folder's `schema.sql`, then `_apply_migrations(conn)`, and records the file's `PRAGMA schema_version` in the module-level `_INITIALISED` dict. It is idempotent and safe on every start; on an up-to-date file it writes nothing (`tests/test_db_numbered_migration.py::test_an_up_to_date_database_starts_without_taking_the_write_lock`).

`init_db_once(conn)` skips the work when this process already ran `init_db()` on the same file and `PRAGMA schema_version` hasn't changed since. A file another process changed, a recreated file, or an in-memory database (no path) is set up again. The controller's periodic tasks use it because a dozen simultaneous `init_db()` calls at every controller start each took the write lock and the last waited past `busy_timeout` ("database is locked" on every start). Guard: `tests/test_db_init_once.py::test_skips_a_database_this_process_already_set_up`, `tests/test_db_init_once.py::test_runs_again_when_the_schema_changed`.

### How a migration is written

Numbered migrations (`common/schema_migrations.py`). `db.MIGRATIONS` is append-only; a released number never changes meaning. `_apply_migrations()` runs, in order:

1. **The core migrations** the file hasn't had (`MigrationRunner` with `CoreVersion`, which is `PRAGMA user_version`). Each runs in its own `BEGIN IMMEDIATE`, re-reads the number under the lock (another process may have applied it while this one waited), and sets the number in the same transaction. A failure rolls back that migration only; the ones before it stay committed.
2. **Each integration folder's** `migrate.py` `MIGRATIONS`, numbered in [`integration_schema_versions`](#integration_schema_versions) (`FolderVersion`), so a folder added to an up-to-date database still gets its own.
3. **The policy-generation triggers**: checked read-only, and rewritten under the lock only when one is missing or its text differs.

**Migration 1** is `_migrate_locked()`: every change from before the numbering. A database at number 0 can be of any age, so its checks stay idempotent and order-free; `db._migrate()` runs them in their own transaction regardless of the number, for the tests below. Its parts that used to run on every start (the data repairs) now run once per database, and after a restore where `restore_config()` calls them. Its checks are written this way:

- **New table:** nothing in `_migrate_locked()`; the `CREATE TABLE IF NOT EXISTS` in `SCHEMA` creates it on any existing database.
- **New column:** `cols = {row["name"] for row in conn.execute("PRAGMA table_info(t)")}` then `if cols and "x" not in cols: ALTER TABLE t ADD COLUMN x ...`. SQLite's `ADD COLUMN` needs a `DEFAULT` for `NOT NULL`, can't add a `PRIMARY KEY`/`UNIQUE` column, and a `REFERENCES` column must default to NULL (`adguard_allowlist.allowlist_group_id` is the example). An inline `CHECK` is deliberately left off migrated columns, so an upgraded database doesn't enforce the CHECK a fresh one has.
- **Dropped columns:** `ALTER TABLE ... DROP COLUMN` (SQLite 3.35+; every image ships 3.40), as the internal #29 `schedules` window move does.
- **Data repairs:** plain idempotent `UPDATE`/`DELETE`/`INSERT OR IGNORE` statements, or a one-time function guarded by a `settings` marker.

The `_migrate()` transaction exists because two processes racing a `PRAGMA table_info` + `ALTER TABLE` pair in autocommit both saw "column missing" and the loser crashed with `duplicate column name`. Guard: `tests/test_db_migration_concurrency.py::test_migrate_begin_immediate_blocks_a_concurrent_caller`, `tests/test_db_migration_concurrency.py::test_two_connections_racing_the_same_missing_column_never_crash`.

### Table rebuilds

SQLite can't alter a constraint in place, so changing a `CHECK` means a rebuild. With `foreign_keys=ON`, dropping or recreating a **parent** table cascade-deletes every child row: rebuilding `domains` (for example to widen `kind`) would delete every `user_domains`, `group_domains`, `device_domains` and `domain_paths` row; rebuilding `schedules` every `schedule_*` row.

**A parent table is rebuilt only in a `Migration(..., rebuilds_parent=True)`**: the runner switches foreign keys off before `BEGIN` (they can't be switched inside a transaction), runs `PRAGMA foreign_key_check` before committing (any reference that wasn't already broken before rolls the whole migration back with `MigrationError`; an older one must not keep OptiGate from starting), and switches them on again. The body is `schema_migrations.TableRebuild(table, create_sql).apply`, SQLite's documented procedure: create the new table under `<table>__rebuild`, copy the shared columns, drop the old table, rename the new one into place, recreate the old table's indexes and triggers. The new table is renamed, never the old one: since SQLite 3.26 a rename rewrites the children's `REFERENCES`, and renaming the old table away first would point them at the wrong name. `TableRebuild` refuses to run with foreign keys on for a table another table references (`_referenced()`). Guard: `tests/test_db_numbered_migration.py::test_rebuilding_domains_to_widen_its_kind_keeps_every_grant_path_index_and_trigger`, `::test_a_rebuild_that_leaves_a_broken_reference_is_rolled_back`, `::test_a_reference_broken_before_the_rebuild_does_not_stop_it`.

Inside migration 1, `db._widen_check(conn, table, marker)` rebuilds a table to `SCHEMA`'s definition with `TableRebuild` when its `CREATE TABLE` text in `sqlite_master` lacks `marker`, then makes `SCHEMA`'s indexes for it: `system_events` (`severity` allows `'info'`), `yt_requests` (`kind` allows `'live'`) and `yt_searches` (`source` allows `'link'`). It runs with foreign keys on, which is safe only because nothing references those tables. Guard: `tests/test_system_events.py::test_migrate_widens_an_existing_pre_info_table_without_losing_data`, `tests/test_youtube_live_requests.py::test_an_older_request_table_is_rebuilt_to_take_live_requests_and_keeps_its_rows`, `tests/test_db_yt_search_links_migration.py`, `tests/test_db_numbered_migration.py::test_a_table_nothing_references_is_rebuilt_with_foreign_keys_on`.

### What migration 1 (`_migrate_locked()`) does

| Change | Kind | Guard test |
|---|---|---|
| `access_log` gains `asked_from_kids`, `approval_answer`, `approval_answered_at` | Add column | `tests/test_kid_home.py::test_a_database_from_before_the_request_answers_gains_the_columns` |
| `access_log` gains `approval_requested_at`, `device_id`, `ip_address`, `block_source` | Add column | `tests/test_db_adguard_allowlist_migration.py::test_migrate_adds_block_source_to_a_pre_existing_database_without_losing_data` |
| `devices` gains `last_seen_at`, `quarantined_at`, `pending_dismissed_at` | Add column | `tests/test_db_devices_and_curated_grants_migrations.py::test_devices_migration_adds_last_seen_at_to_an_existing_database` |
| `interception_runtime` gains `desired_policy_json`, `nft_mode`, `nft_last_healthy_at`, `nft_fail_reason`, `sni_router_mode`, `sni_router_last_healthy_at`, `sni_router_fail_reason`, `last_reported_at`, `nft_last_reported_at`, `sni_router_last_reported_at` | Add column (no CHECK) | `tests/test_db_sni_router_health_columns_migration.py::test_migrate_adds_sni_router_columns_to_a_pre_existing_database_without_losing_data` |
| `schedules` gains `is_fallback`; its `days_of_week`/`start_time`/`end_time` move into `schedule_windows` and are dropped | Add column, data move, `DROP COLUMN` | `tests/test_db_schedule_windows_migration.py::test_migration_moves_each_window_and_keeps_child_rows` |
| `groups` gains `ignored`, `bypass_login` | Add column | `tests/test_db_schedule_windows_migration.py::test_migration_adds_groups_bypass_login` |
| `device_bindings` gains `hostname`, `last_confirmed_at` | Add column | `tests/test_db_device_bindings_hostname_migration.py::test_migrate_adds_hostname_to_a_pre_existing_database_without_losing_data`, `tests/test_mac_spoof_guard.py::test_migration_adds_last_confirmed_at_to_an_older_database` |
| `users` gains `safesearch` | Add column | `tests/test_db_users_safesearch_migration.py::test_migrate_adds_users_safesearch_to_an_older_database_with_its_check` |
| `filter_lists` gains `skipped_by`, `excluded_count` | Add column | `tests/test_db_filter_lists_skip_columns_migration.py::test_migrate_adds_both_columns_to_an_older_database_and_keeps_its_rows` |
| `categories` gains `service_id`, `service_enabled` and the unique index `idx_categories_service` | Add column, index | `tests/test_db_category_service_migration.py::test_migrate_adds_both_columns_and_the_index_to_an_older_database_and_keeps_its_rows` |
| `categories` gains `domains_version`, every existing row stamped with a random non-negative value | Add column | `tests/test_category_domains_version.py::test_an_existing_database_gets_the_column_and_every_category_a_version_once` |
| `categories` gains `last_subscription_hash` | Add column | `tests/test_db_category_subscription_hash_migration.py::test_migrate_adds_last_subscription_hash_to_a_pre_existing_database_without_losing_data` |
| `domains` gains `protected` (seed backfills 1 on its own rows) | Add column | `tests/test_db_domains_protected_migration.py::test_migrate_adds_protected_to_a_pre_existing_database_without_losing_data` |
| `users` gains `paused_at`, `youtube_stage`, `yt_include_shorts`, `yt_search_enabled`, `yt_search_daily_limit`, `yt_search_bonus`, `yt_search_bonus_day` | Add column | `tests/test_db_youtube_schema.py::test_migrate_adds_the_youtube_columns_to_an_older_database_without_losing_rows` |
| `yt_channels` gains `include_shorts`, `include_videos`, `banner_url`, `include_live`; `yt_videos` gains `description`, `live_state`, `live_starts_at`; `yt_requests` gains `kid_dismissed`, `declined_by_block` | Add column | `tests/test_db_youtube_schema.py::test_migrate_is_idempotent_for_the_youtube_columns` |
| `yt_requests.kind` CHECK widened to include `'live'`, with `live_state`, `live_starts_at`, `expired` | Table rebuild | `tests/test_youtube_live_requests.py::test_an_older_request_table_is_rebuilt_to_take_live_requests_and_keeps_its_rows` |
| `yt_live_access` filled from `yt_channels.include_live` (on for whoever has the channel; marker `yt_live_access_migrated`) | One-time copy | `tests/test_youtube_live_requests.py::test_a_channel_with_live_on_before_the_change_keeps_it_for_exactly_who_has_it` |
| `system_events.severity` CHECK widened to include `'info'` | Table rebuild | `tests/test_system_events.py::test_migrate_widens_an_existing_pre_info_table_without_losing_data` |
| Crunchyroll `domain_paths`: delete the two blanket rules `^/playback/v[0-9]+/` and `^/content/v[0-9]+/`, insert the two narrow replacements | Data repair, every start | `tests/test_db_crunchyroll_paths_migration.py::test_migrate_removes_the_stale_blanket_rules_and_seeds_the_narrow_replacements` |
| `category_catalog` filled from `common/data/v2fly_category_catalog.tsv` when empty | One-time bootstrap | — |
| `devices.is_authenticated = 1` for any device already assigned to a user or group | Data repair, every start | `tests/test_db_device_authentication_backfill.py::test_migrate_authenticates_a_device_assigned_to_a_user_before_the_fix` |
| Every `category_overrides` row becomes a global `adguard_allowlist` row (pattern `re.escape()`d), then the table is emptied | Data repair, every start | `tests/test_db_adguard_allowlist_migration.py::test_migrate_ports_a_pre_existing_category_override_into_adguard_allowlist` |
| `devices.last_known_ip`, `devices.youtube_stage`, `schedules.is_mode`, `interception_runtime.desired_generation` dropped (`db.RETIRED_COLUMNS`); `restore_config()` leaves them out of an older backup | `DROP COLUMN` | `tests/test_db_retired_columns.py::test_an_existing_database_drops_them_and_keeps_its_rows`, `tests/test_db_retired_columns.py::test_a_backup_taken_before_the_columns_were_dropped_restores` |
| `adguard_allowlist` gains `allowlist_group_id`; index `idx_adguard_allowlist_group` | Add column + index | `tests/test_db_adguard_allowlist_migration.py::test_fresh_database_already_has_the_new_tables_and_column` |
| `_migrate_allowlist_notes_to_groups()`: each shared note with one common scope becomes an `allowlist_groups` row | One-time, marker `allowlist_groups_migrated` | `tests/test_allowlist_groups.py::test_notes_become_groups_with_nobodys_access_changing`, `tests/test_allowlist_groups.py::test_the_migration_runs_once` |
| `_migrate_curated_allowlist_grants()`: an Always Allow entry matching a `domains` row has its grants copied onto the domain | One-time, marker `migration_gh45_curated_allowlist_grants` | `tests/test_db_devices_and_curated_grants_migrations.py::test_migration_copies_always_allow_grants_on_a_curated_site_once` |
| `_delete_retired_dns_settings()`: deletes the settings rows the move from AdGuard left (`_RETIRED_DNS_SETTINGS`: AdGuard's address and login, the rewrite pair, Activity back-fill position, the import's report, the switch's `dns_server`, `dns_server_applied` and `dns_server_changed`) | One-time, marker `migration_retired_dns_settings` | `tests/test_db_retired_dns_settings_migration.py::test_the_retired_rows_are_deleted_and_nothing_else`, `::test_the_deletion_runs_once` |
| `escape_legacy_dot_patterns()`: bare dots in `domains`, `adguard_allowlist` and manual `category_domains` patterns become `\.` (a rewritten `category_domains` row renews its category's `domains_version`) | Data repair, every start and after restore | `tests/test_wildcard_patterns.py::test_the_startup_migration_escapes_legacy_patterns` |
| `anchor_bare_root_path_rules()`: a `domain_paths` pattern `^/` becomes `^/$` (or is deleted if `^/$` exists) | Data repair, every start and after restore | `tests/test_wildcard_patterns.py::test_the_startup_migration_anchors_a_stale_homepage_path_rule` |

### The migrations after 1

| Number | Change | Kind | Guard test |
|---|---|---|---|
| 2 | `managed_devices` gains `safety_scan`, `safety_changed_ms`. Each column is checked on its own, so a file that took migration 1 before the columns were part of it gains them too | Add column | `tests/test_db_safety_scan_migration.py::test_a_database_at_migration_one_without_them_gains_them_and_keeps_its_phones` |
| 3 | `managed_devices` gains `safety_alerted_at`, `safety_acknowledged_at` | Add column | `tests/test_safety_alerts.py::test_a_database_at_migration_two_gains_the_columns` |
| 4 | `managed_safety_alerts` gains `phone_alert_id` (unique per phone), `false_alarm`, `opened_at` and `pushed`; `managed_devices` gains `safety_deletions_pushed_at` | Add column | `tests/test_safety_findings.py` |
| 5 | `managed_safety_alerts` gains `quiet` | Add column | `tests/test_safety_categories.py::test_a_database_before_it_gains_the_column_and_the_table` |
| 6 | `managed_safety_media` gains `transcript`, `transcript_tries`; `managed_safety_alerts` gains `heard` | Add column | `tests/test_safety_transcripts.py` |
| 7 | `managed_devices` gains `safety_push_searches` | Add column | `tests/test_safety_searches.py::test_a_database_before_it_gains_the_column` |
| 8 | `access_log` gains `idx_access_log_answered` and `idx_access_log_series` | Add index | `tests/test_db_access_log_lookups.py::test_an_existing_database_gains_them_and_keeps_its_rows` |
| 9 | `schedules` gains `app_mode`, `pause` for every schedule already there | Add column | `tests/test_db_schedule_app_mode.py::test_an_existing_database_gains_it_as_pause_and_keeps_its_schedules` |
| 10 | `managed_devices` gains `checkins_alerted_at` | Add column | `tests/test_tunnel_status.py::test_a_database_before_it_gains_the_checkins_alert_column` |
| 11 | `interception_runtime` gains `still_intercepting` | Add column | `tests/test_controller_fail_open_meaning.py::test_a_failure_an_older_controller_stored_claims_neither` |
| 12 | `devices` gains `needs_owner` | Add column | `tests/test_api_device_needs_owner.py::test_a_database_before_it_gains_the_column_and_flags_nothing` |
| 13 | `users` and `devices` never use an id twice (`AUTOINCREMENT`), and start past every id a `user_id` / `device_id` column still names (`db.IdsNeverReused`) | Rebuild, `rebuilds_parent` | `tests/test_db_ids_not_reused.py` |

### integration_schema_versions

One row per integration folder that has had a migration: `folder` (TEXT, primary key) and `version` (INTEGER), written by `schema_migrations.FolderVersion` in the same transaction as the migration. The core schema's number is `PRAGMA user_version` instead. Excluded from backups: it describes this database file, not the household's configuration, and a restore writes neither number.

### config_generation

A singleton row (`CHECK (singleton_id = 1)`) that `_ensure_generation_triggers()` creates at the end of `_migrate_locked()`, with every trigger that bumps it. `common/policy_snapshot.py`'s `PolicyCache` reads it before each use of its snapshot and rebuilds the snapshot only when it changed.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `singleton_id` | INTEGER | no | | Always 1 |
| `token` | TEXT | no | | Random hex, set once: two database files never share a cached snapshot |
| `generation` | INTEGER | no | | Bumped by triggers |

- **Triggers:** `<table>_generation_insert`, `_update` and `_delete` (`AFTER`, one bump per row) on every table in `db.GENERATION_TABLES`; on `settings` only for the keys in `db.GENERATION_SETTINGS` (`local_network`, `block_page_mode`). Never on a bulk table (`category_domains`, the logs, `device_bindings`, `yt_videos`). They are created after every other migration, so a rebuilt table gets its triggers back, and a trigger whose stored text differs from today's is replaced.
- **Adding a table or setting a decision reads:** add it to `GENERATION_TABLES` or `GENERATION_SETTINGS` and load it in `PolicySnapshot.load()`. `PolicySnapshot.setting()` refuses any other key.
- **Backups:** excluded; a restore's own writes bump it.
- Guard: `tests/test_policy_snapshot.py::test_every_table_the_snapshot_reads_bumps_the_generation_on_every_kind_of_write`, `::test_a_trigger_whose_text_changed_is_replaced_on_the_next_start`.

### How settings defaults get in

`init_db()` inserts no settings. Defaults come from three places:

1. **`dashboard.bootstrap_admin()`** at dashboard start: `admin_username` and `admin_password_hash` when missing (from `DASHBOARD_USER` / `DASHBOARD_PASSWORD`, or a generated password printed once to the container log), then `set_setting_if_absent` for `local_network`, `secret_key`, `household_time_zone` (only if `HOUSEHOLD_TIME_ZONE` is set), `safesearch_enabled`, `arp_stall_detector_enabled`, `snat_enabled`.
2. **`proxy/entrypoint.sh`**: `set_setting_if_absent` for `local_network` and `block_page_mode`.
3. **Reader defaults:** most keys are never seeded; each reader passes its default to `db.get_setting(conn, key, default)`. That default is the real default, so changing it means changing every reader. [The settings table](#the-settings-table) lists them.

`db.set_setting()` upserts, and skips the write when the stored value is already the same; `db.set_setting_if_absent()` inserts only when the key is missing; `db.get_setting()` returns the stored string or the default. Values are always TEXT.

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

- `access_log.user_id` / `device_id`, and `user_id` / `device_id` in `yt_watch_events`, `yt_searches` and `yt_api_calls`: history must survive the user or device being deleted. `users.id` and `devices.id` are `AUTOINCREMENT`, so a new child or device never takes over a deleted one's history.
- `access_log.domain` / `series_id` hold the observed hostname and show or video id, not keys: most rows describe things that are not configured.
- `device_bindings.mac_address` matches `devices.mac_address` by value; `db.relink_orphaned_bindings()` uses it to re-attach orphaned bindings.
- `yt_videos.channel_id` is not a key into `yt_channels`: cached videos of unapproved channels are normal. `yt_watch_progress.video_id`, `yt_favorites.video_id`, `yt_user_removed.target_id`, `yt_blocked`, `yt_unwatched` and `yt_requests.target_id` name YouTube ids, not rows.
- `series_cache.series_id` is compared as a string with `user_shows.series_id`.
- `admin_sessions.admin_peer_id` references `admin_peers` (CASCADE): removing an admin phone ends its sessions.
- Standalone: `settings`, `admin_peers`, `interception_runtime`, `system_events`, `dns_unpinned`, `nic_live_samples`, `category_catalog`, `yt_search_cache`, `yt_search_items`, `yt_assets`.

## Table index

| Group | Table | Holds | Backup |
|---|---|---|---|
| People and devices | [`users`](#users) | One row per person (kid) | yes |
| | [`groups`](#groups) | Named sets of shared devices | yes |
| | [`devices`](#devices) | One row per MAC address | yes |
| | [`push_subscriptions`](#push_subscriptions) | Browsers that turned on alerts | yes (format 11) |
| Schema | [`integration_schema_versions`](#integration_schema_versions) | Each integration folder's migration number | no |
| Domains and access | [`config_generation`](#config_generation) | Singleton: counts edits to the tables the policy snapshot reads | no |
| | [`domains`](#domains) | Sites OptiGate knows, with mode/kind/global | yes |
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
| | [`schedule_overrides`](#schedule_overrides) | "Use another schedule" forced schedules | yes |
| | [`holidays`](#holidays) | Holidays and breaks: dates judged as a Saturday or Sunday | yes (format 9) |
| | [`holiday_dates`](#holiday_dates) | A holiday's date ranges | yes (format 9) |
| | [`holiday_users`, `holiday_groups`, `holiday_devices`](#holiday-assignments) | Who a holiday is for | yes (format 9) |
| Filtering | [`filter_lists`](#filter_lists) | Household ad and tracker lists | yes (format 12) |
| | [`dns_local_names`](#dns_local_names) | The admin's local DNS names | yes (format 12) |
| Report and logging | [`access_log`](#access_log) | Every allow/deny decision (Activity) | no |
| | [`traffic_counts`](#traffic_counts) | DNS lookups counted per hour, device and kind (Report traffic figures) | no |
| | [`network_events`](#network_events) | MAC/IP identity changes | no |
| Interception and discovery | [`device_bindings`](#device_bindings) | Observed MAC to IPv4 pairings | no |
| | [`binding_move_checks`](#binding_move_checks) | Held moves of Ignore/Bypass MACs | no |
| | [`spoof_quarantine`](#spoof_quarantine) | IPs caught using a copied MAC | no |
| | [`tunnel_peers`](#tunnel_peers) | Devices protected away from home: one VPN peer each | configuration columns (format 13) |
| | [`tunnel_status_history`](#tunnel_status_history) | Each protected device's status changes, kept 14 days | no |
| | [`managed_devices`](#managed_devices) | Phones the OptiGate app manages as device owner | all but the last heartbeat (format 15) |
| | [`enrolment_tokens`](#enrolment_tokens) | One-time codes that put the OptiGate app on a phone | no |
| | [`app_approvals`](#app_approvals) | Each person's apps approved or turned down for their managed phones | yes (format 16) |
| | [`managed_device_apps`](#managed_device_apps) | The apps each managed phone last reported | no |
| | [`managed_bypasses`](#managed_bypasses) | Emergency bypasses managed phones reported, kept a year | no |
| | [`managed_single_apps`](#managed_single_apps) | Single-app mode managed phones reported, kept a year | no |
| | [`managed_locations`](#managed_locations) | Where managed phones were while location sharing is on, kept 14 days | no |
| | [`managed_safety_alerts`](#managed_safety_alerts) | What safety scanning found on managed phones, text only | no |
| | [`managed_safety_categories`](#managed_safety_categories) | Which of a managed phone's safety alerts push, are only listed, or are off | no |
| | [`schedule_apps`](#schedule_apps) | The apps a non-lockout schedule pauses on managed phones | yes (format 17) |
| | [`bedtime_apps`](#bedtime_apps) | Each person's apps that keep working at bedtime on their managed phones | yes (format 17) |
| | [`daily_limits`](#daily_limits) | Each person's minutes a day on their managed phones, by day of the week | yes (format 18) |
| | [`app_limits`](#app_limits) | Each person's minutes a day in one app on their managed phones | yes (format 18) |
| | [`managed_device_usage`](#managed_device_usage) | The minutes each managed phone counted in each app today and yesterday | no |
| | [`time_requests`](#time_requests) | Children's requests for more time | no |
| | [`extra_time`](#extra_time) | Time a parent added for one day | no |
| | [`managed_app`](#managed_app) | The OptiGate app release managed phones install | no |
| | [`interception_runtime`](#interception_runtime) | Singleton: desired policy and component health | no |
| | [`dns_unpinned`](#dns_unpinned) | DNS-pinning report snapshot | no |
| Health and events | [`system_events`](#system_events) | The Events page | no |
| | [`arp_stall_incidents`](#arp_stall_incidents) | ARP send-counter stalls | no |
| Crunchyroll | [`user_shows`](#user_shows) | Approved shows per person | yes |
| Integrations | [`integration_people`](#integration_people) | Who each integration is switched on for | yes (format 8) |
| | [`integration_stash`](#integration_stash) | A switched-off integration's domain rows | yes (format 8), as readable JSON |
| | [`integration_news`](#integration_news) | The kids' "New for you" list | no |
| | [`integration_removed`](#integration_removed) | What a child took off their own approved list | no |
| | [`integration_unwatched`](#integration_unwatched) | Approvals nobody has on their list | no |
| | [`series_cache`](#series_cache) | CMS object id to series id cache | no |
| YouTube | [`yt_channels`](#yt_channels) | Approved channels | yes (v4+) |
| | [`yt_videos`](#yt_videos) | Catalogue and lookup cache; direct approvals | approved rows only (v4+) |
| | [`yt_channel_*`, `yt_video_*`](#youtube-approval-scope) | Who a channel or video is approved for | yes (v4+) |
| | [`yt_channel_backfill`](#yt_channel_backfill) | How far the sync has loaded each channel's older videos | no |
| | [`yt_channel_live`](#yt_channel_live) | How far the sync has loaded each channel's live streams | no |
| | [`yt_live_access`](#yt_live_access) and its scope tables | Who each channel's live streams are on for | yes (format 10) |
| | [`yt_live_checks`](#yt_live_checks) | Kids' looks for live streams, for a daily cap | no |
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
| | [`admin_peers`](#admin_peers) | The admin's phones for managing from away from home | no |
| Caches | [`category_catalog`](#category_catalog) | "Add category from catalog" picker entries | no |
| | [`service_catalog`](#service_catalog) | The downloaded blocked-services list | no |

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
| `paused_at` | TEXT | yes | NULL | Set by Pause, cleared by Resume. Every device of a paused user is quarantined by `controller/policy_state.py`, including one that logs in later, and the captive portal refuses their login |
| `youtube_stage` | TEXT | yes | NULL | `curated` = YouTube integration switched on for this person; anything else (including leftover `off`/`kids`/`app`) is treated as NULL by `yt_policy.normalize_stage()`. No CHECK |
| `yt_include_shorts` | INTEGER | no | 0 | Watch page may show Shorts (only from channels whose `include_shorts` is on) |
| `yt_search_enabled` | INTEGER | no | 0 | "Search YouTube" on the Watch page |
| `yt_search_daily_limit` | INTEGER | no | 10 | Live searches per quota day |
| `yt_search_bonus` | INTEGER | no | 0 | Extra live searches a parent granted for one day |
| `yt_search_bonus_day` | TEXT | yes | NULL | The Pacific-time quota day the bonus applies to; ignored on any other day |
| `safesearch` | TEXT | yes | NULL | `'on'` / `'off'` override the household SafeSearch switch on this person's devices; NULL inherits it. CHECK (safesearch IN ('on', 'off')) |
| `kids_alerts` | INTEGER | no | 0 | Alerts on this person's devices when a parent approves something; the household switch is the `kids_alerts` setting |
| `app_approvals` | INTEGER | no | 1 | New apps on this person's managed phones wait for a parent ([`app_approvals`](#app_approvals)); 0 lifts it. Written by `dashboard/services/app_approvals.py` (`ApprovalList.turn`) |

- **Writers:** `dashboard/services/users.py` (`add_user`, `reset_password`, `delete_user`, `set_safesearch`), `dashboard/services/pausing.py` (`set_user_pause`), `dashboard/services/devices.py` (`resume_all`), `dashboard/services/youtube.py` (`update_person`, `add_search_bonus`), `dashboard/services/kids_alerts.py` (`AlertSwitches`, for `kids_alerts`).
- **Readers:** `common/device_identity.py` (`resolve_user_for_device`), `controller/dns_policy.py` (`PolicyCompiler._safesearch`), `dashboard/captive_portal_server.py` (login), `controller/policy_state.py` (`compute_desired_policy`, for `paused_at`), `controller/dns_rules.py` (`EligibleDevices`, for `youtube_stage`), `common/yt_policy.py` (`effective_stage`, `user_options`, `sync_embed_domain`), the dashboard services.
- Deleting a user cascades to every `user_*` grant, `category_users`, `schedule_users`, `schedule_overrides`, the YouTube per-user rows, and sets `devices.user_id` to NULL.

### groups

A named set of shared devices ("TVs", "IoT") with its own grants. Parallel to `users`, not a kind of user.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `name` | TEXT | no | | UNIQUE |
| `ignored` | INTEGER | no | 0 | Group-level Ignore: a member's effective ignore is `devices.ignored OR groups.ignored` |
| `bypass_login` | INTEGER | no | 0 | For the whole group, "Go online without signing in": effective `bypass_login` is the device's OR the group's |
| `created_at` | TEXT | no | | |

- **Writers:** `dashboard/services/groups.py` (`add_group`, `delete_group`, `set_ignored`, `set_bypass_login`).
- **Readers:** every policy query that classifies devices must `LEFT JOIN groups` and OR in both flags: `controller/policy_state.py`, `controller/desired_state.py`, `controller/dns_rules.py` (`EligibleDevices`), `common/identity.py` (`_hold_move`), `controller/mdns_lookup.py` (`select_pending_targets`), the dashboard's pending-login queries.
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
| `last_seen_at` | TEXT | yes | NULL | Never written by anything; real "last seen" is `MAX(device_bindings.last_seen_at)` for the MAC |
| `bump_enabled` | INTEGER | no | 0 | Admin opt-in to SSL-Bump; only honored for an AUTHENTICATED device (`policy_class.bump_eligible()`) |
| `bypass_login` | INTEGER | no | 0 | Skips the captive-portal login but stays filtered |
| `is_authenticated` | INTEGER | no | 1 | Captive-portal flag. 1 for admin-created devices (the admin vouches); `identity.create_pending_device()` inserts 0 for an auto-discovered MAC (PREAUTH) |
| `quarantined_at` | TEXT | yes | NULL | Pause (QUARANTINE). Set and cleared by `services/pausing.set_quarantine()` |
| `pending_dismissed_at` | TEXT | yes | NULL | "Dismiss" on the Devices awaiting login card; display only, never reset (newer activity simply outranks it) |
| `needs_owner` | INTEGER | no | 0 | 1 once its child or group was deleted (`users.delete_user`, `groups.delete_group`) or it was taken out of its group (`groups.remove_device`), until a parent says whose it is, the whole house included, or a child signs in on it. Display only |
| `created_at` | TEXT | no | | |

- **Constraint:** `CHECK (user_id IS NULL OR group_id IS NULL)`.
- **Indexes:** `idx_devices_user (user_id)`, `idx_devices_group (group_id)`.
- **Writers:** `dashboard/services/devices.py` (`add_device`, `import_csv`, `update_device`, `batch_assign_devices_to_group`, `bulk_set_ignored`, `bypass_login`, `dismiss_pending`, `delete_device`, `bulk_delete`), `dashboard/services/groups.py` (`remove_device`), `dashboard/services/pausing.py` (`set_quarantine`), `dashboard/services/settings_cards.py` (`StaleDevicesCard.cleanup`), `common/identity.py` (`create_pending_device`), `dashboard/captive_portal_server.py` (login sets `is_authenticated`, `user_id`, `label`), `controller/main.py` (`_purge_offlan_discovery_junk` deletes Docker-bridge junk rows), `db._migrate_locked()` (authentication backfill).
- **Readers:** `common/device_identity.py` (`resolve_device`), the controller's policy computation through `common/policy_class.py`, `common/yt_policy.py`, `controller/arp_stall_detector.py`, `controller/move_verifier.py`, every dashboard device view.
- Deleting a device cascades its grants and sets `device_bindings.device_id` to NULL (the binding history survives). `db.relink_orphaned_bindings()` re-attaches bindings when a device with that MAC is added again.

### push_subscriptions

A browser on a device that turned on alerts (design). A device keeps at most 3.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `device_id` | INTEGER | no | | FK `devices(id)` ON DELETE CASCADE |
| `user_id` | INTEGER | yes | NULL | FK `users(id)` ON DELETE SET NULL. The device's person when the row was last used; when it differs, the sender starts the row from now instead of sending the new person's backlog |
| `endpoint` | TEXT | no | | UNIQUE. The push service URL, checked by `services/web_push.PushEndpoint` when stored and before every send. Never shown to parents |
| `p256dh`, `auth` | TEXT | no | | The browser's public key and authentication secret (base64url) |
| `installed` | INTEGER | no | 0 | 1 when subscribed from the installed app |
| `told_through` | TEXT | no | | "New for you" entries approved up to here have been dealt with |
| `last_sent_at`, `sent_this_hour`, `hour_started_at` | | | | The limits: one message every 2 minutes, 10 an hour |
| `failures`, `retry_after` | | | 0, NULL | Back-off while the push service fails; ten refusals in a row delete the row |
| `created_at` | TEXT | no | | |

- **Index:** `idx_push_subscriptions_device (device_id)`.
- **Writers:** `dashboard/services/kids_alerts.py` (`DeviceAlerts.add`, `remove`, `delete`; `AlertSwitches` deletes rows when alerts are switched off), `dashboard/alert_sender.py`.
- **Readers:** `dashboard/alert_sender.py`, `dashboard/services/kids_alerts.py`.
- In the backup from format 11. Without the signing key (`kids_alerts_vapid_key`, an encrypted setting) a row cannot be sent to.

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
| `own_rule` | TEXT | yes | NULL | JSON `{mode, is_global, note, paths}` (`common/own_rule.py`): the parent's own rule, set aside while an integration uses the site. It decides for everyone the integration isn't on for, with the row's grants, and is put back when the integration goes off (`common/site_row.py`). Migration 14 |

- **Writers:** `common/site_row.py` (an integration takes a site or gives it back), `dashboard/services/domains.py` (`add_domain`, `update_domain`, `replace_domain_access`, `approve_page`, `delete_domain`, `bulk_delete`), `dashboard/services/report.py` (`_approve_domain` creates a `splice` row noted "Auto-added from report approval"), `common/yt_policy.py` (`ensure_embed_domain`, `sync_embed_domain`), `defaults/seed_defaults.py` (`seed`), `db._migrate_curated_allowlist_grants()`, `db.escape_legacy_dot_patterns()`.
- **Readers:** `common/matching.py` (`find_domain`, `device_domain_reason`), `controller/dns_rules.py` (`DomainDenyRules`, `AlwaysAllowRules`, `CategoryExceptions`, `EchStripRules`), `controller/sni_router_sync.py` (`_fetch_bump_or_splice_patterns`), the dashboard services.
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
- **Writers:** `dashboard/services/domains.py` (`add_domain`, `replace_domain_access`, `approve_page`), `dashboard/services/target_sites.py` (`remove`: one child's or group's row), `dashboard/services/report.py` (`_approve_domain`), `db._migrate_curated_allowlist_grants()`.
- **Readers:** `common/matching.py` (`user_has_domain`, `group_has_domain`, `device_has_domain`, combined by `device_domain_reason()` in the order global, user, group, device), the dashboard detail pages.

### adguard_allowlist

Always Allow (the table names are kept from AdGuard): a hostname pattern that no filter list or category may deny for its audience. `controller/dns_rules.py`'s `AlwaysAllowRules` turns each row into a bypass rule in the DNS policy, and `CategoryExceptions` into a category entry's exception. Distinct from `domains`, which is a content-permission decision.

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
- **Readers:** `controller/dns_rules.py` (`AlwaysAllowRules`, `CategoryExceptions`), `common/yt_block.py` (`_allowlisted`), `common/matching.py` (`device_allowlist_reason`), the dashboard.
- An entry for a site that has its own `domains` row no longer excepts anyone from that site's deny; the domain's grants decide on both tiers.

### Always Allow grants

`user_adguard_allowlist`, `group_adguard_allowlist` and `device_adguard_allowlist`: who a non-global `adguard_allowlist` entry applies to.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `user_id` / `group_id` / `device_id` | INTEGER | no | | FK to `users` / `groups` / `devices`, ON DELETE CASCADE |
| `allowlist_id` | INTEGER | no | | FK `adguard_allowlist(id)` ON DELETE CASCADE |

- **Constraints:** `UNIQUE(<target>_id, allowlist_id)`.
- **Writers:** `common/allowlist_groups.py` (`write_entry_scope`, through `_grant()`), `dashboard/services/report.py` (`_approve_always_allow`).
- **Readers:** `common/matching.py` (`user_has_allowlist_entry`, `group_has_allowlist_entry`, `device_has_allowlist_entry`, combined by `device_allowlist_reason()`), `common/allowlist_groups.py` (`entry_scope`), `db._allowlist_scope()`, `dashboard/services/applies_to.py`.

### allowlist_groups

A named set of Always Allow entries for one app or purpose, which owns who the whole set applies to. Write-through: `common/allowlist_groups.set_group_scope()` copies the group's `is_global` and scope rows onto every member's own `is_global` and per-entry grant rows, so enforcement only ever reads the per-entry rows.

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
- **Writers:** `common/allowlist_groups.py` (`set_group_scope`), `db._migrate_allowlist_notes_to_groups()`. **Readers:** `common/allowlist_groups.py` (`group_scope`), `dashboard/services/applies_to.py`.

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
| `domains_version` | INTEGER | no | 0 | Random stamp renewed by `db.bump_category_domains_version()` with every change to the category's entries; the DNS set export rewrites `sets/category-<id>.hset` only when it differs from the file's header |
| `service_id` | TEXT | yes | NULL | A blocked service's category: the service's id in `service_catalog`; UNIQUE (`idx_categories_service`, NULLs distinct). Its rows are written only by `common/service_categories.py` (`ServiceCategories._replace_entries`); `last_subscription_hash` and `last_synced_at` then mean the digest of the entries last written and when they were last checked ([Blocked services](../features/blocked-services.md)) |
| `service_enabled` | INTEGER | no | 1 | 0 once the service is turned off: no entries, targets and schedule links kept. Always 1 for an ordinary category |

- **Writers:** `dashboard/services/categories.py` (`add_category`, `update_subscription`, `replace_category_access`, `delete_category`, `bulk_delete`; the two deletes also call `db.add_deleted_category_name()`), `common/category_fetch.py` (`fetch_and_sync_category`), `common/service_categories.py` (`ServiceCategories`: a service's category, its `service_enabled` and digest), `defaults/seed_defaults.py` (`seed`), `db.bump_category_domains_version()` (from every `category_domains` writer and `backup.restore_config()`).
- **Readers:** `common/matching.py` (`find_categories_for_hostname`), `controller/dns_rules.py` (`CategoryRules`), `controller/dns_sets.py`, `common/yt_block.py` (`_category_block`), `dashboard/services/report.py` (`covering_category_parents`), `controller/dns_rules.py` (`CategoryRules`), `controller/dns_sets.py`.
- A category with more than `matching.MAX_SCOPED_CATEGORY_DOMAINS` (5000) domains yields to a matching bypass and shows no block page (`dns_rules.CategoryRules`, `yields_to_bypass`); it can be blocked for anyone.

### category_domains

A category's resolved domain list.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `category_id` | INTEGER | no | | FK `categories(id)` ON DELETE CASCADE |
| `pattern` | TEXT | no | | Regex body; manual rows are `re.escape()`d, subscription rows keep the upstream list's own escaping (compare with `matching.normalize_domain_pattern()`) |
| `source` | TEXT | no | | CHECK `subscription`, `manual` |
| `created_at` | TEXT | no | | |

- **Constraint:** `UNIQUE(category_id, pattern)`. **Indexes:** `idx_category_domains_manual (category_id, pattern) WHERE source = 'manual'`, for the slow path and every other manual-rows-only read (a query must say `source = 'manual'` as a literal to use it), and `idx_category_domains_pattern (pattern)`, for `find_categories_for_hostname()`'s exact-pattern fast path across all categories (the UNIQUE index leads with `category_id`, useless for that lookup).
- **Writers:** `common/category_list_store.py` (`replace_subscription`, called by `category_fetch.fetch_and_sync_category()`: applies the difference from the stored list 5,000 rows per transaction, never touching `manual` rows; `delete_subscription_rows`, `delete_all_rows`: chunked deletes, the latter before `services/categories.py` deletes a category), `dashboard/services/categories.py` (`add_domain`, `bulk_add_domains`, `delete_domain`; `update_subscription` deletes the old source's `subscription` rows), `defaults/seed_defaults.py` (the AI category's manual starter rows), `db.escape_legacy_dot_patterns()` (manual rows only), `common/service_categories.py` (`_replace_entries`: a blocked service's `subscription` rows, rewritten whole in the caller's transaction). Each also calls `db.bump_category_domains_version()`: in the same transaction, or, for `category_list_store.py`'s chunked writes, once the last chunk is in (`tests/test_category_domains_version.py`).
- **Readers:** `common/matching.py` (`find_categories_for_hostname`), `controller/dns_rules.py` (`CategoryCoverage`, `CategoryRules`), `controller/dns_sets.py` (`CategoryEntries`), `dashboard/services/categories.py`, `dashboard/services/report.py` (`covering_category_parents`), `common/backup.py` (manual rows only), `controller/dns_sets.py` (`CategoryEntries`), `controller/dns_rules.py` (`CategoryRules`, exception lookup).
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
- **Readers (still, always empty in steady state):** `common/matching.py` (`find_categories_for_hostname`), `controller/dns_rules.py` (`CategoryCoverage`), `controller/dns_sets.py` (`CategoryEntries`). Still listed in `common/backup.py`'s `_CHILD_TABLES`, so an old backup can refill it until the next process start ports it again. The start-up port renews each affected category's `domains_version`.

### Category assignments

`category_users`, `category_groups` and `category_devices`: who a non-global category blocks. Same shape as the domain grants, opposite meaning.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `category_id` | INTEGER | no | | FK `categories(id)` ON DELETE CASCADE |
| `user_id` / `group_id` / `device_id` | INTEGER | no | | FK to `users` / `groups` / `devices`, ON DELETE CASCADE |

- **Constraints:** `UNIQUE(category_id, <target>_id)`.
- **Writers:** `dashboard/services/categories.py` (`replace_category_access`). **Readers:** `common/matching.py` (`category_applies_to_device`), `controller/dns_rules.py` (`CategoryCoverage`), `dashboard/services/categories.py`.

### schedules

A policy that applies while any of its windows is open: either a category block (`schedule_categories`) or a full lockout.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `name` | TEXT | no | | UNIQUE (`services/schedules.unique_schedule_name()` makes "Copy of X (2)") |
| `time_zone` | TEXT | no | | IANA name stored per schedule (new schedules start from `household_time_zone`), so changing the household default never moves an existing schedule |
| `lockout_all` | INTEGER | no | 0 | 1 = no internet at all for the targets while active (nftables QUARANTINE via `controller/policy_state.py`); `schedule_categories` unused |
| `is_global` | INTEGER | no | 0 | 1 = applies to everyone |
| `is_fallback` | INTEGER | no | 0 | 1 = active only while none of the target's regular schedules is active, inside its own windows |
| `created_at` | TEXT | no | | |
| `app_mode` | TEXT | no | `'pause'` | CHECK `pause`/`only` (migration 9): what its `schedule_apps` mean on managed phones. `pause` pauses them; `only` pauses every app but them and calls, apps installed later too; an `only` list may be empty. Written by `ScheduleApps.set` |

- **Writers:** `dashboard/services/schedules.py` (`add_schedule`, `update_schedule`, `copy_schedule`, `replace_schedule_access`, `delete_schedule`, `bulk_delete`); `app_mode` by `dashboard/services/screen_time.py` (`ScheduleApps`).
- **Readers:** `common/schedule_eval.py` (`active_schedules_for_target`, `is_full_lockout_active`, `_regular_schedule_active`), `controller/dns_rules.py` (`CategoryApplicability`), `common/yt_block.py` (`_category_block`), `dashboard/schedule_coverage.py` (`coverage`), `dashboard/services/overrides.py`, `dashboard/services/schedules.py`.

### schedule_windows

When a schedule is active: while any window is open. The dashboard never saves a schedule without one.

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
- **Writers:** `dashboard/services/schedules.py` (`update_schedule`, `copy_schedule`). **Readers:** `controller/dns_rules.py` (`CategoryApplicability`, `CategoryCoverage`), `common/yt_block.py` (`_category_block`), `dashboard/services/schedules.py`.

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

"Use another schedule": force one schedule active for one target until `expires_at`. While an override is live for a target, the named schedule is active and every other schedule reaching that target is inactive, whatever the clock says (`schedule_eval.schedule_is_active_for_target()`).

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

### holidays

A holiday or break (design): on its dates every schedule that reaches its targets uses the windows of `day_type` instead of the real day of the week. With no rows, nothing changes.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `name` | TEXT | no | | UNIQUE ("Snow Day", "Christmas") |
| `day_type` | TEXT | no | | CHECK `sat` or `sun`; fixed per holiday |
| `is_global` | INTEGER | no | 1 | 1 = Everyone; 0 = the [holiday assignments](#holiday-assignments) |
| `created_at` | TEXT | no | | |

- **Writers:** `dashboard/services/holidays.py` (`HolidayEditor`). **Readers:** `common/holiday_calendar.py` (`HolidayCalendars`), `dashboard/services/holidays.py` (`HolidayRecords`).

### holiday_dates

A holiday's date ranges: local calendar dates, judged in each schedule's own time zone.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `holiday_id` | INTEGER | no | | FK `holidays(id)` ON DELETE CASCADE |
| `start_date` / `end_date` | TEXT | no | | `YYYY-MM-DD`, both inclusive; CHECK `end_date >= start_date` |
| `yearly` | INTEGER | no | 0 | 1 = the same month and day every year from `start_date`'s year on (29 February falls on the 28th in other years) |
| `created_at` | TEXT | no | | |

- **Index:** `idx_holiday_dates_holiday (holiday_id)`.
- A range covers at most 366 days, a yearly one fewer than 365 (`services/holidays.MAX_HOLIDAY_DAYS`, `holiday_calendar.MAX_YEARLY_DAYS`). Two holidays at the same level for a shared target may not overlap (`services/holidays.HolidayClashes`).
- Past ranges are kept; nothing prunes them.

### Holiday assignments

`holiday_users`, `holiday_groups` and `holiday_devices`: who a non-global holiday is for. Same shape as the [schedule assignments](#schedule-assignments), keyed by `holiday_id` (FK `holidays(id)` ON DELETE CASCADE), with `UNIQUE(holiday_id, <target>_id)`.

- Where two holidays cover one date for a target, the one that names its device beats its person beats its group beats Everyone, then the later occurrence (`holiday_calendar.HolidayCalendar`).


## Filtering

### filter_lists

The household's ad and tracker filter lists ([Filter lists](../features/filter-lists.md)): the AdGuard DNS filter and the uBlock Origin lists the household had before the move from AdGuard, plus any the admin adds. Backed up from format 12.

| Column | Type | Null | Default | Meaning |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key; the compiled files are `sets/filterlist-<id>.hset` and `.rules` |
| `name` | TEXT | no | | Unique; Activity's `block_source` for its blocks |
| `url` | TEXT | yes | NULL | Unique; fetched from here. NULL for a local list held in `rules_text` |
| `rules_text` | TEXT | yes | NULL | A local list's rules |
| `enabled` | INTEGER | no | 1 | Only enabled lists are compiled and named by the policy |
| `allowlist` | INTEGER | no | 0 | Every rule counts as an exception (an allowlist) |
| `builtin` | INTEGER | no | 0 | Seeded; can be turned off, not deleted |
| `rule_count`, `skipped_count` | INTEGER | no | 0 | From the last compile |
| `skipped_by` | TEXT | no | `'{}'` | The compile's skipped lines by reason, a JSON object (`common/filter_lists.SkipCounts`; reasons in [filter-lists.md](../features/filter-lists.md#skipped-rules)); `skipped_count` is their sum |
| `excluded_count` | INTEGER | no | 0 | Lines a `!#if` condition left out; not skips |
| `last_synced_at`, `last_error` | TEXT | yes | NULL | The last successful update; the last fetch error, cleared by the next success |
| `last_hash` | TEXT | yes | NULL | SHA-256 over the compiled rules |
| `rules_version` | INTEGER | no | 0 | Random stamp both compiled files carry; 0 = never compiled |
| `created_at` | TEXT | no | | |

- `CHECK (url IS NOT NULL OR rules_text IS NOT NULL)`.
- **Writers:** `defaults/seed_defaults.seed()` (the six built-ins, and the built-in row without an address, Custom rules, through `common/filter_lists.CustomRulesList.ensure()`, which `backup.restore_config()` also calls after restoring the lists), `dashboard/services/filter_lists.py` (the Custom rules card writes `rules_text` of rows without an address), `controller/filter_lists_sync.py` (counts, versions, errors), `backup.restore_config()`. **Readers:** `controller/dns_policy.py` (`_filter_lists()`), `dashboard/dns_report_sync.py` (list names), the API.

### dns_local_names

The admin's local DNS names (System > Settings), answered by the DNS plugin for devices after OptiGate's own hostname. Written by `dashboard/services/local_names.py`, read by `controller/dns_policy.py`.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | |
| `name` | TEXT UNIQUE NOT NULL | an exact host, or `*.host` for every name below it; lower case, no trailing dot |
| `answer` | TEXT NOT NULL | an IPv4 address (A) or a host name (CNAME) |
| `note` | TEXT | the admin's note, or NULL |
| `created_at` | TEXT NOT NULL | UTC ISO-8601 |

## Report and logging

### access_log

Every allow/deny decision worth showing: Activity page, its Approve workflow, and the kid's "Request approval" button. Rows are inserted only through `logging_util.log_access()` (apart from the end-to-end test fixtures in `dashboard/e2e_server.py`).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `ts` | TEXT | no | | Decision time; a back-filled DNS row carries the query's own time |
| `user_id` | INTEGER | yes | NULL | Soft reference to `users.id` |
| `device_id` | INTEGER | yes | NULL | Soft reference to `devices.id`; lets Activity filter a person-less device or a group |
| `username` | TEXT | no | | The user's `username`; else the device's label or MAC; else `(unauthenticated)` (`device_identity.log_identity_fields()`) |
| `domain` | TEXT | no | | The observed hostname (SNI, Host header or DNS name), not the matching pattern. `dns_tier_allowed` rows store the last two labels (`dns_report_sync.SiteKey`) |
| `path` | TEXT | yes | NULL | NULL at the SNI and DNS layers; the request path at the HTTP layer |
| `series_id` | TEXT | yes | NULL | Crunchyroll series id; for `yt_*` rows the YouTube video id |
| `series_name` | TEXT | yes | NULL | Show or video title when known; `services/report.resolve_series_names()` back-fills it |
| `allowed` | INTEGER | no | | 1 allowed, 0 denied |
| `reason` | TEXT | yes | NULL | See [Access-log reason values](#access-log-reason-values). No CHECK |
| `approval_requested_at` | TEXT | yes | NULL | Set by the `/blocked` page's Request approval and by the Kids Dashboard's Ask a parent; cleared when an admin approves or dismisses |
| `asked_from_kids` | INTEGER | no | 0 | 1 = written by the Kids Dashboard for a site a child asked about without visiting it; `reason` is the rule that blocks the site |
| `approval_answer` | TEXT | yes | NULL | How a parent answered a request: `approved` (only when something was granted) or `dismissed`. The child's Requests screen reads it |
| `approval_answered_at` | TEXT | yes | NULL | When that answer was given |
| `ip_address` | TEXT | yes | NULL | Raw source IP, independent of whether a device resolved |
| `block_source` | TEXT | yes | NULL | List name for `dns_category_deny` (a category name) and `dns_native_filter_deny` (the household filter list's name, or `Filter list` when it is gone; older rows may name an AdGuard filter, or `AdGuard`) |

- **Indexes:** `idx_access_log_period (ts, reason, allowed, domain)`, which covers Activity's period-wide counts (totals, chart, top domains) so they never read the table (it replaced `idx_access_log_ts`); `idx_access_log_dedupe (username, domain, allowed, series_id, ts DESC)`; `idx_access_log_pending (approval_requested_at) WHERE approval_requested_at IS NOT NULL` (partial, so the pending count on every page stays cheap); `idx_access_log_answered (approval_answered_at) WHERE approval_answer IS NOT NULL` (partial: the Kids Dashboard's "a parent said no this week" and Requests list, every 60 s per device; migration 8); `idx_access_log_series (series_id) WHERE series_id IS NOT NULL` (partial: Activity writing a show's name onto its rows; migration 8).
- **Writers:** `common/logging_util.py` (`write_access`, the only INSERT: for the Squid helpers through `common/access_log_writer.py`'s batches, and called directly from `dashboard/block_page_server.py`, `dashboard/dns_report_sync.py`, `dashboard/services/youtube_watch.py`); `dashboard/dashboard.py` (`request_approval` sets `approval_requested_at` on a denied row from the same IP); `dashboard/services/kid_home.py` (`KidRequests`: sets `approval_requested_at`, and inserts the `asked_from_kids` row for a typed site, the one INSERT outside `write_access`: it must not be deduplicated away); `dashboard/services/report.py` (`approve`, `dismiss_request`, `_keep_pending`, `resolve_series_names`); `dashboard/dns_report_sync.py` (`RetentionPruner.prune_allowed`, `.prune_old`).
- **Readers:** `dashboard/services/report.py` (activity, pending requests, totals, charts, `approve`), `dashboard/services/health.py` (`pending_approval_count`), `dashboard/dashboard.py` (`blocked`: the newest denied row with a `user_id` from this IP in the last 30 s), `controller/dns_rules.py` (`NativeFreeRules` reads 30 days of `dns_native_filter_deny` hosts).
- **Indexes** added for internal #166: `idx_access_log_reason_ts (reason, ts)` (the 30-day retention deletes, the controller's native-block scan) and `idx_access_log_device_ts (device_id, ts)` (Activity's device and group filters).
- **Dedupe** (`logging_util.write_access()`): one row per (`username`, `domain`, `allowed`, `series_id`, `path` without its query string) per 5 minutes (`DEDUPE_WINDOW_SECONDS`); for a back-filled row the window is centered on its own `ts`. `device_id`, `ip_address` and `block_source` are not part of the key. Guard: `tests/test_logging_dedupe.py::test_path_differing_only_by_query_string_is_deduped`.
- **Retention** (hourly, in `dns_report_sync.DnsReportLoop`, deleted 5,000 rows per commit): `dns_tier_allowed` and `dns_filter_rewrite` after 30 days; `dns_native_filter_deny` after 30 days; everything else after 365 days; a row with a pending `approval_requested_at` is never pruned.
- Activity's group filter is `device_id IN (SELECT id FROM devices WHERE group_id = ?)`, so it follows a device's current group, not the group it was in when logged.

### traffic_counts

DNS lookups counted per UTC hour, device and kind, for Activity's traffic figures. `access_log` can't give real counts: it keeps one row per 5 minutes for a repeat and only a sample of allowed lookups.

| Column | Type | Notes |
|---|---|---|
| `hour` | TEXT | `YYYY-MM-DDTHH`, UTC |
| `device_id` | INTEGER | `0` = not a device OptiGate knows. No foreign key: a deleted device's counts stay in the household totals |
| `kind` | TEXT | `allowed`, `unwanted` (the household's filter lists), `own_rule` (a category or a Domains-page site), `system` (anti-DoH, rebinding that leaves no address and a player's deny; the HTTPS-record strip is no block and counts as `allowed`) |
| `name` | TEXT | The category (`own_rule`) or filter list (`unwanted`); `''` otherwise |
| `count` | INTEGER | Lookups in that bucket |

- **Primary key:** `(hour, device_id, kind, name)`.
- **Written by:** each DNS server's reader, through `traffic_counts.Tally`, for the lookups it answered: `dashboard/dns_report_sync.py` from the OptiGate DNS App's `counts/` files (`TrafficCounter`), one transaction per file before it is deleted. Either way, a batch that is rolled back and read again is not counted twice.
- **Retention:** `traffic_counts.prune()`, hourly in `dns_report_sync.RetentionPruner`.
- **Read by:** `dashboard/services/traffic_figures.py`.
- **Retention:** 365 days (`traffic_counts.prune()`, run with the other prunes).
- **Not backed up** (`EXCLUDED_TABLES`), like `access_log`: counting starts again after a restore.
- **Not counted:** lookups past the query-log pages one poll reads (`_QUERYLOG_MAX_PAGES` x `_QUERYLOG_LIMIT` per 15 s); on Technitium, counts past the DNS App's 20,000 keys a minute and the last minute before it stops; anything from before the version that added the table.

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
- **Writers:** `common/identity.py` (`_record_event`, from `record_binding()`, `_hold_move()` and the public `record_network_event()`); `dashboard/dns_report_sync.py` (`RetentionPruner.prune_old` deletes rows older than 90 days).
- **Readers:** none in the application; it exists for diagnosis with a SQLite shell. The admin-visible counterpart is `system_events` (`device_discovery`).

## Interception and discovery

How these feed ARP spoofing and nftables is in [Controller](../backend/controller.md) and [Interception daemons](../server/interception.md). Unseen-sender detection and the ARP lease live only in the kernel (`unseen_v4` set) and in process memory; they have no tables.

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
| `confidence` | REAL | no | 1.0 | Retired: nothing writes or reads it. Kept one release because an older controller image still writes it; then it joins `db.RETIRED_COLUMNS` |
| `active` | INTEGER | no | 1 | At most one active binding per IP and per MAC is maintained by `record_binding()` |
| `hostname` | TEXT | yes | NULL | Best-effort mDNS reverse-PTR name (`controller/mdns_lookup.py`); display only, never used to match devices |
| `last_confirmed_at` | TEXT | yes | NULL | Last kernel-verified sighting (REACHABLE/PERMANENT/NOARP); `controller/move_verifier.py` uses it |

- **Constraint:** `UNIQUE(mac_address, ipv4_address)`. **Indexes:** `idx_device_bindings_device (device_id)`, `idx_device_bindings_ip_active (ipv4_address, active)`.
- **Writers:** `common/identity.py` (`record_binding` → `_record_binding_locked`, called by `controller/discovery.py` with `snapshot`, `controller/rtnetlink_listener.py` with `rtnetlink`, `controller/move_verifier.py` with `active_scan`; `touch_binding_by_ip`, called by `dashboard/dns_report_sync.py`, only refreshes `last_seen_at` and sets `source = 'adguard'`), `common/device_identity.py` (`resolve_device` repoints an orphaned binding), `db.relink_orphaned_bindings()`, `controller/mdns_lookup.py` (`lookup_once`), `controller/main.py` (`_purge_offlan_discovery_junk`). `bettercap` is allowed by the CHECK but never written.
- **Readers:** `common/device_identity.py` (`resolve_device`: the newest active binding for an IP), `controller/desired_state.py`, `controller/policy_state.py`, `controller/dns_rules.py` (`EligibleDevices`), `controller/active_scan.py` (`select_stale_bindings`), `controller/arp_stall_detector.py`, `controller/move_verifier.py`, `controller/mdns_lookup.py`, `dashboard/services/devices.py`, `dashboard/services/health.py` (`dns_pinning_view`).
- `record_binding()` drops IPs outside `local_network`, auto-creates a PREAUTH `devices` row only for a MAC never seen in any binding, and never lets an unconfirmed (STALE) sighting take an IP or MAC from another active binding. It runs under `BEGIN IMMEDIATE` so two observers can't leave two active rows for one IP.

### binding_move_checks

One row per MAC: an Ignore/Bypass device's MAC confirmed at a new IP while still holding another, or any device's MAC confirmed at an address it held before. `common/identity.py` holds the move here instead of applying it; `controller/move_verifier.py` waits `SETTLE_SECONDS` (60), nudges both IPs, waits `ANSWER_SECONDS` (10), then applies the move, quarantines the new IP, or for an ordinary device leaves the binding where it is.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `mac_address` | TEXT | no | | Primary key |
| `device_id` | INTEGER | yes | NULL | FK `devices(id)` ON DELETE CASCADE |
| `old_ipv4` | TEXT | no | | |
| `new_ipv4` | TEXT | no | | |
| `detected_at` | TEXT | no | | |
| `nudged_at` | TEXT | yes | NULL | When both addresses were nudged |

- **Writers and readers:** `common/identity.py` (`_hold_move`, `_recheck_caught_device`), `controller/move_verifier.py` (`check_once`).

### spoof_quarantine

An IP caught using a copy of an Ignore/Bypass device's MAC while that device was live elsewhere, or one a device borrowed from another, silent device. It goes in the QUARANTINE set and the ARP target list, so its traffic is intercepted and dropped.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `ipv4_address` | TEXT | no | | Primary key |
| `mac_address` | TEXT | no | | The copied MAC, or the borrower's; not bound to this IP while it is here |
| `device_id` | INTEGER | yes | NULL | FK `devices(id)` ON DELETE SET NULL |
| `detected_at` | TEXT | no | | |
| `last_seen_at` | TEXT | no | | |

- **Writers:** `controller/move_verifier.py` (`_quarantine`), `common/identity.py` (`_record_binding_locked` refreshes `last_seen_at`, and deletes the row when a different MAC is confirmed at that IP or the move is applied after all), `dashboard/services/devices.py` (`clear_spoof_quarantine`, the Devices page's Clear).
- **Readers:** `controller/policy_state.py`, `controller/desired_state.py`, `dashboard/services/devices.py` (`list_view`).

### tunnel_peers

A device protected away from home (design): one VPN peer with a fixed address inside the tunnel range (setting `tunnel_range`, default `10.214.0.0/24`). It is not a kind of `device_bindings` row, so no LAN reader (ARP spoofing, the nftables sets, the move verifier, discovery) ever sees it. While the setting `tunnel_enabled` is `1`, an address inside the range resolves from this table and nowhere else (`device_identity.resolve_device()`), the proxy helpers accept it (`matching.ip_in_configured_lan(..., tunnel=True)`), `identity.record_binding()` refuses it, and `dns_rules.EligibleDevices` lists it.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `device_id` | INTEGER | no | | FK `devices(id)` ON DELETE CASCADE; UNIQUE (one peer per device) |
| `address` | TEXT | no | | UNIQUE; inside the tunnel range, never the box's own (its first host) |
| `public_key` | TEXT | no | | UNIQUE; the device's tunnel public key. The private key is never stored |
| `created_at` | TEXT | no | | |
| `last_handshake_at` | TEXT | yes | NULL | Heartbeat, from `tunnel-manager` |
| `rx_bytes` | INTEGER | no | 0 | Heartbeat, from `tunnel-manager` |
| `rx_changed_at` | TEXT | yes | NULL | When `rx_bytes` last grew |
| `status` | TEXT | no | `pending` | CHECK `pending`, `connected`, `not_seen`, `vpn_off`; from the heartbeat, every 30 seconds (`controller/tunnel_status.py`) |
| `status_changed_at` | TEXT | yes | NULL | |
| `policy` | TEXT | no | `blocked` | CHECK `blocked`, `allowed`, `bump`; what the tunnel forwards for the peer, from its device's classification (`controller/tunnel_policy.py`). `blocked` until first computed |
| `alerted_at` | TEXT | yes | NULL | When the parents were sent a "not seen" alert that no "back" alert has answered yet (`controller/tunnel_status.py`) |
| `last_endpoint` | TEXT | yes | NULL | The address the peer last connected from, without its port (`tunnel-manager`); inside `local_network`, or the home's own public address (looped back by the router), means the device is at home (`tunnel.HomeNetwork`). Kept while the interface knows none |
| `acknowledged_at` | TEXT | yes | NULL | When a parent acknowledged on the dashboard that the peer is Not seen, which keeps it out of `away_not_seen` (the banner); cleared when it is Connected again (`controller/tunnel_status.py`) |

- **Writers:** `common/tunnel.py` (`create_peer`: refuses an Ignore/Bypass device, a second peer, or a feature that is off; `replace_key`: a new QR code, which clears the heartbeat; `delete_peer`; `acknowledge`: `acknowledged_at`, only while Not seen), called by the dashboard (`services/away_from_home.py`); `controller/tunnel_policy.py` (`policy`, every 10 seconds, only when it changes); `controller/tunnel_status.py` (`status`, `status_changed_at`, `alerted_at`, and clearing `acknowledged_at` on Connected, every 30 seconds while the feature is on); `tunnel-manager` (the heartbeat).
- **Readers:** `common/tunnel.py`, `controller/dns_rules.py` (`EligibleDevices`), `tunnel-manager` (peers and `policy`).
- **Backups:** from format 13, only `id`, `device_id`, `address`, `public_key` and `created_at`. A format 1-12 restore keeps this box's peers, re-attached to the device with the same MAC.

### managed_devices

A phone the OptiGate app manages as device owner (design): a tunnel peer with more attached. Its `tunnel_peers` row (same `device_id`) holds the tunnel key the phone made itself, so the device page's Phase 1 controls are refused while this row exists.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `device_id` | INTEGER | no | | FK `devices(id)` ON DELETE CASCADE; UNIQUE |
| `signing_key` | TEXT | no | | UNIQUE; the app's ECDSA P-256 public key (SubjectPublicKeyInfo DER, base64). Its private key never leaves the phone's Keystore |
| `app_version` | TEXT | no | | From enrolment, then each heartbeat |
| `last_request_ms` | INTEGER | no | 0 | The phone's clock on the last request accepted; a request must be later |
| `heartbeat` | TEXT | yes | NULL | The last heartbeat, JSON |
| `heartbeat_at` | TEXT | yes | NULL | When the box received it |
| `recovery_set_at` | TEXT | yes | NULL | When the phone said it showed the parent its recovery code; the code never leaves the phone |
| `enrolled_at` | TEXT | no | | |
| `removal_requested_at` | TEXT | yes | NULL | A parent asked to remove management |
| `protection_alerted_at` | TEXT | yes | NULL | When the parents were told the last heartbeat said always-on or lockdown was off; cleared, with a "back" alert, when a heartbeat says both are on (`controller/managed_protection.py`) |
| `usage_access` | INTEGER | yes | NULL | 1 or 0 as the phone last reported whether it may count the time apps are open; without it the phone acts as if the limit is reached |
| `screen_time_off_until` | TEXT | yes | NULL | A parent turned bedtime and downtime off on the phone itself, behind the parent code, until then (UTC); its full lockouts and app-pausing schedules don't run for it until then (`common/schedule_eval.py` `lifted_on_phone`). Cleared by **Turn back on** on the device page (`dashboard/services/screen_time_off.py`). Live state |
| `location_sharing` | INTEGER | no | 0 | 1 while a parent shares this phone's location (`dashboard/services/phone_location.py`); set at home only, 0 again on a new enrolment |
| `location_unlocked` | INTEGER | no | 0 | 1 when the child may turn Location off while sharing is on; 0 keeps it locked on |
| `locate_requested_ms` | INTEGER | yes | | A parent asked for a fresh position ("Locate now"), at this box time in ms, also the request's id; NULL once the phone answered; one older than 10 minutes counts as none |
| `debugging_until` | TEXT | yes | | The end of the last USB debugging window a parent opened (`services/phone_debugging.py`); a time in the past means off (turning it off early sets it to that moment); NULL: none since the phone enrolled |
| `last_wait_ms` | INTEGER | no | 0 | Like `last_request_ms`, for the held connection (`/managed/api/v1/wait`) alone, which runs beside the phone's other requests |
| `safety_scan` | INTEGER | no | 0 | 1 while a parent has safety scanning on for this phone (`services/phone_safety.py`); set at home only, 0 again on a new enrolment |
| `safety_changed_ms` | INTEGER | yes | | When a parent last turned safety scanning on or off, at this box time in ms: the held connection's mark, so the phone hears at once; NULL once the phone checked in after it; one older than 10 minutes counts as none |
| `safety_alerted_at` | TEXT | yes | | When the phone first said safety scanning can't fully work (`degraded` or `no_permission`) while it is on: the parents' alert and every page's banner (`services/safety_alerts.py`); NULL while it works or is off |
| `safety_acknowledged_at` | TEXT | yes | | When a parent last acknowledged that banner; it shows again a day later while the problem lasts |
| `safety_push_searches` | INTEGER | no | 0 | 1 when a parent wants the phone's search alerts pushed; off, they are listed only. Reset on enrolling again; not in a backup |
| `checkins_alerted_at` | TEXT | yes | NULL | When the parents were told the phone stopped checking in while its tunnel stayed Connected (no check-in for 30 minutes); cleared, with a "checking in again" push, at its next check-in (`controller/managed_checkins.py`). Not in a backup |

- **Writers:** `dashboard/services/managed_devices.py` (`ManagedDevices`: enrolment, every accepted request's `last_request_ms`, heartbeats, removal); `controller/managed_protection.py` (`protection_alerted_at`) and `controller/managed_checkins.py` (`checkins_alerted_at`), every 30 seconds with the tunnel status; `dashboard/services/phone_safety.py` (`safety_scan`, `safety_changed_ms`) and `dashboard/services/safety_alerts.py` (`safety_alerted_at`, `safety_acknowledged_at`); `dashboard/services/safety_search_push.py` (`safety_push_searches`).
- **Readers:** the same, and `dashboard/services/away_from_home.py` (the device page); `common/schedule_eval.py` reads `screen_time_off_until` for every schedule check of the phone (controller, Kids Dashboard, the phone's plan).
- **Backups:** from format 15, every column but `heartbeat`, `heartbeat_at`, `protection_alerted_at`, `screen_time_off_until`, `location_sharing`, `location_unlocked`, `locate_requested_ms`, `last_wait_ms`, `debugging_until`, `safety_scan`, `safety_changed_ms`, `safety_alerted_at`, `safety_acknowledged_at` and `checkins_alerted_at` (so a restored box shares no location and scans nothing until a parent turns it on again; public keys only; `last_request_ms` comes along so an old request can't be replayed after a restore). A format 1-14 restore keeps this box's rows, re-attached to the device with the same MAC.

### enrolment_tokens

One-time codes a parent shows on a device's page. Only a SHA-256 of the token is kept; it is deleted when a phone enrols with it, not by a refused try.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `device_id` | INTEGER | no | | FK `devices(id)` ON DELETE CASCADE; UNIQUE (a new code replaces the older one) |
| `token_hash` | TEXT | no | | UNIQUE |
| `expires_at` | TEXT | no | | 15 minutes after it was made |

- **Writers and readers:** `dashboard/services/managed_devices.py` (`EnrolmentTokens`).

### managed_app

The OptiGate app release managed phones are offered. One row; the APK is `managed-app/optigate.apk` next to the database.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key; always 1 |
| `version_code` | INTEGER | no | | From the APK's manifest; an upload must be higher |
| `version_name` | TEXT | no | | From the manifest |
| `sha256` | TEXT | no | | Of the APK, for the phone to check its download |
| `size` | INTEGER | no | | Bytes |
| `signer_sha256` | TEXT | no | | The signing certificate's SHA-256, kept from the first upload; an upload signed with another key is refused |
| `uploaded_at` | TEXT | no | | |

- **Writers and readers:** `dashboard/services/managed_app.py` (`AppReleases`).
- **Backups:** no; neither is the APK, so a restored box needs it uploaded again (and takes the next upload's key).

### app_approvals

Each person's list of apps a parent approved or turned down for their managed phones. The only source of truth; a phone keeps a copy. An app on none of the person's rows waits for a parent.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |
| `package` | TEXT | no | | The Android package name; UNIQUE with `user_id` |
| `label` | TEXT | no | | The app's name as a phone last reported it |
| `decision` | TEXT | no | | CHECK `approved` / `not_approved` |
| `decided_at` | TEXT | no | | |

- **Writers and readers:** `dashboard/services/app_approvals.py` (`ApprovalList`).
- **Backups:** from format 16. A format 1-15 restore keeps this box's rows, re-attached to the person with the same username.

### managed_bypasses

Emergency bypasses a parent turned on in a managed phone's Parent options while the box was down, as the phone reports them in its heartbeats (`dashboard/services/phone_bypass.py`). One row per start; each new start is an Events error and each new end an Events recovery under `managed-bypass`, each with one ntfy push.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `managed_device_id` | INTEGER | no | | FK `managed_devices(id)` ON DELETE CASCADE; UNIQUE with `started_ms` |
| `started_ms` | INTEGER | no | | When it started, the phone's clock |
| `until_ms` | INTEGER | yes | | When it ends by itself; NULL: until the box answers again |
| `code` | TEXT | no | | `parent_code` or `recovery_code`: which code opened Parent options |
| `ended_ms` | INTEGER | yes | | When it ended; NULL while it's on |
| `ending` | TEXT | yes | | `box_back`, `time_up`, `phone`, `dashboard` or `removed`; set with `ended_ms`. `superseded` is the box's own: a newer start arrived while this one still looked on |
| `restore_requested_ms` | INTEGER | yes | | When a parent asked on the device page to end it; the heartbeat's policy says `bypass_end` while it's on |
| `heard_at` | TEXT | no | | When the box last stored news of it; rows older than a year are deleted at the next report |

- **Writers and readers:** `dashboard/services/phone_bypass.py` (`PhoneBypass`), from `dashboard/managed_api.py`'s heartbeat.
- **Backups:** no: a log, not configuration.

### managed_single_apps

Single-app mode, a managed phone's owner pinning it to one app before handing it to a younger child, as the phone reports it in its heartbeats (`single_app`: the one on, or the last that ended; `dashboard/services/phone_single_app.py`). One row per start; each new start and each new end is one Events info entry under `managed-single-app`, with no ntfy push.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `managed_device_id` | INTEGER | no | | FK `managed_devices(id)` ON DELETE CASCADE; UNIQUE with `started_ms` |
| `package` | TEXT | no | | The pinned app's package; the device page names it from `managed_device_apps` |
| `started_ms` | INTEGER | no | | When it started, the phone's clock |
| `ended_ms` | INTEGER | yes | | When it ended; NULL while it's on |
| `ending` | TEXT | yes | | `phone`, `parent`, `dashboard`, `paused`, `stopped` or `removed`; set with `ended_ms`. `superseded` is the box's own: a newer start arrived while this one still looked on |
| `end_requested_ms` | INTEGER | yes | | When a parent asked on the device page to end it; the heartbeat's policy says `single_app_end` (this row's `started_ms`) while it's on |
| `heard_at` | TEXT | no | | When the box last stored news of it; rows older than a year are deleted at the next report |

- **Writers and readers:** `dashboard/services/phone_single_app.py` (`PhoneSingleApp`), from `dashboard/managed_api.py`'s heartbeat.
- **Backups:** no: a log, not configuration.

### managed_locations

Where each managed phone said it was, from its check-ins while location sharing is on (`dashboard/services/phone_location.py`, design). A child's movements: kept 14 days, deleted when a parent turns sharing off, the phone enrols again or management ends.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `managed_device_id` | INTEGER | no | | FK `managed_devices(id)` ON DELETE CASCADE |
| `latitude_e7`, `longitude_e7` | INTEGER | no | | Degrees times 10^7 |
| `accuracy_m` | INTEGER | no | | The fix's accuracy radius, metres |
| `fixed_at` | TEXT | no | | When the phone took the fix (its clock); one row per fix |
| `received_at` | TEXT | no | | When the box got it; rows older than 14 days are deleted at every heartbeat and every look |
| `provider` | TEXT | no | | Android's provider: `fused`, `gps`, `network` |

- **Writers:** `PhoneLocation.record` (heartbeats), `PhoneLocation.set` (turning off deletes), `ManagedDevices.enrol`.
- **Readers:** `PhoneLocation.latest`, only through `POST /devices/<id>/managed/location/view`, which logs every look in Events.
- **Backups:** never.

### managed_safety_alerts

What safety scanning found on a managed phone (design 7.2). Text and numbers only: no row holds or points to a picture, and nothing ever stores a file for a sexual-path alert. Kept 14 days, deleted with the phone's management. Never on a child's page or the Kids Dashboard. Every view by an admin is an Events entry.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key; the next number up, never one used before (`services/alert_numbers.py`, setting `safety_alert_last_number`): SQLite would give a deleted row's out again |
| `managed_device_id` | INTEGER | no | | FK `managed_devices(id)` ON DELETE CASCADE |
| `kind` | TEXT | no | | `sexual_path`, `other_flag`, `deleted_unscanned` (gone before it could be checked), `queue_expired` (an other-path file never reached the box) or `degraded` (scanning degraded too long) |
| `category`, `confidence` | TEXT | yes | | What the scan found, in words (`possible`, never `found`); NULL for the kinds that aren't a finding |
| `record` | TEXT | no | | The phone's text record (JSON): when, source, folder, type, size, words read, a SHA-256 of the file, the model versions |
| `found_at` | TEXT | no | | The phone's time |
| `received_at` | TEXT | no | | When the box got it |
| `state` | TEXT | no | `'new'` | `new`, `reviewed`, `dismissed` or `talked` (a parent talked to the child) |
| `reviewed_by`, `reviewed_at` | TEXT | yes | | Who changed `state` last, and when |
| `phone_alert_id` | TEXT | yes | | The phone's own id for it, unique per phone: one sent twice is kept once |
| `false_alarm`, `opened_at`, `pushed` | INTEGER, TEXT, INTEGER | | 0, NULL, 0 | A parent's mark; when it was first opened; whether a push told of it (older rows recorded it for deletions only, so a new, unopened finding from then is pushed once more) |
| `quiet` | INTEGER | no | 0 | 1 when every category it was flagged for is listed only: no push, no banner |

- **Writers:** `SafetyFindings` (the phone's alerts, an admin's marks); `dashboard/safety_sweep.py` deletes rows after 14 days, hourly, and every 5 minutes marks `pushed` for those a refused push now told of.
- **Readers:** `SafetyFindings`; `SafetyMedia`, to tell which alert may have a photo.
- **Backups:** never, nor in a deploy copy (`common/deploy_copy.py`).

### managed_safety_categories

What a parent chose for one of a phone's safety alert categories (design 5). No row: it pushes. Goes with the phone's management, and a phone enrolled again starts without any.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `managed_device_id` | INTEGER | no | | Primary key with `category`; FK `managed_devices(id)` ON DELETE CASCADE |
| `category` | TEXT | no | | One of `services/safety_categories.py`'s `CATEGORIES` |
| `handling` | TEXT | no | | `push`, `list` (in the portal only) or `off` (the phone raises none) |

- **Writers:** `SafetyCategories`; `ManagedDevices` clears them at a new enrolment.
- **Readers:** `SafetyCategories`, for the device page, the phone's policy and each new alert.
- **Backups:** never: set with safety scanning, which a restore on another box leaves off.

### managed_safety_media

The photo of an alert flagged for weapons or drugs, or only for its words (design 4.7 and 7.2). No key and no picture: those are on the `optigate_safety_keys` and `optigate_safety_media` volumes (`services/safety_vault.py`).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `alert_id` | INTEGER | no | | Primary key; FK `managed_safety_alerts(id)` ON DELETE CASCADE |
| `token` | TEXT | yes | | The photo's name in the vault; NULL once destroyed. The row stays, so a photo is taken once |
| `size_bytes`, `rotation` | INTEGER | no | | As the phone announced |
| `sha256` | TEXT | yes | | As announced; NULL once the photo is complete |
| `content_type` | TEXT | yes | | `image/jpeg` or `image/png`, as the box found it |
| `next_part` | INTEGER | no | 0 | The part expected next |
| `started_at` | TEXT | no | | An upload not finished in 72 hours is destroyed |
| `stored_at`, `destroyed_at` | TEXT | yes | | When it was complete; when it was destroyed |

- **Writers:** `SafetyMedia`.
- **Readers:** `SafetyMedia`; an alert's page through `SafetyFindings.open`.
- **Backups:** never, nor in a deploy copy (`common/deploy_copy.py`).

### managed_device_apps

The launchable apps each managed phone last reported. Live state: the phone reports again.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `managed_device_id` | INTEGER | no | | FK `managed_devices(id)` ON DELETE CASCADE; primary key with `package` |
| `package` | TEXT | no | | |
| `label` | TEXT | no | | |
| `preloaded` | INTEGER | no | | Came with the phone: turning it down hides it instead of uninstalling it |
| `pausable` | INTEGER | no | | 0 for an app Android won't let the app pause (the launcher, the dialer); always allowed |
| `first_seen_at` | TEXT | no | | |
| `alerted_at` | TEXT | yes | | When the parents were told it waits for them |
| `review` | INTEGER | no | 0 | 1 for an app from the phone's first report, reviewed on the device page instead of an alert each |

- **Writers and readers:** `dashboard/services/app_approvals.py` (`PhoneApps`).
- **Backups:** never.

### schedule_apps

The apps a non-lockout schedule pauses on the managed phones it reaches while it is in effect (downtime), or with `schedules.app_mode` `only` the only apps that work then besides calls. A full-lockout schedule pauses every app instead, so its rows are ignored.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `schedule_id` | INTEGER | no | | FK `schedules(id)` ON DELETE CASCADE; primary key with `package` |
| `package` | TEXT | no | | The Android package name |
| `label` | TEXT | no | | The app's name as a phone reported it |

- **Writers and readers:** `dashboard/services/screen_time.py` (`ScheduleApps`, `PhonePlan`).
- **Backups:** from format 17. A format 1-16 restore keeps this box's rows, re-attached to the schedule with the same name.

### bedtime_apps

Each person's apps that keep working on their managed phones during a full lockout, beside the phone's own dialer, texting app and clock.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE; primary key with `package` |
| `package` | TEXT | no | | |
| `label` | TEXT | no | | |

- **Writers and readers:** `dashboard/services/screen_time.py` (`BedtimeApps`, `PhonePlan`).
- **Backups:** from format 17. A format 1-16 restore keeps this box's rows, re-attached to the person with the same username.

### daily_limits

Each person's minutes of phone time a day on their managed phones, by day of the week. A day without a row has no limit; a holiday counts as the day of the week it is set to. Time in the always-allowed apps never counts.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE; primary key with `weekday` |
| `weekday` | INTEGER | no | | 0 (Monday) to 6 (Sunday) |
| `minutes` | INTEGER | no | | 0 to 1440 |

- **Writers and readers:** `dashboard/services/screen_limits.py` (`DailyLimits`, `PhoneLimits`).
- **Backups:** from format 18. A format 1-17 restore keeps this box's rows, re-attached to the person with the same username.

### app_limits

Each person's minutes a day in one app on their managed phones; that time counts toward the daily limit too.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE; primary key with `package` |
| `package` | TEXT | no | | |
| `label` | TEXT | no | | The app's name as a phone reported it |
| `minutes` | INTEGER | no | | 0 to 1440 |

- **Writers and readers:** `dashboard/services/screen_limits.py` (`AppLimits`, `PhoneLimits`).
- **Backups:** from format 18. A format 1-17 restore keeps this box's rows, re-attached to the person with the same username.

### managed_device_usage

The minutes each managed phone counted in each app on a household day, so a person's limit covers all their phones. Only today and yesterday are kept.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `managed_device_id` | INTEGER | no | | FK `managed_devices(id)` ON DELETE CASCADE; primary key with `day`, `package` |
| `day` | TEXT | no | | `YYYY-MM-DD` in the household time zone |
| `package` | TEXT | no | | |
| `minutes` | INTEGER | no | | |

- **Writers and readers:** `dashboard/services/screen_limits.py` (`PhoneUsage`).
- **Backups:** no: live state.

### time_requests

A child's "Ask for more time" from a managed phone, for the whole phone or one app, on one household day.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |
| `device_id` | INTEGER | no | | FK `devices(id)` ON DELETE CASCADE: the phone that asked |
| `day` | TEXT | no | | `YYYY-MM-DD` in the household time zone |
| `package` | TEXT | yes | NULL | NULL: the whole phone |
| `label` | TEXT | yes | NULL | The app's name |
| `status` | TEXT | no | `'waiting'` | `waiting`, `granted` or `declined` |
| `minutes` | INTEGER | yes | NULL | What was granted |
| `created_at` | TEXT | no | | |
| `decided_at` | TEXT | yes | NULL | |

- **Indexes:** `idx_time_requests_user_day` on `(user_id, day)`.
- **Writers and readers:** `dashboard/services/screen_limits.py` (`TimeRequests`).
- **Retention:** days more than 90 days old are deleted by `dashboard/dns_report_sync.py` `RetentionPruner`.
- **Backups:** no: each lasts a day.

### extra_time

Minutes a parent added to a person's limit for one household day, answering a request or unasked.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |
| `day` | TEXT | no | | `YYYY-MM-DD` in the household time zone |
| `package` | TEXT | yes | NULL | NULL: the whole phone |
| `minutes` | INTEGER | no | | More than 0 |
| `request_id` | INTEGER | yes | NULL | FK `time_requests(id)` ON DELETE SET NULL: the request it answered |
| `created_at` | TEXT | no | | |

- **Indexes:** `idx_extra_time_user_day` on `(user_id, day)`.
- **Writers and readers:** `dashboard/services/screen_limits.py` (`ExtraTime`).
- **Retention:** pruned with `time_requests`, after 90 days.
- **Backups:** no: it lasts a day.

### tunnel_status_history

Each change of a protected device's `tunnel_peers.status`, so the soak can read when and for how long a phone stopped checking in, at home or away. Keyed by device, so it outlives turning protection off and on.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `device_id` | INTEGER | no | | FK `devices(id)` ON DELETE CASCADE |
| `status` | TEXT | no | | The new status |
| `at_home` | INTEGER | no | | 1 when the new status is `vpn_off` (just seen on the home network) or the device's `last_endpoint` was at home (`tunnel.HomeNetwork`: inside `local_network` or the home's public address) at the change |
| `last_handshake_at` | TEXT | yes | NULL | Its last check-in at the change: for Not seen or VPN off, when the silence began |
| `changed_at` | TEXT | no | | Indexed (`idx_tunnel_status_history_changed`) |

- **Writer:** `controller/tunnel_status.py`, in the same transaction as the status change; rows older than 14 days (`HISTORY_DAYS`) are deleted then.
- **Readers:** none in code yet; read it with SQL during the soak.
- **Backups:** excluded (history, not configuration).

### interception_runtime

A singleton row (`CHECK (singleton_id = 1)`) shared by the controller, `nftables-manager` and the dashboard: the desired nftables policy plus each component's health, in separate columns so the writers never clobber each other. There is no seed row; the first writer upserts it.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `singleton_id` | INTEGER | no | | Primary key, always 1 |
| `applied_generation` | INTEGER | no | 0 | Last ARP-worker generation confirmed (`controller/health.report_healthy()`) |
| `mode` | TEXT | no | `stopped` | Controller/ARP pipeline: CHECK `stopped`, `running`, `repair_only`, `fail_open` |
| `last_healthy_at` | TEXT | yes | NULL | Only advanced on a healthy report |
| `fail_open_reason` | TEXT | yes | NULL | |
| `still_intercepting` | INTEGER | yes | NULL | What a `fail_open` `mode` means for the devices: 1 = arp-worker keeps the last targets it was given, 0 = devices go straight to the router, NULL = not known (or `mode` isn't `fail_open`). CHECK 0 or 1. Guard: `tests/test_controller_fail_open_meaning.py` |
| `desired_policy_json` | TEXT | yes | NULL | JSON object with sorted IPv4 lists under `authenticated`, `unauthenticated`, `bypass`, `quarantine`, `bump`, `pin_enforce` (devices that refuse connections DNS didn't give them) and the IPv4 networks of `pin_expected` (the allow-list), plus `"interception_off": true` while interception is turned off from the dashboard, written by `controller/policy_state.write_desired_policy()`. NULL = not computed yet |
| `nft_mode` | TEXT | no | `stopped` | `nftables-manager`: `stopped`, `running`, `fail_open` (CHECK only on a fresh database) |
| `nft_last_healthy_at` | TEXT | yes | NULL | Never advanced by a `fail_open` report |
| `nft_fail_reason` | TEXT | yes | NULL | Also set on a `running` row for an SNAT-only problem, prefixed `snat:` |
| `sni_router_mode` | TEXT | no | `stopped` | sni-router (HAProxy), reported by `controller/sni_router_sync.py`: `stopped`, `running`, `fail_open` |
| `sni_router_last_healthy_at` | TEXT | yes | NULL | |
| `sni_router_fail_reason` | TEXT | yes | NULL | |
| `last_reported_at` | TEXT | yes | NULL | Stamped on every controller report, healthy or not |
| `nft_last_reported_at` | TEXT | yes | NULL | Stamped on every `nftables-manager` report |
| `sni_router_last_reported_at` | TEXT | yes | NULL | Stamped on every sni-router report |

- **Writers:** `controller/health.py` (`report_healthy`, `report_fail_open`, `report_repair_only`, `report_sni_router_healthy`, `report_sni_router_fail_open`, each through `_safe_write()`), `controller/policy_state.py` (`write_desired_policy`), `nftables-manager` (`dbsource.Store.WriteHealth`).
- **Readers:** `dashboard/services/health.py` (`get_runtime_row`: the Health page, sidebar alarm and staleness checks use the `*_last_reported_at` columns), `nftables-manager` (`dbsource.Store.ReadPolicy`: the sets and `interception_off`, parsed once a cycle).
- A missing row or NULL `desired_policy_json` makes `ReadPolicy` return `ErrNoDesiredPolicy`, and `nftables-manager` holds the kernel state instead of applying an empty policy. Guard: `phase3/nftables-manager/internal/dbsource/sqlite_test.go` `TestReadDesiredPolicy_NoRowReturnsErrNoDesiredPolicy`, `TestReadDesiredPolicy_NullColumnReturnsErrNoDesiredPolicy`, `TestReadDesiredPolicy_PopulatesBumpField`.

### dns_pin_expected

DNS-pinned connections' allow-list (Domains → Advanced): destinations that use built-in addresses on purpose, never refused by a device set to block and shown as *expected* in the report.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `cidr` | TEXT | no | | Primary key. An IPv4 network in canonical form, or a bare address for a /32 (how nft lists an interval element) |
| `note` | TEXT | no | `''` | |
| `created_at` | TEXT | no | | |

- **Writer:** `services/dns_pinning.PinBlocking.add_expected()` / `remove_expected()`: public IPv4 only, no host bits, no wider than /8, none overlapping another (nft refuses overlapping intervals), at most 200.
- **Seed:** once per database (`_seed_dns_pin_expected()`, marker `settings.dns_pin_expected_seeded`) with `db.DNS_PIN_EXPECTED_SEED`; an entry the admin deletes stays deleted.
- **Reader:** `controller/policy_state.compute_desired_policy()` (the policy's `pin_expected`) and the Health card's row status.
- **Backups:** from format 14. A format 1-13 restore leaves this box's list as it is.

### nic_live_samples

Live network-card loss monitoring: one row per second while an admin has it on, made from the host diagnostic poller's log by `dashboard/nic_live_recorder.py`.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `second` | TEXT | no | | UTC, `db.now_iso()`'s format; primary key |
| `rx_packets` | INTEGER | no | | Packets received in that second |
| `rx_missed` | INTEGER | no | | The card's `rx_missed_errors` in that second |
| `rx_dropped` | INTEGER | no | | Its `rx_dropped` in that second |

- **Writer:** the recorder only, every 2 seconds while `settings.nic_live_until` is in the future. A second is stored once a later one has a sample, or two seconds after it.
- **Kept 24 hours** after its second, whether monitoring is on or off; the recorder prunes it on every tick.
- Not backed up (`EXCLUDED_TABLES`).

### dns_unpinned

The DNS-pinned-connections report (design): web connections a device opened to an address DNS never gave it, copied from `nftables-manager`'s kernel set `dns_unpinned_v4` (which keeps each for 24 hours after its latest attempt).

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
- **Writer:** `nftables-manager` only (`dbsource.Store.WritePinningReport`, about once a minute): deletes and refills the table in one transaction, together with `settings.dns_pinning_status`; a failed kernel read keeps the previous rows and updates only the status.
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
| `detail` | TEXT | yes | NULL | Optional context: the device's MAC for `captive_portal_login` errors (looked up by `services/devices.failed_login_attempts()`), the missing rules for `sni_router_ech_check` (old rows only) |

- **Index:** `idx_system_events_ts (ts DESC)`.
- **Writer:** `common/system_events.py` (`log_event`, the only INSERT; also `failure_recovery_callbacks()` for periodic loops). After every insert it deletes everything but the newest `_MAX_STORED_EVENTS` (5000) rows, because failed logins make writes partly attacker-controlled; an identical `error` (same source and message) within 600 s is skipped. Guards: `tests/test_system_events.py::test_log_event_prunes_back_down_to_the_cap`, `tests/test_system_events.py::test_an_identical_repeated_error_is_logged_once_per_window`.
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

The people an integration is switched on for. Crunchyroll uses it; YouTube still uses `users.youtube_stage`, and `common/integration_registry.py` hides the difference.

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

The optional YouTube integration end to end is in [YouTube](../features/youtube.md); the Watch page backend is in [Watch backend](../dashboard/watch-backend.md). While `settings.yt_enabled` isn't `1`, none of these tables affects any decision. The per-person switches live on [`users`](#users) (`youtube_stage`, `yt_*` columns).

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
| `banner_url` | TEXT | yes | NULL | Banner on `yt3.ggpht.com` for the Watch page's channel view; NULL = not looked up, `''` = none |
| `include_live` | INTEGER | no | 0 | 1 = its live streams (on air, upcoming, recordings) are on for someone; who is [`yt_live_access`](#yt_live_access). Kept in step by `services/youtube._write_live()`; read by the sync and the live check. Approving never turns it on |

- **Writers:** `dashboard/services/youtube.py` (`add_channel` upsert, `_apply_access`, `set_channel_content`, `set_channel_live`, `remove_channel`, `remove_approvals`, `block` deletes a blocked channel), `controller/yt_sync.py` (`sync_channel`, `sync_once` sets `sync_error`), `dashboard/services/youtube_watch.py` (`channel_videos` fills `banner_url`), `common/backup.py` (`restore_config`).
- **Readers:** `common/yt_policy.py` (`approved_for`, `approved_ids`, `channel_content`), `controller/yt_sync.py` (`sync_once`, `refresh_stale`, `prune`), `dashboard/services/youtube.py`, `dashboard/services/youtube_audience.py`, `dashboard/services/youtube_watch.py`.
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
| `live_state` | TEXT | yes | NULL | CHECK `live`, `upcoming` or `ended` (a past stream's recording); NULL = an ordinary upload. A stream always has `is_short = 0` |
| `live_starts_at` | TEXT | yes | NULL | When the stream started, or is scheduled to |

- **Indexes:** `idx_yt_videos_channel (channel_id, published_at DESC)`; `idx_yt_videos_visible (channel_id, is_short, live_state, embeddable, video_id, published_at, live_starts_at)`, made by `_migrate()` because two of its columns were added later: it answers the Watch page's filter, counts and sort keys and the admin's per-channel counts on its own; `idx_yt_videos_everyone (video_id) WHERE everyone = 1` (a query must say `everyone = 1` as a literal); `idx_yt_videos_synced (last_synced_at)`, for the prune.
- **Writers:** `common/yt_api.py` (`upsert_video`: never touches `everyone`/`approved_at`, keeps a known `is_short` and `description`), `controller/yt_sync.py` (`sync_channel`, `refresh_stale` marks vanished videos `embeddable = 0`, `prune`), `dashboard/services/youtube.py` (`_apply_access`, `remove_video`, `_unapprove_video`, `remove_approvals`), `dashboard/services/youtube_watch.py` (`video_description`), `common/backup.py` (`restore_config`).
- **Readers:** `common/yt_policy.py` (`decide_video`), `common/yt_api.py` (`resolve_video`), `controller/yt_sync.py`, `dashboard/services/youtube.py`, `dashboard/services/youtube_audience.py`, `dashboard/services/youtube_watch.py`.
- `yt_sync.prune()` deletes a row only when it isn't directly approved, its channel isn't approved, and it wasn't synced for 30 days.

### YouTube approval scope

`yt_channel_users`, `yt_channel_groups`, `yt_channel_devices`, `yt_video_users`, `yt_video_groups` and `yt_video_devices`: who a channel or a directly approved video is for. Same four-axis shape as the domain grants (`yt_policy.SCOPE`, a `curated_scope.CuratedScope`, maps them).

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `channel_id` / `video_id` | TEXT | no | | FK `yt_channels(channel_id)` / `yt_videos(video_id)` ON DELETE CASCADE |
| `user_id` / `group_id` / `device_id` | INTEGER | no | | FK to `users` / `groups` / `devices`, ON DELETE CASCADE |

- **Constraints:** `UNIQUE(channel_id, <target>_id)` and `UNIQUE(video_id, <target>_id)`.
- **Writers:** `dashboard/services/youtube.py` (`_apply_access` replaces a target's scope), `common/backup.py` (`restore_config`). **Readers:** `common/yt_policy.py` (`approved_for`, `approved_ids`), `dashboard/services/youtube.py` (`_access_map`), `dashboard/services/youtube_audience.py`, `controller/yt_sync.py` (the `_DIRECT_VIDEOS` subquery), `common/backup.py`.
- Guard: `tests/test_db_youtube_schema.py::test_deleting_a_channel_cascades_its_scope_rows`.

### yt_channel_backfill

Where the catalogue sync got to while loading an approved channel's older videos, one row per kind. No row means loading hasn't started; channels approved before this table existed start on their next sync.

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

### yt_live_access

Who a channel's live streams are on for: the `live` kind of `yt_policy.SCOPE`, with the same shape as a channel's own approval. A stream plays only where both the channel and its live streams are on (`yt_policy.channel_includes_live()`). No row = off for everyone.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `channel_id` | TEXT | no | | Primary key; FK `yt_channels(channel_id)` ON DELETE CASCADE |
| `everyone` | INTEGER | no | 0 | 1 = on for everyone who has the channel |
| `approved_at` | TEXT | yes | NULL | |

`yt_live_users` (`channel_id`, `user_id`), `yt_live_groups` (`channel_id`, `group_id`) and `yt_live_devices` (`channel_id`, `device_id`) hold the scope, each UNIQUE per pair, FKs ON DELETE CASCADE to `yt_live_access` and to the user, group or device.

- **Writers:** `dashboard/services/youtube.py` `_write_live()` (from `set_channel_live`, `set_person_live`, `add_channel` with `include_live`, `decide_request` `approve_live`); `common/db.py` `live_access_from_include_live()` (the one-time upgrade, and a restore of a backup older than format 10); `common/backup.py`.
- **Readers:** `common/yt_policy.py` (`channel_includes_live`, `approved_ids(conn, "live", ...)`), `dashboard/services/youtube.py` (`view`, `person_live`), `dashboard/services/youtube_watch.py`, `dashboard/services/youtube_audience.py` (`people_with`).

### yt_live_checks

A kid's on-request look for a channel's live streams: one row per look that called YouTube, for the per-person cap (`youtube_watch.LIVE_LOOKS_PER_DAY`); a look in the last 5 minutes by anyone is reused instead. Rows over two days old are deleted at the next look. Not in the backup.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `user_id` | INTEGER | yes | NULL | FK `users(id)` ON DELETE CASCADE |
| `device_id` | INTEGER | yes | NULL | FK `devices(id)` ON DELETE CASCADE |
| `channel_id` | TEXT | no | | |
| `checked_at` | TEXT | no | | |

- **Index:** `idx_yt_live_checks (channel_id, checked_at)`.

### yt_channel_live

A channel's live streams, read from its `UULV...` playlist only while `yt_channels.include_live` is on (on for someone). One row per channel; no row means loading hasn't started.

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
- **Access:** through `yt_policy.BLOCKED` (`common/curated_tables.py` `BlockList`): written by `dashboard/services/youtube.py` (`block`, `unblock`), read by `yt_policy` (`blocked_ids`, `blocked_by_parent`, `NOT_BLOCKED_SQL`) and `youtube.view`.
- **Writers:** `dashboard/services/youtube.py` (`block`: also deletes a blocked channel's approval, unapproves blocked videos and declines pending requests for them; `unblock`), `common/backup.py` (`restore_config`, format 5 only).
- **Readers:** `common/yt_policy.py` (`blocked_ids`, `blocked_by_parent`, `NOT_BLOCKED_SQL` used by the Watch-page queries), `dashboard/services/youtube.py` (`view`).

### yt_user_removed

What a kid took off their own Watch page: a tidy-up, not a restriction. The approval, other people's pages and the proxy are unaffected.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |
| `kind` | TEXT | no | | CHECK `video`, `channel`. `channel` = an approved channel; `video` = a directly approved video, or one video of an approved channel |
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
| `kind` | TEXT | no | | CHECK `video`, `channel`, `live` (all live streams from the channel in `target_id`). Widening the CHECK rebuilt the table once (`db._migrate_yt_live_requests()`) |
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
| `declined_by_block` | INTEGER | no | 0 | 1 = declined because a parent blocked the video or channel, not by answering the request |
| `live_state` | TEXT | yes | NULL | A request for one stream: `live` or `upcoming` when asked; NULL for an ordinary video or a recording |
| `live_starts_at` | TEXT | yes | NULL | That stream's start |
| `expired` | INTEGER | no | 0 | 1 = an upcoming stream's request nobody answered lapsed a day after its start (`youtube_watch.expire_stream_requests()`); status `declined`, no note |

- **Index:** `idx_yt_requests_status (status, created_at DESC)`.
- **Writers:** `dashboard/services/curated_requests.py` over `youtube_watch.REQUESTS` (`create`, `cancel` deletes a pending one, `dismiss`, `dismiss_answered`, `answer`), called from `youtube_watch.py` and `youtube.py` (`decide_request`); `dashboard/services/youtube.py` (`block`), `controller/yt_sync.py` (`prune` deletes decided requests after 30 days).
- **Readers:** `dashboard/services/curated_requests.py` (`parent_list`, `pending_count`, `open_request`, `DeclineHistory`, `pending`, `own_list`, `_own`), called from `youtube.py` and `youtube_watch.py`.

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
- **Writer:** `dashboard/services/youtube_watch.py` (`record_event` through `yt_policy.WATCH_LOG`, a `curated_tables.WatchLog`, which also updates `yt_watch_progress` and, for `unapproved`, logs `yt_unapproved_play`). Pruned after 30 days by `controller/yt_sync.py` (`prune`). Nothing reads it in the application.

### yt_watch_progress

Where each person got to in each video and their watch history.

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

A kid's favorite videos, listed only while the video is still playable for them.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `user_id` | INTEGER | no | | FK `users(id)` ON DELETE CASCADE |
| `video_id` | TEXT | no | | |
| `created_at` | TEXT | no | | |

- **Primary key:** `(user_id, video_id)`.
- **Writer:** `dashboard/services/youtube_watch.py` (`set_favorite`). **Readers:** `dashboard/services/youtube_watch.py` (`_favorites`, `_add_progress`).

### yt_searches

Every Watch-page search, and every video looked up for a link pasted on the Kids Check page. `live` and `link` rows count against a person's daily cap.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | rowid | Primary key |
| `ts` | TEXT | no | | |
| `quota_day` | TEXT | no | | Pacific-time date the Data API quota resets on (`yt_api.quota_day()`), `YYYY-MM-DD` |
| `user_id` | INTEGER | yes | NULL | Soft reference |
| `device_id` | INTEGER | yes | NULL | Soft reference |
| `query` | TEXT | no | | As typed, cut to `MAX_QUERY_LEN` (100) |
| `normalized_query` | TEXT | no | | |
| `source` | TEXT | no | | CHECK `live` (a Data API call), `cache` (same query within 24 h), `saved` (saved results while live search isn't possible), `link` (a pasted link's video looked up; `query` and `normalized_query` are its id; added by `_migrate_yt_search_links()`) |
| `result_count` | INTEGER | no | 0 | |

- **Index:** `idx_yt_searches_user_day (user_id, quota_day, source)`.
- **Writer:** `dashboard/services/youtube_watch.py` (`youtube_search`, `_look_up_link`). **Readers:** `dashboard/services/youtube_watch.py` (`live_searches_today`, `todays_searches`), `dashboard/services/youtube.py` (`_people`). Pruned after 30 days.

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
- **Access:** through `yt_api.CALLS` (`common/curated_tables.py` `ApiCallLog`). **Writer:** `common/yt_api.py` (`_record`, from `call()`). **Readers:** `common/yt_api.py` (`units_used` sums non-search units, `searches_used` sums search units), `dashboard/services/youtube.py` (`usage`). Pruned after 30 days by `controller/yt_sync.py`.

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
| `admin_peer_id` | INTEGER | yes | NULL | FK `admin_peers(id)` ON DELETE CASCADE. The admin phone a session was started from over the tunnel; NULL at home. Such a session works only from that phone, with idle 30 min (`REMOTE_IDLE_TIMEOUT`) and absolute 12 h (`REMOTE_ABSOLUTE_LIFETIME`) |
| `away_at` | TEXT | yes | NULL | When a phone's session was first used away from home (`admin_sessions.mark_away()`); the admin is alerted then, once per session |

- **Index:** `idx_admin_sessions_last_seen (last_seen_at)`, `idx_admin_sessions_peer (admin_peer_id)` (made in `_migrate()`, after the column).
- **Writers:** `dashboard/admin_sessions.py` (`create` deletes expired rows and keeps the newest `MAX_SESSIONS` (50); `lookup` deletes an expired row and touches `last_seen_at`; `revoke`; `revoke_all`). `dashboard/services/settings_accounts.py` calls `revoke_all()` on an admin password change (keeping the changer's session) and on a restore that changes the admin login (all sessions).
- **Reader:** `dashboard/admin_sessions.py` (`lookup`), called by `dashboard/dashboard.py` (`_current_admin_session()` for the JSON API).

### admin_peers

The admin's phones that may manage OptiGate from away from home over the away-from-home tunnel (design). Not a kind of `tunnel_peers` row: an admin phone is not a device, is never filtered, and reaches only the dashboard.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | INTEGER | no | | Primary key |
| `name` | TEXT | no | | Shown in Events ("from Sam's phone"); never in an ntfy alert |
| `address` | TEXT | no | | UNIQUE. Fixed address inside the tunnel range, from the top down |
| `public_key` | TEXT | no | | UNIQUE. The phone's VPN key; the private key is shown once and never stored |
| `created_at` | TEXT | no | | |
| `last_handshake_at`, `last_endpoint` | TEXT | yes | NULL | From `tunnel-manager`, as for `tunnel_peers` |
| `last_sign_in_at` | TEXT | yes | NULL | The last dashboard sign-in from the phone |

- **Writers:** `common/tunnel.py` (`create_admin_peer` takes addresses from the top of the range and refuses a key any device or phone holds; `replace_admin_key` also ends the phone's sessions; `delete_admin_peer`, `delete_all_admin_peers`), called by `dashboard/services/admin_phones.py`; `dashboard/services/remote_admin.py` (`RemoteActivity.signed_in` sets `last_sign_in_at`); `phase3/tunnel-manager` (`last_handshake_at`, `last_endpoint`). `common/tunnel.py`'s device allocation skips admin phones' addresses.
- **Readers:** `dashboard/services/remote_admin.py` (`caller`, from `dashboard/webapi/guards.py`: the phone and whether `last_endpoint` is on the home network); `dashboard/services/admin_phones.py`; `phase3/tunnel-manager` (`internal/store`, only while `admin_tunnel_enabled` is 1; a row sharing a device's address or key is left out).
- **Backup:** excluded (`common/backup.py` `EXCLUDED_TABLES`): a way in is never carried by a file.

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

- **Writers:** `common/category_catalog_sync.py` (`sync_category_catalog` replaces the whole table in one `BEGIN IMMEDIATE`; run daily by the dashboard's `category_catalog_sync.start()` thread and on demand by `services/settings_cards.CatalogCard.refresh()`), `db._migrate_locked()` (bootstrap from `common/data/v2fly_category_catalog.tsv`, 116 rows, only while the table is empty).
- **Readers:** `dashboard/services/categories.py` (`catalog_combo`), `dashboard/services/settings_cards.py` (`CatalogCard.view`).

### service_catalog

The blocked-services list ([Blocked services](../features/blocked-services.md)): downloaded by the controller with the filter lists, replaced whole by each download that passes the checks, never backed up. Nothing references it by foreign key; `categories.service_id` names a row by id, and a service category outlives its row.

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | TEXT | no | | Primary key. `[a-z0-9_]{1,64}` |
| `name` | TEXT | no | | 1 to 100 printable characters |
| `group_id` | TEXT | no | | The list's group, `[a-z0-9_]{1,64}` |
| `rules_json` | TEXT | no | | The service's rules as listed, a JSON list of texts; `service_catalog.ServiceRule` reads them as category entries |

- **Writers:** `common/service_catalog.py` (`ServiceCatalogStore.replace`: one transaction, with the two settings below).
- **Readers:** `common/service_catalog.py`, `common/service_categories.py` (`refresh`), `controller/dns_rules.py` (`CategoryRules`, for each service's answer), `dashboard/services/blocked_services.py`, `dashboard/services/categories.py` (`service_json`).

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
| `admin_username` | seeded from `DASHBOARD_USER`, else `admin` | text | Dashboard admin login name | `dashboard.bootstrap_admin()`, `services/settings_accounts.AdminLogin.update()` | `webapi/auth_routes.py` (the sign-in and `GET /auth/session`) |
| `admin_password_hash` | seeded from `DASHBOARD_PASSWORD`, else a generated password printed once to the log | PBKDF2 hash (`common/auth.py`) | Admin password | same | same |
| `local_network` | seeded from `LOCAL_NETWORK` (`192.168.1.0/24`) by both `bootstrap_admin()` and `proxy/entrypoint.sh` | space-separated IPv4 CIDRs, normalized by `services/settings_cards.LocalNetwork`; `""` disables the LAN check | The LAN | `services/settings_cards.NetworkCard.update()` | `matching.ip_in_configured_lan()`, `identity.record_binding()`, `controller/network_sweep.py`, `controller/main.py`, `services/devices.py`, `nftables-manager` `ReadSNATSettings` (SNAT scope and the unseen-sender LAN set) |
| `block_page_mode` | seeded `terminate` by `proxy/entrypoint.sh` | `terminate` or `redirect` | Whether a denied splice connection is bumped to show a block page | `services/settings_filtering.FilteringSettings.update()` | `sni_helper.handle_block_page()` |
| `safesearch_enabled` | seeded `0` | `0`/`1` | The household SafeSearch switch | `FilteringSettings.update()` | `controller/dns_policy.py` `PolicyCompiler._safesearch()`, `services/users.user_detail()` |
| `safesearch_engines` | unset = every engine | comma-separated engine ids in table order; `""` = none | Engines SafeSearch covers | `services/settings_filtering.FilteringSettings.update()` | `common/safesearch_table.SafeSearchTable.enabled_engine_ids()` |
| `household_time_zone` | `UTC` (seeded only when `HOUSEHOLD_TIME_ZONE` is set) | IANA name | Display zone and the zone new schedules start with | `services/settings_cards.HouseholdCard.update()` | `services/timefmt.household_tz()`, `webapi/meta.py`, `dashboard/schedule_coverage.py` |
| `optigate_hostname_prefix` | `optigate` | DNS label | First label of the troubleshooting address; `.home` is fixed (`db.optigate_hostname()`) | `HouseholdCard.update()` | `db.optigate_hostname()`, `common/optigate_rewrite.py`, `dashboard/block_page_server.py`, `watch_origin.canonical_watch_origin()` |
| `device_stale_days` | `""` (off) | integer days 1 to 3650 or `""` | Threshold for the outdated-device cleanup | `services/settings_cards.StaleDevicesCard.set_days()` | `services/settings_cards.StaleDevicesCard.cleanup()` |
| `network_sweep_enabled` | `1` | `0`/`1` | Active subnet discovery sweep on/off | `NetworkCard.update()` | `controller/network_sweep.py` (`_enabled`) |
| `network_sweep_interval_minutes` | `60` | integer ≥ 1 | Sweep interval | `NetworkCard.update()` | `controller/network_sweep.py` (`_interval_seconds`) |
| `arp_stall_detector_enabled` | seeded `1` | `0`/`1` | ARP stall detector on/off | `NetworkCard.update()` | `controller/arp_stall_detector.py`, `services/health.py` |
| `snat_enabled` | seeded `0` | exactly `1` = on | Masquerade intercepted LAN-to-WAN traffic | `NetworkCard.update()` | `nftables-manager` `ReadSNATSettings` |
| `show_region_specific_categories` | `0` | `0`/`1` | Show region-specific `category_catalog` entries | `services/settings_cards.CatalogCard.set_region_specific()` | `services/categories.py` |
| `deleted_category_names` | `[]` | JSON list of names | Starter categories the admin deleted, so seeding doesn't bring them back | `db.add_deleted_category_name()` | `db.get_deleted_category_names()` (`seed_defaults.seed()`) |
| `dns_pinning_mode` | `off` | `off` or `report` | DNS-pinned connections reporting | `services/health.set_dns_pinning_mode()` | `nftables-manager` `ReadPinningMode`, `services/health.dns_pinning_view()` |
| `ui_default` | — | `legacy` or `spa` | **Retired**: chose the classic or new interface until the classic one was removed in 2.0. An older database may still hold the row; nothing reads it and backups leave it out (`EXCLUDED_SETTINGS`) | — | — |
| `dns_upstream_mode` | `forward` | `forward` or `recursive` | Technitium forwards lookups or resolves recursively | `dashboard/services/settings_dns.py` `ResolverCard.update()` (through `dns_resolver.ResolverSettings.save()`) | `controller/technitium_sync.py` via `ResolverSettings.load()` |
| `dns_forwarders` | `["https://dns10.quad9.net/dns-query (9.9.9.10)"]` | JSON list of forwarders in their protocol's form (`common/dns_resolver.py`) | where Technitium forwards | same | same |
| `dns_forwarder_protocol` | `Https` | `Https`, `Tls`, `Udp`, `Tcp`, `Quic` | the forwarders' protocol | same | same |
| `dns_dnssec_validation` | `1` | `1`/`0` | Technitium validates DNSSEC | same | same |
| `dns_backup_resolver` | `["cloudflare", "google"]` | JSON list of preset ids (`quad9`, `cloudflare`, `google`), `[]` for none | The backup resolvers the DNS App asks, all at once, only when Technitium's own lookup fails; a damaged row reads as the default | `ResolverCard.update()` (through `dns_resolver.BackupResolver.save()`) | `controller/dns_policy.py` via `BackupResolver.load()`, `services/settings_dns.ResolverCard.view()` |
| `dns_aaaa_filter` | `1` (on) | `0`/`1` | Withhold AAAA answers from the policy's devices while an A record exists | `services/settings_dns.ProtectionsCard.update()` | `controller/dns_policy.py`, `services/settings.SettingsPage.view()` |
| `dns_rebinding_protection` | `1` (on) | `0`/`1` | DNS rebinding protection for every non-box client | same | same |
| `dns_rebinding_allowed` | `[]` | JSON list of lower-case names, at most 50 | Names (and every name under them) allowed to answer with home-network addresses | same | same |
| `tunnel_enabled` | absent (off) | `1` = on | Protection away from home, household switch. While off, no reader treats any address as a tunnel peer | Integrations > Away from home | `common/tunnel.py` (`enabled()`, `configured_range()`) |
| `tunnel_range` | absent = `10.214.0.0/24` | one RFC 1918 IPv4 network, /16 to /29, overlapping neither `local_network` nor Docker's 172.16.0.0/12 (`tunnel.parse_range()`) | The tunnel's addresses; the box takes the first host. A stored value tunnel-manager's `checkRange` would refuse reads as off in Python too (`tunnel.configured_range()`) | Integrations > Away from home (refused while a device is protected); `NetworkCard.update()` refuses a `local_network` that overlaps it | `common/tunnel.py` |
| `tunnel_endpoint` | absent (no QR code can be made) | `host:port`, the host a public name or IPv4 address, the port 1-65535 (default 51820) (`tunnel.parse_endpoint()`) | Where phones reach the box: the home connection's public name and the router's forwarded UDP port; written into each QR code | Integrations > Away from home | `common/tunnel.py` (`endpoint()`), `services/away_from_home.py` |
| `tunnel_asleep_minutes` | absent = `60` | whole minutes, 15 to 1440; anything else reads as 60 | How long a tunnel peer whose last check-in came from the home network may stay quiet before it is Not seen and alerts; until then it shows VPN off (asleep at home). The same window decides whether a silent peer is at home at all: one of its bindings must have been confirmed on the LAN (`last_confirmed_at`, not `last_seen_at`, which a stale neighbour entry keeps renewing) within it (`controller/tunnel_status.py`) |
| `tunnel_not_seen_minutes` | absent = `15` | whole minutes, 5 to 1440; anything else reads as 15 | How long a tunnel peer goes without a handshake before it is Not seen and the parents are alerted | Integrations > Away from home | `tunnel.not_seen_minutes()` (`controller/tunnel_status.py`) |
| `ntfy_server` | absent = `https://ntfy.sh` | an `http`/`https` URL | The ntfy server for the parents' push alerts | Integrations > Away from home | `common/ntfy_sender.py` |
| `ntfy_topic` | absent (alerts off) | `enc:v1:...`, encrypted by `common/stored_secrets.py` (secret); 1-64 letters, digits, `_`, `-` | The household's ntfy topic | Integrations > Away from home | `NtfySender.from_settings()` |
| `ntfy_token` | absent | `enc:v1:...`, encrypted by `common/stored_secrets.py` (secret) | The ntfy access token, sent as a bearer token | Integrations > Away from home | `NtfySender.from_settings()` |
| `ddns_token` | absent (no updates) | `enc:v1:...`, encrypted by `common/stored_secrets.py` (secret); printable ASCII, 16-128 characters, no spaces | The deSEC token that keeps the endpoint's name pointing at the home | Integrations > Away from home | `controller/ddns_sync.py` |
| `ddns_status` | absent (never checked) | JSON: `name`, `address`, `updated_at`, `checked_at`, `error` | What the last address check found; status, not backed up | `controller/ddns_sync.py`; cleared when the token is saved | the Away from home page |
| `home_address_status` | absent (never checked) | JSON: `own` (the endpoint's address while it was the home's), `seen` (a different one seen once), `checked_at`, `alert_due` (bool) | What the last look at the home's address found; status, not backed up | `controller/home_address.py`; `checked_at` cleared when a parent changes the endpoint | the same, and the Away from home page |
| `safety_alert_last_number` | absent (none yet) | a whole number | The highest safety alert number used; never backed up, so a restore can't set it back | `AlertNumbers`, as an alert is kept | `AlertNumbers` |
| `tunnel_box_key` | absent | `enc:v1:...`, encrypted by `common/stored_secrets.py` (secret) | The box's private VPN key (Curve25519, base64); made the first time the controller finds the feature on, and written for the tunnel service to `/tunnel/box.key`, mode 0600, while it stays on | `tunnel_key.BoxKey.ensure()` (controller, `tunnel_key_file.py`) | `BoxKey.private_key()`, `public_key()` |
| `yt_enabled` | absent (off) | `1` = on | YouTube integration household switch | `services/youtube.set_enabled()` | `integration_registry.enabled()` |
| `kids_alerts` | `0` | `1` = on | Alerts on the children's devices, household switch; off deletes every `push_subscriptions` row | `services/kids_alerts.AlertSwitches.update()` | `AlertSwitches`, `kids_page.py` (the worker answers 404 while off), `alert_sender.py` |
| `kids_alerts_text` | `title` | `title` or `generic` | What an alert's lock-screen text says: the approved thing's title, or "Something new is ready for you" | same | `alert_sender.AlertMessage` |
| `kids_alerts_vapid_key` | absent | `enc:v1:...`, encrypted by `common/stored_secrets.py` (secret; never sent to a browser, only its public half) | The VAPID key alerts are signed with; made the first time alerts are switched on | `services/kids_alerts.AlertKey.ensure()` | `AlertKey.get()` |
| `crunchyroll_enabled` | `0` on a fresh install; `1` on an upgrade that already used Crunchyroll (`db._adopt_crunchyroll_switch()`) | `1` = on | Crunchyroll integration household switch | `integration_switch.set_enabled()`, `adopt_restored_rows()` | `integration_registry.enabled()` |
| `yt_api_key` | absent | `enc:v1:...`, encrypted by `common/stored_secrets.py` (secret; never sent to a browser) | YouTube Data API key | `services/youtube.set_api_key()`, `clear_api_key()` | `yt_api.api_key()` |
| `yt_quota_daily_limit` | `10000` (100..1,000,000) | integer | Daily API units for everything but searches | `services/youtube.update_settings()` | `yt_policy.int_setting()` |
| `yt_search_quota_daily` | `100` (1..100,000) | integer | Daily search allowance | same | same |
| `yt_sync_interval_hours` | `3` (1..24) | integer | Catalogue sync interval | same | `controller/yt_sync.py` |
| `yt_search_retention_days` | `5` (1..30) | integer | How long saved search results are kept | same | `controller/yt_sync.prune()` |
| `yt_category_skips` | `[]` | JSON list of category ids | The categories a parent unticked on Integrations > YouTube: they don't block YouTube's own domains on the Watch page for switched-on people (`common/integration_categories.py`) | `services/youtube.set_categories()` | `CategoryScope` (`yt_block`, `dns_rules`, `kid_home`) |
| `yt_channel_video_limit` | `5000` (200..20,000) | integer | Most videos of one kind (regular or Shorts) the sync loads from a channel's back catalogue; new uploads still arrive past it | same | `controller/yt_sync._video_limit()`, `services/youtube.view()` |

### State keys (not backed up)

| Key | Format | Meaning | Written by | Read by |
|---|---|---|---|---|
| `filter_lists_rewrite_scope` | `own` (default) or `all` | the Filter lists card's Custom answers from | `services/filter_lists.py`, `backup.restore_config()` | `controller/dns_policy.py` (`policy.json` `rewrite_scope`) |
| `category_fetch_run_now_requested_at` | timestamp | A full pass over every subscribed category is wanted: after a restore (`category_fetch.request_sync()`) | `backup.restore_config()` | `category_fetch.run_loop()` (`FetchSchedule`), `category_fetch.sync_pending()` for Health, `services/categories.sync_all()` |
| `category_fetch_run_now_answered` | timestamp | The request value the last full pass answered, failed lists or not; Health stops saying the lists are downloading | `category_fetch.answer_request()` (the controller's loop, `services/categories.sync_all()`) | `category_fetch.sync_pending()` |
| `dns_pin_expected_seeded` | `"1"` | The DNS-pinning allow-list's starting entries were added once, so one the admin deletes stays deleted | `db._seed_dns_pin_expected()` | the same |
| `filter_lists_run_now_requested_at` | timestamp | the Filter lists card's and the Services card's Update now, and every list change | `services/filter_lists.py`, `services/blocked_services.py`, `backup.restore_config()` | `controller/filter_lists_sync.py` (also downloads the service list) |
| `service_catalog_updated_at`, `service_catalog_error` | timestamp, text | When the blocked-services list was last stored; why the last download failed (cleared by the next good one, at most 500 characters). Not backed up | `common/service_catalog.py` | `services/blocked_services.py` |
| `secret_key` | hex | Flask's old session-signing key: no longer made or read; installs from before still hold the row, which backups never export | none now | none |
| `dns_pinning_status` | JSON (`mode`, `learner_alive`, `replies`, `addresses`, `failures`, `snapshot_error`, `at`) | `nftables-manager`'s pinning status | `dbsource.Store.WritePinningReport` | `services/health.dns_pinning_view()` |
| `household_paused_at` | timestamp | "Pause the whole house" is on, so new devices are paused too | `services/devices.pause_all()`; deleted by `resume_all()` | `db.household_paused()` (`controller/policy_state.py`, captive portal), `services/devices.py` |
| `household_pause_exempt_device_id` | device id or `""` | The device that clicked Pause stays online | `pause_all()`; deleted by `resume_all()` | `controller/policy_state.py` |
| `interception_off` | JSON (`at`, `until` or null, `by`) | Interception turned off from the dashboard; absent while on | `services/health.turn_interception_off()`; deleted by `turn_interception_on()` and, once a timed off ends, by the controller (`interception_off.end_if_due()`) | `common/interception_off.read()` (`controller/desired_state.py`, `run_cycle()`, `services/health.py`) |
| `migration_gh45_curated_allowlist_grants` | timestamp | One-time migration marker | `db._migrate_curated_allowlist_grants()`; deleted and re-run by `restore_config()` | same |
| `migration_retired_dns_settings` | timestamp | One-time migration marker | `db._delete_retired_dns_settings()` | same |
| `allowlist_groups_migrated` | `1` | One-time migration marker | `db._migrate_allowlist_notes_to_groups()` | same |
| `seeded_crunchyroll_paths` | JSON list | Crunchyroll path rules this install has been given | `integration_switch._ensure_defaults()` | same |
| `seeded_ai_site_domains` | JSON list | AI-category domains already seeded | same | same |
| `cr_resolver_last_error` | `<timestamp> <error>`, max 500 chars | Last Crunchyroll resolver failure, shown on Activity | `series_resolve._record_resolver_error()`; deleted by `_clear_resolver_error()` | `services/report.py` |
| `network_sweep_last_run_at` | timestamp | Sweep status | `controller/network_sweep.py` | `services/settings_cards.py` |
| `network_sweep_last_host_count` | integer | Sweep status | same | same |
| `network_sweep_run_now_requested_at` | timestamp | The Settings page's Run now press | `services/settings_cards.NetworkCard.run_sweep()` | `controller/network_sweep.py` |
| `nic_health_baseline` | JSON | The Health page's counter reset point | `services/health.reset_nic_baseline()` | `services/health.get_nic_baseline()` |
| `nic_live_until` | ISO | When live network-card monitoring switches itself off; on while it is in the future | `services/nic_live.NicLiveMonitor.turn_on()` / `turn_off()` | `nic_live_recorder.monitoring_on()` |
| `nic_live_started_at` | ISO | When it was last turned on | `NicLiveMonitor.turn_on()` | `NicLiveMonitor.view()` |
| `access_log_dropped_rows` | integer | Activity rows the helpers' log writers dropped (full queue or a failed batch); every helper process adds to it | `common/access_log_writer.AccessLogWriter` | `services/health.py` |
| `access_log_dropped_at` | ISO time | When a row was last dropped | same | same |
| `sni_router_stat_squid_backend` | integer | HAProxy session counter for the Squid backend | `controller/sni_router_sync._capture_backend_stats()` | `services/health.py` |
| `sni_router_stat_direct_backend` | integer | HAProxy session counter for the direct backend | same | same |
| `sni_router_left_out_rules` | text | The site rules sni-router's list leaves out; deleted when there are none | `sni_router_sync._record_left_out()` | `services/health.py` |
| `sni_router_relay_problem` | text | Why sni-router can't relay to Squid; deleted when fixed | `sni_router_sync._record_relay_problem()` | `services/health.py`, `dashboard.py` |
| `yt_quota_exhausted_day` | Pacific date | Google refused for quota today; no non-search calls until the reset | `yt_api.mark_exhausted()` | `yt_api.is_exhausted()` |
| `yt_search_exhausted_day` | Pacific date | Same for searches | `yt_api.mark_exhausted(search=True)` | `yt_api.is_search_exhausted()` |
| `yt_quota_alert_level` | `<quota day>:<flags>` (`s`, `u`) | Which quota warnings were already logged today | `controller/yt_sync.check_quota_alerts()` | same |
| `yt_sync_run_now_requested_at` | timestamp | A requested catalogue sync | `services/youtube._request_sync()`, `request_sync()` | `controller/yt_sync.py` |
| `yt_live_checked_at` | timestamp | When the live check last ran | `controller/yt_live.py` | `controller/yt_live.py` |
| `yt_live_check_requested_at` | timestamp | The Watch page's "Check for live streams": the check runs after 5 minutes instead of 15 | `services/youtube_watch.py` (the request, within its limits) | `controller/yt_live.py` |
| `yt_last_sync_at` | timestamp | Last catalogue sync | `yt_sync.sync_once()` | `services/youtube.py` |
| `yt_last_sync_error` | text, max 300 chars | First error of the last sync; deleted after a clean one | `yt_sync.sync_once()` | `services/youtube.py` |
| `yt_key_check` | JSON `{of, worked, at}` | How Google took the last request, and a fingerprint of the key it was sent with | `common/credential_check.py` (`yt_api.KEY_CHECK`) | `services/youtube.py` |
| `dns_policy_version` | SHA-256 hex | Version of the policy.json the controller last wrote; compared with the DNS App's status.json | `controller/dns_policy.DnsPolicySync` | `common/dns_status.py`: the dashboard's DNS server card and the controller's `dns_server` watch |
| `dns_server_alert` | JSON `{problem, message, since}` | The Technitium-trouble alert, while Technitium is in trouble; deleted when it clears | `controller/technitium_sync.TroubleAlert` | `common/technitium_alert.Alert.stored()`: Health's DNS area |
| `technitium_versions` | JSON object | The Technitium releases the controller found (version, tags' commits, known values) | `controller/technitium_versions.VersionCatalog` | `services/technitium_versions.py` |
| `technitium_versions_checked_at`, `technitium_versions_error` | timestamp, text | When the release list was last read; why the last read failed | same | same |
| `technitium_versions_check_requested_at` | timestamp | Check for versions was pressed | `services/technitium_versions.request_check()` | `technitium_versions.CatalogSchedule` |
| `technitium_version_requested` | JSON object | The admin's switch request: `{id, version, from_source, requested_at, by}` | `services/technitium_versions.request_switch()` | `technitium_switch.JobIntake` |
| `technitium_version_status` | JSON object | The switch job and what the versions volume reports, mirrored by the controller | `technitium_switch.SwitchMemory` | `common/dns_versions.VersionStatus`: the Settings card, Health's DNS server card |
| `technitium_version_hashes` | JSON object | Release-archive checksums recorded at each unknown release's first download | `technitium_switch.BuildStage` | same |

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
| `category_domains.source` (CHECK) | `subscription` | Fetched from `categories.subscription_url`; each sync applies the difference from the stored list in 5,000-row transactions (`common/category_list_store.py`) |
| | `manual` | Added by an admin or the seed; never touched by a sync |
| `device_bindings.source` (CHECK) | `rtnetlink` | Kernel neighbor events (`controller/rtnetlink_listener.py`) |
| | `snapshot` | Periodic neighbor-table poll (`controller/discovery.py`) |
| | `adguard` | DNS lookups refreshing an existing binding: the DNS App's events (`identity.touch_binding_by_ip()`); the name is kept from AdGuard's query log |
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
| Category schedule | `lockout_all = 0`, rows in `schedule_categories` | Blocks those categories at DNS for its targets (`controller/dns_rules.CategoryRules`) |
| Lockout schedule | `lockout_all = 1` | No internet at all for its targets (QUARANTINE overlay in `controller/policy_state.py`) |
| Fallback | `is_fallback = 1` | Active only inside its windows while none of the target's regular schedules is active (`schedule_eval.schedule_is_active_for_target()`) |
| Global | `is_global = 1` | Applies to everyone; otherwise `schedule_users` / `schedule_groups` / `schedule_devices` |
| Override | a `schedule_overrides` row | The named schedule is forced active for that target until `expires_at`; the target's other schedules are forced inactive |

### Event sources and types

`system_events.severity` (CHECK): `error` (one row per failure occurrence, identical repeats suppressed for 600 s), `recovery` (the first success after a run of failures), `info` (rare one-off events only).

| `system_events.source` | Written by | Severities |
|---|---|---|
| `discovery`, `rtnetlink_listener`, `sni_router_sync`, `technitium_sync`, `dns_policy`, `filter_list_fetch`, `newcomers`, `move_verifier`, `active_scan`, `category_fetch`, `network_sweep`, `yt_sync`, `gateway_keepalive`, `mdns_lookup`, `arp_stall_detector` | `controller/main.py` (`_events()` around each periodic loop, via `system_events.failure_recovery_callbacks()`) | error, recovery (`rtnetlink_listener` reports errors only) |
| `dns_server` | `controller/technitium_sync.py` (`ApiBindWatch`: Technitium's API listens beyond 127.0.0.1 / is back on it; `DnsServerWatch`: the DNS server stops filtering as the controller intends / all clear) | error, recovery |
| `dns_version` | `controller/technitium_switch.py` (`VersionEvents`: each step of a Technitium version switch; a rollback Technitium's container did on its own; `run_loop` failures) | error, info, recovery |
| `controller_heartbeat` | `controller/main.py` (`_on_heartbeat_error`) | error |
| `arp_stall` | `controller/arp_stall_detector.py` | error, recovery |
| `mac_spoof` | `controller/move_verifier.py` (error); `dashboard/services/devices.py` `clear_spoof_quarantine()` (recovery) | error, recovery |
| `sni_router_relay` | `controller/sni_router_sync.py` (`_record_relay_problem`) | error, recovery |
| `sni_router_rules` | `controller/sni_router_sync.py` (`_record_left_out`) | error, recovery |
| `network_sweep` | `controller/network_sweep.py` (manual sweep finished) | info |
| `yt_sync` | `controller/yt_sync.py` (manual sync finished) | info |
| `yt_quota` | `common/yt_api.py` `mark_exhausted()` (error); `controller/yt_sync.py` `check_quota_alerts()` (info) | error, info |
| `device_discovery` | `common/identity.py` (new device; device moved to a new IP) | info |
| `captive_portal_login` | `dashboard/captive_portal_server.py` (failed login, `detail` = MAC; successful login) | error, info |
| `dashboard_admin_login` | `dashboard/dashboard.py` (failed admin login) | error |
| `device_health` | `dashboard/device_performance.py` | error, info, recovery |
| `diagnostic_poller` | `dashboard/diagnostic_poller_status.py` | error, recovery |
| `host_tuning` | `dashboard/host_tuning_status.py` | error, recovery |
| `ipv6_watch` | `dashboard/ipv6_watch.py` | error, info, recovery |
| `schedule_coverage` | `dashboard/schedule_coverage.py` | error, recovery |

Retired sources, in old rows only: `adguard_sync`, `adguard_discovery`, `adguard_account` and `sni_router_ech_check` (written until AdGuard Home was removed), and `adguard_import` (until its leftovers were deleted).

`network_events.event_type` (all from `common/identity.py`):

| Type | Meaning | `payload_json` |
|---|---|---|
| `ip_reassigned` | An IP actively bound to another MAC was taken by a new MAC; the old binding is deactivated | `{"new_mac_address": ...}` |
| `ip_changed` | A MAC moved to a new IP; its old binding is deactivated | `{"new_ipv4_address": ...}` |
| `device_auto_created` | A never-seen MAC got a PREAUTH `devices` row | NULL |
| `binding_pending_association` | A binding was recorded with no device | NULL |
| `move_held` | An Ignore/Bypass device's move, or any device's return to an address it held before, was held for `move_verifier` | `{"new_ipv4_address": ...}` |
| `move_dismissed` | A held return was not applied: the current address still answers and the other answered ARP only | `{"new_ipv4_address": ...}` |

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

Every `access_log.reason` string written anywhere, with the emitting function. "Approve" says whether Activity offers its Approve button on a denied row and what approving does; the rules are in `dashboard/services/report.py` (`UNAPPROVABLE_REASONS`, `DNS_REASONS`, `approve()`). Allowed rows never get Approve.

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
| `yt_restricted_mode` | 0 or 1 | `authz_helper._decide_youtube()` (`common/yt_restricted.py`) | A Watch-page embed arrived at YouTube's Restricted Mode address. Written right after the video's own row, with the same `allowed`, `series_id` and `series_name`; `domain` is the Restricted Mode name (`restrict.youtube.com` or `restrictmoderate.youtube.com`), so the access-log dedupe keeps it apart from the video's row | No (unapprovable) |
| `yt_search` | 1 | `dashboard/services/youtube_watch.py` `youtube_search()` | A Watch-page search (`domain` `www.youtube.com`, `path` `/results?search_query=...`) | — |
| `yt_link` | 1 | `dashboard/services/youtube_watch.py` `_look_up_link()` | A YouTube link looked up on the Kids Dashboard's Check page | — |
| `dns_tier_allowed` | 1 | `dashboard/dns_report_sync.py` `ReportRowWriter` | Sampled successful DNS lookup by a tracked device; `domain` is the last two labels. Hidden unless Activity's `show_routine` is on; kept 30 days | — |
| `outside_lan` | 0 | `sni_helper.handle_splice()`; `authz_helper.decide()` | Source IP outside `local_network` | No (unapprovable) |
| `not_authenticated` | 0 | `sni_helper.handle_splice()` | No active binding for the source IP; logged as `(unauthenticated)` | No button: the row has no user or device. Not in `UNAPPROVABLE_REASONS` or the label map, so it shows raw |
| `domain_not_assigned` | 0 | `sni_helper.handle_splice()`; `authz_helper.decide()` | The domain has a row but no grant reaches this device | Yes: a domain grant for the person, device, group or everyone (`_approve_domain()`) |
| `address_mismatch` | 0 | `authz_helper.decide()` | The connection goes to an address that isn't the Host header's site: plain HTTP (`common/destination_check.py`), or a decrypted request whose Host isn't its TLS connection's SNI | No (unapprovable) |
| `address_unverified` | 0 | same | The destination couldn't be checked (no DNS answer); fails closed | No (unapprovable) |
| `path_not_allowed` | 0 | `authz_helper.decide()` (generic bump domain); `authz_helper._decide_crunchyroll()` (unrecognized request shape) | No `domain_paths` rule matches (or the domain has none and the path isn't `/`) | Yes: opens a path-rule review prefilled with the path (no "everyone" form) |
| `show_requires_user` | 0 | `authz_helper.decide()` | Crunchyroll allowed through a group or device grant, but the device has no person, and shows are per person | No (unapprovable) |
| `path_hidden` | 0 | `authz_helper.decide()` (generic bump domain) | The path has a dot segment in some reading, or isn't a `Field` (`common/sent_path.py`) | No (unapprovable) |
| `blocked_shape` | 0 | `authz_helper._decide_crunchyroll()` | `cr_urls.classify()` returned `BLOCKED_SHAPE`, or the path could be read as another one (`common/sent_path.py`) | No (unapprovable) |
| `resolution_failed` | 0 | `authz_helper._decide_crunchyroll()` | Episode/object ids couldn't be resolved to a series and no usable cache entry exists; fails closed | No (unapprovable) |
| `show_not_approved` | 0 | `authz_helper._decide_crunchyroll()` | The resolved series isn't in the person's `user_shows` (`series_id` / `series_name` set) | Yes: approves the show for that person, or everyone (`_approve_show()`) |
| `yt_not_approved` | 0 | `authz_helper._decide_youtube()` via `decide_video()` | Neither the video nor its channel is approved for this device | No (approve on Integrations > YouTube) |
| `yt_short_not_included` | 0 | same | A Short, and Shorts aren't included for this person or this channel | No (unapprovable) |
| `yt_video_not_included` | 0 | same | A regular video from a channel approved for its Shorts only | No (unapprovable) |
| `yt_live_not_included` | 0 | same | A live stream (live, upcoming, or a past one's recording) from an approved channel whose live streams aren't on for this device | No (unapprovable) |
| `yt_bad_referer` | 0 | `authz_helper._decide_youtube()` | The embedded player wasn't opened from a Watch-page origin | No (unapprovable) |
| `yt_resolution_failed` | 0 | via `decide_video()` | Looking up an uncached video failed (quota or network) | No (unapprovable) |
| `yt_blocked_shape` | 0 | `authz_helper._decide_youtube()`; `decide_video()` (malformed id) | A player request that could play other videos | No (unapprovable) |
| `yt_blocked_by_parent` | 0 | via `decide_video()` | The video or its channel is on `yt_blocked` | No (unapprovable) |
| `dns_tier_denied` | 0 | `dashboard/block_page_server.py` `_BlockPageHandler._log_block()` | Plain-HTTP request reached the block page for a host OptiGate itself blocks | Yes: an Always Allow entry; a domain grant instead when the site has its own `splice`/`trusted` `domains` row; refused for a `bump` site |
| `dns_hard_deny` | 0 | `dns_report_sync.ReportRowWriter` (a bump or splice deny in the DNS App, no block-page IP needed) | The DNS App answered a managed domain with a hard deny (HTTPS, so the block page never loaded) | Yes, as `dns_tier_denied` |
| `dns_category_deny` | 0 | `dns_report_sync.ReportRowWriter` (any category in the DNS App) | One of the household's own categories blocked it; `block_source` = category name | Yes, as `dns_tier_denied`; may first ask to widen the allow to a parent domain a category lists |
| `dns_native_filter_deny` | 0 | same | One of the household's filter lists blocked it (a custom answer that blocks included); `block_source` = list name. Hidden unless `show_native_blocks` is on; kept 30 days | Yes, as `dns_tier_denied` |
| `dns_filter_rewrite` | 1 | `dashboard/dns_report_sync.py` `ReportRowWriter` (the plugin's `rewrite` events) | A filter list's custom answer for a tracked device; `block_source` = list name. Routine: hidden unless `show_routine` is on; kept 30 days | No |
| `dns_rebinding_deny` | 0 | `dashboard/dns_report_sync.py` `ReportRowWriter` (the plugin's rebinding events) | A public name answered with a home-network address; the plugin removed those addresses (NODATA when none was left) | No (unapprovable: add an exception under Rules > Filters > DNS protections) |
| `unknown_domain` | 0 | none (old rows only) | Old wording for a request with no `domains` row | Yes per code (domain grant) |
| `not_bump_mode` | 0 | none (old rows only) | Old wording for a non-bump domain at the HTTP layer | Yes per code (domain grant) |

- **When the button appears:** `allowed = 0`, reason not in `UNAPPROVABLE_REASONS`, and the row has a `user_id` (approve for the person) or a `device_id` (approve for the device). `row_json()` sends this as `approvable`; `approve()` re-checks and refuses an unapprovable reason before clearing the pending request. The pending-requests card also offers "for everyone".
- **What approve picks:** a row with `series_id` approves the show; `path_not_allowed` goes to path review; a `DNS_REASONS` row (`dns_category_deny`, `dns_native_filter_deny`, `dns_hard_deny`, `dns_tier_denied`) goes to Always Allow; everything else gets a domain grant, creating a `splice` row when the domain has none.
- **Never logged:** `trusted` domains; Crunchyroll metadata and browsing shapes (`CMS_OBJECTS`, `SERIES_PAGE`, `UP_NEXT`); YouTube player code and API requests (`STATIC`, `PLAYER_API`); embed requests while YouTube isn't switched on for the person; a plain-HTTP request from an IP with no device (`authz_helper.decide()` denies it unlogged).
- **Labels:** `ACCESS_LOG_REASON_LABELS` (the canonical list, English labels from the classic pages) and `spa/src/i18n/locales/en/report.json` (`reasons`, `unapprovable`) must cover every code above; an unknown code is shown raw. Guards: `tests/test_i18n_server_codes.py::test_every_report_reason_has_an_english_label`, `tests/test_api_report.py::test_unapprovable_keeps_the_request_pending`.

## Backup and restore

`common/backup.py` builds and applies the configuration snapshot; `dashboard/services/settings_backup.py` (`BackupExport.zip`) and `settings_restore.py` (`BackupRestore.restore`) wrap it in a zip with `config.json` plus, in a full backup, the encrypted `secrets.enc` (uploads capped at `BACKUP_UPLOAD_MAX_BYTES`, 50 MB). Operator steps are in [Deployment](../server/deployment.md).

### Format

`config.json` is `{"format_version": 19, "settings": {key: value}, "secrets": {"included": bool, "names": [...]}, "<table>": [row, ...], ...}`. Rows are `SELECT *` dicts, so a new column on an included table is exported and restored with no code change. `FORMAT_VERSION = 19`; `_READABLE_VERSIONS = (1, 2, ..., 19)`.

| Version | Sections added |
|---|---|
| 1 | `users`, `groups`, `devices`, `domains`, `categories`, `schedules`; `user_domains`, `domain_paths`, `user_shows`, `group_domains`, `device_domains`, `category_overrides`, `category_users`, `category_groups`, `category_devices`, `schedule_categories`, `schedule_users`, `schedule_groups`, `schedule_devices`, `schedule_overrides`; `category_domains` (`manual` rows only) |
| 2 | Always Allow: `allowlist_groups`, `adguard_allowlist`, `user_/group_/device_adguard_allowlist`, `user_/group_/device_allowlist_groups` |
| 3 | `schedule_windows` (versions 1 and 2 kept one window in the `schedules` row; `_split_legacy_windows()` converts it) |
| 4 | YouTube approvals: `yt_channels`, directly approved `yt_videos` only (`_APPROVED_VIDEOS_SQL`), the six `yt_channel_*` / `yt_video_*` scope tables |
| 5 | `yt_blocked` |
| 6 | What the kids did on the Watch page: `yt_favorites`, `yt_user_removed`, `yt_requests` |
| 7 | No new section. `adguard_username`, `adguard_password` and `yt_api_key` left `settings`; a `secrets` note lists which secrets exist |
| 8 | Integration switches: the setting `crunchyroll_enabled`, `integration_people`, and `integration_stash` with each stash's `data` as a JSON object, not a string |
| 9 | Holidays: `holidays`, `holiday_dates`, `holiday_users`, `holiday_groups`, `holiday_devices`. An older backup leaves the current holidays and re-attaches who they are for |
| 10 | Who each channel's live streams are on for: `yt_live_access`, `yt_live_users`, `yt_live_groups`, `yt_live_devices`. An older backup's channels with `include_live` turn live on for whoever has them |
| 11 | Alerts on the children's devices: `push_subscriptions`, the settings `kids_alerts` and `kids_alerts_text`; the signing key `kids_alerts_vapid_key` is encrypted. An older backup restores no subscriptions: each device turns alerts on again |
| 12 | `filter_lists` (a restore of it also sets `filter_lists_run_now_requested_at`) and `dns_local_names`; a version 1–11 backup leaves the lists and the local names as they are |
| 13 | Protection away from home: `tunnel_peers` without its heartbeat and status columns, the settings `tunnel_enabled` and `tunnel_range`; the box's private key `tunnel_box_key` is encrypted. A version 1–12 backup keeps the current peers, re-attached by MAC |

Settings travel key by key: only `SETTINGS_ALLOWLIST` (the configuration keys in [the settings table](#the-settings-table)). `admin_password_hash` (`HASHED_SETTINGS`) stays in `config.json`; `ENCRYPTED_SETTINGS` (`yt_api_key`, `kids_alerts_vapid_key`, `tunnel_box_key`, `ntfy_topic`, `ntfy_token`, `ddns_token`) are returned separately by `export_secrets()`, with each managed phone's parent-code secret (`common/parent_secrets.py`), and reach a backup only inside a full backup's encrypted `secrets.enc`, with the CA pair ([Backup secrets and encryption](../security/backup-encryption.md)). The users' and devices' YouTube columns travel with their rows.

### Excluded tables

| Table | Why (`EXCLUDED_TABLES`) |
|---|---|
| `settings` | Handled key by key |
| `access_log`, `system_events`, `network_events`, `arp_stall_incidents` | History, not configuration |
| `device_bindings`, `binding_move_checks`, `spoof_quarantine` | Network-observed state tied to live addresses; discovery rebuilds it |
| `interception_runtime`, `dns_unpinned` | Live state of the running services |
| `series_cache`, `category_catalog`, `service_catalog` | Caches that rebuild themselves |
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

1. **Validate before writing** (`_validate()`): a known version, every section that version must have (as a list), a `settings` dict, a valid IANA `time_zone` for every schedule and valid `HH:MM` times for every window, and holiday dates `holiday_calendar.HolidayDates` accepts (v9+). Every row is a non-empty object of text, numbers or nulls, and every setting is text. `optigate_hostname_prefix` must be one DNS label (`db.OPTIGATE_PREFIX_RE`) and `tunnel_range` must pass `tunnel.parse_range()` against the backup's own `local_network`, as their Settings pages require. Any problem raises `RestoreError` with the database untouched.
2. **One `BEGIN IMMEDIATE` transaction.** For a section the backup predates (Always Allow before v2, YouTube before v4, holidays before v9), the current per-user/group/device scope rows are saved with the username, group name or MAC they belong to.
3. **Set this box's managed phones aside** (`common/kept_phones.py`): `managed_devices` and `tunnel_peers` rows of the phones that can still reach the box afterwards (the backup has no box tunnel key, or the same one, or the very same enrolment) hang from stand-in devices with negative ids, so nothing of theirs is deleted: keys, tunnel address, pause or lock, safety scanning and its alerts, location sharing. The backup's rows for the same phone, keys or tunnel address are left out, and so are its `tunnel_range`, `tunnel_endpoint` and an off `tunnel_enabled`. A phone the backup doesn't manage yet also keeps its device row (person or group by name; without them, `needs_owner`). **Delete** the six root tables (cascading every child, both `category_domains` sources included); the Always Allow tables (v2+); `yt_blocked` (v5); `yt_channels` and every video approval (`everyone = 0`, `approved_at = NULL`), plus the backup's own `yt_videos` rows so they are replaced whole (v4+); `holidays`, cascading its dates and assignments (v9+); `filter_lists` and `dns_local_names` (v12).
4. **Insert every section with its original ids**, so foreign keys line up with no remapping. Column names come from the file, so each must be a real column (`PRAGMA table_info`), or the restore aborts and rolls back.
5. **Re-attach the saved scope rows** to whichever restored user, group or device has the same username, group name or MAC; never by id. Then the managed phones kept in step 3.
6. **Repair:** `db.escape_legacy_dot_patterns()`, `db.anchor_bare_root_path_rules()`, delete the internal #45 marker and re-run `db._migrate_curated_allowlist_grants()`, then `db.relink_orphaned_bindings()` (deleting `devices` orphaned every binding).
7. **Upsert allowlisted settings only**; every other key keeps its current value. Without the encrypted secrets, `SECRET_DESTINATION_SETTINGS` (`ntfy_server`) keep this install's value too, since this install's ntfy topic and token stay. A value the schema refuses (`sqlite3.IntegrityError`) rolls everything back as a `RestoreError`.
8. **Integration switches**. Format 8: `integration_stash` is replaced by the backup's (each stash checked by `integration_switch.check_stash()` during validation; rows for an unknown integration dropped), a managed switch the backup does not name is set off, then `integration_switch.reconcile_all()` makes every integration's rows match its switch. Older formats: `integration_switch.adopt_restored_rows()` runs before step 7, so the switch follows whether the backup holds the integration's rows, and the people switched on here are kept by username.

`backup.switch_changes(conn, data)` returns the household and person switches a restore would flip, without writing, and `backup.phone_outcomes(conn, data, secrets)` every phone managed now with whether it is kept. The restore preview uses both (`services/settings_restore.BackupRestore.preview()`).

After the commit, `services/settings_restore.BackupRestore.restore()` records each household switch the restore flipped on the Events page, swaps in the CA pair (if valid and different), and revokes every admin session when the admin login changed. `access_log`, `system_events`, `network_events` and all excluded tables are left as they are.

Guards: `tests/test_backup.py::test_every_table_is_backed_up_or_deliberately_excluded`, `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`, `tests/test_backup.py::test_restore_rejects_wrong_format_version_without_touching_data`, `tests/test_backup.py::test_restore_leaves_operational_tables_untouched`, `tests/test_backup.py::test_restore_relinks_device_bindings_to_the_restored_devices`, `tests/test_backup.py::test_a_version_1_backup_keeps_grants_with_the_same_person_not_the_same_id`, `tests/test_backup.py::test_restore_rejects_a_column_name_that_is_not_a_real_column`, `tests/test_backup_youtube.py::test_export_carries_channels_scopes_and_only_directly_approved_videos`, `tests/test_backup_youtube.py::test_a_version_3_backup_keeps_current_youtube_approvals_reattached_by_username`, `tests/test_backup_youtube.py::test_a_version_4_backup_leaves_the_current_block_list_alone`.

## Seed data

`defaults/seed_defaults.py` runs on every proxy container start (`proxy/entrypoint.sh`); the full lists and their rationale are in [Seed data](../backend/seed-data.md). Nothing of an integration's is seeded: Crunchyroll's 22 `domains` rows and 33 path rules exist only while it is switched on (`common/integration_switch.py`). What the seed writes:

| Rows | Table | Shape |
|---|---|---|
| 10 `DEFAULT_CATEGORIES` | `categories` | Not global, no assignments, no subscription rows until the first sync; "Weapons" has no URL |
| 1,195 `AI_SITE_DOMAINS` | `category_domains` | `manual` rows of the AI category |

- Inserts are `INSERT OR IGNORE`, except the infrastructure domains, which use `ON CONFLICT(pattern) DO UPDATE SET protected = 1` to backfill the flag without touching an admin's edits.
- Path rules and AI domains go through `_seed_new_items()`, which records what was seeded in `seeded_crunchyroll_paths` / `seeded_ai_site_domains`, so an item the admin deleted never comes back but an item new to the list is still added once.
- A starter category named in `deleted_category_names` is skipped.
- Seeding never removes a row. A dangerous row that older versions seeded must be removed by a `_migrate_locked()` repair (the Crunchyroll blanket paths are the example).
- `category_catalog`'s day-one rows come from `common/data/v2fly_category_catalog.tsv` through `_migrate_locked()`, not from the seed script.

Guards: `tests/test_seed_idempotent.py::test_seed_is_idempotent_on_row_counts`, `tests/test_seed_idempotent.py::test_seed_does_not_resurrect_an_explicitly_deleted_default_category`, `tests/test_seed_idempotent.py::test_seed_does_not_resurrect_a_deleted_ai_domain_or_crunchyroll_path`, `tests/test_seed_idempotent.py::test_seed_backfills_protected_onto_a_pre_existing_infrastructure_domain`.

## How to add a table or column

1. **Schema.** Add the `CREATE TABLE IF NOT EXISTS` (and any `CREATE INDEX IF NOT EXISTS`) to `SCHEMA` in `common/db.py`, with a short comment on purpose and invariants. A new table needs nothing else to reach existing databases.
2. **New column on an existing table.** Add it to the table's `CREATE TABLE` in `SCHEMA` and append a migration to `db.MIGRATIONS`:

   ```python
   def _add_widget_colour(conn: sqlite3.Connection) -> None:
       conn.execute("ALTER TABLE widgets ADD COLUMN colour TEXT")

   MIGRATIONS = (
       Migration(1, "every schema change from before numbered migrations", _migrate_locked),
       Migration(2, "widgets.colour", _add_widget_colour),
   )
   ```

   A fresh database already has the column from `SCHEMA` and still runs migration 2, so guard an `ADD COLUMN` with a `PRAGMA table_info` check. Give a `NOT NULL` column a `DEFAULT`; leave the inline `CHECK` off the `ALTER` and validate in code. A table other tables reference is rebuilt only as in [Table rebuilds](#table-rebuilds).
3. **Foreign keys.** Pick `ON DELETE CASCADE` for grants and per-entity state, `SET NULL` for observations that must outlive the entity, and no `REFERENCES` at all for history (`access_log`'s convention).
4. **Backup.** Either add the table to the right tuple in `common/backup.py` (bump `FORMAT_VERSION`, extend `_READABLE_VERSIONS` and `_tables_for()`, export it, delete and re-insert it in `restore_config()`, and decide what an older backup leaves in place), or add it to `EXCLUDED_TABLES` with a reason. `tests/test_backup.py::test_every_table_is_backed_up_or_deliberately_excluded` fails until you do. A new settings key goes in `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS`; name its constant `*_SETTING` / `*_KEY` so the test's scan finds it.
5. **The Go reader.** If `nftables-manager` needs the data, add the query to `phase3/nftables-manager/internal/dbsource/` with the read-only DSN (`file:<path>?mode=ro&_busy_timeout=5000`) and create the minimal table inside its Go test; the Go side never runs migrations.
6. **Tests.** Add `tests/test_db_<topic>_migration.py`: a fresh database already has it, and a database set back to the number before (`PRAGMA user_version = N - 1`, with the column dropped) gains it without losing rows when `init_db()` runs.
7. **Docs.** Update this file (table, index row, backup table, settings or enumerations as relevant) and the feature or service doc that uses it.
8. **Images.** `common/db.py` is copied into the `proxy`, `dashboard` and `controller` images; rebuild all three.

## Gotchas

- **Rebuilding a referenced table deletes its children.** With `foreign_keys=ON`, the rename-recreate-copy pattern cascade-deletes every grant row (widening `domains.kind` would wipe `user_domains`, `group_domains`, `device_domains` and `domain_paths`). Use `DROP COLUMN`, or validate in code. Guard: `tests/test_db_schedule_windows_migration.py::test_migration_moves_each_window_and_keeps_child_rows`.
- **A migrated column has no CHECK.** `interception_runtime.nft_mode` and `sni_router_mode` only have their CHECK on a fresh database, and `users.youtube_stage` has none at all, so code must write valid values and normalize on read (`yt_policy.normalize_stage()`).
- **`executescript()` commits any open transaction.** `init_db()` uses it, so never call `init_db()` inside `db.transaction()`, and never use it inside `_migrate_locked()`: the `system_events` rebuild there runs its statements one at a time with `execute()` so `_migrate()`'s `BEGIN IMMEDIATE` holds.
- **The Squid helpers never run `init_db()`.** `proxy/entrypoint.sh` migrates before Squid starts; a helper running the migration would hold or wait for the write lock while Squid waits for its answer. No test covers this.
- **Logging never denies or delays.** The helpers queue their rows after answering; a database busy for long enough can lose Activity rows (counted in `access_log_dropped_rows`, shown on the Health page) but never flips or holds up a verdict. Guard: `tests/test_access_log_writer.py`.
- **Deleting a device orphans its bindings rather than deleting them.** Anything that recreates devices must re-link by MAC (`db.relink_orphaned_bindings()`), or every intercepted IP falls to PREAUTH. Guards: `tests/test_backup.py::test_restore_relinks_device_bindings_to_the_restored_devices`, `tests/test_device_identity.py::test_resolve_device_attaches_an_orphaned_binding_to_a_re_added_device_with_its_mac`.
- **Timestamps compare as strings.** Every writer must use `db.now_iso()`'s fixed-width UTC format (`nowISO()` in Go matches). The exceptions are `series_cache.expires_at` (epoch REAL) and the Pacific-date day values (`quota_day`, `users.yt_search_bonus_day`, the `yt_*_exhausted_day` settings).
- **`interception_runtime` has no seed row.** A missing row or NULL `desired_policy_json` means "nothing computed yet" and `nftables-manager` holds the kernel state; never write an empty policy to mean "unknown". Guard: `TestReadDesiredPolicy_NoRowReturnsErrNoDesiredPolicy` in `phase3/nftables-manager/internal/dbsource/sqlite_test.go`.
- **Seeding is additive only.** Removing a row an older release seeded takes a `_migrate_locked()` repair, and a repair that should also fix restored data must be called from `restore_config()` too. Guard: `tests/test_db_crunchyroll_paths_migration.py::test_migrate_removes_the_stale_blanket_rules_and_seeds_the_narrow_replacements`.
- **`^/` in `domain_paths` opens the whole site.** It matches the start of every path; homepage approval stores `^/$`, and the startup repair rewrites stale rows. Guard: `tests/test_wildcard_patterns.py::test_the_startup_migration_anchors_a_stale_homepage_path_rule`.
- **Pattern columns hold regex bodies.** A bare `.` is "any character"; legacy patterns are escaped at every start and after restore, and the same domain can exist in two spellings, so compare with `services/patterns.find_duplicate_pattern()` or `matching.normalize_domain_pattern()`. Guard: `tests/test_wildcard_patterns.py::test_the_startup_migration_escapes_legacy_patterns`.
- **`category_overrides` is retired.** It is emptied into `adguard_allowlist` at every start; don't build on it. Guard: `tests/test_db_adguard_allowlist_migration.py::test_migrate_ports_a_pre_existing_category_override_into_adguard_allowlist`.
- **Some `SCHEMA` comments are stale.** The `users.youtube_stage` comment lists `off`/`kids`/`app`; the code only reads `users.youtube_stage = 'curated'`. The `yt_unwatched` comment sits above `yt_blocked`. The code wins.
- **`devices.last_seen_at` is never written.** Use `device_bindings` (`MAX(last_seen_at)` by MAC) for "last seen" and the current IP.
- **History references are soft.** `access_log.user_id` / `device_id` survive deletes, and Activity's group filter joins through the device's current `group_id`. A restore from another install reuses that install's ids, so old rows can point at different people afterwards.
- **Drop a column only once no older image writes it.** The images aren't always rebuilt together, and an older one writing a dropped column fails that write. A column goes in `db.RETIRED_COLUMNS` once nothing in the previous release writes it; `restore_config()` strips the same columns from older backups, because a restore refuses an unknown column. Guard: `tests/test_db_retired_columns.py::test_a_backup_taken_before_the_columns_were_dropped_restores`.
- **A new table or settings key must be classified for backup.** Guards: `tests/test_backup.py::test_every_table_is_backed_up_or_deliberately_excluded`, `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`.
- **`init_db_once()` caches per process.** It re-runs only when the file's `schema_version` changes; a test or tool that edits the schema behind its back gets set up again, an in-memory database every time. Guard: `tests/test_db_init_once.py::test_runs_again_when_the_schema_changed`.
