# Common library reference

One entry per module in `common/`: what it is for, its public functions and constants, the invariants it keeps, who imports it and which tests cover it. Read the entry before calling into or changing a module; for tables and columns go to [schema](../database/schema.md).

**Source:** `common/*.py` (30 modules), `common/data/`
**Related:** [Backend overview](overview.md), [Squid helpers](proxy-helpers.md), [Controller](controller.md), [Seed data](seed-data.md), [Database schema](../database/schema.md), [Dashboard services](../dashboard/services.md)

## At a glance

- 30 flat modules, imported by bare name (`import db`) in the proxy, dashboard and controller images and in tests; how that works is in [overview](overview.md#import-model).
- Standard library only; keep everything importable on Python 3.11 (the proxy's interpreter).
- Every module that touches the database takes a `sqlite3.Connection` as its first argument. The only places in `common/` that open their own are `db.init_db()` (when given none), `squid_helper.run()`, the callbacks from `system_events.failure_recovery_callbacks()`, `category_fetch.run_loop()` and `category_catalog_sync.start()`.
- Modules that make network calls: `cr_api`, `yt_api`, `adguard_client`, `category_fetch`, `category_catalog_sync` (HTTP), `destination_check` (DNS over UDP), `haproxy_admin_client` and `sdnotify` (UNIX sockets). Everything else is pure or database-only.
- Pure (no I/O at all): `cr_urls`, `yt_urls`, `blocklist_parser`, `policy_class`, `rate_limit`, `auth`, `schedule_eval.window_is_active()`/`next_window_start()`/`uncovered_spans()`, `category_catalog_sync.build_catalog()`.
- Settings keys a module owns are module constants ending in `_SETTING` where possible; every key must be classified in `common/backup.py`.
- Each module has a `tests/test_<module>.py` (a few share one; see each entry).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| New column or table | `db.SCHEMA` and `db._migrate_locked()` | `backup.py` table lists, a migration test, [schema](../database/schema.md) |
| Who a grant or block applies to | `matching.device_domain_reason()`, `device_allowlist_reason()`, `category_applies_to_device()`, `schedule_applies_to_target()` | `controller/adguard_sync.py`, `tests/test_matching.py` |
| Domain pattern syntax | `matching.wildcard_to_pattern()`, `domain_suffix_regex_body()` | `dashboard/services/patterns.py`, `tests/test_wildcard_patterns.py` |
| Client IP to device | `device_identity.resolve_device()` | `tests/test_device_identity.py` |
| How discovery records bindings | `identity.record_binding()` | `tests/test_identity_bindings.py`, `tests/test_mac_spoof_guard.py` |
| Interception policy class | `policy_class.classify_device()` | `phase3/nftables-manager/internal/policy` (same precedence), `tests/test_policy_class.py` |
| Access-log dedupe | `logging_util.write_access()` | `tests/test_logging_dedupe.py` |
| A Crunchyroll URL shape | `cr_urls.classify()` | `common/crunchyroll_defaults.py` `CRUNCHYROLL_PATHS`, `tests/test_cr_urls.py`, `tests/test_helpers_protocol.py` |
| YouTube approval rules | `yt_policy.decide_video()` | `tests/test_yt_policy.py`, `tests/test_authz_youtube.py`, [YouTube](../features/youtube.md) |
| A YouTube Data API call | `yt_api.call()` and its wrappers | `tests/test_yt_api.py` |
| An AdGuard endpoint | `adguard_client` | `tests/test_adguard_client.py`, [AdGuard](../server/adguard.md) |
| Blocklist formats | `blocklist_parser.parse_hostlist()` | `tests/test_blocklist_parser.py` |
| Schedule timing | `schedule_eval` | `tests/test_schedule_eval.py`, `tests/test_schedule_fallback.py` |
| What a backup contains | `backup.SETTINGS_ALLOWLIST`, `_ALL_TABLES`, `FORMAT_VERSION` | `tests/test_backup.py`, `tests/test_backup_youtube.py` |

## Module index

| Module | Group | Purpose | Tests |
|---|---|---|---|
| `db` | Database | schema, migrations, connections, settings, timestamps | `test_db_*.py`, `test_system_events.py`, `test_wildcard_patterns.py` |
| `matching` | Matching | domain/path regexes, grant checks, LAN check, category lookup | `test_matching.py`, `test_wildcard_patterns.py` |
| `device_identity` | Identity | client IP to `devices` row, for request handlers | `test_device_identity.py` |
| `identity` | Identity | writes MAC/IP bindings and identity events | `test_identity_bindings.py`, `test_mac_spoof_guard.py` |
| `policy_class` | Identity | interception policy class of a device | `test_policy_class.py` |
| `squid_helper` | Squid plumbing | `external_acl_type` line protocol loop | `test_helpers_protocol.py`, `test_squid_conf_regressions.py` |
| `logging_util` | Squid plumbing | deduplicated `access_log` writer | `test_logging_dedupe.py` |
| `access_log_writer` | Squid plumbing | a helper's `Decision`, and the queue and thread that log it after the reply | `test_access_log_writer.py` |
| `destination_check` | Squid plumbing | does plain HTTP really go to the site it names | `test_destination_check.py` |
| `cr_urls` | Crunchyroll | classify a decrypted Crunchyroll URL | `test_cr_urls.py` |
| `series_resolve` | Crunchyroll | object id to series id, cached in SQLite | `test_series_resolve.py` |
| `cr_api` | Crunchyroll | anonymous CMS API client | `test_cr_api.py` |
| `integration_registry` | Integrations | which integrations exist; household and per-person on/off; kids' Home tiles | `test_integration_registry.py` |
| `integration_switch` | Integrations | switching on and off; the stash; rows after a restore | `test_integration_switch.py` |
| `integration_news` | Integrations | the kids' "New for you" list: recording newly approved things, reading them per person | `test_integration_news.py` |
| `crunchyroll_defaults` | Integrations | Crunchyroll's default domain rows and path rules (data) | `test_integration_switch.py` |
| `yt_policy` | YouTube | approvals, embed decision, Watch-page origin | `test_yt_policy.py`, `test_authz_youtube.py` |
| `yt_urls` | YouTube | classify embedded-player requests, parse admin input | `test_yt_urls.py` |
| `yt_api` | YouTube | Data API client with quota accounting | `test_yt_api.py` |
| `yt_block` | YouTube | is YouTube blocked for a device right now by other rules | `test_controller_yt_dns_rules.py` |
| `site_policy` | DNS filtering | is a site blocked for one device right now by the household's own rules | `test_site_policy.py` |
| `adguard_client` | DNS filtering | AdGuard Home `/control` API client | `test_adguard_client.py` |
| `optigate_rewrite` | DNS filtering | the `optigate.home` DNS rewrite | `test_controller_adguard_sync.py`, `test_controller_block_page_ip.py` |
| `household_origins` | DNS filtering | the kids' and the admin dashboard's web origins | `test_kids_front.py` |
| `allowlist_groups` | DNS filtering | Global Allow groups, write-through scope | `test_allowlist_groups.py` |
| `category_fetch` | DNS filtering | fetch category subscription lists | `test_category_fetch.py` |
| `category_list_store` | DNS filtering | write a fetched list as a difference, in short transactions | `test_category_list_store.py` |
| `category_catalog_sync` | DNS filtering | the "Add category from catalog" list | `test_category_catalog_sync.py` |
| `blocklist_parser` | DNS filtering | blocklist text to plain domains | `test_blocklist_parser.py` |
| `schedule_eval` | DNS filtering | schedule windows, overrides, fallbacks | `test_schedule_eval.py`, `test_schedule_fallback.py` |
| `auth` | Operations | PBKDF2 password hashing | `test_auth.py` |
| `rate_limit` | Operations | in-memory login rate limiter | `test_rate_limit.py` |
| `backup` | Operations | configuration export and restore | `test_backup.py`, `test_backup_youtube.py` |
| `system_events` | Operations | the Events page log | `test_system_events.py` |
| `sdnotify` | Operations | systemd `sd_notify` client | `test_sdnotify.py` |
| `haproxy_admin_client` | Operations | sni-router runtime-socket client | `test_controller_sni_router_sync.py` |
| `nic_health` | Operations | RPS and drop counters for the Health page | `test_nic_health.py` |
| `oui_lookup` | Operations | MAC prefix to vendor name | `test_oui_lookup.py` |

## Database

### db

Schema, migrations, connections, settings access and timestamp helpers. Every other module that touches SQLite imports it.

| Name | Behavior |
|---|---|
| `DB_PATH` | `Path(os.environ.get("OG_DB_PATH", "/config/optigate.db"))`, read at call time by `get_conn()`; tests and `controller/main.py` reassign it |
| `SCHEMA` | every `CREATE TABLE/INDEX IF NOT EXISTS`, with the column rationale as SQL comments |
| `get_conn(durable=False)` | creates the parent directory; `timeout=5.0`, `isolation_level=None` (autocommit), `journal_mode=WAL`, `busy_timeout=5000`, `foreign_keys=ON`, `synchronous=NORMAL` (`FULL` when `durable`, for an admin's edits), `journal_size_limit` 64 MB, `sqlite3.Row` rows |
| `init_db(conn=None)` | runs `SCHEMA` then `_migrate()`; opens and closes its own connection when given none; records the file's `schema_version` |
| `init_db_once(conn)` | `init_db()` unless this process already set up the same file and its `schema_version` is unchanged; `:memory:` always runs. Controller background tasks use it |
| `transaction(conn)` | context manager: `BEGIN IMMEDIATE`, `COMMIT`, or `ROLLBACK` and re-raise on any exception (internal #75) |
| `get_setting(conn, key, default=None)` / `set_setting(conn, key, value)` / `set_setting_if_absent(conn, key, value)` | the `settings` key/value table; `set_setting` upserts and writes nothing when the value is unchanged |
| `delete_in_chunks(conn, table, where, params=(), *, chunk_rows=5000)` | a `DELETE` applied `chunk_rows` at a time, each chunk its own commit; returns the rows deleted. `table` and `where` are code, never input |
| `optimize(conn)` | `PRAGMA optimize` with `analysis_limit=400`; hourly from `adguard_report_sync` |
| `household_paused(conn)` | whether "Pause the whole house" is on (`HOUSEHOLD_PAUSED_SETTING` = `household_paused_at`; the exempt device is `HOUSEHOLD_PAUSE_EXEMPT_SETTING` = `household_pause_exempt_device_id`) |
| `relink_orphaned_bindings(conn)` | re-attaches `device_bindings` rows with a NULL `device_id` to the `devices` row with the same MAC; returns the count (internal #40) |
| `anchor_bare_root_path_rules(conn)` | rewrites a `^/` path rule (matches every path) to `^/$`, deleting it if `^/$` already exists |
| `escape_legacy_dot_patterns(conn)` | rewrites bare-dot patterns in `domains`, `adguard_allowlist` and manual `category_domains` to escaped ones via `matching.escape_legacy_dots()` |
| `get_deleted_category_names(conn)` / `add_deleted_category_name(conn, name)` | the `deleted_category_names` setting (a JSON list) that stops the seed from re-creating a deleted starter category |
| `optigate_hostname(conn)` | `optigate_hostname_prefix` setting (default `DEFAULT_OPTIGATE_HOSTNAME_PREFIX` = `optigate`) plus the fixed `OPTIGATE_HOSTNAME_SUFFIX` = `.home` |
| `ARP_STALL_RESTART_NOTE` | `arp_stall_incidents.note` text for an incident closed by a controller restart |
| `CURATED_ALLOWLIST_MIGRATION_MARKER` | settings key `migration_gh45_curated_allowlist_grants`; `backup.restore_config()` clears it to re-run that one-time copy |
| `now_iso()` / `iso_secs_ago(seconds)` | UTC `YYYY-MM-DDTHH:MM:SSZ`; fixed width, so string comparison orders correctly |

What `_migrate_locked()` does on every `init_db()`, each step idempotent:

| Step | Effect |
|---|---|
| Column additions | `ALTER TABLE ... ADD COLUMN` for every column added after a table's first release (`access_log`, `devices`, `interception_runtime`, `schedules`, `groups`, `device_bindings`, `categories`, `domains`, `users`, `yt_channels`, `yt_videos`, `yt_requests`) |
| Schedule windows (internal #29) | copies `schedules.days_of_week/start_time/end_time` into `schedule_windows`, then `DROP COLUMN` (SQLite 3.35+), so no child rows cascade away |
| `system_events` CHECK | rebuilds the table to accept `info` when its stored SQL lacks it |
| Crunchyroll path repair | deletes the two blanket rules `^/playback/v[0-9]+/` and `^/content/v[0-9]+/` from `crunchyroll\.com` and adds the two narrow replacements |
| Catalog bootstrap | when `category_catalog` is empty, loads `data/v2fly_category_catalog.tsv` (see [seed-data.md](seed-data.md)) |
| Authentication backfill | `is_authenticated = 1` for any device assigned to a user or group |
| Category overrides | ports every `category_overrides` row into a global `adguard_allowlist` row (`re.escape()`d), then empties the table |
| Allowlist groups | adds `adguard_allowlist.allowlist_group_id` and its index; once (setting `allowlist_groups_migrated`), turns shared notes with identical scope into groups |
| Curated allowlist grants (internal #45) | once (the marker above), copies Always Allow grants for a site that has its own `domains` row onto that row's grants |
| Pattern repairs | `escape_legacy_dot_patterns()`, `anchor_bare_root_path_rules()` |

Invariants:

- `_migrate()` runs everything inside one `BEGIN IMMEDIATE`, so concurrent `init_db()` calls in different containers serialize instead of racing to add the same column. One exception: the `system_events` rebuild uses `executescript()`, which commits the open transaction first, so on a database old enough to need it the remaining steps of that run are not atomic.
- A CHECK constraint can't be altered; widening one means a table rebuild, which cascade-deletes children of a parent table. Only `system_events` (no children) is rebuilt.
- `set_setting()` never commits on its own: in autocommit mode the statement commits itself, and inside `transaction()` it joins the transaction.

Consumers: every module below that touches SQLite; the proxy helpers and `proxy/entrypoint.sh`; every dashboard module and service; every controller module; `defaults/seed_defaults.py`.

Tests: `tests/test_db_init_once.py`, `tests/test_db_migration_concurrency.py`, `tests/test_db_adguard_allowlist_migration.py`, `tests/test_db_category_subscription_hash_migration.py`, `tests/test_db_crunchyroll_paths_migration.py`, `tests/test_db_device_authentication_backfill.py`, `tests/test_db_device_bindings_hostname_migration.py`, `tests/test_db_domains_protected_migration.py`, `tests/test_db_schedule_windows_migration.py`, `tests/test_db_sni_router_health_columns_migration.py`, `tests/test_db_youtube_schema.py`, `tests/test_system_events.py::test_migrate_widens_an_existing_pre_info_table_without_losing_data`, `tests/test_wildcard_patterns.py::test_the_startup_migration_escapes_legacy_patterns`, `tests/test_api_categories.py::test_list_counts_flags_and_catalog` (catalog bootstrap).

## Matching

### matching

Domain-suffix and path regex matching, the four-axis grant checks shared by Squid and AdGuard, the LAN check, wildcard input, and the cross-category hostname lookup.

Domain patterns and wildcards:

| Name | Behavior |
|---|---|
| `domain_suffix_regex_body(pattern)` | `(?:^\|\.)(?:PATTERN)$`: the pattern itself or any subdomain, never a substring. Shared with AdGuard rules (RE2, prefixed `(?i)`) and sni-router ACLs (PCRE2) |
| `wildcard_to_pattern(text)` | admin input with `*` to a stored pattern: dots escaped, `*` becomes `WILDCARD_LABEL_REGEX` (`[a-z0-9_-]*`, within one label). Raises `WildcardPatternError` for invalid characters, a bare ending (`com`, `co.uk`, internal #110) or a wildcard in the last two labels (three under a two-letter TLD with a known second-level label such as `co`) |
| `pattern_to_wildcard(pattern)` | the wildcard text of a stored pattern, or `None` for a real regex or a pattern with a bare `.` |
| `escape_legacy_dots(pattern)` | the escaped form of a legacy bare-dot plain domain, or `None` |
| `WildcardPatternError` | `ValueError` whose message is shown to the admin |

Lookups and grants:

| Name | Behavior |
|---|---|
| `find_domain(conn, hostname)` | the first `domains` row (by `id`) whose pattern matches, case-insensitive, after stripping whitespace and a trailing dot; invalid regexes are skipped; `None` if none matches |
| `path_allowed(conn, domain_id, path)` | `True` if any `domain_paths` regex for the domain matches (`re.search`, case-insensitive, so unanchored unless the rule has `^`); an empty path counts as `/` |
| `device_domain_reason(conn, device, domain)` | `global_domain`, `user_domain`, `group_domain` or `device_domain`, first match in that order, else `None` |
| `user_has_domain` / `group_has_domain` / `device_has_domain` | the single-axis checks behind it |
| `device_allowlist_reason(conn, device, allowlist_row)` | the same precedence over `adguard_allowlist`: `global_allowlist`, `user_allowlist`, `group_allowlist`, `device_allowlist` |
| `user_has_allowlist_entry` / `group_has_allowlist_entry` / `device_has_allowlist_entry` | single-axis checks |
| `category_applies_to_device(conn, device, category)` | block-list polarity: `True` if the category is global or assigned to the device's user, group or the device |
| `schedule_applies_to_target(conn, schedule, *, user_id, group_id, device_id)` / `schedule_applies_to_device(conn, device, schedule)` | whether a schedule targets this identity ("who", not "when") |
| `find_categories_for_hostname(conn, hostname)` | every category whose list contains the hostname: `[{"category", "pattern", "overridden"}]`, sorted by name. Fast path: an indexed `pattern IN (...)` over the escaped suffixes of the hostname (both `\-` and `-` spellings); slow path: real regexes, only for manual rows that look like a custom regex (`_COMPLEX_PATTERN_GLOB`) |
| `normalize_domain_pattern(pattern)` | strips every backslash: the comparison key for "same domain, different escaping" |
| `user_has_show(conn, user_id, series_id)` | `user_shows` lookup, series id upper-cased |
| `get_user_by_username(conn, username)` | `users` row or `None`; no production caller |
| `ip_in_configured_lan(conn, ip)` | `True` if the IP is inside any CIDR of the space-separated `local_network` setting; an empty setting disables the check (`True`); an unparseable IP is `False`; bad CIDR entries are skipped |
| `MAX_SCOPED_CATEGORY_DOMAINS` | 5000: a larger category can only be global (AdGuard can't scope a large list per client) |

Regex safety: every domain and path search goes through `_search_with_timeout()` with a 0.5 s limit (`_PATH_MATCH_TIMEOUT_SECONDS`). On the main thread it uses `SIGALRM`; on other threads (waitress) it hands the search to a long-lived `python -I` worker subprocess (`_RegexWorker`) that is killed on timeout; on Windows it runs unguarded. A timeout counts as no match. Compiled regexes are cached per pattern (`functools.lru_cache`).

Consumers: both Squid helpers; `db`, `identity`, `schedule_eval`, `yt_block`; dashboard `dashboard.py`, `adguard_report_sync.py`, `schedule_coverage.py` and services `allowlist`, `backlinks`, `categories`, `domains`, `patterns`, `report`, `schedules`; controller `adguard_sync.py` (including the private `_domain_regex()` and `_search_with_timeout()`), `sni_router_sync.py`, `main.py`.

Tests: `tests/test_matching.py` (anchoring: `test_find_domain_rejects_substring_prefix_bypass`, `test_find_domain_rejects_suffix_appended_bypass`; timeouts: `test_path_allowed_does_not_hang_on_catastrophic_backtracking`, `test_search_with_timeout_fails_closed_off_the_main_thread`), `tests/test_wildcard_patterns.py`.

## Identity and devices

### device_identity

Turns a request's source IP into a `devices` row; the identity source for the Squid helpers, the captive portal, the block page, the Report back-fill and the Watch page.

| Name | Behavior |
|---|---|
| `resolve_device(conn, client_ip)` | the device on the newest active `device_bindings` row for that IP, regardless of assignment; `None` if there is no active binding. Self-heals an orphaned active binding (device deleted, `device_id` NULL): under `BEGIN IMMEDIATE` it re-checks, attaches to an existing `devices` row with that MAC or creates a pending one (`identity.create_pending_device()`), and repoints every orphaned binding of that MAC |
| `resolve_user_for_device(conn, device)` | the `users` row for `device["user_id"]`, or `None` for no device, an unassigned device or a group device |
| `log_identity_fields(device, user)` | `(user_id, username, device_id)` for `log_access()`: the user; else the device's label (or MAC) with its id; else `(None, "(unauthenticated)", None)` |

Invariants: resolve the device first, then the user, so "no user" (a group or device-only identity, still enforceable) is never confused with "no identity". `resolve_device()` can write, even when called from a Squid helper.

Consumers: `proxy/sni_helper.py`, `proxy/authz_helper.py`; dashboard `captive_portal_server.py`, `block_page_server.py`, `adguard_report_sync.py`, `services/youtube_watch.py`.

Tests: `tests/test_device_identity.py` (for example `test_resolve_device_self_heals_an_orphaned_binding`, `test_resolve_device_attaches_an_orphaned_binding_to_a_re_added_device_with_its_mac`).

### identity

The write side of the identity model: records MAC/IP observations from discovery and logs identity events to `network_events`.

| Name | Behavior |
|---|---|
| `record_binding(conn, mac, ip, source, seen_at=None, confidence=1.0, confirmed=True, allow_held_move=False)` | records one sighting under `BEGIN IMMEDIATE`; see the rules below |
| `create_pending_device(conn, mac, seen_at)` | inserts a `devices` row with `is_authenticated = 0`, `ignored = 0` (PREAUTH) and returns its id |
| `touch_binding_by_ip(conn, ip, seen_at, source="adguard")` | refreshes `last_seen_at` of the active binding for an IP only when `seen_at` is strictly newer; returns whether it did. For IP-only sources (AdGuard's query log) |
| `active_binding_ip(conn, device_id)` | newest active IP of a device; no production caller |
| `record_network_event(conn, event_type, *, device_id, mac_address, ipv4_address, source, observed_at, payload)` | logs an arbitrary `network_events` row; no production caller |

`record_binding()` rules, in order:

1. An IP outside `local_network` is ignored (keeps container bridge addresses out).
2. A repeat of an active (MAC, IP) pair only refreshes it, re-linking an orphaned `device_id` by MAC (internal #40).
3. An IP in `spoof_quarantine` is never bound to the MAC caught there; a different, confirmed MAC clears the quarantine (internal #39).
4. An unconfirmed sighting (`confirmed=False`: STALE, DELAY, PROBE neighbour entries) never takes an IP or MAC from another active binding (internal #61).
5. A confirmed move of an ignored or login-bypassing device (own flag or its group's) is held in `binding_move_checks` for `controller/move_verifier.py` unless `allow_held_move=True` (internal #39).
6. Otherwise every other active binding for the IP is deactivated (`ip_reassigned`), the MAC's other active binding is deactivated (`ip_changed`, plus an `info` Events row from source `device_discovery`), and the binding is inserted or reactivated.
7. A MAC never seen in any binding and with no `devices` row gets a pending device (`device_auto_created`, plus an `info` Events row); a known MAC without a device gets `binding_pending_association`.

`source` must be one of the `device_bindings.source` CHECK values: `rtnetlink`, `snapshot`, `adguard`, `bettercap`, `active_scan`.

Consumers: `device_identity`; controller `discovery.py`, `rtnetlink_listener.py`, `adguard_discovery.py` (`touch_binding_by_ip`), `move_verifier.py`.

Tests: `tests/test_identity_bindings.py` (for example `test_record_binding_never_leaves_two_active_bindings_for_one_ip`, `test_an_unconfirmed_sighting_never_takes_an_ip_from_its_active_holder`), `tests/test_mac_spoof_guard.py`.

### policy_class

The interception policy class of a device, mirroring `phase3/nftables-manager`'s four sets.

| Name | Behavior |
|---|---|
| `PolicyClass` | enum `AUTHENTICATED`, `PREAUTH`, `BYPASS`, `QUARANTINE` |
| `classify_device(row, group_ignored=False)` | `BYPASS` if `ignored` or `group_ignored`; else `QUARANTINE` if `quarantined_at`; else `AUTHENTICATED` if `is_authenticated` or `bypass_login`; else `PREAUTH` |
| `bump_eligible(row, group_ignored=False)` | `bump_enabled` and the class is `AUTHENTICATED`, never for any other class |
| `to_set_name(policy_class)` | `authenticated`, `unauthenticated`, `bypass`, `quarantine`: the nftables set names and the DesiredPolicy JSON keys |

Invariants: the precedence matches the nftables prerouting order; callers must `LEFT JOIN groups` and pass `group_ignored`, because the function sees one row only. Takes no connection.

Consumers: controller `policy_state.py`, `adguard_sync.py`; dashboard `services/youtube.py`, `services/youtube_watch.py`.

Tests: `tests/test_policy_class.py`.

## Squid plumbing

### squid_helper

The `external_acl_type` stdin/stdout loop shared by both helpers. Protocol details: [proxy-helpers.md](proxy-helpers.md#the-helper-protocol).

| Name | Behavior |
|---|---|
| `run(name, field_count, handler, *, unquote=True, keep_trailing_spaces=False)` | opens one connection, then per line: wrong field count gives `ERR` without calling the handler; fields are percent-decoded; `handler(conn, *fields)` returns a `Decision`; an exception, or anything that is not a `Decision`, gives `ERR` and a stderr line; the reply is written and flushed, then the decision's rows go to the process's `AccessLogWriter`; at end of input the writer is flushed and 0 returned |

Invariants: never calls `db.init_db()` (internal #64). `unquote=False` and `keep_trailing_spaces=True` are unused by the current helpers but tested.

Consumers: `proxy/sni_helper.py` (3 fields), `proxy/authz_helper.py` (7 fields).

Tests: `tests/test_helpers_protocol.py` (`test_protocol_*`), `tests/test_squid_conf_regressions.py::test_sni_helper_field_count_matches_squid_conf_template`.

### access_log_writer

What a Squid helper returns, and how it is logged after Squid has its answer (internal #166).

| Name | Behavior |
|---|---|
| `AccessLogEntry` | frozen model of one row, fields as `write_access()`; `stamped()` fixes `ts` at submit time; `dedupe_key()` is the key `write_access()` compares |
| `Decision(allowed, entries=())`, `Decision.allow(*entries)`, `Decision.deny(*entries)` | a helper's verdict and the rows that record it |
| `AccessLogWriter(connect, *, batch_seconds=0.25, batch_rows=200, capacity=10_000)` | one per helper process; `submit(entry)` never touches the database; a daemon thread with its own connection commits each batch in one `BEGIN IMMEDIATE`; `close()` flushes |
| `RecentKeys(window_seconds)` | the keys this process logged inside the window; a repeat never reaches the queue |
| `DROPPED_ROWS_SETTING`, `DROPPED_AT_SETTING` | `settings` keys `access_log_dropped_rows` (every process adds to it) and `access_log_dropped_at` |

Invariants: a full queue drops its oldest row and counts it. A batch that hits a lock error goes back on the queue; a batch that fails any other way is counted as dropped and the thread carries on. The database dedupe inside the batch is the guard across helper processes.

Consumers: `common/squid_helper.py`, `proxy/sni_helper.py`, `proxy/authz_helper.py`, `dashboard/services/health.py` (the two setting names).

Tests: `tests/test_access_log_writer.py`.

### logging_util

The one `access_log` INSERT.

| Name | Behavior |
|---|---|
| `log_access(conn, *, user_id, username, domain, path, allowed, reason, series_id=None, series_name=None, device_id=None, ip_address=None, block_source=None, ts=None)` | `write_access()` with a `sqlite3.OperationalError` logged as a warning and the row dropped; for callers that log on their own connection (the dashboard) |
| `write_access(conn, *, ...same fields)` | inserts one row unless an identical event is already logged within the window; raises on a lock error |
| `DEDUPE_WINDOW_SECONDS` | 300 |

Dedupe key: `username`, `domain`, `allowed`, `series_id` (null-safe `IS`) and `path` with its query string removed, within `DEDUPE_WINDOW_SECONDS` before now. With `ts` given (a back-filled row, internal #123) the row keeps that time and the window is centred on it. `reason`, `user_id`, `device_id`, `ip_address`, `series_name` and `block_source` are stored but are not part of the key. A path-less row and a path-bearing row are different keys.

Consumers: both Squid helpers; dashboard `block_page_server.py`, `adguard_report_sync.py`, `services/youtube_watch.py`.

Tests: `tests/test_logging_dedupe.py`.

### destination_check

Checks that an intercepted plain-HTTP request really connects to an address of the host it names (internal #68), because Squid runs with `host_verify_strict off`.

| Name | Behavior |
|---|---|
| `check(host, destination, resolver=resolve, fallback=resolve_via_adguard, clock=time.monotonic)` | `OK`, `MISMATCH` or `UNVERIFIED`; see the rules below |
| `resolve(name)` | A records from the first answering resolver in `RESOLVERS`, or `None` |
| `resolve_via_adguard(name)` | A records from AdGuard at `ADGUARD_DNS`, the answer devices got |
| `OK` / `MISMATCH` / `UNVERIFIED` | `"ok"`, `"mismatch"`, `"unverified"` |
| `RESOLVERS` | `("9.9.9.10", "149.112.112.10")`, kept equal to `dns_nameservers` in `proxy/squid.conf.template` |
| `ADGUARD_DNS` | `("127.0.0.1", ADGUARD_DNS_PORT or 5354)` |
| `QUERY_TIMEOUT` / `REMEMBER_SECONDS` | 1.5 s per query; addresses remembered 30 minutes |

`check()` rules: a destination that is not an IP is `UNVERIFIED`; a non-public or IPv6 destination is `OK` (LAN devices, the router); a host that is itself an IP must equal the destination; an address remembered for the host is `OK`; otherwise ask Quad9, then AdGuard, remembering every address seen; a hit is `OK`, an answer without the address (including NXDOMAIN) is `MISMATCH`, no answer at all is `UNVERIFIED`; a host that isn't a valid DNS name is `MISMATCH`. The DNS client is hand-written (`_query()`, `_parse_a_records()`), and the memory is per process, capped at 5000 names (cleared wholesale when full).

Consumers: `proxy/authz_helper.py`.

Tests: `tests/test_destination_check.py` (`test_resolvers_match_squids_own` keeps the resolver list in sync), `tests/test_helpers_protocol.py::test_authz_plain_http_to_another_address_is_denied_and_logged`.

## Crunchyroll

### cr_urls

Classifies a decrypted Crunchyroll URL. No I/O, no state.

| Name | Behavior |
|---|---|
| `RequestKind` | `SERIES_PAGE`, `WATCH_PAGE`, `PLAYBACK`, `UP_NEXT`, `CMS_OBJECTS`, `BLOCKED_SHAPE`, `OTHER` |
| `ClassifiedRequest(kind, ids)` | frozen dataclass; `ids` upper-cased |
| `classify(url)` | see the shapes below |
| `GUARDED_MARKERS` | `/watch/`, `/playback/`, `/cms/objects/`, `/cms/series/`, `/cms/seasons/`, `/discover/up_next/` |

| Shape on `www.crunchyroll.com` | Kind |
|---|---|
| `/series/<id>[/...]` | `SERIES_PAGE` |
| `/watch/<id>[/...]` | `WATCH_PAGE` |
| `/playback/v<n>/[manifest/ or token/]<id>[/...]` | `PLAYBACK` |
| `/content/v<n>/discover/up_next/<id>` | `UP_NEXT` |
| `/content/v<n>/cms/objects/<id>[,<id>...]` | `CMS_OBJECTS` (all ids) |
| `/content/v<n>/cms/series/<id>[/seasons]` | `CMS_OBJECTS` |
| `/content/v<n>/cms/seasons/<id>/episodes` | `CMS_OBJECTS` |
| anything containing a guarded marker that matched none of the above | `BLOCKED_SHAPE` |
| a `.` or `..` path segment, a non-string or empty URL | `BLOCKED_SHAPE` |
| anything else | `OTHER` |

Before matching, the path is percent-decoded and repeated slashes are collapsed (internal #53), so `/pl%61yback/...` and `/watch//<id>` classify like their plain forms. The series, watch, up-next and CMS shapes accept a query string and fragment; the playback shape accepts only a trailing `/...`. Every shape names `www.crunchyroll.com`, so a request to any other host under the Crunchyroll domain is `OTHER` (or `BLOCKED_SHAPE` if it contains a guarded marker).

Consumers: `proxy/authz_helper.py`.

Tests: `tests/test_cr_urls.py`.

### series_resolve

Resolves Crunchyroll object ids (episodes, playback objects) to their parent series id, cache-first in the `series_cache` table.

| Name | Behavior |
|---|---|
| `resolve_series_ids(conn, object_ids)` | `{object_id: series_id or None}`, or `None` when it can't answer (callers deny) |
| `POSITIVE_TTL_SECONDS` / `NEGATIVE_TTL_SECONDS` | 30 days / 1 hour |

Rules: a valid cache hit (positive, or negative stored as the `__missing__` sentinel) answers without the network; the misses go to one `cr_api.SeriesResolver.resolve()` call, whose answers are cached. When the resolver raises `ResolutionError`, each missing id may be served from an expired positive row (`allow_stale=True`); one id without positive history makes the whole call return `None`. An expired positive row is never deleted before the re-resolve, or the stale fallback would have nothing to serve. Failures are recorded in the `cr_resolver_last_error` setting and cleared on the next success. One resolver per process.

Consumers: `proxy/authz_helper.py`.

Tests: `tests/test_series_resolve.py` (`test_resolver_failure_with_stale_positive_cache_serves_stale`, `test_resolver_failure_with_no_prior_cache_fails_closed`).

### cr_api

Crunchyroll's anonymous CMS API: a client-credentials token (the public anonymous web-client id, no account) and the objects endpoint. Does not grant playback.

| Name | Behavior |
|---|---|
| `TokenManager(timeout)` / `.token(force_refresh=False)` | POSTs to `TOKEN_URL`, caches the token until its lifetime minus `TOKEN_REFRESH_MARGIN` (300 s, at least 60 s) |
| `SeriesResolver(timeout)` / `.resolve(object_ids)` | one GET of `OBJECTS_URL` for all de-duplicated, upper-cased ids; retries once with a fresh token on HTTP 401 |
| `series_id_of(entry)` | `episode_metadata.series_id`, else a top-level `series_id`, else the entry's own id when `type == "series"`, else `None` |
| `series_title(series_id)` | best-effort show title; returns `None` on any failure, never raises |
| `ResolutionError` | every failure (HTTP, network, timeout, malformed JSON); callers fail closed |
| `TOKEN_URL` / `OBJECTS_URL` | `https://www.crunchyroll.com/auth/v1/token`, `https://www.crunchyroll.com/content/v2/cms/objects/{ids}` |
| `DEFAULT_TIMEOUT` / `MAX_RESPONSE_BYTES` | 5 s / 2 MiB |

If token requests start failing with `invalid_client`, the anonymous client id (`ANON_BASIC_CREDENTIAL`) was rotated and must be re-derived from the web app.

Consumers: `series_resolve`; dashboard `services/report.py` and `services/users.py` (`series_title()`).

Tests: `tests/test_cr_api.py`.

## Integrations

### integration_registry

The list of integrations and their on/off state (internal #172, design). Entries are data and SQL only; the module imports no integration's own module, so those can import it. Stdlib only.

| Name | Behavior |
|---|---|
| `YOUTUBE`, `CRUNCHYROLL` | the keys |
| `all_integrations()`, `get(key)` | the `Integration` entries (key, name, content type, `enabled_setting`, `person_sql`, `people_sql`, tile kind, site address, admin path). An unknown key raises `KeyError` |
| `enabled(conn, key)` | the household switch: the entry's `enabled_setting` equals `"1"` (`yt_enabled`, `crunchyroll_enabled`) |
| `enabled_for_user(conn, key, user_id)` | on for the household and for that person (YouTube: `users.youtube_stage = 'curated'`; Crunchyroll: a row in `integration_people`). `None` is never on |
| `people_switched_on(conn, key)` | sorted user ids; empty while the household switch is off |
| `tiles_for_user(conn, user_id)` | one dict per integration on for that person: `key`, `name`, `content_type`, `tile_kind` (`watch_page` or `site`), `site_url` |
| `Integration.item_url(kind, target_id)` | where a "New for you" entry leads, from the entry's `item_links` (internal #224); `None` for a kind it has no link for |
| `admin_links()` | every entry's `admin_links` as `{key: {kind: template}}`: where an admin opens an approved thing on the service itself, a `https://` URL with `{id}` (internal #228). YouTube `channel`, `video`; Crunchyroll `show`. `GET /api/v1/meta` sends it to the admin interface, whose `ItemLink` fills in the percent-encoded id |
| `image_hosts()` | every host any integration's pictures may come from; the Kids Dashboard's CSP is built from it |
| `Integration.approved_kinds` | what the Kids Dashboard lists as approved for a person (internal #226): YouTube `channel`, `video`; Crunchyroll `show`. Each needs a source in `dashboard/services/approved_lists.py` |

### integration_news

The kids' "New for you" list (internal #224, design). Class `IntegrationNews`. Stdlib only.

| Name | Behavior |
|---|---|
| `IntegrationNews.record(conn, integration, user_ids, kind, target_id, title, thumbnail_url=None, note=None)` | tells each person, inside the caller's write; approving again brings the entry back as new. Pass only the people newly given access. Keeps a picture only when it is `https` from the entry's `image_hosts` |
| `IntegrationNews.add_note(...)` | the parent's note, on the asker's own unseen entry |
| `IntegrationNews(conn, user_id).items()`, `.unseen_counts()` | the list and the per-integration unseen counts, only for integrations switched on for the person |
| `.mark_seen()`, `.clear()` | the child's own actions; a switched-off integration's entries are left alone |

Callers: `services/youtube.py` `_apply_access()`, `decide_request()`; `services/users.py` `grant_show()`; `services/kid_home.py`, `kids_page.py`.

Consumers: `yt_policy`, `integration_switch`; `proxy/authz_helper.py`; controller `adguard_sync.py`, `yt_sync.py`; dashboard `landing_page.py`, services `youtube`, `youtube_audience`, `integrations`, `users`, `report`.

Tests: `tests/test_integration_registry.py` (the YouTube entry's literals match `yt_policy`'s constants).

To add an integration: add an entry to `_REGISTRY` and its key constant; extend the tests' expected list. If it owns domain rows, declare them in `integration_switch` (below); never seed them.

### integration_switch

Switches an integration on and off (internal #172). Off means none of its rows are in `domains`, `domain_paths` or the `*_domains` tables, so nothing else has to check the switch. The rows are stashed in `integration_stash`, not deleted. Manages Crunchyroll; YouTube's one domain row still follows `yt_policy.sync_embed_domain()`. Every function writes: call inside `db.transaction()`. Stdlib only.

| Name | Behavior |
|---|---|
| `managed_keys()`, `manages_rows(key)` | the integrations switched here; an unknown key raises `KeyError`, an unmanaged one `ValueError` from the functions below |
| `set_enabled(conn, key, enabled)` | writes the setting, then `reconcile()` |
| `set_person(conn, key, user_id, enabled)` | adds or removes the `integration_people` row. Changes who is managed, never what is decrypted |
| `reconcile(conn, key)`, `reconcile_all(conn)` | makes the tables match the switch, from any state. On: restore the stash, then create missing default rows (`protected` set back to 1, edits kept) and path rules this install has not been given. Off: stash the live rows |
| `owned_domain_ids(conn, key)` | the live rows that belong to it: `protected = 1` with a default pattern |
| `has_stash(conn, key)` | whether a stash exists |
| `adopt_restored_rows(conn, key, kept_user_ids)` | after restoring a backup older than format 8: the switch becomes on exactly when the backup held its rows; the people switched on are those kept, or everyone when nobody was kept and it ends up on; then `reconcile()` |
| `check_stash(document)` | raises `ValueError` unless a stash's parsed JSON is one `_restore()` can put back; used on a stash that arrives in a backup |
| `owned_patterns(key)` | the patterns of the integration's default domain rows |

Rules it keeps: rows are never both live and stashed; live rows replace an older stash; a live row with a stashed row's pattern wins on restore; a path rule the admin deleted stays deleted, through a switch off and on too.

Consumers: `defaults/seed_defaults.py` (`reconcile_all` on every proxy start), `common/backup.py` (`reconcile_all` for a format 8 backup, `adopt_restored_rows` for an older one, `check_stash`, `owned_patterns`), dashboard services `integrations`, `users`, `report`.

Tests: `tests/test_integration_switch.py`. `test_off_is_identical_to_never_installed` is the standing check every managed integration must pass: domain tables, DNS deny rules and sni-router's list equal to a database that never had it.

To add an integration that owns domain rows: add its default rows to `_DEFAULT_DOMAINS` (and `_DEFAULT_PATHS`, `_PEOPLE_BEFORE_SWITCHES_SQL` if it has them). The standing test picks it up from `managed_keys()`.

### crunchyroll_defaults

Data only: `DOMAIN_PATTERN`, `DOMAIN_NOTE`, `GLOBAL_SPLICE_DOMAINS` (19), `TRUSTED_DOMAINS` (2), `CRUNCHYROLL_PATHS` (33), `SEEDED_PATHS_SETTING`. Moved from `defaults/seed_defaults.py`. Consumer: `integration_switch`.

## YouTube

How the parts fit together end to end: [YouTube](../features/youtube.md).

### yt_policy

Pure decisions over the database: who is switched on (the household switch is read through `integration_registry.enabled()`), approvals, the DNS hosts to deny, the embedded-player decision, the Watch-page origin and the embed host's `domains` row. No network I/O; a lookup is injected as `resolver`.

| Name | Behavior |
|---|---|
| `effective_stage(conn, device)` | `STAGE_CURATED` when the switch is on and the device's user has `users.youtube_stage = 'curated'`; else `None` (no user, switch off, any other stored value). `devices.youtube_stage` is not read |
| `normalize_stage(value)` | `STAGE_CURATED` or `None` |
| `dns_deny_hosts(stage, bump_ok, blocked_now=False)` | for a switched-on person: `SITE_HOSTS`, plus `EMBED_HOST` when the device isn't bump-eligible or YouTube is blocked for it now; `()` for anyone else |
| `user_options(conn, device)` | `UserOptions(include_shorts, search_enabled, search_daily_limit)`; restrictive defaults for a device without a user |
| `approved_for(conn, kind, target_id, device)` | a channel (`kind="channel"`) or a directly approved video (`"video"`) approved for everyone, the user, the group or the device |
| `approved_ids(conn, kind, device)` | every approved channel or video id for the device |
| `channel_content(conn, channel_id)` | `(include_videos, include_shorts)` of an approved channel, `(False, False)` if not approved |
| `channel_includes_shorts(conn, channel_id)` | the channel's Shorts flag; no production caller |
| `blocked_ids(conn, kind)` / `blocked_by_parent(conn, video_id, channel_id)` / `NOT_BLOCKED_SQL` | the household block list (`yt_blocked`) |
| `video_visible(video, include_shorts)` | embeddable and a known regular video (or Shorts included); no production caller |
| `decide_video(conn, device, video_id, *, resolver=None)` | `VideoDecision(allowed, reason, title)`, see the order below |
| `canonical_watch_origin(conn)` | `https://<optigate hostname>`, the kids' origin on port 443 (`household_origins.HouseholdOrigins.kids`, internal #174) |
| `watch_origins(conn)` | that one origin; neither the admin port nor the box's address is a Watch origin |
| `referer_origin(referer)` | the https origin of a Referer, or `None` for absent, `-`, malformed or non-https |
| `ensure_embed_domain(conn)` | creates or repairs the embed host's `domains` row: `bump`, `generic`, global, protected |
| `sync_embed_domain(conn)` | the row exists exactly while the switch is on and at least one user is switched on; deletes it otherwise. Call inside the caller's transaction |
| `int_setting(conn, key)` | one of `INT_SETTINGS`, parsed and clamped to its range |
| `is_video_id(value)` / `is_channel_id(value)` | 11-character id / `UC` plus 22 characters |
| `SCOPE_TABLES` | `kind -> (root, key, users table, groups table, devices table)`; shared with `dashboard/services/youtube.py` |

`decide_video()` order: a malformed id is `yt_blocked_shape`; the block list (the video, or its channel once known) is `yt_blocked_by_parent` and beats every approval; a directly approved video is `yt_video_approved`; an uncached video goes to `resolver` (none given or nothing found: `yt_not_approved`; resolver raised: `yt_resolution_failed`); an unapproved channel is `yt_not_approved`; a live stream (`live_state` set) is `yt_channel_approved` when the channel's `include_live` is on and `yt_live_not_included` otherwise (internal #171); a Short (or unknown) without both the person's and the channel's Shorts option is `yt_short_not_included`; a regular video (or unknown) from a channel approved for Shorts only is `yt_video_not_included`; otherwise `yt_channel_approved`.

Constants:

| Constant | Value |
|---|---|
| `EMBED_HOST` / `EMBED_DOMAIN_PATTERN` | `www.youtube-nocookie.com` / `www\.youtube-nocookie\.com` |
| `SITE_HOSTS` | `youtube.com`, `www.youtube.com`, `m.youtube.com` (never a YouTube Kids host) |
| `STAGE_CURATED` / `STAGES` | `curated` / `("curated",)` |
| `SHORTS_MAX_SECONDS` | 180: anything longer is a regular video without probing |
| `DEFAULT_DASHBOARD_PORT` | 8787 |
| `INT_SETTINGS` | `yt_quota_daily_limit` (10000, 100 to 1000000), `yt_search_quota_daily` (100, 1 to 100000), `yt_sync_interval_hours` (3, 1 to 24), `yt_search_retention_days` (5, 1 to 30), `yt_channel_video_limit` (5000, 200 to 20000: the most videos of one kind the sync loads from a channel's back catalogue) |

Settings keys (`*_SETTING`): `yt_enabled`, `yt_api_key`, `yt_quota_daily_limit`, `yt_search_quota_daily`, `yt_sync_interval_hours`, `yt_search_retention_days`, `yt_channel_video_limit`, `yt_quota_exhausted_day`, `yt_search_exhausted_day`, `yt_quota_alert_level`, `yt_sync_run_now_requested_at`, `yt_last_sync_at`, `yt_last_sync_error`.

Consumers: `proxy/authz_helper.py`; `yt_api`, `yt_urls`, `yt_block`; dashboard services `youtube`, `youtube_watch`, `youtube_audience`, `integrations`, and `e2e_server.py`; controller `adguard_sync.py`, `yt_sync.py`.

Tests: `tests/test_yt_policy.py` (`test_decide_video_order`, `test_the_block_list_beats_every_approval`, `test_the_embed_domain_exists_only_while_the_integration_is_on_and_used`), `tests/test_authz_youtube.py`.

### yt_urls

Classifies decrypted requests to the embedded-player host, and parses the channel and video references an admin pastes. No I/O.

| Name | Behavior |
|---|---|
| `YtRequestKind` | `EMBED_PAGE`, `EMBED_OTHER`, `PLAYER_API`, `STATS`, `STATIC`, `OTHER` |
| `YtRequest(kind, video_ids)` | frozen dataclass |
| `classify(path)` | `path` is Squid's `%PATH` (path plus query); see the table below |
| `ChannelRef(channel_id, handle)` / `parse_channel_input(text)` | a `UC...` id, an `@handle`, or a youtube.com channel or handle URL; else `None` |
| `parse_video_input(text)` | a video id from a bare id or a watch, `youtu.be`, shorts, embed, live or `/v/` URL; else `None` |
| `FORBIDDEN_EMBED_PARAMS` | `playlist`, `list`, `listtype`, `v`: parameters that make an embed play other videos |
| `RESERVED_EMBED_NAMES` | `videoseries`, `live_stream` |

| Path | Kind |
|---|---|
| `/embed/<valid id>` with no forbidden parameter | `EMBED_PAGE` (the gated request) |
| any other `/embed` form | `EMBED_OTHER` |
| `/youtubei/v1/...` | `PLAYER_API` (ids only in the POST body) |
| `/api/stats/...` (`docid`), `/ptracking` (`video_id`), `/api/timedtext` (`v`) | `STATS`, with the valid ids from that parameter |
| `/s/...`, `/yts/...`, `/generate_204`, `/error_204`, `/favicon.ico`, `/robots.txt` | `STATIC` |
| anything else | `OTHER` |

Consumers: `proxy/authz_helper.py`; dashboard `services/youtube.py` (admin input).

Tests: `tests/test_yt_urls.py`, `tests/test_authz_youtube.py::test_shapes_that_could_load_other_videos_are_denied`.

### yt_api

YouTube Data API v3 client. Every request goes through `call()`, which enforces the key and quota and records the request in `yt_api_calls`.

| Name | Behavior |
|---|---|
| `call(conn, method, params, *, purpose, user_id=None, device_id=None, timeout=5.0)` | GET `API_BASE + method`; before any network use raises `ValueError` for an unknown method or purpose, `NotConfigured` without a key, and `QuotaExceeded` once Google refused for quota today (for a search, also once OptiGate's own count reaches the search allowance); the key travels in the `X-goog-api-key` header, never the URL; one `yt_api_calls` row per request |
| `quota_day(now=None)` / `next_reset(now=None)` | the Pacific-time quota date / the next Pacific midnight in UTC (fixed UTC-8 without a time-zone database) |
| `api_key(conn)` / `is_configured(conn)` | the `yt_api_key` setting |
| `daily_limit(conn)` / `search_limit(conn)` | the admin-set allowances |
| `units_used(conn, day=None)` / `searches_used(conn, day=None)` | today's non-search units / today's searches |
| `is_exhausted(conn)` / `is_search_exhausted(conn)` / `mark_exhausted(conn, *, search=False)` | quota state per Pacific day (`yt_quota_exhausted_day`, `yt_search_exhausted_day`); marking logs one `yt_quota` Events error per day |
| `get_channel(conn, *, channel_id=None, handle=None, purpose="approval")` | one channel's metadata, or `None` |
| `get_channel_banner(conn, channel_id, *, purpose="resolve")` | the banner rewritten onto `BANNER_HOST` (`yt3.ggpht.com`), or `''` |
| `get_videos(conn, video_ids, *, purpose)` | `videos.list` in batches of `BATCH` (50), as `yt_videos`-shaped dicts |
| `playlist_video_ids(conn, playlist_id, page_token=None, *, purpose="sync")` | one page of ids and the next token; a missing playlist (404) is an empty page |
| `search_videos(conn, query, *, user_id, device_id, max_results=25)` | live search, embeddable videos only, `safeSearch=strict`, HTML-unescaped titles |
| `probe_is_short(video_id, timeout=3.0)` | HEAD `https://www.youtube.com/shorts/<id>`: 200 is a Short, a redirect is not, otherwise `None`; no quota |
| `resolve_video(conn, video_id)` | looks up one uncached video (purpose `resolve`), probes Shorts if needed, upserts it and returns the row; the `resolver` for `yt_policy.decide_video()` |
| `video_row(item)` / `upsert_video(conn, row)` | API item to `yt_videos` columns / insert or refresh without touching approval columns, keeping a known `is_short` and description |
| `parse_duration(text)` | ISO 8601 duration to seconds |
| `YouTubeApiError`, `NotConfigured`, `QuotaExceeded`, `ApiHttpError(status, reason)` | callers fail closed on any of them |

Costs: every method costs 1 (`COSTS`); `search` draws on its own daily allowance, the others share the units. `PURPOSES` = `search`, `approval`, `sync`, `resolve`. A quota refusal records 0 units; another HTTP error records the cost.

Consumers: `proxy/authz_helper.py` (`resolve_video`); dashboard services `youtube`, `youtube_watch`, and `e2e_server.py`; controller `yt_sync.py`.

Tests: `tests/test_yt_api.py` (`test_the_key_travels_in_a_header_never_in_the_url`, `test_quota_exceeded_marks_the_day_logs_one_event_and_stops_further_requests`).

### site_policy

Whether a site is blocked for one device right now by the household's own rules (internal #174): the question `controller/adguard_sync.py` answers for every device at once, asked for one. Stdlib only; reads OptiGate's tables and nothing else.

| Name | Behavior |
|---|---|
| `SitePolicy(conn).block(device, host, now=None)` | a `Block`, or `None`. A managed domain the device has no grant for (not `trusted`); else a category the host is in, unless the entry was taken out of the category or the device is excepted from it (the domain's own grants when the pattern is also a managed domain, else a Global Always Allow entry for that exact pattern); assigned gives `category`, an active non-lockout schedule gives `schedule` |
| `Block(kind, name, category, schedule_id)` | `kind` is `domain`, `category` or `schedule`; `name` the category's or the schedule's; `category` what a schedule blocks |

Invariant: the answer equals what the DNS rule builders emit for that device and host. Guard: `tests/test_site_policy.py::test_the_answer_is_the_one_the_controllers_dns_rules_give`.

Consumers: `yt_block`; dashboard `services/kid_home.py` (`SiteCheck`).

### yt_block

Answers "is YouTube blocked for this device right now by something other than the integration": a category (always on, or through an active schedule) or the Domains page.

| Name | Behavior |
|---|---|
| `block_reason(conn, device, now=None)` | `("schedule", name)`, `("category", name)`, `("domain", "")` or `None`; checks `BLOCKING_HOSTS` (`www.youtube.com`, then the embed host); a category hit is skipped when an applicable Always Allow entry covers that pattern |
| `youtube_blocked_now(conn, device, now=None)` | `block_reason() is not None` |
| `KIND_SCHEDULE` / `KIND_CATEGORY` / `KIND_DOMAIN` | the `kind` values |

Invariants: the integration's own deny of youtube.com is not a block reason. A device without an id is never blocked. Needs time-zone data (`schedule_eval`), so the proxy never calls it; the DNS rule enforces it there.

Consumers: controller `adguard_sync.py` (`youtube_blocked_now`, for the embed host's DNS rule); dashboard `services/youtube_watch.py` (`block_reason`, shown on the Watch page).

Tests: `tests/test_controller_yt_dns_rules.py` (`test_a_schedule_blocks_the_player_only_while_it_is_active`, `test_youtube_as_a_managed_domain_the_device_is_not_assigned_blocks_too`).

## DNS filtering

How these modules combine into DNS policy: [DNS filtering](../features/dns-filtering.md) and [controller](controller.md).

### adguard_client

A thin client for AdGuard Home's `/control` API, HTTP Basic auth, standard library only. Each function takes `base_url, username, password` (from the `adguard_url`, `adguard_username`, `adguard_password` settings) and an optional `timeout`.

| Function | Request | Notes |
|---|---|---|
| `get_custom_rules` | `GET /control/filtering/status` | `user_rules`; `null` (fresh instance) is `[]`; a missing key or non-list raises, so a sync never overwrites rules after a malformed read |
| `set_custom_rules` | `POST /control/filtering/set_rules` | full replace; pass the complete list |
| `get_rewrites` | `GET /control/rewrite/list` | plain list |
| `add_rewrite` / `delete_rewrite` | `POST /control/rewrite/add`, `/delete` | `{"domain", "answer"}`; delete matches the exact pair |
| `set_filters_update_interval` | `POST /control/filtering/config` | `{"enabled": true, "interval": hours}`; no Python caller (`adguard/entrypoint.sh` posts this body itself) |
| `refresh_filters` | `POST /control/filtering/refresh` | `{"whitelist": false}`; returns the `updated` count |
| `get_query_log` | `GET /control/querylog?limit=N[&older_than=...]` | the `data` list, newest first |
| `normalize_query_log_time(raw)` | none | AdGuard's fractional-second UTC time truncated to `now_iso()` format; raises on any other shape |
| `get_filters_status` | `GET /control/filtering/status` | the `filters` list |
| `check_host(..., name, client=None)` | `GET /control/filtering/check_host?name=&client=` | AdGuard's decision for one name as one client: `reason`, `rules` (each `text`, `filter_list_id`). Writes no query-log entry (internal #208) |
| `add_filter_url` / `remove_filter_url` | `POST /control/filtering/add_url`, `/remove_url` | `remove_filter_url` has no production caller |
| `set_filter_url_enabled` | `POST /control/filtering/set_url` | `data` replaces the filter's fields, so `name` is resent |
| `get_safesearch_status` / `set_safesearch_settings` | `GET /control/safesearch/status`, `PUT /control/safesearch/settings` | network-wide; the setter replaces every field |
| `set_credential_source(source)` | none | a process-wide callable returning the current `(username, password)`; replaces whatever a caller passes (internal #81) |

Errors: `AdGuardError(message, status_code=None)`; `status_code` separates "unreachable" (`None`) from "rejected" (for example 401 after an admin password change that AdGuard hasn't reloaded). Responses are capped at 16 MiB, and a truncated body raises instead of being parsed.

Consumers: `optigate_rewrite`; dashboard `adguard_report_sync.py`, `dashboard.py`, `services/settings.py`; controller `adguard_sync.py`, `adguard_discovery.py`, `readiness.py`, `sni_router_sync.py`, `main.py`.

Tests: `tests/test_adguard_client.py`.

### optigate_rewrite

Keeps one AdGuard DNS rewrite, `<prefix>.home` to the box's LAN IP, so devices can reach the troubleshooting page by name. Lives here so the dashboard can push it without the controller's `interception` profile.

| Name | Behavior |
|---|---|
| `parse_block_page_ip(dashboard_url)` | the plain IPv4 host of a `DASHBOARD_URL`-shaped value, else `None` |
| `sync_optigate_rewrite(conn, base_url, username, password, block_page_ip, timeout)` | no-op without an IP; deletes only its own previous pair (setting `optigate_rewrite_managed`, internal #60) or another answer for the current hostname, then adds the desired pair if missing |
| `MANAGED_SETTING` | `optigate_rewrite_managed` |

Invariant: never deletes an admin's own `.home` rewrite. Ignored and login-bypassing devices don't use AdGuard and can't resolve the name.

Consumers: dashboard `services/settings.py`, `dashboard.py`, `adguard_report_sync.py`; controller `adguard_sync.py`, `main.py`.

Tests: `tests/test_controller_adguard_sync.py::test_sync_optigate_rewrite_never_deletes_an_admins_own_home_rewrite`, `tests/test_controller_block_page_ip.py`, `tests/test_api_settings.py`.

### household_origins

The two web origins of a household (internal #174), from the `optigate.home` name and `DASHBOARD_URL`'s port. They are separate origins on purpose: a kids' page can never reach an admin session.

| Name | Behavior |
|---|---|
| `HouseholdOrigins(hostname, dashboard_url="")` | refuses an empty host name; lower-cases it and drops a trailing dot |
| `HouseholdOrigins.for_household(conn, dashboard_url=None)` | from `db.optigate_hostname()` and the `DASHBOARD_URL` environment variable |
| `.kids` | `https://<prefix>.home`, port 443, served by `kids-tls`: the landing page, the Watch page, the Kids Dashboard |
| `.dashboard` | `https://<prefix>.home:<port>`, port from `DASHBOARD_URL` (default 8787), served by `dashboard-tls` |

Consumers: `yt_policy` (`canonical_watch_origin()`, `watch_origins()`); dashboard `landing_page.py`, `block_page_server.py`.

Tests: `tests/test_kids_front.py::test_the_kids_origin_has_no_port_and_the_dashboards_follows_dashboard_url`, `::test_origins_follow_the_households_own_name`.

### allowlist_groups

Global Allow groups (internal #27): a named set of `adguard_allowlist` entries sharing one "applies to". Write-through: the group's scope is copied onto each member's own rows, so enforcement keeps reading per-entry rows only. No function commits.

| Name | Behavior |
|---|---|
| `Scope(is_global, user_ids, group_ids, device_ids)` | frozen dataclass |
| `group_scope(conn, group_id)` / `entry_scope(conn, allowlist_id)` | read a scope |
| `write_entry_scope(conn, allowlist_id, scope)` | replace one entry's scope rows |
| `set_group_scope(conn, group_id, scope)` | replace the group's scope and copy what was stored onto every member; returns the member count |
| `create_group(conn, name, scope)` / `find_group(conn, name)` | create (names unique, case-insensitive) / look up |
| `member_ids(conn, group_id)` | member entry ids |
| `add_to_group(conn, allowlist_id, group_id)` | the entry takes the group's scope |
| `remove_from_group(conn, allowlist_id)` | the entry keeps the scope it had |
| `delete_group_and_entries(conn, group_id)` | deletes the group and its entries; returns how many entries |

A grant to a user, group or device deleted meanwhile is skipped rather than failing the whole change.

Consumers: dashboard `dashboard.py`, `services/allowlist.py`.

Tests: `tests/test_allowlist_groups.py`, `tests/test_backup.py::test_global_always_allow_and_its_groups_round_trip`.

### category_list_store

Writes a category's subscription list without holding the write lock for the whole list (internal #166). A full rewrite of a 953K-row list made another writer wait over 5 s; applying a 1% change now makes it wait about 30 ms.

| Name | Behavior |
|---|---|
| `CategoryListStore(conn).replace_subscription(category_id, patterns, content_hash, now)` | stages the list in the connection's temp database (no write lock on the shared file), works out the rows that went and the patterns that are new, applies them `CHUNK_ROWS` (5,000) per transaction, and writes `last_synced_at` and `last_subscription_hash` last |
| `.delete_subscription_rows(category_id)`, `.delete_all_rows(category_id)` | chunked deletes through `db.delete_in_chunks()` |

Invariants: manual rows are never touched, and a listed pattern that already exists as a manual row stays manual. The hash is written last, so a sync cut short leaves the old hash and the next run finishes it. While chunks are applied the category is briefly a mix of the old and new lists. Staging uses a plain `BEGIN`: `BEGIN IMMEDIATE` would take the shared file's write lock.

Consumers: `category_fetch.fetch_and_sync_category()`; `dashboard/services/categories.py` (`delete_category`, `bulk_delete`, which empty a category in chunks before deleting it).

Tests: `tests/test_category_list_store.py`.

### category_fetch

Fetches each category's `subscription_url` and replaces its `source='subscription'` rows in `category_domains`. In `common/` because both the dashboard ("Sync now") and the controller (the daily loop) call it.

| Name | Behavior |
|---|---|
| `fetch_and_sync_category(conn, category, timeout=20.0)` | fetch, follow includes, parse, `re.escape()` each domain, and hand the list to `CategoryListStore.replace_subscription()`, which writes only the difference; manual rows are untouched; returns the domain count |
| `sync_all_categories(conn, timeout=20.0)` | every category with a URL; one failure is logged and skipped; returns `{name: count}` |
| `run_loop(interval, on_error=None, on_success=None)` | a `controller/periodic.py` `PeriodicTask` around `sync_all_categories()` with its own connection; `periodic` is imported inside the function |
| `CategoryFetchError` | any fetch or apply failure |
| `_fetch(url, timeout)` | the HTTP GET, also used by `category_catalog_sync` |

Rules:

- Unchanged content is skipped: the sorted escaped domain set is hashed and compared with `categories.last_subscription_hash`, but only when subscription rows still exist (internal #52); `last_synced_at` advances either way.
- `include:<name>` lines (the v2fly convention) are followed recursively within the same directory, with a cycle guard, at most `MAX_INCLUDED_FILES` (300) files and `MAX_TOTAL_INCLUDE_BYTES` (256 MiB); an unreachable include is skipped.
- Each response is capped at `MAX_RESPONSE_BYTES` (64 MiB). Redirects are followed only to public http(s) targets (`_PublicOnlyRedirects`, internal #102); the stored URL itself is validated when saved (`dashboard/services/categories.py` `validate_subscription_url()`). A hostname that resolves to a private address is a known residual gap.

Consumers: `category_catalog_sync`; dashboard `dashboard.py`, `services/categories.py`, `services/settings.py`; controller `main.py` (`run_loop`, `--category-fetch-interval`, default 86400 s).

Tests: `tests/test_category_fetch.py` (`test_fetch_and_sync_category_repopulates_when_rows_are_gone_but_the_hash_matches`, `test_a_redirect_to_a_private_address_is_refused`).

### category_catalog_sync

Maintains `category_catalog`, the searchable list behind the Categories page's "Add category from catalog" picker, from v2fly/domain-list-community's `data/category-*` files. A catalog row only pre-fills the add form; it is never a category itself.

| Name | Behavior |
|---|---|
| `build_catalog(filenames)` | pure: `category-*` file names to `[{"slug", "display_name", "file_path", "region"}]`; for a region-split family keeps the `-!cn` file as the global entry and skips the bare union file; region files get their code; `_WHOLE_NAME_REGION_OVERRIDE` and `_WHOLE_NAME_DROP` handle names without a suffix |
| `resolve_subscription_url(file_path)` | `https://raw.githubusercontent.com/v2fly/domain-list-community/master/data/<file_path>` |
| `sync_category_catalog(conn, timeout=20.0)` | lists the repository through GitHub's git-trees API (`recursive=1`; the contents API truncates at 1000 entries) and replaces the whole table in one transaction; raises `CategoryFetchError` and leaves the table alone on failure |
| `start(interval=86400.0, timeout=20.0, stop_event=None)` | a daemon thread that syncs immediately, then every `interval`; failures are logged and skipped |

Region codes recognized: `cn`, `ru`, `ir`, `jp`, `hk`, `uk`, `mm`. Region rows stay hidden unless the `show_region_specific_categories` setting is `1`.

Consumers: dashboard `dashboard.py` (`start()` at process start, regardless of profile), `services/settings.py` (the refresh button, `POST /api/v1/settings/category-catalog/refresh`), `services/categories.py` (`resolve_subscription_url()`); `defaults/seed_defaults.py` (the AI category URL).

Tests: `tests/test_category_catalog_sync.py`.

### blocklist_parser

Pure text extraction from fetched blocklists.

| Name | Behavior |
|---|---|
| `parse_hostlist(text)` | de-duplicated, lower-cased plain domains in first-seen order; NOT regex-escaped (callers escape) |

| Line format | Example | Handling |
|---|---|---|
| comment or blank | `# ...`, `! ...` | skipped |
| AdGuard / uBlock | `\|\|example.com^$important` | host taken, modifiers ignored |
| hosts file | `0.0.0.0 example.com alias.example.com` | every token after `0.0.0.0`, `127.0.0.1`, `::` or `::1` |
| URL | `https://example.com/path?x=1` | the URL's host |
| bare domain | `example.com` | taken |
| v2fly | `domain:example.com @ads`, `full:example.com` | prefix and `@attribute` tags stripped, then parsed as above; `keyword:`, `regexp:`, `include:` lines skipped |

Anything else (exception rules, regex rules, malformed lines) is skipped silently.

Consumers: `category_fetch`.

Tests: `tests/test_blocklist_parser.py`.

### schedule_eval

When schedules are active. A schedule is active while any of its `schedule_windows` is open, evaluated in the schedule's own IANA time zone.

| Name | Behavior |
|---|---|
| `window_is_active(window, time_zone, now_utc)` | pure; same-day window `[start, end)` on a listed day; equal start and end means all day; an overnight window (end before start) also covers the next morning after a listed day |
| `windows_for(conn, schedule_id)` | the schedule's windows |
| `schedule_is_active(conn, schedule_row, now_utc)` | the bare clock check, ignoring overrides |
| `next_window_start(windows, time_zone, now_utc, within)` | the next opening within `within`, DST-aware (a skipped wall time opens when the clock jumps past it) |
| `change_points(windows, time_zone, now_utc, within)` | every moment within `within` at which one of the windows could open or close (each start, each end, each midnight), in order, UTC. A superset on purpose: the kids' "now and next" (`services/kid_home.py`, internal #174) asks what is active at each one |
| `uncovered_spans(schedules_with_windows, start_utc, end_utc)` | pure; the gaps no window covers, exact to the minute |
| `active_override_for_target(conn, now_utc, *, user_id, group_id, device_id)` / `active_override_for_device(conn, device, now_utc)` | the unexpired `schedule_overrides` row for the target; device beats user beats group |
| `schedule_is_active_for_target(conn, schedule_row, now_utc, *, user_id, group_id, device_id)` / `schedule_is_active_for_device(conn, schedule_row, device, now_utc)` | the enforcement check: an override for the target makes only its named schedule active and every other one inactive; a fallback (`is_fallback`) is active only while no regular schedule of the target is |
| `is_fallback(schedule_row)` | tolerant of rows without the column |
| `active_schedules_for_target(conn, now_utc, *, user_id, group_id, device_id)` | every schedule in effect for the target now, lockouts first |
| `is_full_lockout_active(conn, device, now_utc)` | any `lockout_all` schedule active for and targeting the device |

Invariants: a naive `now_utc` is UTC; stored times must be `HH:MM` (the dashboard and `backup._validate()` check this; a malformed value raises here and stops whatever loop called it, internal #51). Needs `zoneinfo` data (`tzdata` in the dashboard and controller images).

Consumers: `yt_block`; controller `policy_state.py` (`is_full_lockout_active`), `adguard_sync.py`; dashboard `dashboard.py`, `schedule_coverage.py` (`uncovered_spans`), services `groups`, `overrides`, `schedules`, `users`.

Tests: `tests/test_schedule_eval.py`, `tests/test_schedule_fallback.py`.

## Operations

### auth

PBKDF2-SHA256 password hashing for the admin login and kids' portal logins.

| Name | Behavior |
|---|---|
| `hash_password(password)` | `pbkdf2_sha256$260000$<16-byte salt hex>$<digest hex>` |
| `verify_password(password, encoded)` | constant-time digest compare; `False` for a wrong field count, a non-integer iteration count or another algorithm; a non-hex salt or an iteration count below 1 raises `ValueError` |
| `verify_admin_credentials(username, password, expected_username, expected_hash)` | `False` when no admin is configured; always runs both the hash and a constant-time username compare, so timing doesn't reveal the username (internal #79) |
| `ITERATIONS` / `ALGORITHM` | 260000 / `pbkdf2_sha256` |

The stored iteration count is honored, so raising `ITERATIONS` keeps old hashes valid.

Consumers: dashboard `dashboard.py`, `captive_portal_server.py`, `e2e_server.py`, `services/settings.py`, `services/users.py`, `webapi/auth_routes.py`.

Tests: `tests/test_auth.py`.

### rate_limit

| Name | Behavior |
|---|---|
| `RateLimiter(max_attempts, window_seconds)` | per-key sliding window of failures, thread-safe, in memory |
| `.is_limited(key)` | `True` once `max_attempts` failures fall inside the window; prunes expired entries for that key |
| `.record_failure(key)` / `.clear(key)` | add a failure / forget the key after a success |

State is per process and lost on restart, an accepted tradeoff on a LAN-only box. Each login surface holds its own instance.

Consumers: dashboard `dashboard.py`, `captive_portal_server.py`.

Tests: `tests/test_rate_limit.py`.

### backup

Configuration export and restore (the dashboard's backup feature). The CA certificate files and the encryption of secrets are handled by `dashboard/services/settings.py`, not here; see [Backup secrets and encryption](../security/backup-encryption.md).

| Name | Behavior |
|---|---|
| `export_config(conn)` | a JSON-ready dict: `format_version`, allowlisted `settings` except `ENCRYPTED_SETTINGS`, every configuration table by `SELECT *`, manual `category_domains` only, directly approved `yt_videos` only |
| `export_secrets(conn)` | the `ENCRYPTED_SETTINGS` this install has; the caller must encrypt them before they leave the box |
| `restore_config(conn, data, secrets=None)` | validates the file first (`RestoreError` before anything is written), then a full replace with original row ids in one `BEGIN IMMEDIATE` transaction; a problem found during the replace (an unknown column name) raises `RestoreError` and rolls everything back. `secrets` is `export_secrets()`'s shape; without it the install's current `ENCRYPTED_SETTINGS` stay |
| `RestoreError` | invalid file, unknown version, malformed section, bad time zone or time, unknown column name (internal #109) |
| `FORMAT_VERSION` / `_READABLE_VERSIONS` | 8 / 1 to 8 |
| `switch_changes(conn, data)` | every integration switch `restore_config(data)` would flip, without writing: `{integration, name, enabled, person}`, `person` `None` for the household switch (internal #172). Raises `RestoreError` for a file that can't be restored |
| `carries_switches(data)` | True from format 8 on: the backup says which integrations are on |
| `SETTINGS_ALLOWLIST` | the settings keys a backup carries; everything else is excluded by default |
| `HASHED_SETTINGS` / `ENCRYPTED_SETTINGS` | how a backup protects each credential setting (internal #176): a one-way hash stays in the config; a secret presented to another service (`adguard_username`, `adguard_password`, `yt_api_key`) never does |
| `has_unprotected_secrets(data)` | True for a backup before version 7 with a credential in plain text |
| `EXCLUDED_SETTINGS` / `EXCLUDED_TABLES` | every other key and table, each with the reason |

Restore details: deleting the six root tables (`users`, `groups`, `devices`, `domains`, `categories`, `schedules`) cascades the child rows; an older backup without a section (Global Allow before version 2, YouTube approvals before 4, the block list before 5) leaves that section as it is, and for Global Allow and YouTube approvals saves their per-user/group/device grants first and re-attaches them by username, group name or MAC; versions 1 and 2 have their single schedule window converted. Afterwards it runs `db.escape_legacy_dot_patterns()`, `db.anchor_bare_root_path_rules()`, re-runs the curated allowlist copy and `db.relink_orphaned_bindings()`, upserts only allowlisted settings, and makes each integration's rows match its switch (format 8: the backup's switches, people and stash; older: `integration_switch.adopt_restored_rows()`).

Invariant: every table in `db.SCHEMA` and every settings key found in the code must be either backed up or listed as excluded.

Consumers: dashboard `dashboard.py`, `services/settings.py`.

Tests: `tests/test_backup.py` (`test_every_table_is_backed_up_or_deliberately_excluded`, `test_every_setting_is_backed_up_or_deliberately_excluded`, `test_restore_rejects_a_column_name_that_is_not_a_real_column`, `test_every_credential_setting_declares_how_a_backup_protects_it`), `tests/test_backup_youtube.py`.

### secret_envelope

The passphrase-encrypted file a full backup keeps its secrets in (internal #176): AES-256-GCM, with the key derived by Argon2id (scrypt as the fallback). The one module in `common/` that needs a third-party package (`cryptography`); the import is inside the functions, so images without the package can still import the module. Format and reasoning: [Backup secrets and encryption](../security/backup-encryption.md).

| Name | Behavior |
|---|---|
| `seal(plaintext, passphrase, kdf=None)` | bytes: magic, a JSON header line (key-derivation settings and salt), nonce, ciphertext and tag; a fresh salt and nonce every call |
| `open_sealed(blob, passphrase)` | the plaintext, or `WrongPassphrase` (wrong passphrase or a changed file) or `EnvelopeError` (not an envelope, a newer version, or settings outside the allowed bounds) |
| `ARGON2ID`, `SCRYPT` | the settings new envelopes are written with |

Invariants: the magic and header are authenticated as associated data; header settings are bounded before any key derivation runs; the passphrase is NFKC-normalised.

Consumers: dashboard `services/settings.py`.

Tests: `tests/test_secret_envelope.py`.

### stored_secrets

The AdGuard API password and the YouTube API key, encrypted in their `settings` rows (internal #176): `enc:v1:<base64>`, AES-256-GCM, the setting's name as associated data, the key in a file outside the database (`OG_SECRETS_KEY_PATH`, default `/secrets/stored-secrets.key`). Full description: [Stored secrets and first-run passwords](../security/stored-secrets.md).

| Name | Behavior |
|---|---|
| `SECRET_SETTINGS` | `adguard_password`, `yt_api_key` |
| `get_secret(conn, name, default="")` | the real value; `default` when not set or not decryptable (reported, never returned as ciphertext) |
| `set_secret(conn, name, value)` | stores it encrypted; raises `StoredSecretError` and stores nothing when it cannot |
| `set_secret_if_absent(...)` | first-run seeding; keeps the value as given (reported) when it cannot encrypt |
| `protect(name, value)` / `reveal(name, stored)` | the stored form and back; `reveal` passes plain text through |
| `encrypt_stored(conn)` / `decrypt_stored(conn)` | convert values left in plain text; back again for a rollback |
| `ensure_key()` | creates the key file if missing (proxy entrypoint) |
| `status(conn)` and `python3 stored_secrets.py status\|encrypt\|decrypt` | state per secret, never a value |

Invariants: these two settings are never read or written with `db.get_setting()` / `set_setting()`; a read never creates a key; a save never falls back to plain text.

Consumers: `yt_api.api_key()`, `backup.export_secrets()` / `restore_config()`, dashboard (`services/settings.py`, `services/youtube.py`, `adguard_report_sync.py`, `dashboard.py`), controller `main.py`, proxy `authz_helper.py` through `yt_api`.

Tests: `tests/test_stored_secrets.py`.

### system_events

The admin-visible operational log behind the Events page: failures, the recovery that ends them, and a few rare `info` events. Not a firehose.

| Name | Behavior |
|---|---|
| `log_event(conn, source, severity, message, detail=None)` | inserts without committing (a caller's open transaction stays open; outside one each statement autocommits); `severity` must be `error`, `recovery` or `info` (`ValueError` otherwise); an identical `error` (same source and message) within 600 s is skipped (internal #97); prunes the table to the newest 5000 rows |
| `failure_recovery_callbacks(source)` | `(on_error, on_success)` for a `PeriodicTask`: every failure logs an `error`; `recovery` only on a failure-to-success transition, tracked in memory; each call opens and closes its own connection and swallows its own failures |

Invariants: the 5000-row cap exists because failed logins write here, so the table is partly attacker-controlled. `log_event()` never commits, so it is safe inside a caller's transaction (internal #166; `tests/test_system_events.py::test_log_event_leaves_its_callers_open_transaction_open`).

Consumers: `identity`, `yt_api`; dashboard `dashboard.py`, `captive_portal_server.py`, `device_performance.py`, `diagnostic_poller_status.py`, `host_tuning_status.py`, `ipv6_watch.py`, `schedule_coverage.py`, services `devices`, `settings`; controller `main.py`, `arp_stall_detector.py`, `move_verifier.py`, `network_sweep.py`, `sni_router_sync.py`, `yt_sync.py`.

Tests: `tests/test_system_events.py`.

### sdnotify

Minimal systemd notify client.

| Name | Behavior |
|---|---|
| `notify(message)` | one datagram to `NOTIFY_SOCKET` (`@` means the abstract namespace); `False` when unset |
| `ready()` / `watchdog()` | `READY=1` / `WATCHDOG=1` |
| `watchdog_usec()` | `WATCHDOG_USEC` as an int, or `None`; no production caller |

Consumers: controller `main.py`.

Tests: `tests/test_sdnotify.py` (the socket tests need `AF_UNIX`).

### haproxy_admin_client

Client for sni-router's HAProxy runtime socket, one command per connection.

| Name | Behavior |
|---|---|
| `HAProxyAdminClient(socket_path, timeout=5.0)` | |
| `.command(line)` | sends one line, returns the whole reply; a rejected command is reply text, not an exception |
| `.command_ok(line)` | for commands whose success reply is empty; any reply raises `HAProxyAdminError` (internal #50) |
| `escape_cli_arg(value)` | doubles backslashes and escapes `;` and spaces, so a regex arrives verbatim (HAProxy's CLI would otherwise turn `\.` into `.`) |
| `HAProxyAdminError` / `HAProxyAdminConnectionError` | rejected command / socket failure |
| `DEFAULT_ADMIN_SOCKET_PATH` | `/run/sni-router/haproxy-admin.sock` |

Consumers: controller `sni_router_sync.py` only. The dashboard shows sni-router traffic counts from settings the controller writes, not from this socket.

Tests: `tests/test_controller_sni_router_sync.py` (`test_sync_once_raises_when_haproxy_rejects_a_pattern`, `test_sync_once_raises_on_unreachable_admin_socket`).

### nic_health

Reads, from sysfs, whether the primary interface has Receive Packet Steering enabled and its drop counters, for the Health page.

| Name | Behavior |
|---|---|
| `detect_primary_interface()` | the default-route interface from `/proc/net/route`, or `None` |
| `rps_enabled(iface)` | `True` if any `rx-*` queue has a non-zero `rps_cpus` mask, `False` if none, `None` without a `queues` directory |
| `nic_drop_counters(iface)` | `rx_missed_errors`, `rx_dropped`, `rx_packets`, or `None` |
| `nic_load_status(iface=None)` | the Health card dict; `available: False` when host networking isn't visible |
| `with_baseline(status, baseline)` | adds deltas since the admin's "Reset counters" baseline (setting `nic_health_baseline`), flagging an interface change or a real counter reset |

Consumers: dashboard `dashboard.py`, `services/health.py`.

Tests: `tests/test_nic_health.py`, `tests/test_api_health.py`.

### oui_lookup

MAC prefix to vendor name, a display aid on the devices-awaiting-login list. Never used to associate or label devices.

| Name | Behavior |
|---|---|
| `vendor_for_mac(mac_address, table=None)` | longest prefix wins (9, then 7, then 6 hex digits); `None` for malformed or unknown MACs |

The table is `data/oui_prefixes.tsv`, loaded once per process; a missing file means no vendor names (format and refresh: [seed-data.md](seed-data.md)).

Consumers: dashboard `dashboard.py`, `services/devices.py`.

Tests: `tests/test_oui_lookup.py`.

## Gotchas

- **`find_domain()` returns the first match by `id`, not the most specific.** A broad pattern added earlier wins over a narrower one added later, and the winner's mode decides bump, splice or trusted. Guard: `tests/test_matching.py::test_find_domain_first_match_wins_by_insertion_order`.
- **Path rules are unanchored.** `matching.path_allowed()` uses `re.search`, so a rule without `^` matches anywhere in the path and query (`/v1/` in `CRUNCHYROLL_PATHS` does). A rule of exactly `^/` opens the whole site, which is why `db.anchor_bare_root_path_rules()` rewrites it. Guard: `tests/test_wildcard_patterns.py::test_the_startup_migration_anchors_a_stale_homepage_path_rule`.
- **A domain-regex timeout reads as "no matching row".** `find_domain()` then treats the hostname as unconfigured, which the helpers allow. Guard for the timeout itself: `tests/test_matching.py::test_find_domain_does_not_hang_on_catastrophic_backtracking`.
- **`system_events.log_event()` must never commit.** It runs inside `identity.record_binding()`'s transaction (device moved, new device); until internal #166 its `commit()` ended that transaction early, so the statements after it ran unprotected and could not roll back.
- **`device_identity.resolve_device()` can write.** Self-healing an orphaned binding inserts or updates under `BEGIN IMMEDIATE`, even inside a Squid helper. Guard: `tests/test_device_identity.py::test_resolve_device_only_self_heals_once`.
- **`logging_util` dedupe ignores `reason`.** Two decisions that differ only in reason within five minutes produce one row, the first. Guard for the key: `tests/test_logging_dedupe.py::test_identical_call_within_window_is_suppressed`.
- **`blocklist_parser` returns plain domains; storing them unescaped makes every dot a wildcard.** Escape with `re.escape()` before writing `category_domains` (as `category_fetch` does). Guard: `tests/test_category_fetch.py::test_fetch_and_sync_category_inserts_escaped_domains`.
- **`find_categories_for_hostname()`'s fast path depends on literal patterns.** It compares escaped suffixes by string equality, so a pattern written in another escaping style is only found by the slow path, and only for manual rows that contain a regex character. Guard: `tests/test_matching.py::test_find_categories_for_hostname_finds_a_typed_hyphenated_domain`.
- **`category_overrides` is always empty.** `_migrate_locked()` ports and deletes every row on each start, so `find_categories_for_hostname()`'s `overridden` flag is `False` in practice; exceptions live in `adguard_allowlist`. Guard: `tests/test_db_adguard_allowlist_migration.py::test_migrate_ports_a_pre_existing_category_override_into_adguard_allowlist`.
- **`yt_policy.effective_stage()` reads only the person's switch.** A device without a user, or a stale `devices.youtube_stage`, is never affected. Guard: `tests/test_yt_policy.py::test_only_the_persons_switch_counts_never_the_device_or_a_legacy_stage`.
- **`yt_api` only spends quota through `call()`.** Bypassing it skips the key-in-header rule, the quota guard and the usage record. Guard: `tests/test_yt_api.py::test_the_key_travels_in_a_header_never_in_the_url`.
- **`auth.verify_password()` raises on some corrupt hashes.** A non-hex salt or a zero iteration count raises `ValueError` instead of returning `False`; it only matters for a damaged database.
- **A new settings key fails CI until `backup.py` classifies it, but only where the scan looks.** The scan matches `get_setting`/`set_setting` calls with a literal key and module constants named `*SETTING*` or `*_KEY*`, in the top-level `.py` files of `common/`, `dashboard/`, `controller/`, `proxy/` and `defaults/`; a key used only under `dashboard/services/` or `dashboard/webapi/` is not seen, so classify it by hand. Guard: `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`.
