# Common library reference

One entry per module in `common/`: what it is for, its public functions and constants, the invariants it keeps, who imports it and which tests cover it. Read the entry before calling into or changing a module; for tables and columns go to [schema](../database/schema.md).

**Source:** `common/*.py` (79 modules), `common/data/`
**Related:** [Backend overview](overview.md), [Squid helpers](proxy-helpers.md), [Controller](controller.md), [Seed data](seed-data.md), [Database schema](../database/schema.md), [Dashboard services](../dashboard/services.md)

## At a glance

- 79 flat modules, imported by bare name (`import db`) in the proxy, dashboard and controller images and in tests; how that works is in [overview](overview.md#import-model).
- Standard library only, except `cryptography`, which `secret_envelope`, `stored_secrets` and `tunnel_key` import inside their functions (every image has it; [overview](overview.md#interpreters-and-dependencies)); keep everything importable on Python 3.11 (the proxy's interpreter).
- Every module that touches the database takes a `sqlite3.Connection` as its first argument. The only places in `common/` that open their own are `db.init_db()` (when given none), `squid_helper.run()`, the callbacks from `system_events.failure_recovery_callbacks()`, `category_fetch.run_loop()` and `category_catalog_sync.start()`.
- Modules that make network calls: `cr_api`, `yt_api`, `technitium_client`, `category_fetch`, `category_catalog_sync`, `ntfy_sender`, `ddns` (HTTP), `destination_check` and `technitium_alert` (DNS over UDP), `haproxy_admin_client` and `sdnotify` (UNIX sockets). Everything else is pure or database-only.
- Pure (no I/O at all): `dns_wire`, `cr_urls`, `yt_urls`, `blocklist_parser`, `policy_class`, `rate_limit`, `auth`, `schedule_eval.window_is_active()`/`next_window_start()`/`uncovered_spans()`, `holiday_calendar.HolidayDates`/`HolidayCalendar`, `category_catalog_sync.build_catalog()`.
- Settings keys a module owns are module constants ending in `_SETTING` where possible; every key must be classified in `common/backup.py`.
- Each module has a `tests/test_<module>.py` (a few share one; see each entry).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| New column or table | `db.SCHEMA` and `db._migrate_locked()` | `backup.py` table lists, a migration test, [schema](../database/schema.md) |
| Who a grant or block applies to | `matching.device_domain_reason()`, `device_allowlist_reason()`, `category_applies_to_device()`, `schedule_applies_to_target()` | the same rule in `policy_snapshot.PolicySnapshot`, `controller/dns_rules.py`, `tests/test_matching.py`, `tests/test_policy_snapshot.py` |
| A new table or setting a decision reads | `policy_snapshot.PolicySnapshot.load()` | `db.GENERATION_TABLES` / `GENERATION_SETTINGS`, [schema](../database/schema.md#config_generation) |
| Domain pattern syntax | `matching.wildcard_to_pattern()`, `domain_suffix_regex_body()` | `dashboard/services/patterns.py`, `tests/test_wildcard_patterns.py` |
| What a hand-written pattern may hold | `portable_regex.PortableRegex` | `dashboard/services/patterns.py`, `controller/sni_router_sync.py`, `tests/test_portable_regex.py` |
| Client IP to device | `device_identity.resolve_device()` | `tests/test_device_identity.py` |
| How discovery records bindings | `identity.record_binding()` | `tests/test_identity_bindings.py`, `tests/test_mac_spoof_guard.py` |
| Interception policy class | `policy_class.classify_device()` | `phase3/nftables-manager/internal/policy` (same precedence), `tests/test_policy_class.py` |
| Access-log dedupe | `logging_util.write_access()` | `tests/test_logging_dedupe.py` |
| A Crunchyroll URL shape | `cr_urls.classify()` | `common/crunchyroll_defaults.py` `CRUNCHYROLL_PATHS`, `tests/test_cr_urls.py`, `tests/test_helpers_protocol.py` |
| YouTube approval rules | `yt_policy.decide_video()` | `tests/test_yt_policy.py`, `tests/test_authz_youtube.py`, [YouTube](../features/youtube.md) |
| A YouTube Data API call | `yt_api.call()` and its wrappers | `tests/test_yt_api.py` |
| A name shared with Technitium (`/config/dns` files, probe name, box resolver, API port, token file) | `dns_layout` | `tests/test_technitium_service.py`, [Technitium](../server/technitium.md) |
| Blocklist formats | `blocklist_parser.parse_hostlist()` | `tests/test_blocklist_parser.py` |
| Schedule timing | `schedule_eval` | `tests/test_schedule_eval.py`, `tests/test_schedule_fallback.py` |
| Holidays (which weekday a date counts as) | `holiday_calendar` | `tests/test_holiday_calendar.py` |
| What a backup contains | `backup.SETTINGS_ALLOWLIST`, `_ALL_TABLES`, `FORMAT_VERSION` | `tests/test_backup.py`, `tests/test_backup_youtube.py` |

## Module index

| Module | Group | Purpose | Tests |
|---|---|---|---|
| `db` | Database | schema, migrations, connections, settings, timestamps | `test_db_*.py`, `test_system_events.py`, `test_wildcard_patterns.py` |
| `matching` | Matching | domain/path regexes, grant checks, LAN check, category lookup | `test_matching.py`, `test_wildcard_patterns.py` |
| `portable_regex` | Matching | which hand-written site patterns Python, HAProxy's PCRE2 and the DNS App's .NET engine read alike | `test_portable_regex.py` |
| `schema_migrations` | Database | numbered migrations: `Migration`, `MigrationRunner`, `CoreVersion` / `FolderVersion`, `TableRebuild` | `test_db_numbered_migration.py` |
| `policy_snapshot` | Matching | the policy tables read once per edit; the same answers as `matching` without a query | `test_policy_snapshot.py` |
| `device_identity` | Identity | client IP to `devices` row, for request handlers | `test_device_identity.py` |
| `identity` | Identity | writes MAC/IP bindings and identity events | `test_identity_bindings.py`, `test_mac_spoof_guard.py` |
| `policy_class` | Identity | interception policy class of a device | `test_policy_class.py` |
| `sent_path` | Squid plumbing | `SentPath`: whether a path as the site is sent it could be read as another one | `test_hidden_paths.py` |
| `squid_helper` | Squid plumbing | `external_acl_type` line protocol loop | `test_helpers_protocol.py`, `test_squid_conf_regressions.py` |
| `logging_util` | Squid plumbing | deduplicated `access_log` writer | `test_logging_dedupe.py` |
| `access_log_writer` | Squid plumbing | a helper's `Decision`, and the queue and thread that log it after the reply | `test_access_log_writer.py` |
| `proxy_request` | Squid plumbing | what both helpers decide the same way, and `RequestLog`, a request's access_log rows | `test_helpers_protocol.py`, `test_authz_youtube.py`, `test_youtube_golden.py` |
| `destination_check` | Squid plumbing | does plain HTTP really go to the site it names | `test_destination_check.py` |
| `dns_wire` | Squid plumbing | DNS query packets and answers for the box's own lookups | `test_dns_wire.py` |
| `cr_urls` | Crunchyroll | classify a decrypted Crunchyroll URL | `test_cr_urls.py` |
| `series_resolve` | Crunchyroll | object id to series id, cached in SQLite | `test_series_resolve.py` |
| `cr_api` | Crunchyroll | anonymous CMS API client | `test_cr_api.py` |
| `http_errors` | Integrations | `error_body()`: an error reply's body, empty when it can't be read, so a client still reports the status | `test_http_errors.py` |
| `integration_registry` | Integrations | which integrations exist; household and per-person on/off; kids' Home tiles | `test_integration_registry.py` |
| `integration_switch` | Integrations | switching on and off; the stash; rows after a restore | `test_integration_switch.py` |
| `integration_news` | Integrations | the kids' "New for you" list: recording newly approved things, reading them per person | `test_integration_news.py` |
| `crunchyroll_defaults` | Integrations | Crunchyroll's default domain rows and path rules (data) | `test_integration_switch.py` |
| `own_rule` | Integrations | `OwnRule`: a parent's rule set aside in `domains.own_rule`, checked as it is read | `test_lent_sites.py` |
| `site_row` | Integrations | `SiteRow`: an integration takes a site's row and gives it back | `test_lent_sites.py` |
| `site_grants` | Integrations | `SiteGrants`: what a row decides for one device while an integration uses it (`own_rule()`, `reason()`), which integration a row belongs to (`integration()`, `integration_at()`), and whether a block of the site spares it (`spares()`) | `test_lent_sites.py` |
| `integration_folders` | Integrations | an integration's own folder (`integrations/<name>/`): its files and the modules each part of OptiGate loads from it | `test_integration_folders.py` |
| `integration_categories` | Integrations | which categories block an embedded-player integration's own hosts for the people it is on for (`CategoryScope`) | `test_integration_categories.py` |
| `curated_scope` | Integrations | who a curated approval is for: everyone, a person, a group or a device | `test_curated_scope.py`, `test_yt_policy.py` |
| `curated_tables` | Integrations | a curated integration's block list, watch log and API call log over its own tables | `test_curated_tables.py`, `test_yt_policy.py`, `test_yt_api.py` |
| `credential_check` | Integrations | whether a platform took the credentials in use now, for "Saved, and working" | `test_credential_check.py`, `test_api_youtube.py`, `integrations/twitch/tests/test_twitch_admin.py` |
| `watch_origin` | Integrations | the Watch page's origin and the embed check's Referer gate | `test_watch_origin.py`, `test_authz_youtube.py` |
| `yt_policy` | YouTube | approvals, embed decision | `test_yt_policy.py`, `test_authz_youtube.py` |
| `yt_urls` | YouTube | classify embedded-player requests, parse admin input | `test_yt_urls.py` |
| `yt_restricted` | YouTube | YouTube's Restricted Mode addresses, for the proxy's diagnostic row | `test_yt_restricted.py`, `test_authz_youtube.py` |
| `yt_api` | YouTube | Data API client with quota accounting | `test_yt_api.py` |
| `yt_block` | YouTube | is YouTube blocked for a device right now by other rules | `test_controller_yt_dns_rules.py` |
| `site_policy` | DNS filtering | is a site blocked for one device right now by the household's own rules | `test_site_policy.py` |
| `dns_layout` | DNS filtering | names shared with Technitium: `/config/dns` files, probe name, box resolver, API port, token file | `test_technitium_service.py` |
| `dns_resolver` | DNS filtering | the upstream resolver choice for Technitium: defaults, validation, settings/set parameters | `test_dns_resolver.py` |
| `dns_settings_error` | DNS filtering | `DnsSettingsError`, the base of the resolver's and protections' validation errors | `test_dns_resolver.py`, `test_dns_protections.py` |
| `dns_protections` | DNS filtering | AAAA filtering and rebinding protection settings, their validation and policy block | `test_dns_protections.py` |
| `technitium_client` | DNS filtering | Technitium's HTTP API client; `read_token(path)` | `test_technitium_client.py` |
| `dns_status` | DNS filtering | judge the DNS server: status.json, the policy in force, Technitium's health check | `test_dns_status.py` |
| `technitium_alert` | DNS filtering | the Technitium-trouble alert's stored shape (`dns_server_alert`) and the DNS-port probe | `test_controller_dns_server_alert.py`, `test_api_health.py` |
| `dns_versions` | DNS filtering | Technitium versions: the release number, the switch request, the settings the controller mirrors | `test_dns_versions.py` |
| `optigate_rewrite` | DNS filtering | the block page's address from `DASHBOARD_URL`; the retired rewrite's setting name | `test_controller_block_page_ip.py` |
| `household_origins` | DNS filtering | the kids' and the admin dashboard's web origins | `test_kids_front.py` |
| `allowlist_groups` | DNS filtering | Global Allow groups, write-through scope | `test_allowlist_groups.py` |
| `category_fetch` | DNS filtering | fetch category subscription lists | `test_category_fetch.py` |
| `timed_download` | DNS filtering | `TimedHTTPHandler(connect)`, `TimedHTTPSHandler(connect)`: urllib handlers that end a download after `MAX_SECONDS` in all, whatever the server's pace | `test_timed_download.py` |
| `fetch_target` | DNS filtering | `FetchTarget(url).is_public()`: whether OptiGate itself may fetch a URL (http(s), not localhost, no non-public address in any spelling); `PublicConnector.connect()`: opens a connection only to a name whose addresses are all public | `test_fetch_target.py` |
| `service_catalog` | DNS filtering | the blocked-services list: its checks (`ServiceCatalog.parse`), a service's rules as category entries and its answer (`ServiceRule`, `CatalogService`), the stored copy (`ServiceCatalogStore`) and one download (`ServiceCatalogDownload`, through `category_fetch._fetch`) | `test_service_catalog.py` |
| `service_categories` | DNS filtering | blocked services as categories: turning on and off, the refresh from the stored list; `_replace_entries` is the only writer of a service category's rows | `test_service_categories.py` |
| `filterlist_parser` | DNS filtering | adblock syntax → rules with their AdGuard-style meaning; every skipped line under one reason; pure | `test_filterlist_parser.py` |
| `filterlist_preprocess` | DNS filtering | a list's `!#include` files and `!#if` blocks, applied before parsing; pure apart from the injected fetch | `test_filterlist_preprocess.py` |
| `filter_lists` | DNS filtering | the shared names (`RUN_NOW_SETTING`, `NAME_MAX_LENGTH`, `URL_MAX_LENGTH`, `REWRITE_SCOPE_SETTING`, `CUSTOM_RULES_NAME`), the household's own list (`CustomRulesList`: `id()`, `ensure(now)`) and the compiled-file format (`RuleLine`, `RuleKeys`, `FilterListFiles`) | `test_filter_lists.py` |
| `client_refs` | DNS filtering | `$client` names to `device:`/`person:`/`group:` references; the addresses each holds for `policy.json` | `test_client_refs.py` |
| `dns_local_names` | DNS filtering | what a local DNS name and its answer may be; their policy.json entry | `test_dns_local_names.py` |
| `safesearch_table` | DNS filtering | SafeSearch engines, hosts, safe names; the engine choice | `test_safesearch_table.py` |
| `hashed_set` | DNS filtering | the .hset files the DNS plugin memory-maps: name hash, entries, header version, writer, reader | `test_hashed_set.py` |
| `category_list_store` | DNS filtering | write a fetched list as a difference, in short transactions | `test_category_list_store.py` |
| `category_catalog_sync` | DNS filtering | the "Add category from catalog" list | `test_category_catalog_sync.py` |
| `blocklist_parser` | DNS filtering | blocklist text to plain domains | `test_blocklist_parser.py` |
| `schedule_eval` | DNS filtering | schedule windows, overrides, fallbacks | `test_schedule_eval.py`, `test_schedule_fallback.py` |
| `holiday_calendar` | DNS filtering | holidays: dates every schedule judges as a Saturday or Sunday | `test_holiday_calendar.py` |
| `auth` | Operations | PBKDF2 password hashing | `test_auth.py` |
| `rate_limit` | Operations | in-memory login rate limiter | `test_rate_limit.py` |
| `backup` | Operations | configuration export and restore | `test_backup.py`, `test_backup_youtube.py` |
| `system_events` | Operations | the Events page log | `test_system_events.py` |
| `interception_off` | Operations | interception turned off from the dashboard, and when it ends | `test_interception_off.py` |
| `sdnotify` | Operations | systemd `sd_notify` client | `test_sdnotify.py` |
| `haproxy_admin_client` | Operations | sni-router runtime-socket client | `test_controller_sni_router_sync.py` |
| `nic_health` | Operations | RPS and drop counters for the Health page | `test_nic_health.py` |
| `oui_lookup` | Operations | MAC prefix to vendor name | `test_oui_lookup.py` |
| `periodic` | Operations | `PeriodicTask`: a loop on its own thread that stops promptly and reports a failing round; `with_connection()`, `in_background()`; `RunNowRequest`, `Throttle` | `test_controller_periodic.py` |
| `kept_phones` | Operations | the managed phones a restore on their own box leaves alone | `test_kept_phones.py` |
| `parent_secrets` | Operations | the managed phones' parent-code secrets in a backup's encrypted part | `test_parent_code_backup.py` |
| `deploy_copy` | Operations | the database copy taken before a deploy, without safety scanning's findings | — (run by hand) |
| `tunnel` | Away from home | tunnel peers: the switch, the range, the endpoint, at home or away, peers not seen | `test_tunnel.py`, `test_tunnel_status.py`, `test_tunnel_policy.py` |
| `tunnel_key` | Away from home | the box's tunnel key pair (`BoxKey`), and the phones' (`KeyPair`) | `test_tunnel_key.py` |
| `ntfy_sender` | Away from home | push alerts to the parents' phones through ntfy, for any feature | `test_ntfy_sender.py` |
| `ddns` | Away from home | keeps the endpoint's name on the home address (deSEC) | `test_ddns.py`, `test_ddns_sync.py` |
| `home_address_status` | Away from home | what the last look at the home's address found, when the endpoint is a number | `test_home_address.py`, `test_api_away_from_home.py` |
| `router_change` | Operations | the reason the controller stores when the router answers with another MAC | `test_router_watch.py`, `test_health_summary.py` |
| `atomic_file` | Operations | replace a file whole (temp file + rename) with a fixed mode | `test_atomic_file.py` |
| `plain_number` | Operations | `parse()`: a whole number in plain ASCII digits, at most 18, or `None`; `str.isdigit()` also takes `²`, which `int()` refuses | `test_plain_number.py` |

## Database

### db

Schema, migrations, connections, settings access and timestamp helpers. Every other module that touches SQLite imports it.

| Name | Behavior |
|---|---|
| `DB_PATH` | `Path(os.environ.get("OG_DB_PATH", "/config/optigate.db"))`, read at call time by `get_conn()`; tests and `controller/controller_startup.py` reassign it |
| `SCHEMA` | every `CREATE TABLE/INDEX IF NOT EXISTS`, with the column rationale as SQL comments |
| `get_conn(durable=False)` | creates the parent directory; `timeout=5.0`, `isolation_level=None` (autocommit), `journal_mode=WAL`, `busy_timeout=5000`, `foreign_keys=ON`, `synchronous=NORMAL` (`FULL` when `durable`, for an admin's edits), `journal_size_limit` 64 MB, `sqlite3.Row` rows |
| `init_db(conn=None)` | runs `SCHEMA` and the folders' `schema.sql`, then `_apply_migrations()` (the numbered migrations not yet applied, then the generation triggers if stale); opens and closes its own connection when given none; records the file's `schema_version` |
| `MIGRATIONS` | the core schema's numbered migrations; migration 1 is `_migrate_locked()`. Append only |
| `init_db_once(conn)` | `init_db()` unless this process already set up the same file and its `schema_version` is unchanged; `:memory:` always runs. Controller background tasks use it |
| `transaction(conn)` | context manager: `BEGIN IMMEDIATE`, `COMMIT`, or `ROLLBACK` and re-raise on any exception |
| `get_setting(conn, key, default=None)` / `set_setting(conn, key, value)` / `set_setting_if_absent(conn, key, value)` | the `settings` key/value table; `set_setting` upserts and writes nothing when the value is unchanged |
| `delete_in_chunks(conn, table, where, params=(), *, chunk_rows=5000)` | a `DELETE` applied `chunk_rows` at a time, each chunk its own commit; returns the rows deleted. `table` and `where` are code, never input |
| `optimize(conn)` | `PRAGMA optimize` with `analysis_limit=400`; hourly from `dns_report_sync`'s retention pass |
| `bump_category_domains_version(conn, category_id=None)` | renews `categories.domains_version` for one category (None: every category); every `category_domains` / `category_overrides` writer calls it in its transaction |
| `household_paused(conn)` | whether "Pause the whole house" is on (`HOUSEHOLD_PAUSED_SETTING` = `household_paused_at`; the exempt device is `HOUSEHOLD_PAUSE_EXEMPT_SETTING` = `household_pause_exempt_device_id`) |
| `relink_orphaned_bindings(conn)` | re-attaches `device_bindings` rows with a NULL `device_id` to the `devices` row with the same MAC; returns the count |
| `anchor_bare_root_path_rules(conn)` | rewrites a `^/` path rule (matches every path) to `^/$`, deleting it if `^/$` already exists |
| `escape_legacy_dot_patterns(conn)` | rewrites bare-dot patterns in `domains`, `adguard_allowlist` and manual `category_domains` to escaped ones via `matching.escape_legacy_dots()` |
| `get_deleted_category_names(conn)` / `add_deleted_category_name(conn, name)` | the `deleted_category_names` setting (a JSON list) that stops the seed from re-creating a deleted starter category |
| `optigate_hostname(conn)` | `optigate_hostname_prefix` setting (default `DEFAULT_OPTIGATE_HOSTNAME_PREFIX` = `optigate`) plus the fixed `OPTIGATE_HOSTNAME_SUFFIX` = `.home`; a stored prefix that isn't one DNS label (`OPTIGATE_PREFIX_RE`, matched whole) reads as the default, since the name reaches `squid.conf` and certificate names |
| `ARP_STALL_RESTART_NOTE` | `arp_stall_incidents.note` text for an incident closed by a controller restart |
| `CURATED_ALLOWLIST_MIGRATION_MARKER` | settings key `migration_gh45_curated_allowlist_grants`; `backup.restore_config()` clears it to re-run that one-time copy |
| `now_iso()` / `iso_secs_ago(seconds)` | UTC `YYYY-MM-DDTHH:MM:SSZ`; fixed width, so string comparison orders correctly |

What `_migrate_locked()` does on every `init_db()`, each step idempotent:

| Step | Effect |
|---|---|
| Column additions | `ALTER TABLE ... ADD COLUMN` for every column added after a table's first release (`access_log`, `devices`, `interception_runtime`, `schedules`, `groups`, `device_bindings`, `categories`, `domains`, `users`, `yt_channels`, `yt_videos`, `yt_requests`) |
| Schedule windows | copies `schedules.days_of_week/start_time/end_time` into `schedule_windows`, then `DROP COLUMN` (SQLite 3.35+), so no child rows cascade away |
| `system_events` CHECK | rebuilds the table to accept `info` when its stored SQL lacks it |
| Crunchyroll path repair | deletes the two blanket rules `^/playback/v[0-9]+/` and `^/content/v[0-9]+/` from `crunchyroll\.com` and adds the two narrow replacements |
| Catalog bootstrap | when `category_catalog` is empty, loads `data/v2fly_category_catalog.tsv` (see [seed-data.md](seed-data.md)) |
| Authentication backfill | `is_authenticated = 1` for any device assigned to a user or group |
| Category overrides | ports every `category_overrides` row into a global `adguard_allowlist` row (`re.escape()`d), then empties the table |
| Allowlist groups | adds `adguard_allowlist.allowlist_group_id` and its index; once (setting `allowlist_groups_migrated`), turns shared notes with identical scope into groups |
| Curated allowlist grants | once (the marker above), copies Always Allow grants for a site that has its own `domains` row onto that row's grants |
| Pattern repairs | `escape_legacy_dot_patterns()`, `anchor_bare_root_path_rules()` |

Invariants:

- `_migrate()` runs everything inside one `BEGIN IMMEDIATE`, so concurrent `init_db()` calls in different containers serialize instead of racing to add the same column. The `system_events` rebuild runs its statements one by one with `execute()`, not `executescript()` (which would commit the open transaction first), so it stays inside that transaction too.
- A CHECK constraint can't be altered; widening one means a table rebuild, which cascade-deletes children of a parent table unless it runs in a `rebuilds_parent` migration with `schema_migrations.TableRebuild` ([schema](../database/schema.md#table-rebuilds)).
- `set_setting()` never commits on its own: in autocommit mode the statement commits itself, and inside `transaction()` it joins the transaction.

Consumers: every module below that touches SQLite; the proxy helpers and `proxy/entrypoint.sh`; every dashboard module and service; every controller module; `defaults/seed_defaults.py`.

Tests: `tests/test_db_init_once.py`, `tests/test_db_migration_concurrency.py`, `tests/test_db_adguard_allowlist_migration.py`, `tests/test_db_category_subscription_hash_migration.py`, `tests/test_db_crunchyroll_paths_migration.py`, `tests/test_db_device_authentication_backfill.py`, `tests/test_db_device_bindings_hostname_migration.py`, `tests/test_db_domains_protected_migration.py`, `tests/test_db_schedule_windows_migration.py`, `tests/test_db_sni_router_health_columns_migration.py`, `tests/test_db_youtube_schema.py`, `tests/test_system_events.py::test_migrate_widens_an_existing_pre_info_table_without_losing_data`, `tests/test_wildcard_patterns.py::test_the_startup_migration_escapes_legacy_patterns`, `tests/test_api_categories.py::test_list_counts_flags_and_catalog` (catalog bootstrap).

## Matching

### matching

Domain-suffix and path regex matching, the four-axis grant checks shared by Squid and the DNS policy, the LAN check, wildcard input, and the cross-category hostname lookup.

Domain patterns and wildcards:

| Name | Behavior |
|---|---|
| `domain_suffix_regex_body(pattern)` | `(?:^\|\.)(?:PATTERN)$`: the pattern itself or any subdomain, never a substring. Shared with the DNS policy's regex rules (prefixed `(?i)`) and sni-router ACLs (PCRE2) |
| `wildcard_to_pattern(text)` | admin input with `*` to a stored pattern: dots escaped, `*` becomes `WILDCARD_LABEL_REGEX` (`[a-z0-9_-]*`, within one label). Raises `WildcardPatternError` for invalid characters, a bare ending (`com`, `co.uk`) or a wildcard in the last two labels (three under a two-letter TLD with a known second-level label such as `co`) |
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
| `find_categories_for_hostname(conn, hostname)` | every category whose list contains the hostname: `[{"category", "pattern", "overridden"}]`, sorted by name. Fast path: an indexed `pattern IN (...)` over the escaped suffixes of the hostname, none longer than a DNS name (both `\-` and `-` spellings); slow path: real regexes, only for manual rows that look like a custom regex (`_COMPLEX_PATTERN_SQL`: anything but letters, digits, `_` and `-` once the escaped dots and hyphens are out), and for a blocked service's rows (its wildcard entries are `subscription` rows) |
| `normalize_domain_pattern(pattern)` | strips every backslash: the comparison key for "same domain, different escaping" |
| `user_has_show(conn, user_id, series_id)` | `user_shows` lookup, series id upper-cased |
| `ip_in_configured_lan(conn, ip)` | `True` if the IP is inside any CIDR of the space-separated `local_network` setting; an empty setting disables the check (`True`); an unparseable IP is `False`; bad CIDR entries are skipped |
| `CATEGORY_DOMAIN_COUNT_SQL` | the correlated subquery counting a category's `category_domains` rows, for a `categories c` query |
| `MAX_SCOPED_CATEGORY_DOMAINS` | 5000: above it a category yields to a matching Always Allow entry and shows no block page (the DNS App's soft match) |

Regex safety: a plain domain (`is_literal_pattern()`) has nothing to backtrack over and is searched directly; every other domain pattern and every path search goes through `_search_with_timeout()` with a 0.5 s limit (`_PATH_MATCH_TIMEOUT_SECONDS`). On the main thread it uses `SIGALRM`; on other threads (waitress) it hands the search to a long-lived `python -I` worker subprocess (`_RegexWorker`) that is killed on timeout; on Windows it runs unguarded. A timeout returns the caller's `when_slow` answer, the one that fails closed for it: no match for a path rule or a category exemption, a match for the domains row or block category a host falls under (`restricts_when_slow()`: any row but a `trusted` one), since no match there is the unconfigured default-allow. An alarm that lands after the search has returned (a stalled process, at the deadline) is ignored, so the answer stands and nothing escapes. Compiled regexes are cached per pattern (`functools.lru_cache`).

Consumers: both Squid helpers; `db`, `identity`, `schedule_eval`, `yt_block`; dashboard `dashboard.py`, `dns_report_sync.py`, `schedule_coverage.py` and services `allowlist`, `backlinks`, `categories`, `domains`, `patterns`, `report`, `schedules`; controller `dns_rules.py`, `sni_router_sync.py`, `main.py`.

Tests: `tests/test_matching.py` (anchoring: `test_find_domain_rejects_substring_prefix_bypass`, `test_find_domain_rejects_suffix_appended_bypass`; timeouts: `test_path_allowed_does_not_hang_on_catastrophic_backtracking`, `test_search_with_timeout_fails_closed_off_the_main_thread`, `test_search_with_timeout_returns_the_callers_answer_off_the_main_thread`, `test_an_alarm_that_lands_after_the_search_has_finished_never_escapes`), `tests/test_wildcard_patterns.py`.

### policy_snapshot

The household's policy configuration read once and reused until an edit. `PolicySnapshot.load(conn)` reads `domains`, `domain_paths`, every domain, Always Allow, category and schedule grant, `adguard_allowlist`, the non-lockout schedules per category and two settings, about 17 queries. `PolicyCache.get(conn)` reads `config_generation` (one primary-key read) and rebuilds only when it changed; `SHARED` is the process's one cache, safe across threads.

| Name | What it answers |
|---|---|
| `find_domain(host)` | `matching.find_domain()`: the lowest id that matches. Plain domains are a lookup of the host's suffixes, a pattern with one label wildcard is matched in-process, and anything else under `_search_with_timeout()` |
| `domain_reason(device, domain)`, `allowlist_reason(device, entry)` | `matching.device_domain_reason()`, `device_allowlist_reason()` |
| `category_applies(device, category)`, `schedule_applies(device, schedule)` | `matching.category_applies_to_device()`, `schedule_applies_to_device()` |
| `has_path_rules(id)`, `path_allowed(id, path)` | the bump-domain path rules |
| `domains(mode)`, `allowlist()`, `category_schedules(id)` | rows in id order |
| `domain_for_pattern(p)`, `allowlist_for_pattern(p)` | the row spelling `p` the same way, ignoring backslashes |
| `in_local_network(ip)`, `setting(key)` | the LAN check without the tunnel range; one of `db.GENERATION_SETTINGS` (any other key raises) |

- **Inside a transaction** `get()` builds a fresh snapshot and caches nothing: the connection may see its own uncommitted edit.
- **Never in a snapshot:** identity (`device_bindings`), category lists, schedule windows and overrides (`schedule_eval` reads them at the moment it is asked).
- Consumers: both Squid helpers, `site_policy.SitePolicy`, `controller/dns_rules.py` (through `dns_policy.PolicyCompiler`, one snapshot per compile), `dashboard/dns_report_sync.py`, `dashboard/services/report.py`.
- Tests: `tests/test_policy_snapshot.py` (`test_the_snapshot_answers_exactly_what_the_per_row_queries_answer_for_a_random_household`, `test_an_edit_from_another_connection_applies_to_the_very_next_decision`, `test_nothing_is_rebuilt_while_nothing_the_snapshot_reads_is_edited`, `test_an_uncommitted_edit_is_never_handed_to_another_connection`).

## Identity and devices

### device_identity

Turns a request's source IP into a `devices` row; the identity source for the Squid helpers, the captive portal, the block page, Activity back-fill and the Watch page.

| Name | Behavior |
|---|---|
| `resolve_device(conn, client_ip)` | the device on the newest active `device_bindings` row for that IP, regardless of assignment; `None` if there is no active binding. Self-heals an orphaned active binding (device deleted, `device_id` NULL): under `BEGIN IMMEDIATE` it re-checks, attaches to an existing `devices` row with that MAC or creates a pending one (`identity.create_pending_device()`), and repoints every orphaned binding of that MAC |
| `resolve_user_for_device(conn, device)` | the `users` row for `device["user_id"]`, or `None` for no device, an unassigned device or a group device |
| `log_identity_fields(device, user)` | `(user_id, username, device_id)` for `log_access()`: the user; else the device's label (or MAC) with its id; else `(None, "(unauthenticated)", None)` |

Invariants: resolve the device first, then the user, so "no user" (a group or device-only identity, still enforceable) is never confused with "no identity". `resolve_device()` can write, even when called from a Squid helper.

Consumers: `proxy/sni_helper.py`, `proxy/authz_helper.py`; dashboard `captive_portal_server.py`, `block_page_server.py`, `dns_report_sync.py`, `services/watch_viewer.py`, `services/youtube_watch.py`.

Tests: `tests/test_device_identity.py` (for example `test_resolve_device_self_heals_an_orphaned_binding`, `test_resolve_device_attaches_an_orphaned_binding_to_a_re_added_device_with_its_mac`).

### identity

The write side of the identity model: records MAC/IP observations from discovery and logs identity events to `network_events`.

| Name | Behavior |
|---|---|
| `record_binding(conn, mac, ip, source, seen_at=None, confirmed=True, allow_held_move=False)` | records one sighting under `BEGIN IMMEDIATE`; see the rules below |
| `create_pending_device(conn, mac, seen_at)` | inserts a `devices` row with `is_authenticated = 0`, `ignored = 0` (PREAUTH) and returns its id |
| `touch_binding_by_ip(conn, ip, seen_at, source="adguard")` | refreshes `last_seen_at` of the active binding for an IP only when `seen_at` is strictly newer; returns whether it did. For IP-only sources (the DNS App's events; `adguard` is kept as the name of "seen in DNS lookups") |
| `record_network_event(conn, event_type, *, device_id, mac_address, ipv4_address, source, observed_at, payload)` | logs an arbitrary `network_events` row; no production caller |

`record_binding()` rules, in order:

1. An IP outside `local_network` is ignored (keeps container bridge addresses out).
2. A repeat of an active (MAC, IP) pair only refreshes it, re-linking an orphaned `device_id` by MAC.
3. An IP in `spoof_quarantine` isn't bound to the MAC caught there; a different, confirmed MAC clears the quarantine. An ordinary device still using it is checked again, so one that really moved there is let back.
4. An unconfirmed sighting (`confirmed=False`: STALE, DELAY, PROBE neighbour entries) never takes an IP or MAC from another active binding.
5. A confirmed move of an ignored or login-bypassing device (own flag or its group's), or of any device to an address it held before, is held in `binding_move_checks` for `controller/move_verifier.py` unless `allow_held_move=True`. Any binding change that does apply cancels a move still held for that MAC; a sighting at yet another address doesn't replace a running check, which would restart its clock.
6. Otherwise every other active binding for the IP is deactivated (`ip_reassigned`), the MAC's other active binding is deactivated (`ip_changed`, plus an `info` Events row from source `device_discovery`), and the binding is inserted or reactivated.
7. A MAC never seen in any binding and with no `devices` row gets a pending device (`device_auto_created`, plus an `info` Events row); a known MAC without a device gets `binding_pending_association`.

`source` must be one of the `device_bindings.source` CHECK values: `rtnetlink`, `snapshot`, `adguard`, `bettercap`, `active_scan`.

Consumers: `device_identity`; controller `discovery.py`, `rtnetlink_listener.py`, `move_verifier.py`; dashboard `dns_report_sync.py` (`touch_binding_by_ip`).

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

Consumers: controller `policy_state.py`, `dns_rules.py`; dashboard `services/youtube.py`, `services/watch_viewer.py`.

Tests: `tests/test_policy_class.py`.

## Squid plumbing

### sent_path

`SentPath.of(path)` takes a `squid_helper.Field` (anything else: None, which its callers refuse) and keeps the raw path without its query. `has_dot_segment()`: in any reading, decoding at most 8 times (more is refused). `is_ambiguous()`: a backslash, `;`, control character, encoded `?` or `#`, or anything encoded twice.

Consumers: `proxy/authz_helper.py`.

Tests: `tests/test_hidden_paths.py`.

### squid_helper

The `external_acl_type` stdin/stdout loop shared by both helpers. Protocol details: [proxy-helpers.md](proxy-helpers.md#the-helper-protocol).

| Name | Behavior |
|---|---|
| `run(name, field_count, handler)` | opens one connection, then per line: wrong field count gives `ERR` without calling the handler; each field becomes a `Field`; `handler(conn, *fields)` returns a `Decision`; an exception, or anything that is not a `Decision`, gives `ERR` and a stderr line; the reply is written and flushed, then the decision's rows go to the process's `AccessLogWriter`; at end of input the writer is flushed and 0 returned |

| `Field` | a `str` of one field's percent-decoded text, with what Squid wrote in `.raw`; copies keep both |

Invariants: never calls `db.init_db()`.

Consumers: `proxy/sni_helper.py` (3 fields), `proxy/authz_helper.py` (8 fields).

Tests: `tests/test_helpers_protocol.py` (`test_protocol_*`), `tests/test_squid_conf_regressions.py::test_sni_helper_field_count_matches_squid_conf_template`.

### access_log_writer

What a Squid helper returns, and how it is logged after Squid has its answer.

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

### proxy_request

What `proxy/sni_helper.py` (TLS layer) and `proxy/authz_helper.py` (HTTP) decide the same way, and the rows every proxy check writes.

| Name | Behavior |
|---|---|
| `RequestLog.of(device, user, domain, path, client_ip)` | who made the request (`device_identity.log_identity_fields()`) and what it asked for, filled in once; `path` is None at the TLS layer. `entry(allowed, reason, item_id=None, item_name=None, *, domain=None)` is one `AccessLogEntry` (`item_*` go to `series_id`/`series_name`), `decision(allowed, reason)` the verdict with that one row, `at(path)` the same request under another path. Integration folders' proxy checks use it too |
| `on_home_network(conn, policy, client_ip)` | the network-tier check both helpers make before identity: in the tunnel range or the configured LAN |
| `unconfigured(log)` | a domain with no row is allowed and logged `unconfigured_domain`, as at the DNS tier |
| `splice_check(policy, device, domain, log)` | a splice-mode domain: allowed with the grant's reason, else `domain_not_assigned` |

Tests: `tests/test_helpers_protocol.py`, `tests/test_sni_site_decryption.py`, `tests/test_authz_youtube.py`, `tests/test_youtube_golden.py`.

### logging_util

The one `access_log` INSERT.

| Name | Behavior |
|---|---|
| `log_access(conn, *, user_id, username, domain, path, allowed, reason, series_id=None, series_name=None, device_id=None, ip_address=None, block_source=None, ts=None)` | `write_access()` with a `sqlite3.OperationalError` logged as a warning and the row dropped (False); for callers that log on their own connection (the dashboard) |
| `write_access(conn, *, ...same fields)` | inserts one row (True) unless an identical event is already logged within the window (False); raises on a lock error |
| `DEDUPE_WINDOW_SECONDS` | 300 |

Dedupe key: `username`, `domain`, `allowed`, `series_id` (null-safe `IS`) and `path` with its query string removed (kept with `match_query=True`, which both Watch-page searches pass), within `DEDUPE_WINDOW_SECONDS` before now. With `ts` given (a back-filled row) the row keeps that time and the window is centred on it. `reason`, `user_id`, `device_id`, `ip_address`, `series_name` and `block_source` are stored but are not part of the key. A path-less row and a path-bearing row are different keys.

Consumers: both Squid helpers; dashboard `block_page_server.py`, `dns_report_sync.py`, `services/youtube_watch.py`.

Tests: `tests/test_logging_dedupe.py`.

### destination_check

Checks that an intercepted plain-HTTP request really connects to an address of the host it names, because Squid runs with `host_verify_strict off`.

| Name | Behavior |
|---|---|
| `DestinationCheck(seen, clock=time.monotonic).check(host, destination, resolvers)` | `OK`, `MISMATCH` or `UNVERIFIED`; see the rules below. `proxy/authz_helper.py` keeps one, with one `SeenAddresses` |
| `SeenAddresses()` | every address seen for a name, kept `REMEMBER_SECONDS`, at most 5,000 names, thread-safe |
| `LOOKUPS` | what `proxy/authz_helper.py` passes to `check()`: `(DnsLookup(*BOX_RESOLVER),)`, Technitium's box listener, the server Squid's `dns_nameservers` names |
| `DnsLookup(server, port=53, timeout=QUERY_TIMEOUT)(name)` | A records from one server over UDP, or `None`; a name that isn't a DNS name raises `ValueError` |
| `FirstAnswer(lookups)(name)` | the first lookup's answer that isn't `None` |
| `QUAD9` | `FirstAnswer` over `RESOLVERS`; `common/yt_restricted.py`'s lookup |
| `ARecordQuery(name, query_id=None)` | `.packet`, `.answer(msg)` (a set, empty for NXDOMAIN, or `None`); the packet and its reading are `dns_wire`'s |
| `OK` / `MISMATCH` / `UNVERIFIED` | `"ok"`, `"mismatch"`, `"unverified"` |
| `RESOLVERS` | `("9.9.9.10", "149.112.112.10")`, Quad9's plain-DNS addresses |
| `BOX_RESOLVER` | `dns_layout.BOX_RESOLVER`, `("127.0.0.153", 53)`; Squid's resolver |
| `QUERY_TIMEOUT` / `REMEMBER_SECONDS` | 1.5 s per query; addresses remembered 30 minutes |

`check()` rules: a destination that is not an IP is `UNVERIFIED`; a non-public or IPv6 destination is `OK` (LAN devices, the router); a host that is itself an IP must equal the destination; an address remembered for the host is `OK`; otherwise ask `resolvers` in turn (`LOOKUPS`: Technitium's box listener), remembering every address seen; a hit is `OK`, an answer without the address (including NXDOMAIN) is `MISMATCH`, no answer at all is `UNVERIFIED`; a host that isn't a valid DNS name is `MISMATCH`. The DNS client is hand-written (`DnsLookup`, `ARecordQuery`), and the memory is per process, capped at 5000 names (cleared wholesale when full).

Consumers: `proxy/authz_helper.py`.

Tests: `tests/test_destination_check.py` (`test_squid_asks_what_the_check_asks_first` keeps Squid's resolvers equal to the check's first one in each mode), `tests/test_helpers_protocol.py::test_authz_plain_http_to_another_address_is_denied_and_logged`.

### dns_wire

DNS messages for the box's own lookups: no sockets.

| Name | Behavior |
|---|---|
| `WireName.encode(name)` / `.skip(message, position)` | a name as labels (`ValueError` for one that isn't a DNS name); the position after a name, compressed or not |
| `WireQuestion(name, rtype, query_id=None)` | `.query_id`, `.packet` (one question, recursion desired), `.answer(message)` |
| `WireAnswer.parse(message, query_id)` | `rcode`, `records`, `.addresses()` (A records), `.texts()` (each TXT record's strings); `None` for a message that isn't the answer to that query |
| `TYPE_A`, `TYPE_TXT`, `CLASS_IN`, `RCODE_NOERROR`, `RCODE_NXDOMAIN` | 1, 16, 1, 0, 3 |

Consumers: `common/destination_check.py`, `dashboard/services/dns_explain.py`. Tests: `tests/test_dns_wire.py`.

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

Before matching, the path is percent-decoded and repeated slashes are collapsed, so `/pl%61yback/...` and `/watch//<id>` classify like their plain forms. The series, watch, up-next and CMS shapes accept a query string and fragment; the playback shape accepts only a trailing `/...`. Every shape names `www.crunchyroll.com`, so a request to any other host under the Crunchyroll domain is `OTHER` (or `BLOCKED_SHAPE` if it contains a guarded marker).

Consumers: `proxy/authz_helper.py`.

Tests: `tests/test_cr_urls.py`.

### series_resolve

Resolves Crunchyroll object ids (episodes, playback objects) to their parent series id, cache-first in the `series_cache` table.

| Name | Behavior |
|---|---|
| `resolve_series_ids(conn, object_ids)` | `{object_id: series_id or None}`, or `None` when it can't answer (callers deny) |
| `POSITIVE_TTL_SECONDS` / `NEGATIVE_TTL_SECONDS` | 30 days / 1 hour |

Rules: a valid cache hit (positive, or negative stored as the `__missing__` sentinel) answers without the network; the misses go to one `cr_api.SeriesResolver.resolve()` call, whose answers are cached. When the resolver raises `ResolutionError`, each missing id may be served from an expired positive row (`allow_stale=True`); one id without positive history makes the whole call return `None`. An expired positive row is never deleted before the re-resolve, or the stale fallback would have nothing to serve. Failures are recorded in the `cr_resolver_last_error` setting and cleared on the next success. A cache write that fails is skipped: the fetched answer still stands. One resolver per process.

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
| `ResolutionError` | every failure (HTTP, network, timeout, malformed JSON, and an error reply whose body can't be read); callers fail closed |
| `TOKEN_URL` / `OBJECTS_URL` | `https://www.crunchyroll.com/auth/v1/token`, `https://www.crunchyroll.com/content/v2/cms/objects/{ids}` |
| `DEFAULT_TIMEOUT` / `MAX_RESPONSE_BYTES` | 5 s / 2 MiB |

If token requests start failing with `invalid_client`, the anonymous client id (`ANON_BASIC_CREDENTIAL`) was rotated and must be re-derived from the web app.

Consumers: `series_resolve`; dashboard `services/report.py` and `services/users.py` (`series_title()`).

Tests: `tests/test_cr_api.py`.

## Integrations

### integration_registry

The list of integrations and their on/off state (design). Entries are data and SQL only; the module imports no integration's own module, so those can import it. Stdlib only.

| Name | Behavior |
|---|---|
| `YOUTUBE`, `CRUNCHYROLL` | the keys |
| `all_integrations()`, `get(key)` | the `Integration` entries (key, name, content type, `enabled_setting`, `person_sql`, `people_sql`, tile kind, site address, admin path). An unknown key raises `KeyError` |
| `enabled(conn, key)` | the household switch: the entry's `enabled_setting` equals `"1"` (`yt_enabled`, `crunchyroll_enabled`) |
| `enabled_for_user(conn, key, user_id)` | on for the household and for that person (YouTube: `users.youtube_stage = 'curated'`; Crunchyroll: a row in `integration_people`). `None` is never on |
| `people_switched_on(conn, key)` | sorted user ids; empty while the household switch is off |
| `tiles_for_user(conn, user_id)` | one dict per integration on for that person: `key`, `name`, `content_type`, `tile_kind` (`watch_page` or `site`), `site_url` |
| `Integration.item_url(kind, target_id)` | where a "New for you" entry leads, from the entry's `item_links`; `None` for a kind it has no link for |
| `admin_links()` | every entry's `admin_links` as `{key: {kind: template}}`: where an admin opens an approved thing on the service itself, a `https://` URL with `{id}`. YouTube `channel`, `video`; Crunchyroll `show`. `GET /api/v1/meta` sends it to the admin interface, whose `ItemLink` fills in the percent-encoded id |
| `image_hosts()` | every host any integration's pictures may come from; the Kids Dashboard's CSP is built from it |
| `Integration.embed` / `Embed` | the network facts of an integration watched through an embedded player on the Watch page, `None` otherwise: `host` (the player's host, the only one decrypted; the proxy routes by it), `domain_pattern` and `domain_note` (its `domains` row), `site_hosts` (exact hosts denied at DNS for a switched-on person's devices), `blocking_hosts` (whose block by a category, schedule or the Domains page means the service is blocked right now, in cause order), `needs_bump` (a device the proxy can't decrypt for is denied the player), `safe_search_exempt` (devices allowed to play get a typed `@@` rule for the player host). `Embed.dns_deny_hosts(bump_ok, blocked_now)`: `site_hosts`, plus `host` when the device can't be checked or the service is blocked now; every DNS engine asks it. YouTube: `www.youtube-nocookie.com`; `youtube.com`, `www.youtube.com`, `m.youtube.com`, `music.youtube.com`, `youtube.googleapis.com`, `www.youtubeeducation.com` |
| `Integration.site` / `Site` | the network facts of an integration used on the service's own website, `None` otherwise: `host` (decrypted for its switched-on people only), `domain_pattern` and `domain_note` (its `domains` row), `denied_hosts` (other exact hosts denied at DNS on every device of a switched-on person; never `host` or a name under it) |
| `embedded()` | the entries with an `embed`, in registry order |
| `by_embed_host(host)` | the entry whose player is served from `host` (case and a trailing dot ignored), or `None`. `authz_helper.decide()` routes by it |
| `Integration.approved_kinds` | what the Kids Dashboard lists as approved for a person: YouTube `channel`, `video`; Crunchyroll `show`. Each needs a source in `dashboard/services/approved_lists.py` or the folder's `approved_list.py` |

### integration_news

The kids' "New for you" list (design). Class `IntegrationNews`. Stdlib only.

| Name | Behavior |
|---|---|
| `IntegrationNews.record(conn, integration, user_ids, kind, target_id, title, thumbnail_url=None, note=None)` | tells each person, inside the caller's write; approving again brings the entry back as new. Pass only the people newly given access. Keeps a picture only when it is `https` from the entry's `image_hosts` |
| `IntegrationNews.add_note(...)` | the parent's note, on the asker's own unseen entry |
| `IntegrationNews(conn, user_id).items()`, `.unseen_counts()` | the list and the per-integration unseen counts, only for integrations switched on for the person |
| `.mark_seen()`, `.clear()` | the child's own actions; a switched-off integration's entries are left alone |

Callers: `services/youtube.py` `_apply_access()`, `decide_request()`; `services/users.py` `grant_show()`; `services/kid_home.py`, `kids_page.py`.

Consumers: `yt_policy`, `integration_switch`; `proxy/authz_helper.py`; controller `dns_rules.py`, `yt_sync.py`; dashboard `landing_page.py`, services `youtube`, `youtube_audience`, `integrations`, `users`, `report`.

Tests: `tests/test_integration_registry.py` (the YouTube entry's literals match `yt_policy`'s constants).

To add an integration: add an entry to `_REGISTRY` and its key constant; extend the tests' expected list. If it owns domain rows, declare them in `integration_switch` (below); never seed them.

### integration_switch

Switches an integration on and off. Off means none of its rows are in `domains`, `domain_paths` or the `*_domains` tables, so nothing else has to check the switch. The rows are stashed in `integration_stash`, not deleted. Manages Crunchyroll's rows through the stash. An integration with an embedded player (`integration_registry.Embed`, YouTube) has one row, its player's host, which follows `sync_embed_domain()` instead. Every function writes: call inside `db.transaction()`. Stdlib only.

| Name | Behavior |
|---|---|
| `managed_keys()`, `manages_rows(key)` | the integrations switched here; an unknown key raises `KeyError`, an unmanaged one `ValueError` from the functions below |
| `set_enabled(conn, key, enabled)` | writes the setting, then `reconcile()`; for an embedded player (`switches_people()`), `sync_embed_domain()` |
| `set_person(conn, key, user_id, enabled)` | adds or removes the `integration_people` row. For a row-managed integration it changes who is managed, never what is decrypted; for an embedded player it then runs `sync_embed_domain()` |
| `switches_people(key)` | an integration watched through an embedded player whose people are `integration_people` rows (every one but YouTube), which the two functions above switch too |
| `reconcile(conn, key)`, `reconcile_all(conn)` | makes the tables match the switch, from any state. On: restore the stash, then create missing default rows (`protected` set back to 1, edits kept) and path rules this install has not been given. Off: stash the live rows |
| `owned_domain_ids(conn, key)` | the live rows that belong to it: `protected = 1` with a default pattern |
| `has_stash(conn, key)` | whether a stash exists |
| `adopt_restored_rows(conn, key, kept_user_ids)` | after restoring a backup older than format 8: the switch becomes on exactly when the backup held its rows; the people switched on are those kept, or everyone when nobody was kept and it ends up on; then `reconcile()` |
| `check_stash(document)` | raises `ValueError` unless a stash's parsed JSON is one `_restore()` can put back; used on a stash that arrives in a backup |
| `owned_patterns(key)` | the patterns of the integration's default domain rows |
| `ensure_embed_domain(conn, key)` | creates or repairs the player host's `domains` row: `bump`, `generic`, global, protected, with the registry's note. `ValueError` for an integration without a player |
| `sync_embed_domain(conn, key)` | the player row exists exactly while the household switch is on and `people_switched_on()` is not empty; deleted otherwise. Returns whether it exists |

Rules it keeps: a parent's own rule for the integration's site is set aside and given back, never overwritten (`SiteRow`); rows are never both live and stashed; live rows replace an older stash; a live row with a stashed row's pattern wins on restore; a path rule the admin deleted stays deleted, through a switch off and on too.

Consumers: `defaults/seed_defaults.py` (`reconcile_all` on every proxy start), `common/backup.py` (`reconcile_all` for a format 8 backup, `adopt_restored_rows` for an older one, `check_stash`, `owned_patterns`), dashboard services `integrations`, `users`, `report`.

Tests: `tests/test_integration_switch.py`. `test_off_is_identical_to_never_installed` is the standing check every managed integration must pass: domain tables, DNS deny rules and sni-router's list equal to a database that never had it.

To add an integration that owns domain rows: add its default rows to `_DEFAULT_DOMAINS` (and `_DEFAULT_PATHS`, `_PEOPLE_BEFORE_SWITCHES_SQL` if it has them). The standing test picks it up from `managed_keys()`.

### crunchyroll_defaults

Data only: `DOMAIN_PATTERN`, `DOMAIN_NOTE`, `GLOBAL_SPLICE_DOMAINS` (19), `TRUSTED_DOMAINS` (2), `CRUNCHYROLL_PATHS` (33), `SEEDED_PATHS_SETTING`, `PLAYER_NEEDS` (the support names a block leaves open for the people it is on for: all but `vimeo\.com`), `SITE_HOSTS`. Moved from `defaults/seed_defaults.py`. Consumer: `integration_switch`.

### integration_folders

Each integration that has its own folder (`integrations/<name>/`, [integration folders](../architecture/integration-folders.md)) is found here. `IntegrationFolders.from_environment()` reads the folders an image carries; `names()`, `files(kind)` and `modules(kind)` give each part of OptiGate what it loads: a folder's `backup.py` (its settings and `SECRET_SETTINGS`), its schema, its controller tasks (`FolderTask`), its proxy decision, its kids' and admin routes.

Consumers: `backup`, `db`, `integration_registry`, `stored_secrets`, `controller/background_tasks.py`, `proxy/authz_helper.py`, the dashboard's API, Kids and Watch pages.

Tests: `tests/test_integration_folders.py`.

### integration_categories

`CategoryScope.for_embedded(...)`: which content categories block an embedded-player integration's own hosts for the people it is switched on for, so turning a category on doesn't break an approved player, and which categories it lifts. `entry_host()` and `under()` match a category entry against those hosts.

Consumers: `site_policy`, `yt_block`, `controller/dns_rules.py`, dashboard `services/kid_home.py`, `services/service_overlap.py`, `services/youtube.py`.

Tests: `tests/test_integration_categories.py`.

### curated_scope

Who a curated integration's approval is for, over one integration's table family: a root table with an `everyone` column and three scope tables (users, groups, devices) keyed by the same column. Each integration describes its tables once; YouTube's is `yt_policy.SCOPE`.

| Name | Behavior |
|---|---|
| `ScopeTables(root, key, users, groups, devices)` | one approval kind's tables; a tuple, so writers can unpack it |
| `CuratedScope(kinds)` | `kinds` maps an approval kind to its `ScopeTables` |
| `.tables(kind)` | that kind's tables; `KeyError` for an unknown kind |
| `.approved_for(conn, kind, target_id, device)` | approved for everyone, the device's person, its group or the device itself, in one statement; a NULL person or group (`-1` in the query) matches no scope row |
| `.approved_ids(conn, kind, device)` | every target id of that kind approved for the device |

### curated_tables

Three tables every curated integration keeps in the same shape, each described once per integration. YouTube's are `yt_policy.BLOCKED`, `yt_policy.WATCH_LOG` and `yt_api.CALLS`. Table and column names come from code and are formatted into the SQL; values are parameters.

| Name | Behavior |
|---|---|
| `BlockList(table, parent_kind, parent_column, parent_title_column)` | the household block list, primary key `(kind, target_id)`; a blocked parent (a channel) blocks its items |
| `.ids(conn, kind)` | every blocked id of that kind |
| `.blocks(conn, item_kind, item_id, parent_id)` | the item or its parent is blocked; a `None` id matches nothing |
| `.not_blocked_sql(item_kind, item_column, parent_column)` | a WHERE fragment for rows whose item and parent aren't blocked |
| `.entries(conn)` / `.title(conn, kind, target_id)` | the list newest first / one entry's title or `None` |
| `.add(conn, kind, target_id, title, parent_id, parent_title, now)` / `.remove(...)` | block (blocking again refreshes the title only) / unblock |
| `WatchLog(table, item_column, events)` | `.record(conn, device_id, user_id, item_id, event, position)` (the caller checks `event`), `.prune(conn, before)` |
| `ApiCallLog(table)` | `.record(conn, day, method, units, purpose, outcome, user_id, device_id, detail)` (detail cut to 200 characters; a database error is logged, never raised), `.units(conn, day, method, only=)` (that method's units, or every other method's), `.units_by_day_and_purpose(conn, first_day)`, `.last_error(conn)`, `.prune(conn, before)` |

### credential_check

Whether the key or details an integration uses now have worked. `CredentialCheck(setting, counts)` keeps one setting: `{of, worked, at}`, how the platform took the last request and a short SHA-256 fingerprint of the credentials it was sent with. An answer about other credentials (replaced, removed, restored from a backup) never counts for the ones in use. YouTube's is `yt_api.KEY_CHECK`, Twitch's `helix.CREDENTIALS_CHECK`.

| Name | Behavior |
|---|---|
| `.request(conn, *credentials)` | context manager around one request: records that it worked, or that it failed when `counts(exception)` is true (a used-up quota or a full rate limit says nothing about the credentials) |
| `.last(conn, *credentials)` | `{worked, at}` of the last request sent with these, or `None` |
| `.stored(conn)` / `.restore(conn, stored)` | keep and put back the record when rejected credentials are undone; `restore(conn, None)` forgets it |

### watch_origin

The Watch page's origin and the Referer gate every curated integration's embed check uses. The proxy allows an embedded player only when the Referer's origin is a Watch origin; the dashboard builds the Watch page's address from it.

| Name | Behavior |
|---|---|
| `canonical_watch_origin(conn)` | `https://<optigate hostname>`, the kids' origin on port 443 (`household_origins.HouseholdOrigins.kids`) |
| `watch_origins(conn)` | that one origin; neither the admin port nor the box's address is a Watch origin |
| `referer_origin(referer)` | the https origin of a Referer, or `None` for absent, `-`, malformed or non-https |
| `describe_referer(referer)` | what a refused embed's Referer named, for the proxy's log: `absent`, `malformed`, or `scheme://host[:port]`; never the path or query |

Consumers: `proxy/authz_helper.py`, `dashboard/watch_page.py`, `dashboard/services/youtube.py`, `youtube_watch.py`, `watch_viewer.py`.

## YouTube

How the parts fit together end to end: [YouTube](../features/youtube.md).

### yt_policy

Pure decisions over the database: who is switched on (the household switch is read through `integration_registry.enabled()`), approvals, the DNS hosts to deny, the embedded-player decision and the embed host's `domains` row. The Watch-page origin is [watch_origin](#watch_origin). No network I/O; a lookup is injected as `resolver`.

| Name | Behavior |
|---|---|
| `effective_stage(conn, device)` | `STAGE_CURATED` when the switch is on and the device's user has `users.youtube_stage = 'curated'`; else `None` (no user, switch off, any other stored value). `devices` has no stage of its own |
| `normalize_stage(value)` | `STAGE_CURATED` or `None` |
| `dns_deny_hosts(stage, bump_ok, blocked_now=False)` | for a switched-on person: the registry's `Embed.site_hosts`, plus `EMBED_HOST` when the device isn't bump-eligible or YouTube is blocked for it now; `()` for anyone else |
| `user_options(conn, device)` | `UserOptions(include_shorts, search_enabled, search_daily_limit)`; restrictive defaults for a device without a user |
| `approved_for(conn, kind, target_id, device)` | a channel (`kind="channel"`) or a directly approved video (`"video"`) approved for everyone, the user, the group or the device (`SCOPE.approved_for`) |
| `approved_ids(conn, kind, device)` | every approved channel or video id for the device (`SCOPE.approved_ids`) |
| `channel_content(conn, channel_id)` | `(include_videos, include_shorts)` of an approved channel, `(False, False)` if not approved |
| `blocked_ids(conn, kind)` / `blocked_by_parent(conn, video_id, channel_id)` / `NOT_BLOCKED_SQL` | the household block list (`yt_blocked`) |
| `decide_video(conn, device, video_id, *, resolver=None)` | `VideoDecision(allowed, reason, title)`, see the order below |
| `ensure_embed_domain(conn)` | YouTube's player row: `integration_switch.ensure_embed_domain(conn, YOUTUBE)` |
| `sync_embed_domain(conn)` | `integration_switch.sync_embed_domain(conn, YOUTUBE)`: the row exists exactly while the switch is on and at least one user is switched on. Call inside the caller's transaction |
| `int_setting(conn, key)` | one of `INT_SETTINGS`, parsed and clamped to its range |
| `is_video_id(value)` / `is_channel_id(value)` | 11-character id / `UC` plus 22 characters |
| `SCOPE` | YouTube's [`CuratedScope`](#curated_scope): `channel` and `video` with their `yt_*` tables; `SCOPE.tables(kind)` is shared with `dashboard/services/youtube.py` and `youtube_audience.py` |
| `BLOCKED`, `WATCH_LOG` | YouTube's [`BlockList`](#curated_tables) over `yt_blocked` (parent: the channel) and `WatchLog` over `yt_watch_events`; `blocked_ids()`, `blocked_by_parent()` and `NOT_BLOCKED_SQL` read `BLOCKED` |

`decide_video()` order: a malformed id is `yt_blocked_shape`; the block list (the video, or its channel once known) is `yt_blocked_by_parent` and beats every approval; a directly approved video is `yt_video_approved`; an uncached video goes to `resolver` (none given or nothing found: `yt_not_approved`; resolver raised: `yt_resolution_failed`); an unapproved channel is `yt_not_approved`; a live stream (`live_state` set) is `yt_channel_approved` when the channel's `include_live` is on and `yt_live_not_included` otherwise; a Short (or unknown) without both the person's and the channel's Shorts option is `yt_short_not_included`; a regular video (or unknown) from a channel approved for Shorts only is `yt_video_not_included`; otherwise `yt_channel_approved`.

Constants:

| Constant | Value |
|---|---|
| `EMBED_HOST` / `EMBED_DOMAIN_PATTERN` | `www.youtube-nocookie.com` / `www\.youtube-nocookie\.com`, read from the registry's `Embed` |
| `STAGE_CURATED` / `STAGES` | `curated` / `("curated",)` |
| `SHORTS_MAX_SECONDS` | 180: anything longer is a regular video without probing |
| `DEFAULT_DASHBOARD_PORT` | 8787 |
| `INT_SETTINGS` | `yt_quota_daily_limit` (10000, 100 to 1000000), `yt_search_quota_daily` (100, 1 to 100000), `yt_sync_interval_hours` (3, 1 to 24), `yt_search_retention_days` (5, 1 to 30), `yt_channel_video_limit` (5000, 200 to 20000: the most videos of one kind the sync loads from a channel's back catalogue) |

Settings keys (`*_SETTING`): `yt_enabled`, `yt_api_key`, `yt_quota_daily_limit`, `yt_search_quota_daily`, `yt_sync_interval_hours`, `yt_search_retention_days`, `yt_channel_video_limit`, `yt_quota_exhausted_day`, `yt_search_exhausted_day`, `yt_quota_alert_level`, `yt_sync_run_now_requested_at`, `yt_last_sync_at`, `yt_last_sync_error`, `yt_key_check`.

Consumers: `proxy/authz_helper.py`; `yt_api`, `yt_urls`, `yt_block`; dashboard services `youtube`, `youtube_watch`, `youtube_audience`, `integrations`, and `e2e_server.py`; controller `dns_rules.py`, `yt_sync.py`.

Tests: `tests/test_yt_policy.py` (`test_decide_video_order`, `test_the_block_list_beats_every_approval`, `test_the_embed_domain_exists_only_while_the_integration_is_on_and_used`), `tests/test_authz_youtube.py`.

### yt_urls

Classifies decrypted requests to the embedded-player host, and parses the channel and video references an admin pastes. No I/O.

| Name | Behavior |
|---|---|
| `YtRequestKind` | `EMBED_PAGE`, `EMBED_OTHER`, `PLAYER_API`, `STATS`, `STATIC`, `OTHER` |
| `YtRequest(kind, video_ids)` | frozen dataclass |
| `classify(path)` | `path` is path plus query as YouTube is sent them (`Field.raw`), never decoded: a decoded `#` hid the parameters after it; see the table below |
| `ChannelRef(channel_id, handle)` / `parse_channel_input(text)` | a `UC...` id, an `@handle`, or a youtube.com channel or handle URL; else `None` |
| `parse_video_input(text)` | a video id from a bare id or a watch, `youtu.be`, shorts, embed, live or `/v/` URL; else `None` |
| `FORBIDDEN_EMBED_PARAMS` | `playlist`, `list`, `listtype`, `v`: parameters that make an embed play other videos |
| `RESERVED_EMBED_NAMES` | `videoseries`, `live_stream` |

| Path | Kind |
|---|---|
| `/embed/<valid id>` with no forbidden parameter | `EMBED_PAGE` (the gated request) |
| any other `/embed` form | `EMBED_OTHER` |
| `/youtubei/v1/...` | `PLAYER_API` (ids only in the POST body) |
| `/api/stats/...` (`docid`), `/ptracking` (`video_id`), `/api/timedtext` (`v`) | `STATS`, with the first `MOST_STATS_IDS` (10) valid ids from that parameter |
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

Whether a site is blocked for one device right now by the household's own rules: the question `controller/dns_rules.py` answers for every device at once, asked for one. Stdlib only; reads OptiGate's tables and nothing else.

| Name | Behavior |
|---|---|
| `SitePolicy(conn).block(device, host, now=None)` | a `Block`, or `None`. A managed domain the device has no grant for (not `trusted`); else a category the host is in, unless the entry was taken out of the category or the device is excepted from it (the domain's own grants when the pattern is also a managed domain, else a Global Always Allow entry for that exact pattern); assigned gives `category`, an active non-lockout schedule gives `schedule` |
| `SitePolicy(conn).first_block(device, hosts, now=None)` | the `Block` on the first of `hosts` that is blocked, or `None`: "is this service blocked right now, and why" for a service on several host names, in the order that names the cause best. Each curated integration passes its own list (YouTube: `yt_block.BLOCKING_HOSTS`) |
| `Block(kind, name, category, schedule_id, category_id)` | `kind` is `domain`, `category` or `schedule`; `name` the category's or the schedule's; `category` what a schedule blocks. The ids say where the rule is, for the admin pages; `category_id` is left out of comparisons |

Invariant: the answer equals what the DNS rule builders emit for that device and host. Guard: `tests/test_site_policy.py::test_the_answer_is_the_one_the_controllers_dns_rules_give`.

Consumers: `yt_block`; dashboard `services/kid_home.py` (`SiteCheck`, which `services/site_check.py` asks too).

### yt_block

Answers "is YouTube blocked for this device right now by something other than the integration": a category (always on, or through an active schedule) or the Domains page.

| Name | Behavior |
|---|---|
| `block_reason(conn, device, now=None)` | `("schedule", name)`, `("category", name)`, `("domain", "")` or `None`; `SitePolicy.first_block()` over `BLOCKING_HOSTS` (the registry's `Embed.blocking_hosts`: `www.youtube.com`, then the embed host); a category hit is skipped when an applicable Always Allow entry covers that pattern |
| `KIND_SCHEDULE` / `KIND_CATEGORY` / `KIND_DOMAIN` | the `kind` values |

Invariants: the integration's own deny of youtube.com is not a block reason. A device without an id is never blocked. Needs time-zone data (`schedule_eval`), so the proxy never calls it; the DNS rule enforces it there.

Consumers: dashboard `services/youtube_watch.py` and `services/kid_home.py` (`block_reason`, shown to the kid). The controller's DNS rule asks `SitePolicy.first_block()` itself (`dns_rules.EmbeddedPlayerRules`).

Tests: `tests/test_controller_yt_dns_rules.py` (`test_a_schedule_blocks_the_player_only_while_it_is_active`, `test_youtube_as_a_managed_domain_the_device_is_not_assigned_blocks_too`).

### yt_restricted

Which addresses are YouTube's Restricted Mode, so the proxy can say a Watch-page video arrived through it. Diagnostic only: never changes a verdict.

| Name | Behavior |
|---|---|
| `REASON` | `yt_restricted_mode` |
| `NAMES` | `restrict.youtube.com`, `restrictmoderate.youtube.com` |
| `RestrictedModeAddresses(resolve=destination_check.QUAD9, clock=time.monotonic, start=<thread>)` | `.name_for(address)`: the name an IPv4 address belongs to, or `None` (also before the first answer, and for `-` or garbage); never raises or waits. `.refresh_if_due()`: starts one background lookup when due. Answers kept `REFRESH_SECONDS` (6 h); a name that fails keeps its old addresses and is tried again after `RETRY_SECONDS` (10 min) |
| `ADDRESSES` | the process's instance; `tests/conftest.py`'s `block_network` swaps in one that resolves nothing |

Looked up through Quad9 (`destination_check.QUAD9`), not the household's DNS, which may be what rewrites YouTube's names. IPv4 only: interception decrypts IPv4 only. Consumers: `proxy/authz_helper.py` (`_decide_youtube()`, `main()`); dashboard `services/youtube_watch.py` and `services/report.py` (`REASON`).

## DNS filtering

How these modules combine into DNS policy: [DNS filtering](../features/dns-filtering.md) and [controller](controller.md).

### dns_layout

Constants and `is_port()`, with no imports, so every image can use them.

| Name | Value | Meaning |
|---|---|---|
| `DEFAULT_DIR` | `/config/dns` | where the `optigate_dns` volume is mounted |
| `POLICY_FILE`, `STATUS_FILE` | `policy.json`, `status.json` | the policy OptiGate writes, the status the plugin writes |
| `POLICY_VERSION_SETTING` | `"dns_policy_version"` | the setting holding the version of the policy.json last written |
| `SETS_DIR`, `EVENTS_DIR`, `PENDING_EVENTS_FILE` | `sets`, `events`, `pending.jsonl` | hashed sets in; event files out |
| `PROBE_NAME` | `optigate-probe.home.arpa` | the health probe's TXT name |
| `FIRST_PORT`, `LAST_PORT` | `1`, `65535` | the range `is_port()` accepts |
| `PLAIN_DNS_PORT`, `DNS_OVER_TLS_PORT` | `53`, `853` | DNS's standard ports |
| `DEFAULT_TECHNITIUM_DNS_PORT` | `5356` | Technitium's DNS port without `.env` |
| `MAX_NAME_LENGTH` | `253` | the longest DNS name |
| `POLICY_VERSION_SHOWN` | `12` | how many characters of a policy version messages and logs show |
| `BOX_RESOLVER` | `("127.0.0.153", 53)` | Technitium's box-only listener: Squid's `dns_nameservers` and `destination_check.BOX_RESOLVER` while Technitium answers the devices, and the listener list in `controller/technitium_sync.py` and `technitium/entrypoint.sh` |
| `DEFAULT_API_PORT` | `5380` | Technitium's API port |
| `STATUS_MAX_AGE_SECONDS` | `30` | how old `status.json` may be and still count as fresh |
| `DEFAULT_API_TOKEN_FILE` | `/auth/api-token` | the API token `technitium/entrypoint.sh` makes; `technitium_client`'s default `token_file` |

Consumers: `technitium_client` (`DEFAULT_API_TOKEN_FILE`), `destination_check` (`BOX_RESOLVER`), controller `technitium_sync.py` (`BOX_RESOLVER`), controller `main.py` (`DEFAULT_API_PORT`, `DEFAULT_API_TOKEN_FILE`, `DEFAULT_DIR`), controller `dns_policy.py` (`POLICY_FILE`, `POLICY_VERSION_SETTING`), controller `dns_sets.py` (`SETS_DIR`), `filter_lists` (`SETS_DIR`), dashboard `dns_report_sync.py` (`DEFAULT_DIR`, `EVENTS_DIR`, `PENDING_EVENTS_FILE`). Tests: `tests/test_technitium_service.py`.

### hashed_set

| Name | Behavior |
|---|---|
| `MAGIC`, `HEADER_SIZE` | `b"OGHSET01"`, 32 |
| `FLAG_EXACT`, `FLAG_ALLOW`, `FLAG_IMPORTANT` | 1, 2, 4 |
| `MAX_VERSION` | 2^63 - 1 (the plugin reads versions as a signed 64-bit integer) |
| `SetEntry(name, flags=0)` | `.hash56`: first 7 bytes of SHA-256, big-endian; `.value`: the hash shifted left 8 bits, with the flags. The name must be lower case, no trailing dot or backslash |
| `SetFileHeader(path).version()` | the header's version; None when missing, foreign or not as long as its count says |
| `HashedSetWriter(path).write(version, entries) -> count` | sorted, unique, atomic, mode 0644 |

Consumers: `controller/dns_sets.py`, `filter_lists`, `controller/filter_lists_sync.py`. Nothing in production reads a set back; the tests and `tests/dns_contract/build_fixture.py` use `tests/hashed_set_reader.py` (`HashedSetReader(path)`: `version`, `len()`, `flags_for(name)`). Tests: `tests/test_hashed_set.py`.

### filterlist_parser

| Name | Behavior |
|---|---|
| `FilterRule(allow, match, value, important, line, modifiers=PLAIN)` | frozen; `line` is the rule's line in the list, from 1 (not part of equality); `match` is `suffix`, `exact`, `regex` (a `(?i)` body) or `ip` (an address, IPv4 dotted or IPv6 compressed) |
| `Modifiers(dnstype, denyallow, to, client, ipaddress, rewrite, badfilter)`, `PLAIN` | a rule's DNS options, each in the rules file's canonical form; `.keyed` (an option other than badfilter), `.fields()` (`(key, value)` pairs in `RULE_KEYS` order) |
| `OptionReader(clients, allow)` | one rule's DNS options (`client`, `dnstype`, `denyallow`, `dnsrewrite`, `ipaddress`, `empty`): `.read(name, value, negated)` gives a skip reason or None, `.modifiers()` the `Modifiers` or `bad_modifier` |
| `Rewrite.canonical(value, allow)` | both `$dnsrewrite` forms as `RCODE;TYPE;VALUE`, or None |
| `Addresses.text(value)`, `.network(value)`, `.of_version(value, version)` | an address or network as the rules file writes it, or None; also None for the IPv6 ranges .NET writes with a dotted tail (IPv4-compatible, IPv4-translated, ISATAP) and for an IPv4-mapped network |
| `Names.is_name(text)`, `Names.joined(items)` | a host name as rules write it; names of two labels or more joined ascending with `\|` |
| `ClientNames` | the protocol `$client` names resolve through (`refs(name)`); `client_refs.ClientDirectory` implements it |
| `RULE_KEYS`, `RECORD_TYPES`, `REWRITE_CODES`, `REWRITE_TYPES`, `ADDRESS_KEYWORDS`, `EVERY_NAME` | the option keys in file order; `$dnstype` names to numbers; the custom answers' codes and record types; `lan`, `loopback`; the regex of a rule for every name |
| `ParsedList(rules, skipped_by, excluded, diagnostics)` | the rules in order; `skipped_by` counts the lines a DNS server can't apply by reason (`.skipped` is the sum); `excluded` counts lines a `!#if` left out; `diagnostics` (only when asked for) a `Diagnostic(number, text, reason)` per skipped or excluded line, by line number |
| `SKIP_REASONS`, `EXCLUDED` | the skip reasons in order (`cosmetic`, `url_path`, `page_context`, `resource_type`, `response_modifier`, `client_tag`, `cname_scope`, `unknown_modifier`, `bad_modifier`, `bad_regex`, `engine_regex`, `include_local`, `unknown_client`); `"excluded"`, the diagnostics reason of a left-out line |
| `FilterListParser(*, allowlist=False, excluded=(), diagnostics=False, clients=None).parse(text)` | the AdGuard-style DNS subset of adblock syntax (`||host^`, `|host^`, hosts lines, `.host^`, wildcards, `/regex/`, `||1.2.3.4^`, `@@`, `$important`, `$badfilter` within the list) and uBlock Origin's whole-name options (`$all`, `$doc`, `$document`, `$to`; `$reason`, `$match-case`, `$_` ignored); `excluded` holds the numbers of the lines a `!#if` left out; `allowlist=True` makes every rule an exception |
| `LineReader(clients=None).read(line)` | one stripped line on its own: rules, a `$badfilter` target (with its own rules, marked badfilter), a skip reason, or nothing |

Each skipped line counts under the first reason in `SKIP_REASONS` order that applies; see [Filter lists, Skipped rules](../features/filter-lists.md#skipped-rules). The regex check for constructs .NET's non-backtracking engine refuses lives here (`engine_regex`). Consumers: `controller/filter_lists_sync.py`. Tests: `tests/test_filterlist_parser.py`.

### client_refs

| Name | Behavior |
|---|---|
| `ClientDirectory(devices, people, groups)`, `.load(conn)` | `$client` names to references: `.refs(name)` gives `device:<id>` for a device name, `person:<id>` after `person:` (username or display name), `group:<id>` after `group:`, without regard to case or spaces, every holder of a shared name, in id order; `()` for a name nobody has |
| `ClientRefAddresses(refs)`, `.load(conn, devices)` | `policy.json`'s `client_refs`: every device, person and group's reference with the IPv4 addresses of its rows among `devices` (the rows `dns_rules.EligibleDevices` gives the policy); refuses an address that isn't dotted-quad IPv4; `.to_json()` sorts the keys |
| `DEVICE_PREFIX`, `PERSON_PREFIX`, `GROUP_PREFIX` | `device:`, `person:`, `group:` |

Consumers: `controller/filter_lists_sync.py` (the directory, once per update), `controller/dns_policy.py` (the addresses, every policy), `tests/dns_contract/build_fixture.py`. Tests: `tests/test_client_refs.py`.

### filterlist_preprocess

| Name | Behavior |
|---|---|
| `ListPreprocessor(fetch, condition=None, max_depth=MAX_INCLUDE_DEPTH, max_bytes=MAX_TOTAL_BYTES, clock=time.monotonic)` | `.expand(text, url) -> ExpandedList`; `url` None for a local list (nothing is fetched, its `!#include` lines stay) |
| `ExpandedList(text, excluded, includes)` | the text with every include in place, the numbers (from 1) of the lines a condition leaves out, the included files in the order read |
| `Condition(true_names=TRUE_CONDITIONS).holds(text)` | an `!#if` condition: names with `!`, `&&` (binds tighter), `||` and parentheses; None when it doesn't parse |
| `IncludeError` | a `ValueError`: an include outside the list's directory, a cycle, too deep, too big or too slow |
| `INCLUDE_LINE`, `TRUE_CONDITIONS`, `MAX_INCLUDE_DEPTH`, `MAX_TOTAL_BYTES`, `MAX_INCLUDE_SECONDS` | an `!#include` line; `ext_ublock` and `env_chromium`; 3; 64 MiB; 600 (no include is started after it) |

An include must be a relative path in the list's own directory or below (no `..`, no `%`), on its scheme, host and port; a file included twice is read once; a failure raises, so the caller keeps the list's previous files. A condition that doesn't parse leaves out its whole block. Consumers: `controller/filter_lists_sync.py`; `filterlist_parser` (`INCLUDE_LINE`). Tests: `tests/test_filterlist_preprocess.py`.

### filter_lists

| Name | Behavior |
|---|---|
| `RUN_NOW_SETTING` | `filter_lists_run_now_requested_at`: a new value makes the controller update every list within a minute |
| `NAME_MAX_LENGTH`, `URL_MAX_LENGTH` | 100, 2000 (the API checks both) |
| `RULES_HEADER`, `RULE_KINDS`, `RULE_KEYS` | `# optigate filter list rules v2 id={id} version={version}` (v1 files still read); `R`, `I`, `S`, `E`; the option keys in file order |
| `REWRITE_SCOPE_SETTING`, `REWRITE_SCOPES`, `RewriteScope.load(conn)` | `filter_lists_rewrite_scope`; `own`, `all`; the stored scope, `own` when missing or damaged |
| `SOURCE_MAX_CHARS`, `SOURCE_LINES_PER_ENTRY` | 16 MiB (a longer list keeps no text), 10 (the lines kept for one set entry) |
| `SkipCounts(counts)` | a list's skipped lines by reason as `filter_lists.skipped_by` stores them: `.text` (a JSON object, keys sorted, no zeros), `.total`, `.as_dict()`; `SkipCounts.read(text)` reads anything that isn't such an object as none |
| `RuleOrigins(entries, rules)` | where the compiled rules came from: each set entry's lines, each `.rules` line's line |
| `ListSource(text, origins)` | the text Check a name reads: `.size`, `.compressed(list_id, version)` (gzip, `mtime=0`) |
| `SourceLines.find(path, list_id, version, entries, rules)` | the lines for some set entries and `.rules` lines (`entries`, `rules`, `text`), or None for another version or a damaged file |
| `RuleLine(allow, important, kind, value, keys=())` | one `.rules` line; `kind` `R` (a `(?i)` body on one line), `I` (an address as `Addresses.text()` writes it), `S` or `E` (a name); `keys` checked by `RuleKeys` exactly as the plugin reads them; anything else `ValueError`; `.text`, `RuleLine.parse(text)` |
| `FilterListFiles(directory)` | the files in `<directory>/sets`: `set_path`, `rules_path`, `write(list_id, version, entries, rules)` (set first, both atomic, mode 0644), `version(list_id)` (both headers equal, else None), `rules(list_id)`, `list_ids()` (temp files included), `remove(list_id)` (the kept text too), `source_path`, `write_source(list_id, version, source)` (False, and no file, over `SOURCE_MAX_CHARS`), `source_version(list_id)`, `source_lines(...)`; refuses a `sets/` that is a link |

Consumers: `controller/filter_lists_sync.py`, `controller/dns_policy.py`, `common/backup.py` (`RUN_NOW_SETTING`, `REWRITE_SCOPE_SETTING`), dashboard `services/filter_lists.py`, `services/dns_explain.py`, `webapi/filter_lists.py`, `tests/dns_contract/build_fixture.py`. Tests: `tests/test_filter_lists.py`.

### safesearch_table

| Name | Behavior |
|---|---|
| `shared(data_dir=DATA_DIR)` | the table read once per process and again only when one of its files changes (modification time or size); a failed read raises and isn't kept. The controller and the dashboard use this |
| `SafeSearchTable(data_dir=DATA_DIR)` | reads and checks `data/safesearch.json` and its hosts file (`ValueError` for a malformed table: a document without an `engines` object, a missing label, a target other than one lower-case `cname`, no or upper-case hosts, no https source, a host two engines list, a hosts-file entry without its leading dot) |
| `engines()` | `{id: {label, target: {cname}, hosts}}` in file order; copies |
| `enabled_engine_ids(conn)` | every engine while `safesearch_engines` is unset, else the ids it lists, in file order (unknown ids ignored, `""` = none) |
| `rewrites(conn)` | `policy.json`'s `safesearch.rewrites`: `{engine, hosts, cname}` per enabled engine |
| `ENGINES_SETTING` | `safesearch_engines` |

Consumers: controller `dns_policy.py`; dashboard `services/settings_filtering.py`. Tests: `tests/test_safesearch_table.py`.

### dns_resolver

`ResolverSettings(mode, forwarders, protocol, dnssec_validation)`: an always-valid value object. `defaults()`, `load(conn)` (each missing or invalid value falls back to its default; forwarders that don't fit the protocol fall back to Quad9 over DNS-over-HTTPS as a pair), `save(conn)` (the caller commits), `technitium_params()` (`forwarders` with `forwarderProtocol`, or `forwarders=false` for recursion; `dnssecValidation`). Settings: `UPSTREAM_MODE_SETTING`, `FORWARDERS_SETTING`, `FORWARDER_PROTOCOL_SETTING`, `DNSSEC_VALIDATION_SETTING` (backed up). Accepted forwarder forms: [Technitium](../server/technitium.md#the-upstream-resolver). Errors: `ResolverSettingsError(code, text, *, params, field)` with the codes `settings.resolver.unknown_mode`, `no_forwarder`, `bad_forwarder` (param `value`) and `bad_protocol`.

`ResolverPreset(id, forwarders, protocol)` (checked through `ResolverSettings`), `.matches(settings)`, `.to_json()`; `PRESETS`: Quad9, Cloudflare and Google over DNS-over-HTTPS.

Consumers: `controller/technitium_sync.py`, `dashboard/services/settings_dns.py`. Tests: `tests/test_dns_resolver.py`.

### dns_local_names

`LocalName(name, answer)` (raises `ValueError`): `is_name()`, `is_host()`, `is_address()` (static), `is_self_alias()`, `to_policy()` (`{"name", "a"}` or `{"name", "cname"}`). Consumers: `dashboard/services/local_names.py` (checks before saving), `controller/dns_policy.py` (`_local_names()` leaves out a row that fails). Tests: `tests/test_dns_local_names.py`.

### dns_protections

`ProtectionSettings(aaaa_filter, rebinding, rebinding_allowed)`: names stripped, lower-cased, de-duplicated and sorted; at most `MAX_REBINDING_ALLOWED` (50); `ProtectionSettingsError(code, text, *, params, field)` with the codes `settings.protections.bad_suffix` (param `value`) and `settings.protections.too_many_names` (param `max`), field `rebinding_allowed`. `load(conn)` (only a stored `0` turns a switch off; an unreadable exception list is empty), `save(conn)` (the caller commits), `to_json()` (policy.json's `protections` and the Settings view's). Settings: `AAAA_FILTER_SETTING`, `REBINDING_SETTING`, `REBINDING_ALLOWED_SETTING` (backed up).

Consumers: controller `dns_policy.py`; dashboard `services/settings_dns.py`. Tests: `tests/test_dns_protections.py`.

### technitium_client

`TechnitiumClient(base_url, token_file=DEFAULT_API_TOKEN_FILE, timeout=5.0)` for Technitium's HTTP API. Every call is a form-encoded POST through an opener that ignores proxy variables, with `Authorization: Bearer <token>`. The token is read from `token_file` on the first authenticated call and again after an `invalid-token` reply, retrying once when the file holds another token; a missing or malformed file raises before any request, with status `MISSING_TOKEN` (`"missing-token"`). Replies are capped at 4 MiB, and the JSON `status` must be `ok`. Methods: `status()`, `health_check()` (both without a token), `get_settings()`, `set_settings(params)`, `get_stats_between(start, end)` (`/api/dashboard/stats/get`, `type=Custom`, times in UTC), `flush_cache()`, `delete_cached(domain)`. Errors: `TechnitiumError(message, status=None)`. `read_token(path)`: the token in a file, or `None` when it is missing, unreadable or malformed (the client and the dashboard's `services/technitium.py` both use it).

Consumers: `controller/technitium_sync.py`, `controller/controller_startup.py`, dashboard `services/technitium.py`, `services/dns_health.py`, `services/dns_activity.py`. Tests: `tests/test_technitium_client.py`.

### dns_status

How OptiGate judges its DNS server ([../server/technitium.md](../server/technitium.md#health-and-statistics)).

| Name | Does |
|---|---|
| `PluginStatus(fields)`, `PluginStatus.read(directory)` | status.json; `read()` gives `None` when the file is missing or isn't schema 1 with a valid `at`; a field of the wrong type reads as absent. `.at`, `.fresh(now)`, `.started_at`, `.plugin_version`, `.policy_version`, `.policy_error`, `.counters`, `.skipped_regex`, `.events_dropped` |
| `DnsServerCheck(reachable, status, written_version, written_at, now)`, `DnsServerCheck.load(conn, directory, reachable, now=None)` | one look: `.freshness()` (`FRESH`/`STALE`/`MISSING`), `.policy_applied()` (`None` when either side is unknown), `.problem()` (worst first: `UNREACHABLE`, `STATUS_MISSING`, `STATUS_STALE`, `POLICY_ERROR`, `NO_POLICY`, `POLICY_PENDING`, or `None`) |
| `POLICY_GRACE_SECONDS` (60), `POLICY_PROBLEMS`, `TIME_FORMAT` | the policy problems wait out the grace after the controller writes; `written_at` is `policy.json`'s modification time |

Reads setting `dns_policy_version` (via `db`), `status.json` and `policy.json` in the DNS directory (via `dns_layout`). Consumers: controller `technitium_sync.py` (`DnsServerWatch`); dashboard `services/dns_health.py`. Tests: `tests/test_dns_status.py`.

### dns_versions

The settings the dashboard and the controller share for Technitium versions ([Technitium → Technitium versions](../server/technitium.md#technitium-versions)).

| Name | Behavior |
|---|---|
| `Version.parse(text)` | `X.Y.Z` (each part 1–4, 1–4 and 1–6 digits) or `None`; ordered numerically |
| `BUNDLED` | `"bundled"`, the image's own release, in requests and state |
| `VersionRequest.new(version, by, from_source=False)`, `.load(conn)`, `.save(conn)` | the dashboard's switch request in `technitium_version_requested`: a 32-hex `id`, the version, whether to build it from source, when and by whom; a malformed one reads as `None` |
| `JsonSetting(key)` | a JSON object or list in a setting; anything else reads as `None` |
| `VersionStatus.load(conn)` | the controller's mirror (`technitium_version_status`): `running()`, `selected()`, `previous()`, `last_switch()`, `job()`, `builds()`, `busy(request)`, `health_json()` for Health's DNS server card |

The seven `technitium_version*` settings are not in backups. Tests: `tests/test_dns_versions.py`.

### optigate_rewrite

The box's address for the block page and `optigate.home`, from `DASHBOARD_URL`. The DNS policy answers both names with it (`policy.json`'s `block_page_ip` and `local_names`).

| Name | Behavior |
|---|---|
| `parse_block_page_ip(dashboard_url)` | the plain IPv4 host of a `DASHBOARD_URL`-shaped value, else `None` |

Consumers: dashboard services `settings_filtering`, `settings_cards`, `local_names`, `admin_phones`, `managed_devices`; controller `controller_startup.py`.

Tests: `tests/test_controller_block_page_ip.py`, `tests/test_api_settings.py`.

### household_origins

The two web origins of a household, from the `optigate.home` name and `DASHBOARD_URL`'s port. They are separate origins on purpose: a kids' page can never reach an admin session.

| Name | Behavior |
|---|---|
| `HouseholdOrigins(hostname, dashboard_url="")` | refuses an empty host name; lower-cases it and drops a trailing dot |
| `HouseholdOrigins.for_household(conn, dashboard_url=None)` | from `db.optigate_hostname()` and the `DASHBOARD_URL` environment variable |
| `.kids` | `https://<prefix>.home`, port 443, served by `kids-tls`: the landing page, the Watch page, the Kids Dashboard |
| `.away_from_home`, `.health`, `.device_page(id, part)` | admin pages an alert opens |
| `.dashboard` | `https://<prefix>.home:<port>`, port from `DASHBOARD_URL` (default 8787), served by `dashboard-tls` |

Consumers: `watch_origin` (`canonical_watch_origin()`, `watch_origins()`); dashboard `landing_page.py`, `block_page_server.py`.

Tests: `tests/test_kids_front.py::test_the_kids_origin_has_no_port_and_the_dashboards_follows_dashboard_url`, `::test_origins_follow_the_households_own_name`.

### allowlist_groups

Global Allow groups: a named set of `adguard_allowlist` entries sharing one "applies to". Write-through: the group's scope is copied onto each member's own rows, so enforcement keeps reading per-entry rows only. No function commits.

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

Writes a category's subscription list without holding the write lock for the whole list. A full rewrite of a 953K-row list made another writer wait over 5 s; applying a 1% change now makes it wait about 30 ms.

| Name | Behavior |
|---|---|
| `CategoryListStore(conn).replace_subscription(category_id, patterns, content_hash, now)` | stages the list in the connection's temp database (no write lock on the shared file), works out the rows that went and the patterns that are new, applies them `CHUNK_ROWS` (5,000) per transaction, and writes `last_synced_at`, `last_subscription_hash` and a new `domains_version` last, in one transaction |
| `.delete_all_rows(category_id)` | chunked delete through `db.delete_in_chunks()`, then a new `domains_version` when anything was deleted |

Invariants: manual rows are never touched, and a listed pattern that already exists as a manual row stays manual. The hash is written last, so a sync cut short leaves the old hash and the next run finishes it. While chunks are applied the category is briefly a mix of the old and new lists. Its `domains_version` changes only at the end, so the DNS plugin's copy stays on the old list until then. Staging uses a plain `BEGIN`: `BEGIN IMMEDIATE` would take the shared file's write lock.

Consumers: `category_fetch.fetch_and_sync_category()`; `dashboard/services/categories.py` (`delete_category`, `bulk_delete`, which empty a category in chunks before deleting it).

Tests: `tests/test_category_list_store.py`.

### category_fetch

Fetches each category's `subscription_url` and replaces its `source='subscription'` rows in `category_domains`. In `common/` because both the dashboard ("Sync now") and the controller (the daily loop) call it.

| Name | Behavior |
|---|---|
| `fetch_and_sync_category(conn, category, timeout=20.0)` | fetch, follow includes, parse, `re.escape()` each domain, and hand the list to `CategoryListStore.replace_subscription()`, which writes only the difference; manual rows are untouched; returns the domain count. A category that already has subscription rows keeps them, and the call raises `CategoryFetchError`, when the answer holds no domains (an error page served with 200) or an `include:` is missing: it could not be fetched, or a limit ended the chain before it |
| `sync_categories(conn, ids=None, timeout=20.0)` | every category with a URL, or only those in `ids`; one failure, an unexpected error included, is recorded and skipped, only a database error ends the pass; returns a `SyncResult` (`synced` `{name: count}`, `failed` `{id: (name, reason)}`, `failure_message()`) |
| `request_sync(conn)`, `sync_pending(conn)`, `answer_request(conn, requested)` | a backup restore asks the controller for every list (`RUN_NOW_SETTING`, `category_fetch_run_now_requested_at`); the request no full pass has answered yet, or None; a full pass records the request it read (`ANSWERED_SETTING`) and commits |
| `FetchSchedule(interval, seen_request, clock, retry_seconds)` | `due(requested)` is `ALL` at the first check, `interval` after the last full pass and at a new request; `FAILED` for the failed lists `RETRY_SECONDS` (900) after a pass, doubling to `interval` |
| `run_loop(interval, on_error=None, on_success=None)` | a `PeriodicTask.with_connection()` (`common/periodic.py`) checking every `TICK_SECONDS` (60, or `interval` if shorter); a pass with failures raises `CategoryFetchError` after trying every list; `on_success` only after a clean pass |
| `CategoryFetchError` | any fetch or apply failure |
| `_fetch(url, timeout)` | the HTTP GET, also used by `category_catalog_sync`, filter lists and the blocked-services list; refuses any URL `FetchTarget` doesn't call public before opening it |

Rules:

- Unchanged content is skipped: the sorted escaped domain set is hashed and compared with `categories.last_subscription_hash`, but only when subscription rows still exist; `last_synced_at` advances either way.
- `include:<name>` lines (the v2fly convention) are followed recursively within the same directory; `@attr` / `@-attr` tags on the line keep only the included lines carrying every `@attr` and none of the `@-attr` ones (`IncludeFilter`), with a cycle guard, at most `MAX_INCLUDED_FILES` (300) files, `MAX_TOTAL_INCLUDE_BYTES` (256 MiB) and `MAX_INCLUDE_SECONDS` (600; no file is started after it) (`_IncludeChain`). An unreachable include, or what a limit cut off, is skipped for a new category; for one that already has rows the whole download is refused, so a partial list never replaces a whole one.
- Each response is capped at `MAX_RESPONSE_BYTES` (64 MiB) and `timed_download.MAX_SECONDS` (300), headers included: `timeout` only limits each wait, so a server sending a byte at a time used to hold the thread. Every fetch and every redirect must pass `fetch_target.FetchTarget` (`_fetch()`, `_PublicOnlyRedirects`), so a restored URL and an `include:` line are checked like a saved one (`dashboard/services/categories.py` `validate_subscription_url()`). A name that resolves to a private address is refused when it is connected to (`PublicConnector`).

Consumers: `category_catalog_sync`; dashboard `dashboard.py`, `services/categories.py`, `services/settings_cards.py`; controller `main.py` (`run_loop`, `--category-fetch-interval`, default 86400 s).

Tests: `tests/test_category_fetch.py` (`test_fetch_and_sync_category_repopulates_when_rows_are_gone_but_the_hash_matches`, `test_a_redirect_to_a_private_address_is_refused`, `test_the_loop_answers_a_restores_request_at_its_next_check_and_reports_success_only_after_a_pass`).

### category_catalog_sync

Maintains `category_catalog`, the searchable list behind the Categories page's "Add category from catalog" picker, from v2fly/domain-list-community's `data/category-*` files. A catalog row only pre-fills the add form; it is never a category itself.

| Name | Behavior |
|---|---|
| `build_catalog(filenames)` | pure: `category-*` file names to `[{"slug", "display_name", "file_path", "region"}]`; for a region-split family keeps the `-!cn` file as the global entry and skips the bare union file; region files get their code; `_WHOLE_NAME_REGION_OVERRIDE` and `_WHOLE_NAME_DROP` handle names without a suffix |
| `resolve_subscription_url(file_path)` | `https://raw.githubusercontent.com/v2fly/domain-list-community/master/data/<file_path>` |
| `sync_category_catalog(conn, timeout=20.0)` | lists the repository through GitHub's git-trees API (`recursive=1`; the contents API truncates at 1000 entries) and replaces the whole table in one transaction; raises `CategoryFetchError` and leaves the table alone on failure, and also when the reply isn't a whole listing: `truncated`, no names, or not the expected shape |
| `start(interval=86400.0, timeout=20.0, stop_event=None)` | a daemon thread that syncs immediately, then every `interval`; failures are logged and skipped |

Region codes recognized: `cn`, `ru`, `ir`, `jp`, `hk`, `uk`, `mm`. Region rows stay hidden unless the `show_region_specific_categories` setting is `1`.

Consumers: dashboard `dashboard.py` (`start()` at process start, regardless of profile), `services/settings_cards.py` (the refresh button, `POST /api/v1/settings/category-catalog/refresh`), `services/categories.py` (`resolve_subscription_url()`); `defaults/seed_defaults.py` (the AI category URL).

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

A name whose last label is all digits (an address such as `0.0.0.0`) or `localhost`/`localdomain` is never a domain: hosts files open with such lines.

Anything else (exception rules, regex rules, malformed lines) is skipped silently. Lines are taken apart word by word, never by a regex over their spaces: a list chooses its lines' length, and the controller parses it.

Consumers: `category_fetch`.

Tests: `tests/test_blocklist_parser.py`.

### schedule_eval

When schedules are active. A schedule is active while any of its `schedule_windows` is open, evaluated in the schedule's own IANA time zone.

| Name | Behavior |
|---|---|
| `window_is_active(window, time_zone, now_utc, calendar=NO_HOLIDAYS)` | pure; same-day window `[start, end)` on a listed day; equal start and end means all day; an overnight window (end before start) also covers the next morning after a listed day. The day codes come from `calendar` (`holiday_calendar`): a window belongs to the day it starts on, so the morning leg follows the day before |
| `windows_for(conn, schedule_id)` | the schedule's windows |
| `schedule_is_active(conn, schedule_row, now_utc, calendar=None)` | the bare clock check, ignoring overrides; with no `calendar`, Everyone's holidays (`HolidayCalendars(conn).household()`) |
| `next_window_start(windows, time_zone, now_utc, within, calendar=NO_HOLIDAYS)` | the next opening within `within`, DST-aware (a skipped wall time opens when the clock jumps past it) |
| `change_points(windows, time_zone, now_utc, within)` | every moment within `within` at which one of the windows could open or close (each start, each end, each midnight), in order, UTC. A superset on purpose: the kids' "now and next" (`services/kid_home.py`) asks what is active at each one |
| `uncovered_spans(schedules_with_windows, start_utc, end_utc, calendar=NO_HOLIDAYS)` | pure; the gaps no window covers, exact to the minute |
| `active_override_for_target(conn, now_utc, *, user_id, group_id, device_id)` | the unexpired `schedule_overrides` row for the target; device beats user beats group |
| `schedule_is_active_for_target(conn, schedule_row, now_utc, *, user_id, group_id, device_id)` / `schedule_is_active_for_device(conn, schedule_row, device, now_utc)` | the enforcement check: an override for the target makes only its named schedule active and every other one inactive; otherwise the clock check with the target's holidays (`HolidayCalendars(conn).for_target()`); a fallback (`is_fallback`) is active only while no regular schedule of the target is |
| `is_fallback(schedule_row)` | tolerant of rows without the column |
| `active_schedules_for_target(conn, now_utc, *, user_id, group_id, device_id)` | every schedule in effect for the target now, lockouts first |
| `is_full_lockout_active(conn, device, now_utc)` | any `lockout_all` schedule active for and targeting the device |

Invariants: a naive `now_utc` is UTC; stored times must be `HH:MM` (the dashboard and `backup._validate()` check this; a malformed value raises here and stops whatever loop called it). Needs `zoneinfo` data (`tzdata` in the dashboard and controller images).

Consumers: `yt_block`; controller `policy_state.py` (`is_full_lockout_active`), `dns_rules.py`; dashboard `dashboard.py`, `schedule_coverage.py` (`uncovered_spans`), services `groups`, `overrides`, `schedules`, `users`.

Tests: `tests/test_schedule_eval.py`, `tests/test_schedule_fallback.py`.

### holiday_calendar

Holidays and breaks (design): on a holiday's dates every schedule reaching its targets uses the windows of its day type, Saturday or Sunday. The only place the remapping lives.

| Name | Behavior |
|---|---|
| `HolidayDates` | frozen; one date range of one holiday, both ends inclusive, with `day_type` (`sat`/`sun`), `yearly` and `reach`. Refuses another day type, an end before the start, and a yearly range of `MAX_YEARLY_DAYS` (364) or more days. `covers(day)`, `opened(day)` (first date of the covering occurrence), `overlaps(other)` (in any year), `a_year_later()`. A yearly range repeats from its first year on; 29 February falls on the 28th in other years |
| `HolidayCalendar(ranges)` | pure; `weekday(day)` / `day_code(day)` / `yesterday_code(day)` for a local date, the real weekday when no range covers it; `holiday_on(day)`: the winning range (higher `reach`: device > person > group > Everyone, then the later occurrence). Falsy when empty |
| `NO_HOLIDAYS` | the empty calendar, `schedule_eval`'s default |
| `HolidayCalendars(conn)` | `for_target(*, user_id, group_id, device_id)`: the holidays reaching the target, each with its reach; `household()`: Everyone's only. Returns `NO_HOLIDAYS` (one query) when no holiday has dates |
| `DAY_CODES`, `DAY_TYPES`, `REACH_*` | `mon`..`sun`; the weekday of `sat`/`sun`; the reach levels |

Invariants: holiday dates are local dates, judged in each schedule's own time zone. A holiday never widens anything beyond an ordinary weekend: it only chooses which existing windows apply.

Consumers: `schedule_eval`, `backup` (checks a backup's dates); dashboard `schedule_coverage.py`, services `holidays`, `overrides`.

Tests: `tests/test_holiday_calendar.py`.

## Operations

### periodic

`PeriodicTask`: call something on a fixed interval on its own thread, stop promptly, and report a failing round instead of dying (in `controller/` until internal #463).

| Name | Behavior |
|---|---|
| `PeriodicTask.with_connection(...)` | the round gets a database connection opened on the loop's thread and closed when it stops |
| `PeriodicTask.in_background(...)` | a dashboard loop: always runs its first round, even when asked to stop before it starts |
| `start()`, `stop()`, `stop_requested()`, `thread` | the thread's lifecycle |
| `RunNowRequest` | a "Run now" button's setting: the value at start counts as seen, each new one once (`seen_at_start`, `consume`) |
| `Throttle` | `due()` at most once an interval |
| `CarriedState` | a step that hands its result to the next round (`state = check(conn, state)`); a failing round keeps the old state |

Consumers: every controller loop, `category_fetch`, `category_catalog_sync`, and the dashboard's loops ([side services](../dashboard/side-services.md)).

Tests: `tests/test_controller_periodic.py`.

### parent_secrets

A managed phone's parent-code secret is a column, not a setting. `export(conn)` puts each in a full backup's encrypted part as `managed_parent_secret:<device id>` (`setting_name()`, `device_of()`); `restore(conn, secrets, keeping)` seals each again under the new install's key, but not for the devices in `keeping` (`kept_phones`). A configuration-only restore leaves the phones without a code ([backup encryption](../security/backup-encryption.md)).

Consumers: `backup`, dashboard `services/parent_code.py`. Tests: `tests/test_parent_code_backup.py`.

### kept_phones

A managed phone whose tunnel or enrolment is deleted on the box has no internet, so a restore on its own box leaves it as it is. `KeptPhones(conn, tables, secrets)` is one restore's: `survey()` names every phone managed now and whether it is kept (`PhoneOutcome`); `detach()`, `rows_beside()` and `reattach()` keep the rows through the replace, inside its transaction; `settings()` are the settings the backup must not change. The rules are in the module's docstring and under [Restore rules](../database/schema.md#restore-rules).

Consumer: `backup`. Tests: `tests/test_kept_phones.py`.

### deploy_copy

`DeployCopy.make(label)`: the database copy taken before a deploy, rebuilt without safety scanning's findings (they are about a child and go after 14 days; a copy has no such limit), so no deleted row is left in its free pages. Run by hand: `docker exec optigate-dashboard python3 /app/deploy_copy.py <label>`.

### atomic_file

| Name | Behavior |
|---|---|
| `AtomicFile(path, mode=0o644)` | one file, always replaced whole and left with `mode` |
| `AtomicFile.refuse_linked_directory(directory, contents)` | raises when a folder a less trusted process can write has been replaced with a link |
| `.write_bytes(data)`, `.write_text(text)` | write `<path>.tmp`, set the mode (even if a crash left that file with another one), then `os.replace()` it over `path`; text is UTF-8 |
| `.write_lines(lines)` | each line ends with `\n` |

Consumers: controller `sni_router_sync.py`, `dns_policy.py`. Tests: `tests/test_atomic_file.py`.

### auth

PBKDF2-SHA256 password hashing for the admin login and kids' portal logins.

| Name | Behavior |
|---|---|
| `hash_password(password)` | `pbkdf2_sha256$260000$<16-byte salt hex>$<digest hex>` |
| `verify_password(password, encoded)` | constant-time digest compare; `False` for a wrong field count, a non-integer or out-of-range iteration count (1 to `MAX_ITERATIONS`), a non-hex salt or another algorithm, so a damaged or restored hash never raises or stalls a sign-in |
| `admin_username_matches(username, expected_username)` | constant-time compare; `False` when no admin is configured. The sign-in uses it to count a failure against the account only when the username was right |
| `verify_admin_credentials(username, password, expected_username, expected_hash)` | `False` when no admin is configured; always runs both the hash and a constant-time username compare, so timing doesn't reveal the username |
| `ITERATIONS` / `MAX_ITERATIONS` / `ALGORITHM` | 260000 / 2600000 / `pbkdf2_sha256` |

The stored iteration count is honored, so raising `ITERATIONS` keeps old hashes valid.

Consumers: dashboard `dashboard.py`, `captive_portal_server.py`, `e2e_server.py`, `services/settings_accounts.py`, `services/users.py`, `webapi/auth_routes.py`.

Tests: `tests/test_auth.py`.

### rate_limit

| Name | Behavior |
|---|---|
| `RateLimiter(max_attempts, window_seconds)` | per-key sliding window of failures, thread-safe, in memory |
| `.try_acquire(key)` / `.release(key)` | count an attempt if one is left, in one step: how many there now are, 0 when refused / give the newest one back when the password was right. Every password check uses these, so guesses sent at the same moment can't all pass |
| `.is_limited(key)` | `True` once `max_attempts` failures fall inside the window; drops the key when none is left, so checking an unknown key stores nothing |
| `.record_failure(key)` / `.clear(key)` | add a failure even over the limit and return how many there are, first dropping every expired key once more than `PRUNE_ABOVE` (1,024) are held / forget the key after a success |
| `.key_count()` | how many keys are held |

State is per process and lost on restart, an accepted tradeoff on a LAN-only box. Each login surface holds its own instance.

Consumers: dashboard `webapi/sign_in_limits.py`, `captive_portal_server.py`, `kids_page.py`, `managed_api.py`, `block_page_server.py` (Activity rows).

Tests: `tests/test_rate_limit.py`.

### backup

Configuration export and restore (the dashboard's backup feature). The CA certificate files and the encryption of secrets are handled by `dashboard/services/settings_backup.py` and `settings_restore.py`, not here; see [Backup secrets and encryption](../security/backup-encryption.md).

| Name | Behavior |
|---|---|
| `export_config(conn)` | a JSON-ready dict: `format_version`, allowlisted `settings` except `ENCRYPTED_SETTINGS`, every configuration table by `SELECT *`, manual `category_domains` only, directly approved `yt_videos` only, and `integrations`, each integration folder's own section (only when a folder has a `backup.py`) |
| `export_secrets(conn)` | the `ENCRYPTED_SETTINGS` this install has, and each folder's; the caller must encrypt them before they leave the box |
| `restore_config(conn, data, secrets=None)` | validates the file first (`RestoreError` before anything is written), then a full replace with original row ids in one `BEGIN IMMEDIATE` transaction; a problem found during the replace (an unknown column name, a value the schema refuses) raises `RestoreError` and rolls everything back. `secrets` is `export_secrets()`'s shape; without it the install's current `ENCRYPTED_SETTINGS` stay, and so does `ntfy_server` (`SECRET_DESTINATION_SETTINGS`) |
| `RestoreError` | invalid file, unknown version, malformed section, bad time zone or time, unknown column name, rows of one section with different columns, a row that isn't an object of plain values, a setting that isn't text, a hostname prefix or tunnel range its Settings page would refuse, a value the schema refuses |
| `FORMAT_VERSION` / `_READABLE_VERSIONS` | 19 / 1 to 19 (9: holidays; 10: who live streams are on for, where an older backup turns live on for whoever has a channel with `include_live`; 11: alerts on the children's devices; 12: filter lists and local DNS names, the Technitium work; 13 to 18: protection away from home, DNS-pinned connections and managed phones; 19: filter lists' skips by reason and lines left out) |
| `switch_changes(conn, data)` | every integration switch `restore_config(data)` would flip, without writing: `{integration, name, enabled, person}`, `person` `None` for the household switch. Raises `RestoreError` for a file that can't be restored |
| `phone_outcomes(conn, data, secrets=None)` | every phone the OptiGate app manages now, `PhoneOutcome(name, kept)`: False for one the restore cuts off. Writes nothing; raises like `switch_changes()` |
| `carries_switches(data)` | True from format 8 on: the backup says which integrations are on |
| `FolderBackup`, `FOLDER_BACKUPS` | what each integration folder's `backup.py` puts in a backup: its tables, settings and how its secrets are protected ([Integration folders](../architecture/integration-folders.md#backups)) |
| `skipped_integrations(data)` | the integrations a restore leaves out because this install doesn't have them, by name: a folder section with no folder here, or someone switched on for an integration with no registry entry |
| `SETTINGS_ALLOWLIST` | the settings keys a backup carries; everything else is excluded by default |
| `HASHED_SETTINGS` / `ENCRYPTED_SETTINGS` | how a backup protects each credential setting: a one-way hash stays in the config; a secret presented to another service (`yt_api_key`, the alert and tunnel keys, the ntfy and deSEC tokens) never does |
| `has_unprotected_secrets(data)` | True for a backup before version 7 with a credential in plain text |
| `EXCLUDED_SETTINGS` / `EXCLUDED_TABLES` | every other key and table, each with the reason |

Restore details: deleting the six root tables (`users`, `groups`, `devices`, `domains`, `categories`, `schedules`) cascades the child rows; an older backup without a section (Global Allow before version 2, YouTube approvals before 4, the block list before 5, holidays before 9) leaves that section as it is, and for Global Allow, YouTube approvals and holidays saves their per-user/group/device grants first and re-attaches them by username, group name or MAC; versions 1 and 2 have their single schedule window converted. Afterwards it runs `db.escape_legacy_dot_patterns()`, `db.anchor_bare_root_path_rules()`, re-runs the curated allowlist copy and `db.relink_orphaned_bindings()`, upserts only allowlisted settings, and makes each integration's rows match its switch (format 8: the backup's switches, people and stash; older: `integration_switch.adopt_restored_rows()`). Each integration folder section replaces that folder's tables and settings; a folder the backup has no section for is left as it is, and a section for a folder this install lacks is skipped. A backup older than version 19 has no `skipped_by` or `excluded_count` on its `filter_lists` rows; they restore with their defaults until the restore's compile request fills them in.

Invariant: every table in `db.SCHEMA` and every settings key found in the code, and each integration folder's, must be either backed up or listed as excluded.

Consumers: dashboard `dashboard.py`, `services/settings_backup.py`, `services/settings_restore.py`.

Tests: `tests/test_backup.py` (`test_every_table_is_backed_up_or_deliberately_excluded`, `test_every_setting_is_backed_up_or_deliberately_excluded`, `test_restore_rejects_a_column_name_that_is_not_a_real_column`, `test_every_credential_setting_declares_how_a_backup_protects_it`), `tests/test_backup_youtube.py`, `tests/test_backup_folders.py`.

### secret_envelope

The passphrase-encrypted file a full backup keeps its secrets in: AES-256-GCM, with the key derived by Argon2id (scrypt as the fallback). The one module in `common/` that needs a third-party package (`cryptography`); the import is inside the functions, so images without the package can still import the module. Format and reasoning: [Backup secrets and encryption](../security/backup-encryption.md).

| Name | Behavior |
|---|---|
| `seal(plaintext, passphrase, kdf=None)` | bytes: magic, a JSON header line (key-derivation settings and salt), nonce, ciphertext and tag; a fresh salt and nonce every call |
| `open_sealed(blob, passphrase)` | the plaintext, or `WrongPassphrase` (wrong passphrase or a changed file) or `EnvelopeError` (not an envelope, a newer version, or settings outside the allowed bounds) |
| `ARGON2ID`, `SCRYPT` | the settings new envelopes are written with |

Invariants: the magic and header are authenticated as associated data; header settings are bounded before any key derivation runs; the passphrase is NFKC-normalised.

Consumers: dashboard `services/settings_backup.py`, `services/settings_restore.py`.

Tests: `tests/test_secret_envelope.py`.

### stored_secrets

The stored secrets (the YouTube API key, the alert and tunnel keys, the integrations' keys), encrypted in their `settings` rows: `enc:v1:<base64>`, AES-256-GCM, the setting's name as associated data, the key in a file outside the database (`OG_SECRETS_KEY_PATH`, default `/secrets/stored-secrets.key`). Full description: [Stored secrets and first-run passwords](../security/stored-secrets.md).

| Name | Behavior |
|---|---|
| `SECRET_SETTINGS` | `yt_api_key`, `kids_alerts_vapid_key`, `tunnel_box_key`, `ntfy_topic`, `ntfy_token`, `ddns_token`, and each integration folder's `backup.py` `SECRET_SETTINGS` |
| `get_secret(conn, name, default="")` | the real value; `default` when not set or not decryptable (reported, never returned as ciphertext) |
| `set_secret(conn, name, value)` | stores it encrypted; raises `StoredSecretError` and stores nothing when it cannot |
| `set_secret_if_absent(...)` | first-run seeding; keeps the value as given (reported) when it cannot encrypt |
| `protect(name, value)` / `reveal(name, stored)` | the stored form and back; `reveal` passes plain text through |
| `encrypt_stored(conn)` / `decrypt_stored(conn)` | convert values left in plain text; back again for a rollback |
| `ensure_key()` | creates the key file if missing (proxy entrypoint) |
| `status(conn)` and `python3 stored_secrets.py status\|encrypt\|decrypt` | state per secret, never a value |

Invariants: these settings are never read or written with `db.get_setting()` / `set_setting()`; a read never creates a key; a save never falls back to plain text.

Consumers: `yt_api.api_key()`, `backup.export_secrets()` / `restore_config()`, dashboard (`services/settings_accounts.py`, `services/settings_restore.py`, `services/youtube.py`, `dashboard.py`), controller `main.py`, proxy `authz_helper.py` through `yt_api`.

Tests: `tests/test_stored_secrets.py`.

### system_events

The admin-visible operational log behind the Events page: failures, the recovery that ends them, and a few rare `info` events. Not a firehose.

| Name | Behavior |
|---|---|
| `log_event(conn, source, severity, message, detail=None)` | inserts without committing (a caller's open transaction stays open; outside one each statement autocommits); `severity` must be `error`, `recovery` or `info` (`ValueError` otherwise); an identical `error` (same source and message) within 600 s is skipped; prunes the table to the newest 5000 rows |
| `failure_recovery_callbacks(source)` | `(on_error, on_success)` for a `PeriodicTask`: every failure logs an `error`; `recovery` only on a failure-to-success transition, tracked in memory; each call opens and closes its own connection and swallows its own failures |

Invariants: the 5000-row cap exists because failed logins write here, so the table is partly attacker-controlled. `log_event()` never commits, so it is safe inside a caller's transaction (`tests/test_system_events.py::test_log_event_leaves_its_callers_open_transaction_open`).

Consumers: `identity`, `yt_api`, `interception_off`; dashboard `dashboard.py`, `captive_portal_server.py`, `device_performance.py`, `diagnostic_poller_status.py`, `host_tuning_status.py`, `ipv6_watch.py`, `schedule_coverage.py`, services `devices`, `health`, `settings`; controller `main.py`, `arp_stall_detector.py`, `move_verifier.py`, `network_sweep.py`, `sni_router_sync.py`, `yt_sync.py`.

Tests: `tests/test_system_events.py`.

### interception_off

Interception turned off from the dashboard, instead of `docker compose stop` over SSH. One setting, `interception_off`, holds `{"at", "until", "by"}` as JSON (UTC in `db.now_iso()`'s format; `until` null for an off that lasts until turned back on), so it is written and cleared whole. The controller and nftables-manager stand down while it is set: see [interception](../server/interception.md#turned-off-from-the-dashboard).

| Name | Behavior |
|---|---|
| `DURATIONS` | `15m`, `1h`, `until_on` (None: no end) |
| `read(conn, now=None)` | the `InterceptionOff` in effect, or None when on, including a timed off whose end has passed; `ValueError` when the stored value can't be parsed |
| `turn_off(conn, duration, *, by, client_ip, now=None)` | stores it and logs an `info` event naming who, from where and until when; turning off again replaces the end. Doesn't commit |
| `turn_on(conn, *, by, client_ip)` | clears it and logs a `recovery` event; False (nothing logged) when already on. Also clears a value that can't be parsed |
| `end_if_due(conn, now=None)` | clears a timed off past its end and logs a `recovery` event; deletes only the exact value it read, so an off set at the same moment survives and only one caller logs. The controller calls it every cycle |

Invariant: nothing guesses on an unreadable value. The controller's cycle raises, reports `fail_open` and keeps what it last applied; the dashboard shows it as off with nothing known, and turning back on is the way out.

Consumers: controller `desired_state.py`, `worker_link.py` (`ReconcileCycle`); dashboard `services/health.py`.

Tests: `tests/test_interception_off.py`, `tests/test_controller_desired_state.py`, `tests/test_controller_run_cycle.py`, `tests/test_api_health.py`.

### router_change

`RouterChange.named_in(fail_open_reason)`: whether arp-worker refused the router for answering with another MAC than `GATEWAY_MAC` (fault reason `gateway_changed`).

Consumers: `controller/router_watch.py` (the parents' alert); dashboard `services/health.py` (`router_changed`). Tests: `tests/test_router_watch.py`, `tests/test_health_summary.py`.

### sdnotify

Minimal systemd notify client.

| Name | Behavior |
|---|---|
| `notify(message)` | one datagram to `NOTIFY_SOCKET` (`@` means the abstract namespace); `False` when unset |
| `ready()` / `watchdog()` | `READY=1` / `WATCHDOG=1` |

Consumers: controller `main.py`.

Tests: `tests/test_sdnotify.py` (the socket tests need `AF_UNIX`).

### haproxy_admin_client

Client for sni-router's HAProxy runtime socket, one command per connection.

| Name | Behavior |
|---|---|
| `HAProxyAdminClient(socket_path, timeout=5.0)` | |
| `.command(line)` | sends one line, returns the whole reply; a rejected command is reply text, not an exception |
| `.command_ok(line)` | for commands whose success reply is empty; any reply raises `HAProxyAdminError` |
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

## Away from home

Protection away from home and remote admin; the service that runs the tunnel is [tunnel-manager](../server/tunnel-manager.md).

### tunnel

The tunnel's settings and peers: `enabled()`, `configured_range()`, `in_range()`, `endpoint()` / `parse_endpoint()`, `box_address()`, `public_address()`; `HomeNetwork` and `at_home(conn, endpoint)` (a peer is at home while its tunnel connects from the household's own networks or public address); `not_seen_minutes()`, `asleep_minutes()`, `not_seen_devices()` (the banner's Not seen devices, by name); `device_for_address()` and `address_for_device()` (a peer's device, and a device's peer address while the feature is on). It also writes `tunnel_peers` and `admin_peers` (create, new key, delete, acknowledge).

Consumers: identity (`device_identity`, `identity`, `matching`, `proxy_request`: a tunnel address resolves through its peer only), `backup`, `ddns`, the controller's policy, DNS rules and tunnel loops, and the dashboard's away-from-home, admin-phone and managed-device services.

Tests: `tests/test_tunnel.py`, `tests/test_tunnel_status.py`, `tests/test_tunnel_policy.py`.

### tunnel_key

`KeyPair`: a Curve25519 key pair as the tunnel writes it (32 bytes, base64). `BoxKey(conn)`: the box's own, a stored secret (`tunnel_box_key`): `ensure()` makes it once and raises `BoxKeyUnreadable` for one that can't be opened, `unreadable()`, `store()`, `private_key()`, `public_key()`. A backup carries it, so a restored box keeps every phone working. Imports `cryptography` inside its functions.

Consumers: `controller/tunnel_key_file.py` (hands the key to tunnel-manager as a file), dashboard `services/tunnel_config.py`, `admin_phones.py`, `away_from_home.py`, `managed_devices.py`. Tests: `tests/test_tunnel_key.py`.

### ntfy_sender

`NtfySender.from_settings(conn)`: one message to the parents' ntfy topic, one retry policy, no redirects followed. `configured()`, `valid_topic()`, `valid_server()`, `send(message, click=)` (one retry after a short wait); `NtfyError`. The topic and token are stored secrets.

Consumers: `controller/tunnel_status.py`, and the dashboard's away-from-home, admin-phone, remote-admin, app-approval, device and safety alerts. Tests: `tests/test_ntfy_sender.py`.

### ddns

Keeps the endpoint's name on the home connection's address through deSEC: `DdnsSettings` (`name()`, to keep up to date, so only while protection is on; `host_name()`; token: a stored secret), `AddressCheck.public_address()` (no token) and `DesecClient`, which adds `update()` (the token in a header, never the URL; no redirects), `DdnsStatus` (what was last found, in `ddns_status`).

Consumers: `controller/ddns_sync.py`, `controller/home_address.py`, dashboard `services/away_from_home.py`. Tests: `tests/test_ddns.py`, `tests/test_ddns_sync.py`, `tests/test_home_address.py`.

### home_address_status

`HomeAddressStatus` (`home_address_status`): the endpoint's address once it was seen to be the home's own, and the last check; `check_again()` when a parent changes the endpoint. `address_of(endpoint)`: its host when it is an IPv4 address.

Consumers: `controller/home_address.py` (writes it), dashboard `services/away_from_home.py`. Tests: `tests/test_home_address.py`, `tests/test_api_away_from_home.py`.

## Gotchas

- **`find_domain()` returns the first match by `id`, not the most specific.** A broad pattern added earlier wins over a narrower one added later, and the winner's mode decides bump, splice or trusted. Guard: `tests/test_matching.py::test_find_domain_first_match_wins_by_insertion_order`.
- **Path rules are unanchored.** `matching.path_allowed()` uses `re.search`, so a rule without `^` matches anywhere in the path and query (`/v1/` in `CRUNCHYROLL_PATHS` does). A rule of exactly `^/` opens the whole site, which is why `db.anchor_bare_root_path_rules()` rewrites it. Guard: `tests/test_wildcard_patterns.py::test_the_startup_migration_anchors_a_stale_homepage_path_rule`.
- **A domain-regex timeout reads as a match, unless the row is `trusted`.** Until internal #463 it read as "no matching row", so a slow pattern on a splice or bump row left the host on the unconfigured default-allow. A slow `trusted` row still reads as no match: it only loosens. Guards: `tests/test_matching.py::test_find_domain_does_not_hang_on_catastrophic_backtracking`, `tests/test_policy_snapshot.py::test_a_pattern_that_times_out_counts_only_when_it_restricts`.
- **`system_events.log_event()` must never commit.** It runs inside `identity.record_binding()`'s transaction (device moved, new device); until internal #166 its `commit()` ended that transaction early, so the statements after it ran unprotected and could not roll back.
- **`device_identity.resolve_device()` can write.** Self-healing an orphaned binding inserts or updates under `BEGIN IMMEDIATE`, even inside a Squid helper. Guard: `tests/test_device_identity.py::test_resolve_device_only_self_heals_once`.
- **`logging_util` dedupe ignores `reason`.** Two decisions that differ only in reason within five minutes produce one row, the first. Guard for the key: `tests/test_logging_dedupe.py::test_identical_call_within_window_is_suppressed`.
- **`blocklist_parser` returns plain domains; storing them unescaped makes every dot a wildcard.** Escape with `re.escape()` before writing `category_domains` (as `category_fetch` does). Guard: `tests/test_category_fetch.py::test_fetch_and_sync_category_inserts_escaped_domains`.
- **`find_categories_for_hostname()`'s fast path depends on literal patterns.** It compares escaped suffixes by string equality, so a pattern written in another escaping style is only found by the slow path, and only for manual rows that contain a regex character. Guard: `tests/test_matching.py::test_find_categories_for_hostname_finds_a_typed_hyphenated_domain`.
- **`category_overrides` is always empty.** `_migrate_locked()` ports and deletes every row on each start, so `find_categories_for_hostname()`'s `overridden` flag is `False` in practice; exceptions live in `adguard_allowlist`. Guard: `tests/test_db_adguard_allowlist_migration.py::test_migrate_ports_a_pre_existing_category_override_into_adguard_allowlist`.
- **`yt_policy.effective_stage()` reads only the person's switch.** A device without a user is never affected. Guard: `tests/test_yt_policy.py::test_only_the_persons_switch_counts_never_a_legacy_stage`.
- **`yt_api` only spends quota through `call()`.** Bypassing it skips the key-in-header rule, the quota guard and the usage record. Guard: `tests/test_yt_api.py::test_the_key_travels_in_a_header_never_in_the_url`.
- **A new settings key fails CI until `backup.py` classifies it, but only where the scan looks.** The scan matches `get_setting`/`set_setting` calls with a literal key and module constants named `*SETTING*` or `*_KEY*`, in the top-level `.py` files of `common/`, `dashboard/`, `controller/`, `proxy/` and `defaults/`; a key used only under `dashboard/services/` or `dashboard/webapi/` is not seen, so classify it by hand. Guard: `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`.
