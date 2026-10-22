# Dashboard services layer

The business-logic package behind the JSON API in `dashboard/webapi/` (plus the Watch page and the Kids Dashboard). Read it before changing what an admin action does, which rule refuses it, or what it writes.

**Source:** `dashboard/services/` (29 modules), `dashboard/watch_page.py` (Watch callers)
**Related:** [JSON API](api.md) · [Classic routes](routes.md) · [Watch page backend](watch-backend.md) · [Dashboard overview](overview.md) · [Database schema](../database/schema.md) · [Common library](../backend/common-library.md)

## At a glance

- `dashboard/services/` is a plain package inside the dashboard image (`COPY dashboard/services /app/services`); modules import each other as `from services import x` and the shared `common/*.py` modules by bare name (`import db`, `import matching`).
- Every function takes an open `sqlite3` connection first. Services never import Flask, never call `get_db()`, never read `request`: the client IP, the browser's Host, the session cookie, "now" and the household zone arrive as parameters.
- Success returns a `Notice` (actions) or a dict/dataclass (reads); a user-facing failure raises `ServiceError` (`not_found()` for 404). Anything else is a bug and becomes a 500.
- `Notice.text` / `ServiceError.text` are plain English (the retired classic pages' wording, still the fallback); `code` + `params` are what the SPA translates (`spa/src/i18n/locales/en/server.json`).
- Connections are autocommit (`isolation_level=None`): each statement commits on its own. Only `db.transaction(conn)` (`BEGIN IMMEDIATE` ... `COMMIT`/`ROLLBACK`) makes a multi-statement write atomic. The many `conn.commit()` calls are harmless leftovers from the classic routes the logic came from.
- Network work (YouTube, Crunchyroll, AdGuard, category subscriptions, the catalog source, sni-router's apply wait) happens outside any open transaction, so a slow upstream never holds SQLite's write lock.
- The API returns these objects as JSON ([api.md](api.md)). The classic routes that used to call the same functions, and the `dashboard.py` aliases they reached them through, were removed in SPA step 20c (2026-10-15).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change what an admin action does | the service function named in [api.md](api.md) or the module sections below | the `dashboard/webapi/` view; `tests/test_api_<area>.py` |
| Add a refusal or message | raise `ServiceError("<area>.<action>.<outcome>", "English.", params={...}, field=..., status=...)` | English text in `spa/src/i18n/locales/en/server.json` (`tests/test_i18n_server_codes.py`) |
| Add a multi-statement write | wrap it in `with db.transaction(conn):` and map `sqlite3.IntegrityError` to `common.stale_selection` (409) | a test that a stale id saves nothing (pattern: `tests/test_api_schedules.py::test_update_refusals_change_nothing`) |
| Change how a domain pattern is parsed or shown | `services/patterns.py` (`parse_domain_pattern`, `pattern_json`) | every domain form (Domains, Always Allow, Categories); `tests/test_api_domains.py`; `common/matching.py` for the wildcard rules |
| Change who a domain/category/schedule applies to | `replace_domain_access` / `replace_category_access` / `replace_schedule_access` | the area tests; the proxy and controller read the same tables ([../database/schema.md](../database/schema.md)) |
| Change pausing | `services/pausing.py`, then `devices.pause_*`, `groups.pause_group` | `tests/test_api_devices.py`, `tests/test_api_users.py`, `tests/test_api_groups.py` |
| Change Report approval logic | `services/report.approve()` and its `_approve_*` helpers | `tests/test_api_report.py`; outcome mapping in `webapi/report.py` and `dashboard.approve_from_report` |
| Add an access-log reason | `ACCESS_LOG_REASON_LABELS` (and `UNAPPROVABLE_REASONS` if no grant can fix it) in `services/report.py` | `spa/src/i18n/locales/en/report.json`; the reason table in [../database/schema.md](../database/schema.md) |
| Add a Health card or Overview area | `services/health.py` (`health_view`, `_summary_source`, `health_summary`) | `spa/src/api/endpoints/health.ts`; `tests/test_api_health.py`, `tests/test_health_summary.py` |
| Add a setting to the Settings page | `services/settings.py` (`settings_view` + a setter) | `webapi/settings.py`; `tests/test_api_settings.py`; `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS` in `common/backup.py` (`tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`) |
| Rename or move a service function | the service module | its `webapi/` callers and tests (`grep -rn "<name>" dashboard tests`) |
| Add a module the dashboard imports from outside `services/` | `dashboard/Dockerfile` module `COPY` line | `tests/test_dashboard_dockerfile.py` |

## Conventions

### Function shape

| Rule | Why |
|---|---|
| `def action(conn, ...plain values) -> Notice` / `def view(conn, ...) -> dict` | one implementation for two front ends; testable without Flask |
| Request-derived values are parameters: `client_ip` (`devices.pause_all`), `browser_host` (`health.health_view`, `settings.settings_view`), `keep_token` (`settings.update_admin`), `now_utc` / `household_tz` (`users.user_detail`, `overrides.add_override`, `groups.detail`), `ip` (`youtube_watch.youtube_search`, `record_event`) | services stay request-agnostic |
| Paths and process state are parameters too: `settings.CaPaths(cert, key)` | the API builds it from `Deps.ca_paths` (`webapi/context.py`); tests point it at `tmp_path` |
| Reads return dicts built from explicit keys; timestamps through `timefmt.iso_utc()`; booleans as `bool(...)` | the API contract, and no secret column can leak by accident |
| Codes are string literals passed positionally; params are literal dicts | `tests/test_i18n_server_codes.py` reads the AST |
| Lookups on other services happen before the write transaction | a slow or failing upstream never holds the database lock (stated in `services/youtube.py`; `settings.update_admin` commits before `sync_sni_router_stats_login()`) |

Services never see the API's `Deps` object or the Flask app; `webapi/context.py` and `dashboard.py` translate what they own into parameters.

### Results and errors (`services/result.py`)

| Name | Shape | Notes |
|---|---|---|
| `Notice(code, text, params={}, level="success", followup=None)` | frozen dataclass | `level` is `success`, `warning` or `error`. `error` marks an action that ran but went badly (every sync failed, nothing deletable): HTTP 200 with a red toast. `to_json()` -> `{code, text, params, level, followup?}`; `full_text` = `text` + every follow-up's text (the classic flash) |
| `chain(main, followups)` | `Notice` | attaches follow-ups in order (each keeps its own code and level); follow-up texts start with a space so `full_text` reads as one message |
| `ServiceError(code, text, *, params=None, status=400, field=None)` | exception | `status` is the API status (400 rule, 404 gone, 409 conflict, 403/429 on the Watch page, 502/503 upstream); `field` names the request field so the SPA can highlight it |
| `not_found(code, text)` | `ServiceError(status=404)` | the "that X no longer exists" family |
| `NoticeLevel` | `Literal["success", "warning", "error"]` | |

YouTube and Watch messages carry `{placeholder}` braces in `text` instead of formatted English: they never had a classic page, so only the server.json translation is ever shown.

### Connections and transactions

- `db.get_conn()` opens connections with `isolation_level=None`, WAL, `busy_timeout=5000` and `foreign_keys=ON`. One connection per request: `webapi.context.conn()` for the API, `watch_page._conn()` for the Watch page.
- A single `INSERT`/`UPDATE`/`DELETE` is already committed when it returns.
- `db.transaction(conn)` is the only atomic unit. Used for: every grant replacement (`replace_*_access` callers), `domains.add_domain` (the row and its grants, internal #107), `schedules.add_schedule` / `update_schedule` / `copy_schedule` (internal #75), all Always Allow writes, `categories.bulk_add_domains`, `settings.update_network` / `update_household` / `cleanup_stale_devices`, the YouTube approval writes, `youtube_audience` removals.
- `db.transaction()` cannot nest (a second `BEGIN` fails). A function that calls another service function which opens its own transaction (for example `youtube.decide_request` -> `add_channel`) must not wrap the call.
- `replace_domain_access`, `replace_category_access`, `replace_schedule_access`, `replace_schedule_windows` and `devices.batch_assign_devices_to_group` (which does open its own) are building blocks: the first four never commit, so a bulk caller can run many inside one transaction.
- Older code paths still make several autocommitted statements in a row (`devices.add_device` then `relink_orphaned_bindings`, `categories.delete_category` then the name tombstone, `pausing.pause_user`, `devices.pause_all` / `resume_all`, `settings.update_admin`). Each step is valid on its own; new multi-step writes use `db.transaction()`.
- `sqlite3.IntegrityError` inside a transaction means a referenced user, group, device or category vanished (foreign keys) or a UNIQUE clash. Grant-writing services map "UNIQUE" to a 409 duplicate code and anything else to `common.stale_selection` (409, `pausing.STALE_SELECTION_MESSAGE`); single-row inserts with no foreign keys to check (`users.add_user`, `categories.add_category`, `schedules.add_schedule`) re-raise anything that isn't a UNIQUE clash.

### Validation split

| Layer | Checks |
|---|---|
| `dashboard/webapi/payload.py` (API only) | JSON types, required keys, text length caps, list shapes, enumerated choices |
| services | every business rule, in the order and wording the classic routes had: pattern parsing, duplicates, modes, ranges, existence (404), state conflicts (409) |

A rule belongs in the service, never only in the webapi view.

### Side effects beyond the row

| Effect | Where |
|---|---|
| `system_events` rows | `devices.clear_spoof_quarantine` (`mac_spoof` recovery), `settings.ensure_separate_adguard_account` (`adguard_account`); `yt_api` logs `yt_quota` events when Google refuses for quota |
| `access_log` rows | `youtube_watch.youtube_search` (`yt_search`) and `record_event` (`yt_unapproved_play`), through `logging_util.log_access` |
| "run now" handshakes with background loops (a timestamp setting a loop polls) | `settings.run_network_sweep` (`network_sweep_run_now_requested_at`, read by `controller/network_sweep.py`), `youtube._request_sync` (`yt_sync_run_now_requested_at`, read by `controller/yt_sync.py`) |
| Files | `settings.replace_ca_cert_pair` (CA pair, timestamped `.bak` copies, key written 0600) |
| Network | `settings` (AdGuard, sni-router credential files, catalog source), `categories` (subscriptions, 20 s each), `users`/`integrations`/`report` (`cr_api.series_title`), `youtube`/`youtube_watch` (`yt_api`), `youtube_assets` (YouTube's player scripts) |
| Subprocess | `settings` runs `openssl` to inspect, validate and generate the CA |

AdGuard rules are never written here: `controller/adguard_sync.py` is the single writer, so Always Allow, YouTube and Report notices append `adguard_apply.apply_note()` saying whether that loop is running.

## Module index

| Module | Responsibility | API callers | Other callers |
|---|---|---|---|
| `__init__.py` | the package rules (docstring only) | | |
| `result.py` | `Notice`, `ServiceError`, `chain`, `not_found` | every module | the Watch and Kids pages |
| `access.py` | `AccessSelection` (Everyone + user/group/device ids) | `payload.Body.access()` | |
| `pagination.py` | page parsing, `PageInfo` | users, domains, categories, devices, groups | |
| `timefmt.py` | UTC parsing/formatting, household zone | users, overrides, schedules | Report, Shift mode now |
| `patterns.py` | domain pattern parsing, display, page-rule regexes | via domains, allowlist, categories | |
| `filters.py` | the "whose domains" target filter | domains | |
| `csvexport.py` | formula-safe CSV | via the area `export_csv()` functions | |
| `backlinks.py` | "Back to ..." origin tokens | meta (`/lookups/origin`) | |
| `ui_links.py` | old classic page address -> SPA URL | none | `dashboard.classic_page_moved()` (the old-address redirects) |
| `adguard_apply.py` | "when does this reach AdGuard" follow-up | via allowlist, report, youtube | |
| `events.py` | Events page read | events | |
| `pausing.py` | quarantine and per-user pause | users | devices, groups services |
| `users.py` | kid accounts, Crunchyroll shows, user page | users | |
| `overrides.py` | "Shift mode now" | overrides | |
| `integrations.py` | Integration list; Crunchyroll page | integrations | |
| `domains.py` | Domains page | domains | |
| `allowlist.py` | Global Always Allow entries and groups | allowlist | |
| `categories.py` | categories, subscriptions, block targets | categories | |
| `schedules.py` | schedules, windows, coverage | schedules | schedule_reach |
| `schedule_reach.py` | which schedules and categories reach a person, group or device, and through what; a category's schedules (internal #256) | via categories, users, groups, devices | kid_home (`ends`) |
| `devices.py` | device roster, assignment, pause, import/export | devices | settings, groups services |
| `groups.py` | device groups | groups | |
| `health.py` | Health page, sidebar badges, liveness | meta, health | settings service |
| `report.py` | Report filters, rows, approve, dismiss | report | |
| `settings.py` | Settings page, CA, backup, credentials | settings | `dashboard.py` startup |
| `youtube.py` | Integrations > YouTube (admin) | youtube, meta | none |
| `youtube_watch.py` | the Watch page's logic | none | `dashboard/watch_page.py` |
| `youtube_audience.py` | kids' own removals, "nobody watches this" | via youtube | via youtube_watch |
| `youtube_assets.py` | OptiGate's copy of YouTube's IFrame API scripts | none | `dashboard/watch_page.py` |
| `approved_lists.py` | the Kids Dashboard's "what is approved for me" lists, one source per integration (internal #226) | none | `dashboard/kids_page.py` |
| `integration_audience.py` | a child's removals and "nobody is watching" for every integration but YouTube (internal #226) | via integrations | via approved_lists |

## Shared building blocks

### `access.py`

`AccessSelection(is_global, user_ids, group_ids, device_ids)` (frozen sets). `is_scoped` is true when it names at least one target and isn't Everyone. `to_json()` sorts the ids. The same shape means "may use" for domains, Always Allow and YouTube approvals and "is blocked for" for categories, and "applies to" for schedules.

### `pagination.py`

`LIST_PAGE_SIZE_OPTIONS` = `[25, 50, 100, 250]`, `DEFAULT_LIST_PAGE_SIZE` = 50. `parse_pagination(args, default_per_page=, options=)` -> `(page, per_page)` (page at least 1, per_page one of the options). `PageInfo(page, per_page, total)` with `total_pages`, `offset`, `clamp()` (page clamped to the last page) and `to_json()`. Tests: `tests/test_api_categories.py::test_domains_page_size_and_page_are_sanitized`, `tests/test_api_devices.py::test_roster_pagination`, `tests/test_api_users.py::test_assigned_domains_paginate`.

### `timefmt.py`

| Function | Does |
|---|---|
| `parse_utc_ts(ts)` | either stored UTC form (`...T...Z` from `db.now_iso()` or `datetime('now')`'s space form) -> aware datetime, else `None` |
| `iso_utc(ts)` | -> `YYYY-MM-DDTHH:MM:SSZ`; empty -> `None`; unparseable -> passed through unchanged |
| `iso_utc_dt(dt)` | aware datetime -> the same format |
| `household_tz_name(conn)` / `household_tz(conn)` | setting `household_time_zone` (default `UTC`); `household_tz` falls back to UTC for an unknown zone |

Tests: `tests/test_api_events.py::test_an_old_space_separated_timestamp_is_normalised`, `tests/test_api_health.py::test_every_timestamp_in_the_response_is_utc_iso`, `tests/test_api_report.py::test_a_bad_time_zone_falls_back_to_utc`.

### `patterns.py`

| Function | Does |
|---|---|
| `pattern_json(pattern)` | `{pattern, pattern_display, is_regex}`: the stored regex body plus the wildcard form an admin typed (`matching.pattern_to_wildcard`) |
| `pattern_search_sql(column, q)` | the SQL condition and parameters for "`q` appears in this pattern", comparing the pattern as shown (label wildcards back to `*`, backslashes dropped) and as stored, with LIKE wildcards escaped; a letters-and-digits `q` stays one plain LIKE (internal #196). Used by `categories.domains_page`. `pattern_matches_search(pattern, q)` is the same rule in Python, for `domains.list_domains` |
| `parse_domain_pattern(raw, is_regex)` | the stored pattern or `ServiceError(field="pattern")`: `patterns.required`, `.too_long` (200), `.looks_like_url`, `.bad_regex` (compiled wrapped in `matching.domain_suffix_regex_body()`, the way every consumer compiles it, internal #111), `.regex_unsupported` (lookaround, backreferences: AdGuard's RE2 drops such a rule), `.bad_wildcard` (from `matching.wildcard_to_pattern`) |
| `looks_like_a_pasted_url(pattern)` | true for `://`, `/` or whitespace |
| `find_duplicate_pattern(existing, pattern)` | the existing pattern meaning the same domain after `matching.normalize_domain_pattern()`, else `None` |
| `pattern_for_host(host)` | one exact host stored the same way the forms store it |
| `path_to_pattern(path)` | a page rule: query stripped, `^` + escaped path, no end anchor (later chapters still match, internal #6); bare `/` becomes `^/$` |
| `extract_path(raw)` / `extract_domain(raw)` | a pasted path or URL -> path; one pasted line -> lowercased host without `www.` (blank and `#` lines -> `None`) |
| `TRACKING_QUERY_KEYS`, `URL_LIKE_PATTERN_RE` | constants shared with `domains.approve_page` |

Tests: `tests/test_api_domains.py::test_bad_patterns`, `::test_regex_checks`, `::test_normalized_duplicate_is_refused`, `::test_approve_root_is_anchored`, `tests/test_api_categories.py::test_add_one_domain_uses_the_shared_pattern_rules`, `tests/test_wildcard_patterns.py` (the `matching` side).

### `filters.py`

`parse_filter_target("user:5")` -> `{"user_id": "5"}` (also `group:`, `device:`; anything else `{}`). `TargetFilter(kind, row)` with `label` and `to_json()` -> `{kind, id, label, target}`. `resolve_target_filter(conn, args)`: `?target=` wins over the legacy `?user_id=` / `?group_id=` / `?device_id=`; a stale id raises `users.not_found` / `groups.not_found` / `devices.not_found` (404). Reads `users`, `groups`, `devices`. Callers: `webapi/domains.list_domains`; `report` reuses `parse_filter_target` and `TargetFilter`. Tests: `tests/test_api_domains.py::test_stale_filter_is_404_with_the_legacy_text`, `::test_an_unparseable_target_shows_everything`.

### `csvexport.py`

`SafeCsvWriter` prefixes any text cell starting with `=`, `+`, `-`, `@`, tab or CR with `'` (internal #114: device labels are typed by kids on the captive portal). `csv_writer(buf)`, `csv_response_text(header, rows)`. Used by every `export_csv()`. Tests: `tests/test_api_users.py::test_csv_export_guards_formulas`, `tests/test_api_devices.py::test_csv_uses_binding_last_seen_and_is_formula_safe`.

### `backlinks.py`

`BACK_KINDS` maps `user`, `group`, `device`, `schedule`, `category`, `domain`, `allowlist_group`, `allowlist` to (the retired classic endpoint, id argument, noun, name query). `BACK_FROM_RE` accepts only a known kind plus a 1-10 digit id. `valid_back_from(value)`; `resolve_origin(conn, token)` -> `{kind, id, name}` or `None` (domain and allowlist names shown in wildcard form). The URL is always built by the caller (the SPA's kind -> path table), so `from=` can't become an open redirect (internal #133). Tests: `tests/test_api_meta.py::test_origin_is_null_for_an_invalid_unknown_or_deleted_origin`.

### `ui_links.py`

`CLASSIC_PAGE_RULES` lists the old classic page addresses as Flask rules; `dashboard.py` routes each one (GET only) to `classic_page_moved()`. `spa_url_for(path, args)` maps such a path to its `/app/...` page using the fixed `_ROUTES` table, carrying only `KEPT_QUERY_KEYS` (never the old `message`/`error` flash keys), so it can't produce an open redirect; anything else answers `None`. Tests: `tests/test_ui_links.py`, `tests/test_classic_redirects.py`.

### `adguard_apply.py`

`apply_note(conn)` -> `Notice("adguard.apply.soon", " Usually takes effect within about a minute.")` when `health.interception_controller_is_up()`, else `Notice("adguard.apply.not_running", ..., level="warning")`. Only `controller/adguard_sync.py` writes AdGuard's rules, and only while the interception profile runs. Callers: `allowlist` (every write), `report._approve_always_allow`, `youtube.set_enabled` / `update_person`. Test: `tests/test_api_allowlist.py::test_every_change_carries_the_apply_followup`.

### `events.py`

`EVENT_DISPLAY_LIMIT` = 200. `recent_events(conn, limit)` -> newest-first `[{id, ts, source, severity, message}]` from `system_events` (writers live in `common/system_events.py`; `detail` is not returned). Callers pass the limit explicitly so a monkeypatched constant takes effect. Callers: `webapi/events.list_events`. Tests: `tests/test_api_events.py`.

### `pausing.py`

| Name | Does |
|---|---|
| `set_quarantine(conn, where_sql, params, *, paused)` | `UPDATE devices SET quarantined_at = now or NULL WHERE <where_sql>`; returns the row count |
| `set_user_pause(conn, user_ids, *, paused)` | sets or clears `users.paused_at`, so a device the person logs in later is paused too (internal #42) |
| `pause_user` / `resume_user` / `bulk_pause_users` / `bulk_resume_users` | the user pause; pausing skips `ignored` devices |
| `NOT_GROUP_IGNORED_SQL` | `(group_id IS NULL OR group_id NOT IN (SELECT id FROM groups WHERE ignored = 1))`, ANDed into multi-device pauses |
| `STALE_SELECTION_MESSAGE` | the `common.stale_selection` wording |

Writes `devices.quarantined_at`, `users.paused_at`. Callers: `webapi/users`; `devices`, `groups`. Tests: `tests/test_api_users.py::test_bulk_pause_and_resume_skip_ignored_devices`, `::test_pause_and_resume_one_user`.

## Area modules

### `users.py`

Kid accounts (captive-portal logins), their approved Crunchyroll shows, and the per-user page.

| Function | Does |
|---|---|
| `require_user(conn, user_id)` | 404 `users.not_found` for the API's per-user actions |
| `list_users(conn)`, `cert_banner_dismissed(conn)`, `dismiss_cert_banner(conn)` | the list with `domain_count` (`DOMAIN_COUNT_SQL`: explicit grants + global non-protected domains) and `show_count`; the CA-certificate banner flag (setting `cert_banner_dismissed`) |
| `add_user(conn, username, display_name, password)` | username `[A-Za-z0-9_.-]+`, unique case-insensitively (the portal login matches case-insensitively); PBKDF2 hash via `auth.hash_password`; display name defaults to the username |
| `delete_user`, `bulk_delete_users`, `reset_password`, `export_csv` | plain writes; devices survive a delete, unassigned (`ON DELETE SET NULL`) |
| `parse_series_url(url)`, `resolve_series(conn, existing_series_id=, url=, name=)` | a picked existing show wins; else a `https://www.crunchyroll.com/series/<ID>/<slug>` URL; the title is `name`, else `cr_api.series_title()`, else the slug (never raises on an unreachable API) |
| `approve_show`, `remove_show` | upsert or delete one `user_shows` row |
| `global_domains(conn)` | the "Global sites" card (also the group page) |
| `user_detail(conn, user_id, now_utc=, household_tz=)` | the API's user page: active schedules, every schedule reaching the kid and every category blocked for them (`schedule_reach.blocking`), coverage gaps, the live override, override-eligible schedules, pause counts, devices, global domains, shows, other approved shows |
| `assigned_domains_page(conn, user_id, page, per_page)` | paginated explicit grants |

Tables: writes `users`, `user_shows`; reads `devices`, `domains`, `user_domains`, `schedules`, `schedule_users`, `schedule_overrides` (and the schedule tables through `schedule_eval` / `schedule_coverage`). Callers: `webapi/users`. Tests: `tests/test_api_users.py`.

### `overrides.py`

"Shift mode now": a time-boxed override forcing one schedule active for one user, group or device.

| Function | Does |
|---|---|
| `add_override(conn, *, schedule_id, target, duration_minutes, until_time, until_start, household_tz, now_utc)` | end time from `until_start` ("until it starts on its own", needs a start within 24 h) over `until_time` (next wall-clock `HH:MM` in the household zone) over minutes (1 to 1440); the schedule must already target that exact subject (`not_assigned`); replaces the subject's existing override; stores `expires_at` in UTC |
| `cancel_override(conn, override_id)` | deletes it |
| `next_wall_clock`, `wall_clock_label`, `parse_override_target`, `schedule_targets_selection`, `clear_overrides_for_target` | helpers (`tests/test_service_helpers.py`) |

Tables: writes `schedule_overrides`; reads `schedules`, `schedule_users`, `schedule_groups`, `schedule_devices`, `schedule_windows`. Callers: `webapi/overrides`. Tests: `tests/test_api_overrides.py`.

### `integrations.py`

The Crunchyroll page: every user's show approvals in one place.

| Function | Does |
|---|---|
| `overview(conn)` | every `integration_registry` entry with `enabled`, `people_on` (a count) and `admin_path` |
| `set_enabled(conn, key, enabled)` | the household switch of an integration `integration_switch` manages (Crunchyroll), in one transaction, with an Events row (`source = 'integrations'`) when it changed; `integrations.not_found` otherwise |
| `set_person(conn, key, user_id, enabled)` | one person's switch, with an Events row; `integrations.disabled` (409) while the household switch is off |
| `crunchyroll_view(conn)` | `series` (with their users), `unwatched` (shows nobody switched on still has on their list, `IntegrationAudience.unwatched()`), `known_series`, `users`, `required_domains` (`protected = 1` domains except `yt_policy.EMBED_DOMAIN_PATTERN`) |
| `_devices_by_user(conn)` | every filtered device's label under its person's id (`None` for a shared device), split into `decrypted` (SSL-Bump eligible) and `blocked`; bypass devices left out |
| `approve_for_users(conn, user_ids, existing_series_id=, url=, name=)` | an empty user list is refused before the show is looked at; unknown user ids are dropped; upserts `user_shows` |
| `remove_from_all(conn, series_id)`, `remove_from_one(conn, series_id, user_id)` | deletes; `remove_from_all` refuses when nobody had it |
| `keep_unwatched_show(conn, series_id)` | `IntegrationAudience.keep()`: hides a show on the "Nobody is watching these" card for 30 days |

Tables: writes `user_shows`; reads `users`, `domains`. Callers: `webapi/integrations`. Tests: `tests/test_api_integrations.py`.

### `domains.py`

Curated per-site rules (`domains`) and who gets them. `MODES` = `splice`, `bump`, `trusted`.

| Function | Does |
|---|---|
| `list_domains(conn, target, q, page, per_page)` | every non-protected domain (Everyone first), filtered in Python with the proxy's own `matching.user_has_domain` / `group_has_domain` / `device_has_domain`, searched in pattern (`patterns.pattern_matches_search`) and note, then sliced |
| `add_domain(conn, *, pattern, is_regex, mode, note, access)` | parses the pattern, refuses a normalized duplicate, inserts the row (`kind='generic'`) and its grants in one transaction (internal #107) |
| `delete_domain`, `bulk_delete` | built-in (`kind='crunchyroll'`) and `protected` rows are refused or skipped and counted |
| `replace_domain_access(conn, domain_id, access)` | the whole grant replaced (`is_global` + `user_domains`, `group_domains`, `device_domains`); no commit |
| `update_access`, `bulk_update_access` | one transaction each |
| `approve_page(conn, user_id, url)` | one person + one page: finds or creates the domain in bump mode, adds a page rule (query kept minus `utm_*` and `TRACKING_QUERY_KEYS`, internal #73), grants the user; refuses a non-bump domain |
| `domain_detail`, `update_domain` (mode, note), `add_path` (bump only, internal #107), `delete_path` | the domain page |
| `export_csv` | non-protected domains |

Tables: writes `domains`, `user_domains`, `group_domains`, `device_domains`, `domain_paths`; reads `users`. Callers: `webapi/domains`. Tests: `tests/test_api_domains.py`.

### `allowlist.py`

Global Always Allow (`adguard_allowlist`) entries and their groups (`allowlist_groups`); the group logic itself is `common/allowlist_groups.py`. Every write is one transaction and its notice carries `apply_note()`.

| Function | Does |
|---|---|
| `overview(conn)` | groups (with `scope` as names and members), ungrouped entries, `group_names` |
| `scope_json` | who an entry or group applies to, as names |
| `add_entry(conn, *, pattern, is_regex, note, group_name, access)` | refuses a duplicate entry and a domain that has its own Domains row (that row controls both tiers, internal #45); an existing group name (case-insensitive) decides the scope, a new name creates the group with `access` |
| `entry_detail`, `update_entry` (pattern and note, re-checked), `delete_entry` | an emptied group is deleted with its last member |
| `update_entry_access` | refused for a grouped entry (the group owns the scope, internal #27) |
| `put_in_group`, `take_out_of_group` | joining adopts the group's scope; leaving keeps the same people as the entry's own |
| `group_detail`, `rename_group` (unique, 80 chars), `update_group_access` (copied onto every member), `delete_group` (with its entries) | the group page |

Tables: writes `adguard_allowlist`, `allowlist_groups` and, through `allowlist_groups`, `user_/group_/device_adguard_allowlist` and `user_/group_/device_allowlist_groups`; reads `domains`, `users`, `groups`, `devices`. Callers: `webapi/allowlist`. Tests: `tests/test_api_allowlist.py`, `tests/test_allowlist_groups.py`.

### `categories.py`

Block lists: a category blocks its domains for whoever it is assigned to.

| Function | Does |
|---|---|
| `list_view(conn)`, `catalog_combo(conn, show_region_specific)` | the list, `max_scoped` (`matching.MAX_SCOPED_CATEGORY_DOMAINS`) and the "Add from catalog" picker (region-specific entries only when the setting is on) |
| `lookup(conn, hostname)` | every category listing the host or a parent, flagging overridden matches |
| `validate_subscription_url(raw)` | adds `https://`; refuses a malformed host, `localhost`/`*.localhost` and loopback, private, link-local, reserved or multicast IP literals (SSRF guard; DNS rebinding is checked at fetch time, not here) |
| `add_category(conn, name, subscription_url)` | inserts, then runs the first sync inline (`category_fetch.fetch_and_sync_category`, 20 s timeout); a failed or empty sync still adds the category, with a level-error notice |
| `delete_category`, `bulk_delete` | also tombstone the name (`db.add_deleted_category_name`) so `defaults/seed_defaults.py` doesn't re-create a starter category |
| `replace_category_access`, `update_access`, `bulk_access` | whole replace of `is_global` + `category_users/groups/devices`; a category over `MAX_SCOPED_CATEGORY_DOMAINS` may only be blocked for Everyone (refused, or skipped and named in a bulk) |
| `bulk_sync`, `sync_all`, `sync_now` | fetch subscriptions; empty results, failures and manual-only categories are named in chained follow-ups |
| `add_to_schedule`, `remove_from_schedule` (internal #256) | one `schedule_categories` row in its own transaction, never a re-save of the schedule (so a schedule being edited elsewhere keeps its windows, targets and other categories); a deleted schedule is `common.stale_selection`; a category over `MAX_SCOPED_CATEGORY_DOMAINS` only joins a schedule for Everyone (`categories.schedules.too_large`, it would not be enforced otherwise); a full lockout is allowed with a warning; each change is a `system_events` row (source `schedules`, naming the admin) and ends with `adguard_apply.apply_note` |
| `detail` (also `schedules`, from `schedule_reach.schedules_with_category`, and `other_schedules`), `access_of`, `domains_page` (SQL `LIMIT`/`OFFSET`, `ORDER BY pattern`, `q` through `patterns.pattern_search_sql`), `add_domain`, `bulk_add_domains` (one transaction, `www.` stripped, stored escaped), `delete_domain` (only `manual` rows), `update_subscription` (drops the old source's synced rows and `last_synced_at`, in one transaction) | the category page |
| `export_csv` | |

Tables: writes `categories`, `category_domains`, `category_users`, `category_groups`, `category_devices`, `schedule_categories`, `system_events`, setting `deleted_category_names`; reads `category_catalog`, `settings`. Callers: `webapi/categories`. Tests: `tests/test_api_categories.py`.

### `schedules.py`

Time windows, what they block (categories or a full lockout) and who they apply to.

| Function | Does |
|---|---|
| `windows_json`, `schedule_summary_json`, `coverage_json` | data for the SPA (window labels and gap spans are formatted client-side; gaps as UTC ISO) |
| `format_days`, `window_label`, `valid_time` | English labels for the CSV |
| `WindowInput`, `validate_windows(rows)` | each window needs a day and valid `HH:MM` times; duplicates dropped; 1 to `MAX_SCHEDULE_WINDOWS` (20) |
| `replace_schedule_windows`, `replace_schedule_access` | no commit; access never touches `schedule_categories` |
| `saved_category_ids`, `too_large_categories(conn, category_ids)` | the names of those over `MAX_SCOPED_CATEGORY_DOMAINS`: on a schedule that isn't for Everyone they would never be blocked (`sync_category_subscriptions()` follows only global schedules) |
| `list_view(conn, household_time_zone)` | items, coverage gaps, `active_overrides` |
| `add_schedule`, `update_schedule`, `copy_schedule`, `delete_schedule`, `bulk_delete`, `bulk_access`, `detail`, `schedule_or_404`, `export_csv` | `update_schedule` is one transaction: `name=None` keeps the name, `category_ids=None` keeps the categories (a lockout hides them); it refuses (`schedules.categories.too_large`) when the schedule would be left not for Everyone with a too-large category, sent or kept, lockout or not; `bulk_access` skips and names such schedules when the new targets aren't Everyone (`.skipped_too_large`), as `categories.bulk_access` does; `detail` flags each category `over_threshold`; `copy_schedule` names it "Copy of X" (`unique_schedule_name`) and copies windows, categories and targets but no override |

Tables: writes `schedules`, `schedule_windows`, `schedule_categories`, `schedule_users`, `schedule_groups`, `schedule_devices`; reads `categories`, `devices`, `schedule_overrides`, `users`, `groups`. Uses `schedule_eval` (common) and `schedule_coverage` (dashboard). Callers: `webapi/schedules`. Tests: `tests/test_api_schedules.py`, `tests/test_schedule_fallback.py`.

### `schedule_reach.py`

Which schedules and categories reach a person, group or device, and through what (internal #256): one answer for the
category page's Schedules card and the Schedules card the person, group and device pages share. Built on the calls
enforcement makes (`controller/adguard_sync.py` `build_category_deny_rules()`: `matching.category_applies_to_device`,
or a non-lockout schedule that `matching.schedule_applies_to_device` and `schedule_eval.schedule_is_active_for_device`),
so a page cannot disagree with what is blocked.

| Function | Does |
|---|---|
| `Target.person`, `.group`, `.device`, `.household` | whom a page is about and the devices the answer applies to; `via(conn, links, row)` names the routes (`everyone`, `assigned`, `device` with `device_name`, `person` with `person_name`, `group` with `group_name`); `units(conn, schedule)` is what a schedule's state is evaluated for (each reached device, else the person or group itself, or for the household the people and groups the schedule names) |
| `ends(conn, schedule, units, now, horizon=UNTIL_HORIZON)` | the first moment within 7 days the schedule stops being in effect for every unit (a window closes, a regular schedule takes over from a fallback, a shift ends), or None. The Kids Dashboard's "until" uses it too (`kid_home._schedule_ends`) |
| `targets_json`, `schedule_row(conn, schedule, target, now)` | a schedule as every page draws it: summary, `targets`, `on_now` (override-aware), `until`, `shifted`, `category_ids` |
| `schedules_reaching(conn, target, now)` | every schedule with a non-empty `via` |
| `schedules_with_category(conn, category_id, now)` | the category page's list; "on now" means for anyone in the household |
| `blocking(conn, target, now)` | `{schedules, rows}`: a full-lockout schedule first (no category under it), then each category at all times or during a schedule, by name; `note` `empty` (no domains) or `too_large` (over `MAX_SCOPED_CATEGORY_DOMAINS` and not for Everyone: AdGuard can't scope it, so it is not enforced) |

Tables: reads only (`schedules`, `schedule_*`, `categories`, `category_*`, `category_domains`, `devices`, `users`,
`groups`, `schedule_overrides`). Callers: `categories`, `users`, `groups`, `devices`, `kid_home`. Tests:
`tests/test_schedule_reach.py` (including a check against `build_category_deny_rules()`).

### `devices.py`

Who gets filtered at all. Several rules exist because of real lock-outs.

| Function | Does |
|---|---|
| `normalize_mac`, `MAC_ADDRESS_RE` | colon or hyphen hex pairs -> lowercase colon form |
| `device_assignment_value`, `parse_device_assignment`, `assignment_options` | the composite assignment encoding `""`, `"ignored"`, `"user:<id>"`, `"group:<id>"` (a malformed value falls back to unassigned) |
| `list_view(conn, q, page, per_page)` | roster (pending first) + the unpaginated "awaiting login" card (`pending`, with `login_attempts` from `failed_login_attempts`), spoof quarantine, groups, the household pause flag, assignment options; devices whose only bindings are outside `local_network` are hidden (`out_of_lan_device_ids`) |
| `add_device`, `import_csv` | an admin-typed or imported MAC is trusted: `is_authenticated` keeps its schema default of 1; both relink a deleted device's orphaned bindings (internal #40); import skips known MACs and names bad cells (`preview_list`, 10 max) |
| `update_device` | label, assignment, `bump_enabled`, `bypass_login`; choosing a kid or group sets `is_authenticated = 1`, nothing clears it |
| `bypass_login` | sets `bypass_login = 1` only (skip the login, still filtered) |
| `dismiss_pending` | display-only; the device returns on newer activity |
| `pause_device`, `resume_device`, `bulk_pause`, `bulk_resume` | an ignored device or one in an Ignore-mode group is never paused (BYPASS outranks QUARANTINE, internal #77) |
| `pause_all(conn, client_ip)`, `resume_all(conn)` | the household pause (settings `household_paused_at`, `household_pause_exempt_device_id`): devices joining later are paused too (internal #42); the caller's own device stays online (internal #76); resume clears both settings, every `users.paused_at` and every quarantine |
| `clear_spoof_quarantine(conn, ipv4)` | deletes a `spoof_quarantine` row and logs a `mac_spoof` recovery event |
| `batch_assign_devices_to_group`, `bulk_assign_group`, `bulk_set_ignored`, `bulk_delete`, `delete_device`, `detail`, `device_or_404`, `export_csv` | group assignment clears the user and Ignore and authenticates; Ignore clears user and group |
| `stale_devices(conn, days)` | devices last seen (bindings) more than `days` ago; shared by the Settings review table and cleanup |

Tables: writes `devices`, `device_bindings` (relink), `spoof_quarantine`, `users.paused_at`, `settings` (household pause keys), `system_events`; reads `device_bindings`, `groups`, `users`, `system_events` (`captive_portal_login` attempts). Callers: `webapi/devices`. Tests: `tests/test_api_devices.py`.

### `groups.py`

Device groups and their actions.

| Function | Does |
|---|---|
| `add_group` (100 chars, unique), `delete_group` (members become unassigned), `group_or_404` | |
| `detail(conn, group_id, now_utc)` | active schedules, every schedule reaching the group and every category blocked for it (`schedule_reach.blocking`), live override, override-eligible schedules, pause counts, members, `addable_devices`, global domains |
| `assigned_domains_page` | paginated `group_domains` |
| `add_devices` | `devices.batch_assign_devices_to_group` |
| `remove_device` | only that membership; the device then follows its own settings |
| `set_bypass_login`, `set_ignored` | group flags, additive with each device's own |
| `pause_group`, `resume_group` | an Ignore-mode group is refused with a level-error notice; ignored members are skipped |

Tables: writes `groups`, `devices`; reads `schedules`, `schedule_groups`, `schedule_overrides`, `group_domains`, `domains`. Callers: `webapi/groups`. Tests: `tests/test_api_groups.py`.

### `health.py`

Interception liveness, the Health page as data, the Overview summary and the sidebar badges.

| Name | Does |
|---|---|
| `HEALTH_STALE_AFTER_SECONDS` (30), `SNI_ROUTER_STALE_AFTER_SECONDS` (90), `HEALTH_MODE_BADGE_CLASS` | staleness thresholds (6x and 3x the reporters' intervals, internal #88) |
| `is_stale`, `subsystem_stale`, `subsystem_unhealthy`, `subsystem_is_up` | a process that stops reporting is stale whatever its last mode (`last_reported_at`, internal #119) |
| `get_runtime_row`, `interception_down`, `interception_controller_is_up` | the `interception_runtime` singleton; no row means the interception profile isn't running (no alarm) |
| `pending_approval_count` | Report badge: `access_log` rows with `approval_requested_at` |
| `dns_pinning_view`, `set_dns_pinning_mode` (`off` or `report`) | DNS-pinned connections (internal #134); setting `dns_pinning_mode`, status setting `dns_pinning_status`, table `dns_unpinned` (50 rows, 180 s staleness) |
| `recent_arp_stall_incidents`, `arp_stall_duration_display` | `arp_stall_incidents` (20 newest) |
| `get_nic_baseline`, `reset_nic_baseline`, `nic_loss`, `format_loss_rate` | NIC counters (`common/nic_health.py`); baseline stored as one JSON setting `nic_health_baseline`; loss judged as a share of packets (`NIC_LOSS_WARN_RATIO` 0.1%, `NIC_LOSS_BAD_RATIO` 1%, only past `NIC_LOSS_MIN_PACKETS` 100,000) |
| `device_view` | the status file from `device_performance` |
| `sni_router_stats_url(browser_host)`, `sni_router_login_problem()`, `sni_router_live_stats(conn)` | sni-router's stats page (port 8404), whether its saved login is in force, and the backend counters the controller copies into settings |
| `health_view(conn, *, browser_host)` | every card as explicit keys, plus `summary` |
| `health_summary(view)`, `health_counts(conn)` | one plain status per part (`filtering`, `dns_pinning`, `arp_stalls`, `nic`, `poller`, `device`, `ipv6`, `tuning`) with tone `ok`/`warn`/`bad`/`off`; counts for `/meta` (built from `_summary_source()`, which skips sni-router's live stats) |

Tables: writes settings `dns_pinning_mode`, `nic_health_baseline`; reads `interception_runtime`, `access_log`, `arp_stall_incidents`, `dns_unpinned`, `device_bindings`, `devices`, `settings`. Non-database inputs (status files and sni-router's files) are described in [side-services.md](side-services.md) and [../server/host-services.md](../server/host-services.md). Callers: `webapi/meta`, `webapi/health`. Tests: `tests/test_api_health.py`, `tests/test_health_summary.py`.

### `report.py`

The Report: filters, the activity query, and approving or dismissing a blocked row.

| Name | Does |
|---|---|
| `ReportFilters.from_args(conn, args)` | `target` (wins over legacy `user=<username>`; a vanished target shows everything), `status`, `days` (`REPORT_DAY_OPTIONS` 1/7/14/30, default 7), `show_routine`, `show_native_blocks`; `where()` is the one WHERE clause every query uses |
| `report_view(conn, f)` | `filters`, `resolver_error` (setting `cr_resolver_last_error`), `totals`, `hidden` (`hidden_counts()`: rows the two switches keep out of this view, under the other filters; a switch that is on counts 0), `daily` (local calendar days, one indexed count per day, internal #78), `top_domains` (8), `rows` (200), `pending` (every outstanding request) |
| `row_json`, `ACCESS_LOG_REASON_LABELS` (the canonical reason list, checked against `report.json`), `UNAPPROVABLE_REASONS`, `DNS_REASONS` | row shape; `approvable` = blocked and not in `UNAPPROVABLE_REASONS` |
| `REASON_OUTCOMES`, `RowOutcomes(conn).of(row)` | The Result message (internal #144). Every reason maps to one outcome (`blocked_category`, `blocked_adguard`, `blocked_not_assigned`, `blocked_crunchyroll`, `blocked_youtube`, `blocked_outside_home`, `blocked_address`, `blocked_old`, `allowed_rule`, `allowed_default`, `allowed_crunchyroll`, `allowed_youtube`, `youtube_search`); a reason with none gives `outcome` null. `outcome_name` is the row's `block_source` for a category or AdGuard block. A `dns_hard_deny`/`dns_tier_denied` row stores no cause: it is `blocked_category` when a category lists the site today (`matching.find_categories_for_hostname`, overrides left out, looked up once per site), and `blocked_not_assigned` when the site has its own bump/splice row or no category lists it. To add a reason: add it to `ACCESS_LOG_REASON_LABELS`, `REASON_OUTCOMES` and `report.json` `reasons`; a new outcome also needs `report.json` `outcomes` (`tests/test_i18n_server_codes.py` checks all three) |
| `traffic_figures.TrafficFigures(conn, f, tz).to_json()` (`services/traffic_figures.py`, internal #145) | The `traffic` part of `report_view`. `unwanted {count, regular, pct}`: lookups AdGuard's own lists blocked, as a share of every lookup the household's rules did not block (`allowed` + `unwanted`; `own_rule` and `system` are in neither side). `own_rules {count}`: `own_rule` lookups plus the proxy's blocks in `PROXY_RULE_REASONS` from `access_log` (one row per 5 minutes for a repeat; rows a child only asked about are left out). `daily` (local days), `by_rule` (top 8: `category` with its name, `site`, `crunchyroll`, `youtube`), `top_unwanted` (top 8 hosts, from `access_log`), `hours` (24 local hours, allowed and blocked lookups). Follows `f.target` and `f.days` only: a person is the devices that are theirs today (`_devices()`), and `status` and the two switches change nothing. Nothing before `counted_from` (the first counted hour) is included, so the proxy's blocks are never shown alone. To count another proxy reason as a household rule, add it to `PROXY_RULE_REASONS` |
| `ReportFilters.who()` | The `access_log` condition for the chosen person, group or device, shared by `where()` and the traffic figures |
| `resolve_series_names(conn, rows)` | Crunchyroll titles: the row, then `user_shows`, then at most `SERIES_TITLE_LOOKUP_CAP` (12) `cr_api.series_title()` calls; results written back to `access_log`. YouTube rows (`yt_*` reasons) are skipped, and an id with no title waits 10 minutes in `missed_titles` before it is asked for again (internal #166) |
| `approve(conn, log_id, scope, widen_to="")` | returns `Approved(notice)`, `ReviewPath(domain_id, prefill_path)`, `ConfirmWiden(host, parent, categories, label, label_kind)` or `InAllowlistGroup(group_id, notice)` |
| `covering_category_parents(conn, host)` | parent domains a small category blocks literally (an exact-host allow can't lift those, internal #44) |
| `dismiss_request(conn, log_id)` | clears the request flag, grants nothing |

`approve()` in order:

1. Unknown row -> 404 `report.approve.not_found`; scope not in `APPROVE_SCOPES` (`user`, `device`, `group`, `global`) -> `bad_scope`.
2. Reason in `UNAPPROVABLE_REASONS` -> `unapprovable`, before the pending flag is touched (internal #115).
3. Missing subject -> `no_user` / `no_device` / `no_group`.
4. The pending flag is cleared and committed on its own (later refusals leave it cleared).
5. A row with `series_id` -> a show approval for the kid, or every user for `global`; `device`/`group` -> `show_needs_person`.
6. `path_not_allowed` -> `ReviewPath` with the path minus its query (never auto-saved, internal #70); a vanished domain -> 404 `domain_gone`.
7. A DNS-tier reason (`DNS_REASONS`: `dns_category_deny`, `dns_native_filter_deny`, `dns_hard_deny`, `dns_tier_denied`) on a bump-mode domain -> `bump_site` (internal #41).
8. A DNS-tier reason with no Domains row -> an Always Allow entry scoped to the subject (`ConfirmWiden` when a parent category rule would keep blocking it, `InAllowlistGroup` when the pattern belongs to a group; both keep the request pending).
9. Anything else -> a domain grant (an unknown domain is created in splice mode).

`approve()` doesn't check `allowed` itself: the `approvable` flag on each row (blocked, reason not unapprovable) is what keeps an allowed row out of it. YouTube rows store the video id in `series_id`, so an allowed `yt_unapproved_play` row posted anyway would reach the show branch in step 5.

Tables: writes `access_log` (`approval_requested_at`, `series_name`), `user_shows`, `domains`, `user_domains`, `group_domains`, `device_domains`, `adguard_allowlist`, `user_/group_/device_adguard_allowlist`; reads `devices`, `users`, `allowlist_groups`, `categories`, `category_domains`, `settings`. Callers: `webapi/report`. Tests: `tests/test_api_report.py`, `tests/test_i18n_server_codes.py::test_every_report_reason_has_an_english_label`. Reason values: [../database/schema.md](../database/schema.md).

### `settings.py`

The Settings page, the SSL-Bump CA, backup/restore and the credentials OptiGate hands to AdGuard and sni-router. Nothing here returns a password hash, the AdGuard password, the YouTube API key, the session secret or the CA key in plain form; a full backup carries them only encrypted (internal #176).

| Function | Does |
|---|---|
| `CaPaths`, `ca_cert_info(path)`, `ca_pair_problem(cert, key)`, `validate_ca_cert_pair`, `public_key_der`, `write_private`, `replace_ca_cert_pair`, `upload_ca`, `regenerate_ca` | `openssl` checks (X.509, `CA:TRUE`, keyCertSign, unencrypted key, matching public keys); the previous pair is kept as timestamped `.bak` files and keys are written 0600 (internal #108); Squid reads the CA only at start, so both notices are warnings (`CA_CERT_RESTART_NOTICE`) |
| `backup_zip(conn, paths, kind=, passphrase=)`, `preview_restore(conn, raw, passphrase)`, `restore_backup(conn, raw, paths, passphrase, preview_token=)` | `common/backup.py`'s JSON export as `config.json` (no usable secret); a `full` backup adds `secrets.enc`, the AdGuard account, YouTube key and CA pair sealed by `common/secret_envelope.py` under the passphrase. A restore opens the envelope first (a wrong passphrase restores nothing) and is a full replace; the CA half is validated separately, a changed admin login revokes every session, changed AdGuard credentials are pushed (internal #72). `preview_restore()` reads the file the same way and returns the integration switches the restore would flip with a token (a hash of the file and that list), writing nothing; `restore_backup()` given a `preview_token` restores nothing unless it still matches (internal #172), and records each household switch it flips on the Events page. [Backup secrets and encryption](../security/backup-encryption.md) |
| `admin_password_matches(conn, password)`, `record_backup_download(conn, kind=, client_ip=)`, `record_backup_refusal(conn, client_ip=)` | the admin-password confirmation a backup download needs, and its Events rows (source `backup`) |
| `encrypt_stored_secrets(conn)`, `rehand_adguard_login_if_rejected(conn)`, `leftover_first_run_passwords(conn, environ)` | run once at dashboard start (internal #176): encrypt an AdGuard password or YouTube key still in plain text (not while a controller is running, which may be an older image); hand AdGuard the stored login again when AdGuard answers 401; name the first-run password variables still set in the environment. [Stored secrets and first-run passwords](../security/stored-secrets.md) |
| `update_admin(conn, username, password, *, keep_token)` | username without `:` or control characters (internal #118); a blank password keeps the hash; a new password revokes every other session and is pushed to sni-router's stats page after the commit (`sync_sni_router_stats_login`, up to about 6 s, internal #132) |
| `sync_adguard_api_credentials`, `ensure_separate_adguard_account` | OptiGate's AdGuard login is its own generated `optigate-api` account (`ADGUARD_API_USERNAME`), never the admin password (internal #81); also run at every dashboard start |
| `update_filtering` | `adguard_url`, `safesearch_enabled`, `block_page_mode` (`redirect` or `terminate`; anything else refused, never defaulted to the certificate-needing mode) |
| `refresh_adguard`, `sync_optigate_rewrite_now`, `optigate_rewrite_status`, `rewrite_status`, `adguard_ui_url` | AdGuard filter refresh and the `<prefix>.home` DNS rewrite (needs `DASHBOARD_URL` set to a plain IP); `dashboard.main()` also pushes the rewrite once at start when `DASHBOARD_URL` is set |
| `refresh_catalog`, `set_region_specific` | `category_catalog_sync.sync_category_catalog`; setting `show_region_specific_categories` |
| `parse_local_network`, `update_network`, `run_network_sweep` | canonical space-separated IPv4 CIDRs (one bad token saves nothing, internal #65/#89); the five network settings in one transaction; the sweep "run now" timestamp |
| `update_household` | `household_time_zone` and `optigate_hostname_prefix` (a DNS label, `OPTIGATE_PREFIX_RE`), then pushes the rewrite and reports the real outcome |
| `set_device_stale_days`, `cleanup_stale_devices` | the outdated-device threshold and its cleanup (exactly `devices.stale_devices()`) |
| `settings_view(conn, *, browser_host, ca_paths)` | everything the page shows except the live rewrite status |

Settings keys written: `admin_username`, `admin_password_hash`, `adguard_username`, `adguard_password`, `adguard_url`, `safesearch_enabled`, `block_page_mode`, `show_region_specific_categories`, `local_network`, `network_sweep_enabled`, `network_sweep_interval_minutes`, `arp_stall_detector_enabled`, `snat_enabled`, `network_sweep_run_now_requested_at`, `household_time_zone`, `optigate_hostname_prefix`, `device_stale_days`. Also writes `admin_sessions` (revocation), `devices` (cleanup) and, on restore, every table `common/backup.py` covers. Callers: `webapi/settings`; `dashboard.py` at startup (`encrypt_stored_secrets`, `ensure_separate_adguard_account`, `sync_optigate_rewrite_now`). Tests: `tests/test_api_settings.py`, `tests/test_coexistence.py`.

### `youtube.py`

Integrations > YouTube (internal #139): the household switch, the API key, quota settings, who is switched on, approvals, the block list, kids' requests, "Sync now" and usage. API only. The end-to-end story is [../features/youtube.md](../features/youtube.md).

| Function | Does |
|---|---|
| `view(conn)` | `enabled`, `api_key_set` (never the key), `watch_url`, settings and their limits, `people` (with each device's `bump_eligible`), `channels` (each with `older_videos` from `_older_videos()`: `complete` once both kinds' `yt_channel_backfill` rows are done, `limit` when the rest stopped at `yt_channel_video_limit`, otherwise `loading`), directly approved `videos`, `requests` (100, pending first), `unwatched` (reconciles first), `blocked`, `sync`, `required_domains` (the embed domain) |
| `pending_request_count(conn)` | for `/meta`; 0 while the switch is off |
| `usage(conn)` | units and searches for the Pacific-time quota day, 14 days of history by purpose, the last failed call |
| `set_api_key` (checked with one 1-unit `videos` call; a rejected key restores the previous one), `clear_api_key`, `update_settings` (`SETTING_FIELDS`, ranges from `yt_policy.INT_SETTINGS`) | |
| `set_enabled(conn, enabled)` | needs a key to turn on; writes `yt_enabled` and calls `yt_policy.sync_embed_domain()` in one transaction; on asks for a sync |
| `update_person(conn, user_id, *, enabled, include_shorts, search_enabled, search_daily_limit)` | refused while the switch is off; `users.youtube_stage` = `curated` or `NULL`; re-syncs the embed domain |
| `add_channel(conn, text, access, content=None)`, `add_video` | parse the pasted link/handle/ID (`yt_urls`), look it up on YouTube before the transaction, refuse anything blocked, upsert and set the scope (`_apply_access`). `add_channel`'s `content` (a `CHANNEL_CONTENT` key) sets `include_videos`/`include_shorts` in the same write as the approval, so a Shorts-only channel never shows its regular videos in between; `None` keeps the channel's setting. `add_video` probes Shorts when the API can't tell |
| `set_channel_access`, `set_channel_shorts`, `set_channel_content` (`CHANNEL_CONTENT`: `videos`, `both`, `shorts`), `remove_channel`, `set_video_access`, `remove_video`, `remove_approvals` | a removed video keeps its cached row; a removed channel's videos stay until pruned |
| `block(conn, kind, text)`, `unblock(conn, kind, target_id)` | the household block list beats every approval: blocking removes approvals (a channel's videos too) and declines pending requests; a well-formed ID is blocked even when YouTube is unreachable |
| `add_search_bonus` | extra live searches for today only (`yt_search_bonus`, `yt_search_bonus_day`), capped at `MAX_SEARCH_DAILY_LIMIT` (100) |
| `keep_unwatched` | `youtube_audience.keep()` |
| `decide_request(conn, request_id, action, *, note, access, content)` | `decline`, or `approve_channel` / `approve_video` through `add_channel` / `add_video` (scope defaults to the requester; `content` is passed to `add_channel`), then marks the request answered |
| `request_sync` | sets `yt_sync_run_now_requested_at` for `controller/yt_sync.py` |

Tables: writes `settings` (`yt_api_key`, `yt_enabled`, `yt_quota_daily_limit`, `yt_search_quota_daily`, `yt_sync_interval_hours`, `yt_search_retention_days`, `yt_sync_run_now_requested_at`), `users` (YouTube columns), `domains` (the embed domain row), `yt_channels`, `yt_channel_users/groups/devices`, `yt_videos`, `yt_video_users/groups/devices`, `yt_blocked`, `yt_requests`, `yt_unwatched`; reads `yt_searches`, `yt_api_calls`, `yt_search_items`, `devices`, `groups`. Callers: `webapi/youtube`, `webapi/meta`. Tests: `tests/test_api_youtube.py`.

### `youtube_watch.py`, `youtube_audience.py`, `youtube_assets.py`

The kid-facing Watch page's logic, kids' removals with the admin's "nobody watches these" list, and OptiGate's copy of YouTube's player scripts. Documented function by function in [watch-backend.md](watch-backend.md). Callers: `dashboard/watch_page.py` (watch, assets) and `services/youtube.py` (audience). Tests: `tests/test_watch_api.py`, `tests/test_youtube_audience.py`, `tests/test_youtube_assets.py`.

## Gotchas

- **`conn.commit()` does not make anything atomic.** Connections are autocommit, so each statement is already committed; only `db.transaction(conn)` groups statements, and it cannot nest. Guard: `tests/test_api_schedules.py::test_update_refusals_change_nothing`, `tests/test_api_domains.py::test_a_deleted_device_leaves_no_domain_behind`.
- **Keep `text` and the server.json entry saying the same thing.** The SPA shows the server.json translation and falls back to `text` only for an unknown code, so a wording change usually means editing both. Guard: `tests/test_api_users.py::test_bad_url_keeps_the_legacy_example`, `tests/test_i18n_server_codes.py::test_every_server_message_code_has_an_english_translation`.
- **A code must be a literal for the i18n test to see it.** `services/youtube._existing()` raises two literal codes instead of an f-string for this reason. Guard: `tests/test_i18n_server_codes.py::test_the_scan_finds_the_codes_it_is_meant_to_find`.
- **A level-error `Notice` is still a success response.** Bulk syncs, imports and pauses report "nothing happened" as `level="error"` with HTTP 200 and a red toast; don't raise `ServiceError` for those, or the partial work looks rolled back. Guard: `tests/test_api_categories.py::test_first_sync_problems_still_add_but_say_so_in_red`.
- **An admin-entered MAC is trusted on purpose.** `add_device` and `import_csv` leave `is_authenticated` at its schema default of 1; "fixing" that locks out browser-less devices. Guard: `tests/test_api_devices.py::test_add_trusts_a_typed_mac_and_normalizes_it`.
- **Bypass login only skips the login.** `devices.bypass_login` and `update_device` never set Ignore; Ignore is chosen in the assignment. Guard: `tests/test_api_devices.py::test_bypass_only_skips_the_login`, `::test_bypass_quick_action_never_ignores_and_keeps_an_existing_assignment`.
- **Pausing an ignored device does nothing, so it is refused.** BYPASS outranks QUARANTINE (`common/policy_class.py`); `pause_device` and `pause_group` answer a level-error notice instead of a false "Paused." (internal #77). Guard: `tests/test_api_devices.py::test_pause_is_refused_for_ignored_and_ignore_mode_group_devices`, `tests/test_api_groups.py::test_pause_is_refused_in_ignore_mode_and_skips_ignored_members`.
- **The household pause must not cut off the admin.** `pause_all` exempts the caller's own active device (found by `client_ip`), which only works when `request.remote_addr` is the real client. Guard: `tests/test_api_devices.py::test_pause_all_keeps_the_admins_own_device_and_excludes_ignored`.
- **An oversized category can only be blocked for Everyone.** AdGuard can't scope a list above `MAX_SCOPED_CATEGORY_DOMAINS`; the service refuses (or skips in bulk), not just the UI. The same holds for schedules: it only joins, or stays on, a schedule for Everyone (`categories.add_to_schedule`, `schedules.update_schedule`, `schedules.bulk_access`). A category that grows past the limit on a sync stays where it is, flagged `too_large` / "not enforced", and the next save of that schedule is refused until it comes off. Guard: `tests/test_api_categories.py::test_an_oversized_category_can_only_be_blocked_for_everyone`, `::test_bulk_access_skips_and_names_oversized_ones`, `::test_a_category_too_large_to_scope_only_joins_a_schedule_for_everyone`, `tests/test_api_schedules.py::test_saving_a_too_large_category_on_a_schedule_not_for_everyone_is_refused`, `::test_bulk_access_skips_and_names_schedules_with_a_too_large_category`.
- **Deleting a category must tombstone its name.** Otherwise the seed brings a starter category back on the next proxy start. Guard: `tests/test_api_categories.py::test_delete_and_bulk_delete_tombstone_the_names`.
- **Subscription URLs are fetched server-side, unattended.** `validate_subscription_url` is the SSRF guard for IP literals and `localhost`; hostname-to-private resolution is only caught at fetch time. Guard: `tests/test_api_categories.py::test_private_subscription_urls_are_refused`.
- **Regexes are checked the way they are used.** `parse_domain_pattern` compiles the pattern wrapped by `matching.domain_suffix_regex_body()` and refuses RE2-unsupported features, because AdGuard silently drops (fails open on) a rule it can't compile. Guard: `tests/test_api_domains.py::test_regex_checks`.
- **A domain with its own Domains row can't be in Always Allow.** That row controls both tiers (internal #45); `add_entry` refuses with `allowlist.add.has_domain_row`, and the Report grants the domain instead. Guard: `tests/test_api_allowlist.py::test_refusals`, `tests/test_api_report.py::test_a_dns_block_of_a_curated_splice_site_grants_the_domain`.
- **A grouped Always Allow entry has no scope of its own.** The group decides (internal #27); per-entry access is refused and the Report answers `in_allowlist_group`. Guard: `tests/test_api_allowlist.py::test_grouped_entry_access_is_refused`, `tests/test_api_report.py::test_pattern_in_an_allowlist_group_keeps_the_request`.
- **Report approval must not lift a bump site's DNS block.** A DNS-tier Always Allow entry would hand a non-bump device the whole site unfiltered (internal #41). Guard: `tests/test_api_report.py::test_bump_site_is_refused`.
- **Unapprovable reasons are checked before the request flag is cleared.** Otherwise a kid's request vanishes for something no grant fixes (internal #115). Guard: `tests/test_api_report.py::test_unapprovable_keeps_the_request_pending`.
- **A schedule save replaces targets and windows in one transaction.** A target deleted since the page loaded used to switch the schedule off half-way (internal #75); `category_ids=None` keeps the categories. Guard: `tests/test_api_schedules.py::test_null_category_ids_keep_the_categories_and_an_empty_list_clears_them`.
- **An override must name a subject the schedule already targets.** Forcing an unassigned schedule would silently do nothing at enforcement time. Guard: `tests/test_api_overrides.py::test_not_assigned`.
- **The YouTube integration must change nothing while it is off.** `set_enabled(False)` removes the embed domain row but keeps approvals and per-person choices; `update_person` is refused while off. Guard: `tests/test_api_youtube.py::test_turning_the_integration_off_undoes_everything_but_keeps_choices_and_approvals`, `::test_switching_a_person_on_creates_the_embed_domain_and_off_removes_it`.
- **The block list beats every approval.** `add_channel`, `add_video` and request approvals refuse a blocked item (`youtube.blocked.unblock_first`); blocking removes existing approvals and declines waiting requests. Guard: `tests/test_api_youtube.py::test_blocking_a_channel_removes_its_approvals_declines_requests_and_refuses_approving`.
- **A new `dashboard/*.py` module imported by a service must be copied into the image.** The image is flat; a missing module only shows as a crash-looping container. Guard: `tests/test_dashboard_dockerfile.py::test_every_local_dashboard_module_that_is_imported_is_copied_into_the_image`.
