# Dashboard services layer

The business-logic package behind the JSON API in `dashboard/webapi/` (plus the Watch page and the Kids Dashboard). Read it before changing what an admin action does, which rule refuses it, or what it writes.

**Source:** `dashboard/services/` (104 modules), `dashboard/watch_page.py` (Watch callers)
**Related:** [JSON API](api.md) · [Classic routes](routes.md) · [Watch page backend](watch-backend.md) · [Dashboard overview](overview.md) · [Database schema](../database/schema.md) · [Common library](../backend/common-library.md)

## At a glance

- `dashboard/services/` is a plain package inside the dashboard image (`COPY dashboard/services /app/services`); modules import each other as `from services import x` and the shared `common/*.py` modules by bare name (`import db`, `import matching`).
- Every function takes an open `sqlite3` connection first. Services never import Flask, never call `get_db()`, never read `request`: the client IP, the browser's Host, the session cookie, "now" and the household zone arrive as parameters.
- Success returns a `Notice` (actions) or a dict/dataclass (reads); a user-facing failure raises `ServiceError` (`not_found()` for 404). Anything else is a bug and becomes a 500.
- `Notice.text` / `ServiceError.text` are plain English (the retired classic pages' wording, still the fallback); `code` + `params` are what the SPA translates (`spa/src/i18n/locales/en/server.json`).
- Connections are autocommit (`isolation_level=None`): each statement commits on its own. Only `db.transaction(conn)` (`BEGIN IMMEDIATE` ... `COMMIT`/`ROLLBACK`) makes a multi-statement write atomic. The many `conn.commit()` calls are harmless leftovers from the classic routes the logic came from.
- Network work (YouTube, Crunchyroll, Technitium, category subscriptions, the catalog source, sni-router's apply wait) happens outside any open transaction, so a slow upstream never holds SQLite's write lock.
- The API returns these objects as JSON ([api.md](api.md)). The classic routes that used to call the same functions, and the `dashboard.py` aliases they reached them through, were removed in 2.0.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change what an admin action does | the service function named in [api.md](api.md) or the module sections below | the `dashboard/webapi/` view; `tests/test_api_<area>.py` |
| Add a refusal or message | raise `ServiceError("<area>.<action>.<outcome>", "English.", params={...}, field=..., status=...)` | English text in `spa/src/i18n/locales/en/server.json` (`tests/test_i18n_server_codes.py`) |
| Add a multi-statement write | wrap it in `with db.transaction(conn):` and map `sqlite3.IntegrityError` to `common.stale_selection` (409) | a test that a stale id saves nothing (pattern: `tests/test_api_schedules.py::test_update_refusals_change_nothing`) |
| Change how a domain pattern is parsed or shown | `services/patterns.py` (`parse_domain_pattern`, `pattern_json`) | every domain form (Domains, Always Allow, Categories); `tests/test_api_domains.py`; `common/matching.py` for the wildcard rules |
| Change who a domain/category/schedule applies to | `replace_domain_access` / `replace_category_access` / `replace_schedule_access` | the area tests; the proxy and controller read the same tables ([../database/schema.md](../database/schema.md)) |
| Change pausing | `services/pausing.py`, then `devices.pause_*`, `groups.pause_group` | `tests/test_api_devices.py`, `tests/test_api_users.py`, `tests/test_api_groups.py` |
| Change Approval from Activity logic | `services/report.approve()` and its `_approve_*` helpers | `tests/test_api_report.py`; outcome mapping in `webapi/report.py` and `dashboard.approve_from_report` |
| Add an access-log reason | `ACCESS_LOG_REASON_LABELS` (and `UNAPPROVABLE_REASONS` if no grant can fix it) in `services/report.py` | `spa/src/i18n/locales/en/report.json`; the reason table in [../database/schema.md](../database/schema.md) |
| Add a Health card or Overview area | `services/health.py` (`health_view`, `_summary_source`, `health_summary`) | `spa/src/api/endpoints/health.ts`; `tests/test_api_health.py`, `tests/test_health_summary.py` |
| Add a setting to the Settings page | its card's class in `services/settings_*.py` (`view()` + a setter) | `webapi/settings.py`; `tests/test_api_settings.py`; `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS` in `common/backup.py` (`tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`) |
| Rename or move a service function | the service module | its `webapi/` callers and tests (`grep -rn "<name>" dashboard tests`) |
| Add a module the dashboard imports from outside `services/` | `dashboard/Dockerfile` module `COPY` line | `tests/test_dashboard_dockerfile.py` |

## Conventions

### Function shape

| Rule | Why |
|---|---|
| `def action(conn, ...plain values) -> Notice` / `def view(conn, ...) -> dict` | one implementation for two front ends; testable without Flask |
| Request-derived values are parameters: `client_ip` (`devices.pause_all`), `browser_host` (`health.health_view`), `keep_token` (`settings_accounts.AdminLogin.update`), `now_utc` / `household_tz` (`users.user_detail`, `overrides.add_override`, `groups.detail`), `ip` (`youtube_watch.youtube_search`, `record_event`) | services stay request-agnostic |
| Paths and process state are parameters too: `settings_ca.CaPaths(cert, key)` | the API builds it from `Deps.ca_paths` (`webapi/context.py`); tests point it at `tmp_path` |
| Reads return dicts built from explicit keys; timestamps through `timefmt.iso_utc()`; booleans as `bool(...)` | the API contract, and no secret column can leak by accident |
| Codes are string literals passed positionally; params are literal dicts | `tests/test_i18n_server_codes.py` reads the AST |
| Lookups on other services happen before the write transaction | a slow or failing upstream never holds the database lock (stated in `services/youtube.py`) |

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

- `db.get_conn()` opens connections with `isolation_level=None`, WAL, `busy_timeout=5000` and `foreign_keys=ON`. One connection per request, each a `webapi.context.RequestConnection`: `webapi.context.conn()` for the API (durable), `watch_page.request_conn()` for the Watch page, and the Kids page's and managed-phone API's own.
- A single `INSERT`/`UPDATE`/`DELETE` is already committed when it returns.
- `db.transaction(conn)` is the only atomic unit. Used for: every grant replacement (`replace_*_access` callers), `domains.add_domain` (the row and its grants), `schedules.add_schedule` (with who it is for) / `update_schedule` / `copy_schedule`, all Always Allow writes, `categories.bulk_add_domains`, `settings_cards.NetworkCard.update` / `HouseholdCard.update` / `StaleDevicesCard.cleanup`, the YouTube approval writes, `youtube_audience` removals.
- `db.transaction()` cannot nest (a second `BEGIN` fails). A function that calls another service function which opens its own transaction (for example `youtube.decide_request` -> `add_channel`) must not wrap the call.
- `replace_domain_access`, `replace_category_access`, `replace_schedule_access`, `replace_schedule_windows` and `devices.batch_assign_devices_to_group` (which does open its own) are building blocks: the first four never commit, so a bulk caller can run many inside one transaction.
- Older code paths still make several autocommitted statements in a row (`devices.add_device` then `relink_orphaned_bindings`, `categories.delete_category` then the name tombstone, `pausing.pause_user`, `devices.pause_all` / `resume_all`, `settings_accounts.AdminLogin.update`). Each step is valid on its own; new multi-step writes use `db.transaction()`.
- `sqlite3.IntegrityError` inside a transaction means a referenced user, group, device or category vanished (foreign keys) or a UNIQUE clash. Grant-writing services map "UNIQUE" to a 409 duplicate code and anything else to `common.stale_selection` (409, `pausing.STALE_SELECTION_MESSAGE`); single-row inserts with no foreign keys to check (`users.add_user`, `categories.add_category`) re-raise anything that isn't a UNIQUE clash.

### Validation split

| Layer | Checks |
|---|---|
| `dashboard/webapi/payload.py` (API only) | JSON types, required keys, text length caps, list shapes, enumerated choices |
| services | every business rule, in the order and wording the classic routes had: pattern parsing, duplicates, modes, ranges, existence (404), state conflicts (409) |

A rule belongs in the service, never only in the webapi view.

### Side effects beyond the row

| Effect | Where |
|---|---|
| `system_events` rows | `devices.clear_spoof_quarantine` (`mac_spoof` recovery); `yt_api` logs `yt_quota` events when Google refuses for quota |
| `access_log` rows | `youtube_watch.youtube_search` (`yt_search`) and `record_event` (`yt_unapproved_play`), through `logging_util.log_access` |
| "run now" handshakes with background loops (a timestamp setting a loop polls) | `settings_cards.NetworkCard.run_sweep` (`network_sweep_run_now_requested_at`, read by `controller/network_sweep.py`), `youtube._request_sync` (`yt_sync_run_now_requested_at`, read by `controller/yt_sync.py`) |
| Files | `settings_ca.CaStore.replace` (CA pair, timestamped `.bak` copies, key written 0600) |
| Network | `settings_accounts`, `settings_cards` (sni-router's credential file, catalog source), `technitium`, `dns_explain` (Technitium), `categories` (subscriptions, 20 s each), `users`/`integrations`/`report` (`cr_api.series_title`), `youtube`/`youtube_watch` (`yt_api`), `youtube_assets` (YouTube's player scripts) |
| Subprocess | `settings_ca` runs `openssl` to inspect, validate and generate the CA |

The DNS policy is never written here: `controller/dns_policy.py` is the single writer, so Always Allow, YouTube and Report notices append `dns_apply.apply_note()` saying whether that loop is running.

## Module index

| Module | Responsibility | API callers | Other callers |
|---|---|---|---|
| `__init__.py` | the package rules (docstring only) | | |
| `result.py` | `Notice`, `ServiceError`, `chain`, `not_found` | every module | the Watch and Kids pages |
| `access.py` | `AccessSelection` (Everyone + user/group/device ids) | `payload.Body.access()` | |
| `applies_to.py` | who each rule of a list applies to, by name | via sites, categories, schedules, always_blocked | |
| `pagination.py` | page parsing, `PageInfo` | users, domains, categories, devices, groups | |
| `timefmt.py` | UTC parsing/formatting, household zone | users, overrides, schedules | Report, Use another schedule |
| `time_range.py` | a page's period: presets, custom range, chart bars | via report | |
| `patterns.py` | domain pattern parsing, display, page-rule regexes | via domains, allowlist, categories | |
| `filters.py` | the "whose domains" target filter | domains | |
| `csvexport.py` | formula-safe CSV | via the area `export_csv()` functions | |
| `backlinks.py` | "Back to ..." origin tokens | meta (`/lookups/origin`) | |
| `ui_links.py` | old classic page address -> SPA URL | none | `dashboard.classic_page_moved()` (the old-address redirects) |
| `dns_apply.py` | "when does this reach the DNS server" follow-up | via allowlist, filter_lists, local_names, report, settings_dns, users, youtube | |
| `events.py` | Events page read | events | |
| `remote_admin.py` | managing from an admin phone away from home: `caller()` (who is remote), `RemoteActivity` (sign-in alert, Events entries) | auth_routes | `webapi/guards.py` |
| `pausing.py` | quarantine and per-user pause | users | devices, groups services |
| `pauses.py` | whose pause holds a device, child or group | none | child_now, devices, groups, kid_home, pausing, site_check services |
| `users.py` | kid accounts, Crunchyroll shows, user page | users | |
| `overrides.py` | "Use another schedule" | overrides | |
| `integrations.py` | Integration list; Crunchyroll page | integrations | |
| `integrations_overview.py` | the integrations' first page: who each is on for and what waits, counted by the same functions as `/meta` | integrations |  |
| `sites.py` | the list of Rules → Sites: own rules and Always Allow together | domains | |
| `target_sites.py` | the sites one person or group can open, and taking them off one | sites, domains, allowlist, filters | devices |
| `presence.py` | `Presence(now)`: whether a device is online (seen within 20 minutes) and when it was last seen, the same on every page | child_now | child_now |
| `domains.py` | the sites with a rule of their own | domains | |
| `allowlist.py` | Global Always Allow entries and groups | allowlist | |
| `categories.py` | categories, subscriptions, block targets; refuses hand edits of a blocked service's domains | categories | blocked_services |
| `blocked_services.py` | Services in Rules → Categories: the service list, turning a service on (a category blocked for Everyone) and off, Update now (`BlockedServices`) | blocked_services | service_overlap |
| `service_overlap.py` | the other categories that block some of a service's domains ("Also blocked by"; `ServiceOverlap.covering`, indexed lookups of each domain's suffixes) | via blocked_services, categories | |
| `filter_lists.py` | Rules → Filters → Filter lists | filter_lists | none |
| `folder_requests.py` | requests waiting on integration folders: `counts()` for the menu's marks, `beyond_report()` for Home | meta | home |
| `local_names.py` | System > Settings > Names for things at home | local_names | none |
| `schedules.py` | schedules, windows, coverage | schedules | schedule_reach |
| `always_blocked.py` | who each category blocks at all times, for a schedule's Categories card (`AlwaysBlocked`; a turned-off service blocks no one) | via schedules | |
| `holidays.py` | holidays and their dates | holidays | |
| `schedule_reach.py` | which schedules and categories reach a person, group or device, and through what; a category's schedules | via categories, users, groups, devices | kid_home (`ends`) |
| `search.py` | Home's search: people, devices, apps, sites, categories and schedules by name | home |  |
| `devices.py` | device roster, assignment, pause, import/export | devices | settings_cards, groups services |
| `device_filter.py` | `DeviceFilter`: which devices the roster lists, from what was typed (name, maker, address, whose it is) and whose they picked |  | devices |
| `groups.py` | device groups | groups | |
| `health.py` | Health page, sidebar badges, liveness | meta, health | settings_accounts, settings_cards services |
| `child_now.py` | The children right now: `ChildCards` (what is in effect, phone time, and on their page what follows and the most used apps), `ChildDevices` (online and last seen from `presence.py`, battery, and how many each child has) and `ChildrenList` (the Children page: both, for everyone) | home, users |  |
| `home.py` | Home: each child right now, and what waits for a parent | home, meta |  |
| `technitium.py` | the dashboard's Technitium client, with the token from its file | via health | none |
| `dns_health.py` | DNS server card and its Overview state | via health | none |
| `dns_activity.py` | Activity's DNS activity section: OptiGate's counts plus Technitium's household-wide names and cache | report | none |
| `dns_explain.py` | Check a name: the DNS App's explanation for a name, with names, features and list lines | dns_explain | `dns_list_check` |
| `site_check.py` | Rules' "Can they open it?": a person's devices asked about one site, the rule behind each answer, and what "Allow for" would change | site_check | |
| `dns_list_check.py` | the Kids Dashboard's site check: which category or safety filter blocks a site for the child's device | none | `kid_home`, `kids_page`, `site_check` |
| `report.py` | the activity log's filters, rows, approve, dismiss | report | |
| `activity.py` | the Activity page's answer: sites grouped per person, each group's times, the sites with the most rows | report | none |
| `settings.py` | the Settings page: `SettingsPage` wires the cards below | settings | |
| `settings_ca.py` | the SSL-Bump CA files | settings | |
| `sign_in_alert.py` | `AccountLockAlert`: an Events row and an ntfy push when wrong admin passwords lock the account | auth_routes, reauth | |
| `settings_backup.py` | backup download and its Events rows | settings | |
| `settings_restore.py` | backup restore, preview first | settings | |
| `settings_accounts.py` | admin login, start-up secrets checks | settings, reauth | `dashboard.py` startup |
| `settings_filtering.py` | Filtering card and the `optigate.home` troubleshooting status | settings | |
| `settings_dns.py` | resolver and DNS protections cards | settings | |
| `settings_cards.py` | catalog, network, household and outdated-device cards | settings | |
| `technitium_versions.py` | Technitium versions: the list and the switch request | technitium_versions | — |
| `youtube.py` | Integrations > YouTube (admin) | youtube, meta | none |
| `watch_viewer.py` | who is watching, and whether each integration's Watch section plays for them | none | `youtube_watch`, `dashboard/watch_page.py` (via youtube_watch) |
| `youtube_watch.py` | the Watch page's logic | none | `dashboard/watch_page.py` |
| `curated_requests.py` | kids' requests over a request-table spec, the parent's answer, "declined before" | none | `youtube_watch`, `youtube` |
| `youtube_audience.py` | kids' own removals, "nobody watches this" | via youtube | via youtube_watch |
| `youtube_assets.py` | OptiGate's copy of YouTube's IFrame API scripts | none | `dashboard/watch_page.py` |
| `vendor_copy.py` | `VendorCopy(what, max_bytes, timeout, error)`: a vendor script's capped download without the proxy (`opener`, `fetch()`) and its one-at-a-time refresh that keeps the last good copy on failure (`refresh_unless_busy()`) | none | `youtube_assets`, and an integration folder's own script copy |
| `approved_lists.py` | the Kids Dashboard's "what is approved for me" lists, one source per integration | none | `dashboard/kids_page.py` |
| `integration_audience.py` | a child's removals and "nobody is watching" for every integration but YouTube | via integrations | via approved_lists |
| `unwatched_rows.py` | `UnwatchedRows(conn, table, scope, now)`: the "nobody is watching" table's bookkeeping both audiences share: `changes(kind, unwatched)` (rows added with `since` = now, dropped once watched), `due(kind=None)` (`DueRow`s not hidden by a Keep less than `REMIND_DAYS` (30) old, oldest first), `keep(kind, target_id)` | none | `youtube_audience`, `integration_audience` |
| `tunnel_config.py` | `TunnelConfig.issue(...)`: a phone's tunnel configuration text and QR code (device phones: everything, DNS, keepalive; admin phones: the dashboard's address only); `TunnelEndpoint.require(conn)`: the public address, refused with the caller's codes before a key is stored | none | `away_from_home`, `admin_phones` |
| `phone_plan.py` | `plan_version(data)`: the 16-character version a managed phone compares; `PhonePerson(conn, refusal_code, refusal_message)`: a phone's person (`of()`), or the caller's 409 (`required()`) | none | `app_approvals`, `screen_time`, `screen_limits` |
| `admin.py` | `display_name(conn)`: the admin's username for Events text and "by" columns, "the admin" before one is set; every service names the admin through it | none | many |
| `alert_numbers.py` | safety alerts' numbers, never given out again after a delete |  | safety_findings |
| `app_updates.py` | the OptiGate app's updates on the phones: a refused update and why, Events per version | away_from_home | managed_api, managed_app, managed_devices |
| `approved_source.py` | what an integration's approved list is made of (`ApprovedSource`, `AudienceSource`) |  | approved_lists |
| `device_alerts.py` | one ntfy alert to the parents that opens a device's page, at the part it is about (`spa/src/pages/devices/sections.ts`): an app waiting, a request for time, safety |  | app_approvals, safety_alerts, safety_findings, screen_limits |
| `device_label.py` | a device's name as Events entries and notices give it |  | app_updates, managed_devices, phone_debugging, phone_location, phone_overrides, phone_safety, safety_alerts, safety_categories, safety_findings, safety_media, safety_search_push |
| `kids_alerts.py` | alerts on a child's device: switches, the signing key, each device's subscriptions | kids_alerts | alert_sender, devices, kid_home, kids_page |
| `managed_app.py` | the app release the box offers: upload, signing-key check, the APK | away_from_home | away_from_home, dashboard, managed_api, phone_setup_kit |
| `managed_devices.py` | managed phones: enrolment, signed requests, heartbeats, removal | managed_devices | away_from_home, managed_api, phone_overrides |
| `parent_code.py` | the time-based parent code that opens Parent options on a phone | managed_devices | managed_devices |
| `phone_check_in.py` | Check in now on a managed phone, and how the last one went | managed_devices | managed_api, managed_devices |
| `phone_debugging.py` | USB debugging on a managed phone for one hour | managed_devices | managed_api, managed_devices |
| `phone_endpoints.py` | where a managed phone finds the box, sent with every check-in |  | managed_api |
| `phone_hold.py` | pausing or locking a managed phone on demand | managed_devices |  |
| `phone_location.py` | where a managed phone is: sharing, Locate now, the last fix | managed_devices | managed_api, managed_devices |
| `phone_messages.py` | a parent's messages to a child's phone and their receipts | phone_messages | managed_api |
| `phone_overrides.py` | what a parent did on the phone itself behind the parent code |  | managed_api |
| `phone_safety.py` | safety scanning on a managed phone: the switch and what the phone reports | managed_devices | managed_api, managed_devices, safety_alerts, safety_categories, safety_findings, safety_media, safety_search_push |
| `phone_setup_kit.py` | the phone setup kit: one zip with the app and its install scripts | away_from_home |  |
| `phone_wake.py` | the phones' held connections: wake one for a check-in now |  | dashboard, managed_api, phone_check_in, phone_location, phone_messages, phone_safety |
| `plain_photo.py` | whether a file is one plain JPEG or PNG and nothing else |  | plain_video, safety_media |
| `plain_video.py` | whether a file is one plain MP4, MOV or 3GP and nothing else |  | safety_media |
| `qr_code.py` | a QR code shown once: a tunnel configuration or an enrolment code |  | managed_devices, parent_code, tunnel_config |
| `safety_alerts.py` | the parents' alert that safety scanning on a phone can't fully work | managed_devices, meta | managed_api |
| `safety_categories.py` | which safety categories a parent hears of, per phone | managed_devices | managed_api, managed_devices, safety_conversations, safety_findings, safety_media, safety_transcripts |
| `safety_checker.py` | how the box's optional checker stands (`running`, `stopped`, `left_out`), from its heartbeat and `SAFETY_CHECKER` |  | health, managed_devices, safety_conversations, safety_media |
| `safety_conversations.py` | conversations a phone's filter let through, for the safety worker to judge |  | managed_api, safety_transcriber |
| `safety_findings.py` | what safety scanning found on a phone, and the parents' marks | managed_devices, meta | managed_api, safety_conversations, safety_sweep, safety_transcripts |
| `safety_media.py` | the photos and videos a phone sends for an alert | managed_devices | e2e_server, managed_api, safety_findings, safety_sweep, safety_transcripts |
| `safety_models.py` | the model files the box serves to the phones |  | managed_api |
| `safety_search_push.py` | whether a phone's search alerts push | managed_devices | managed_devices, safety_findings |
| `safety_transcripts.py` | transcripts of flagged videos, done by the safety worker | managed_devices | safety_checker, safety_conversations, safety_media, safety_transcriber |
| `safety_vault.py` | where the photos and videos are kept, sealed, with their wrapped keys |  | safety_media, safety_transcripts |
| `screen_time_off.py` | bedtime and downtime off on a phone for a while, and ending it early | managed_devices | managed_devices, phone_overrides, users |
| `web_push.py` | Web Push for alerts on a child's device: keys, encryption, the send |  | alert_sender, kids_alerts, kids_page |

## Shared building blocks

### `access.py`

`AccessSelection(is_global, user_ids, group_ids, device_ids)` (frozen sets). `is_scoped` is true when it names at least one target and isn't Everyone. `to_json()` sorts the ids. The same shape means "may use" for domains, Always Allow and YouTube approvals and "is blocked for" for categories, and "applies to" for schedules.

`AccessLinks(table, key, users_table, groups_table, devices_table)` is where one kind of item keeps that set; `replace(conn, item_id, access)` rewrites `is_global` and the three link tables to exactly `access`, without committing. Categories, domains and schedules each have one; YouTube's `_apply_access` stays its own, since it keeps only ids that exist and stamps `approved_at`.

### `pagination.py`

`LIST_PAGE_SIZE_OPTIONS` = `[25, 50, 100, 250]`, `DEFAULT_LIST_PAGE_SIZE` = 50. `parse_pagination(args, default_per_page=, options=)` -> `(page, per_page)` (page at least 1, per_page one of the options). `PageInfo(page, per_page, total)` with `total_pages`, `offset`, `clamp()` (page clamped to the last page) and `to_json()`. Tests: `tests/test_api_categories.py::test_domains_page_size_and_page_are_sanitized`, `tests/test_api_devices.py::test_roster_pagination`, `tests/test_api_users.py::test_assigned_domains_paginate`.

### `timefmt.py`

| Function | Does |
|---|---|
| `parse_utc_ts(ts)` | either stored UTC form (`...T...Z` from `db.now_iso()` or `datetime('now')`'s space form) -> aware datetime, else `None` |
| `iso_utc(ts)` | -> `YYYY-MM-DDTHH:MM:SSZ`; empty -> `None`; unparseable -> passed through unchanged |
| `iso_utc_dt(dt)` | aware datetime -> the same format |
| `household_tz_name(conn)` / `household_tz(conn)` | setting `household_time_zone` (default `UTC`); `household_tz` falls back to UTC for an unknown zone, logged once; an unreadable setting raises |

Tests: `tests/test_api_events.py::test_an_old_space_separated_timestamp_is_normalised`, `tests/test_api_health.py::test_every_timestamp_in_the_response_is_utc_iso`, `tests/test_api_report.py::test_a_bad_time_zone_falls_back_to_utc`.

### `time_range.py`

The period a page shows, resolved once into an exact UTC window so every figure on the page counts the same rows. Nothing in it knows about Activity, so another page with a time range can use it.

| Name | Does |
|---|---|
| `TimeRange.from_args(args, tz, now=None)` | `range` = one of `PRESETS` wins: `today` (from midnight in `tz`, which is a 23- or 25-hour day when the clocks change) or a rolling one (`1h`, `24h`, `3d`, `7d`, `14d`, `30d`), each ending now; `range=custom` (or `from`/`to` alone) reads `from` and `to` as wall-clock times (`YYYY-MM-DDTHH:MM`) in `tz`; otherwise the old `days` maps through `LEGACY_DAYS` (1 -> `24h`, 3, 7, 14, 30; any other number is `LEGACY_DEFAULT`, `7d`); anything else is `DEFAULT_PRESET` (`today`). A custom end in the future is cut to now. A refused custom range (`time_range.invalid`, `future`, `order`, `too_long` over `MAX_CUSTOM_DAYS` = 90) is the default preset with `error` set to the `Notice` |
| `.sql(column="ts")` | the condition on a stored UTC column: `>= start` for a preset (it ends now, so a row logged while the page is built counts the same everywhere), `>= start AND < end` for a custom range |
| `.unit` | the bar size from the window's length: `5min` up to 2 hours, `hour` up to 3 days, `day` beyond |
| `.bars(unit=None)` -> `Bars` | the window cut at the household's clock boundaries: every 5 minutes, on the local hour (the repeated hour when clocks fall back is two bars), or at local midnight (a 23- or 25-hour day is that long; a midnight that does not exist still steps one day). The first and last bars are `partial` when the window does not start or end on a boundary |
| `Bars.prefix_length()`, `Bars.index_of(stored)` | fold one grouped query into bars: group by the longest leading part of `ts` that never straddles a bar edge (the hour in a whole-hour zone, 10 minutes at a half-hour offset, else the minute), then find each group's bar. A part before the first bar or after the last counts in the nearest bar |
| `.widened_to_hours()` | the whole UTC hours the window touches, for figures counted by the hour (`traffic_counts`); a preset still ends now |
| `.to_json()` | `range`, `start`, `end` (UTC), `from`, `to` (wall-clock, for the custom fields), `unit`, `error`, `presets`, `default`, `max_custom_days` |

Tests: `tests/test_time_range.py` (presets, old `days`, custom ranges and their refusals, bar edges at midnight and at both daylight-saving changes, grouping lengths for half-hour and 45-minute zones).

### `patterns.py`

| Function | Does |
|---|---|
| `pattern_json(pattern)` | `{pattern, pattern_display, is_regex}`: the stored regex body plus the wildcard form an admin typed (`matching.pattern_to_wildcard`) |
| `pattern_search_sql(column, q)` | the SQL condition and parameters for "`q` appears in this pattern", comparing the pattern as shown (label wildcards back to `*`, backslashes dropped) and as stored, with LIKE wildcards escaped; a letters-and-digits `q` stays one plain LIKE. Used by `categories.domains_page`. `pattern_matches_search(pattern, q)` is the same rule in Python, for `domains.list_domains` |
| `parse_domain_pattern(raw, is_regex)` | the stored pattern or `ServiceError(field="pattern")`: `patterns.required`, `.too_long` (200), `.looks_like_url`, `.bad_regex` (compiled wrapped in `matching.domain_suffix_regex_body()`, the way every consumer compiles it), `.regex_unsupported` (lookaround, backreferences: the DNS App's non-backtracking engine skips such a rule), `.bad_wildcard` (from `matching.wildcard_to_pattern`) |
| `looks_like_a_pasted_url(pattern)` | true for `://`, `/` or whitespace |
| `find_duplicate_pattern(existing, pattern)` | the existing pattern meaning the same domain after `matching.normalize_domain_pattern()`, else `None` |
| `pattern_for_host(host)` | one exact host stored the same way the forms store it |
| `path_to_pattern(path)` | a page rule: query stripped, `^` + escaped path, no end anchor (later chapters still match); bare `/` becomes `^/$` |
| `extract_path(raw)` / `extract_domain(raw)` | a pasted path or URL -> path; one pasted line -> lowercased host without `www.` (blank and `#` lines -> `None`) |
| `TRACKING_QUERY_KEYS`, `URL_LIKE_PATTERN_RE` | constants shared with `domains.approve_page` |

Tests: `tests/test_api_domains.py::test_bad_patterns`, `::test_regex_checks`, `::test_normalized_duplicate_is_refused`, `::test_approve_root_is_anchored`, `tests/test_api_categories.py::test_add_one_domain_uses_the_shared_pattern_rules`, `tests/test_wildcard_patterns.py` (the `matching` side).

### `filters.py`

`parse_filter_target("user:5")` -> `{"user_id": "5"}` (also `group:`, `device:`; anything else `{}`). `TargetFilter(kind, row)` with `label` and `to_json()` -> `{kind, id, label, target}`. `resolve_target_filter(conn, args)`: `?target=` wins over the legacy `?user_id=` / `?group_id=` / `?device_id=`; a stale id raises `users.not_found` / `groups.not_found` / `devices.not_found` (404). Reads `users`, `groups`, `devices`. Callers: `webapi/domains.list_domains`; `report` reuses `parse_filter_target` and `TargetFilter`. Tests: `tests/test_api_domains.py::test_stale_filter_is_404_with_the_legacy_text`, `::test_an_unparseable_target_shows_everything`.

### `csvexport.py`

`SafeCsvWriter` prefixes any text cell starting with `=`, `+`, `-`, `@`, tab or CR with `'` (device labels are typed by kids on the captive portal). `csv_writer(buf)`, `csv_response_text(header, rows)`. Used by every `export_csv()`. Tests: `tests/test_api_users.py::test_csv_export_guards_formulas`, `tests/test_api_devices.py::test_csv_uses_binding_last_seen_and_is_formula_safe`.

### `backlinks.py`

`BACK_KINDS` maps `user`, `group`, `device`, `schedule`, `category`, `domain`, `allowlist_group`, `allowlist` to (the retired classic endpoint, id argument, noun, name query). `BACK_FROM_RE` accepts only a known kind plus a 1-10 digit id. `valid_back_from(value)`; `resolve_origin(conn, token)` -> `{kind, id, name}` or `None` (domain and allowlist names shown in wildcard form). The URL is always built by the caller (the SPA's kind -> path table), so `from=` can't become an open redirect. Tests: `tests/test_api_meta.py::test_origin_is_null_for_an_invalid_unknown_or_deleted_origin`.

### `ui_links.py`

`CLASSIC_PAGE_RULES` lists the old classic page addresses as Flask rules; `dashboard.py` routes each one (GET only) to `classic_page_moved()`. `spa_url_for(path, args)` maps such a path to its `/app/...` page using the fixed `_ROUTES` table, carrying only `KEPT_QUERY_KEYS` (never the old `message`/`error` flash keys), so it can't produce an open redirect; anything else answers `None`. Tests: `tests/test_ui_links.py`, `tests/test_classic_redirects.py`.

### `dns_apply.py`

`apply_note(conn)` -> `Notice("dns.apply.soon", " Usually takes effect within about a minute.")` when `health.interception_controller_is_up()`, else `Notice("dns.apply.not_running", ..., level="warning")`. Only the controller writes `policy.json` and Technitium's settings, and only while the interception profile runs. Callers: `allowlist` (every write), `filter_lists` (every write), `local_names` (every write), `report._approve_always_allow`, `settings_dns.ResolverCard.update` / `ProtectionsCard.update`, `youtube.set_enabled` / `update_person`. Test: `tests/test_api_allowlist.py::test_every_change_carries_the_apply_followup`.

### `events.py`

`EVENT_DISPLAY_LIMIT` = 200. `recent_events(conn, limit)` -> newest-first `[{id, ts, source, severity, message}]` from `system_events` (writers live in `common/system_events.py`; `detail` is not returned). Callers pass the limit explicitly so a monkeypatched constant takes effect. Callers: `webapi/events.list_events`. Tests: `tests/test_api_events.py`.

### `pausing.py`

| Name | Does |
|---|---|
| `set_quarantine(conn, where_sql, params, *, paused)` | `UPDATE devices SET quarantined_at = now or NULL WHERE <where_sql>`; returns the row count |
| `set_user_pause(conn, user_ids, *, paused)` | sets or clears `users.paused_at`, so a device the person logs in later is paused too |
| `pause_user` / `resume_user` / `bulk_pause_users` / `bulk_resume_users` | the user pause; pausing skips `ignored` devices |
| `NOT_GROUP_IGNORED_SQL` | `(group_id IS NULL OR group_id NOT IN (SELECT id FROM groups WHERE ignored = 1))`, ANDed into multi-device pauses |
| `STALE_SELECTION_MESSAGE` | the `common.stale_selection` wording |

Writes `devices.quarantined_at`, `users.paused_at`. Callers: `webapi/users`; `devices`, `groups`. Tests: `tests/test_api_users.py::test_bulk_pause_and_resume_skip_ignored_devices`, `::test_pause_and_resume_one_user`.

### `pauses.py`

The one answer to "is it paused, and by whom", for every page. It says the same as `controller/policy_state.py` enforces.

| Name | Does |
|---|---|
| `Pause(by, since)` | `by`: `house`, `person` or `device` |
| `Pauses(conn).of_device(device, group_ignored)` | the widest pause that holds it, or None; pausing a child or the house marks each device too, so `quarantined_at` alone doesn't say whose pause it is |
| `Pauses(conn).of_person(user_id)`, `.of_group(group_id, group_ignored)` | `{by, since, device_count, paused_count}`; `by` is None unless all are held |
| `Pauses(conn).after_resuming(notice, device_ids)` | the notice, with a warning when another pause still holds one of them |

Tests: `tests/test_pauses.py`.

## Area modules

### `users.py`

Kid accounts (captive-portal logins), their approved Crunchyroll shows, and the per-user page.

| Function | Does |
|---|---|
| `require_user(conn, user_id)` | 404 `users.not_found` for the API's per-user actions |
| `add_user(conn, username, display_name, password)` | username `[A-Za-z0-9_.-]+`, unique case-insensitively (the portal login matches case-insensitively); PBKDF2 hash via `auth.hash_password`; display name defaults to the username |
| `delete_user`, `reset_password` | plain writes; devices survive a delete, unassigned (`ON DELETE SET NULL`). Deleting a child who was paused themselves (`users.paused_at`) resumes their devices first (`pausing.resume_user`): no child is left to resume. The whole house's pause still holds them, and devices paused on their own stay paused, also when that is all of them. `LeftDevices` (`services/left_devices.py`, also for a deleted group) marks their devices `needs_owner` and names them in the notice, with the ones still paused. All of it is one transaction, so a delete that fails leaves the child paused as before |
| `export_csv(conn)` | every child with how many sites (`DOMAIN_COUNT_SQL`: explicit grants + global non-protected domains) and shows they have |
| `parse_series_url(url)`, `resolve_series(conn, existing_series_id=, url=, name=)` | a picked existing show wins; else a `https://www.crunchyroll.com/series/<ID>/<slug>` URL; the title is `name`, else `cr_api.series_title()`, else the slug (never raises on an unreachable API) |
| `approve_show`, `remove_show` | upsert or delete one `user_shows` row |
| `user_detail(conn, user_id, now_utc=, household_tz=)` | the API's user page (with the SafeSearch choice and household state): active schedules, every schedule reaching the kid and every category blocked for them (`schedule_reach.blocking`), coverage gaps, the live override, override-eligible schedules, pause counts, devices, shows, YouTube's channels and searches, other approved shows |
| `set_safesearch(conn, user_id, value)` | `inherit`/`on`/`off` → `users.safesearch` NULL/`'on'`/`'off'`; notice `users.safesearch.saved` chained with `apply_note()` |

Tables: writes `users`, `user_shows`; reads `devices`, `domains`, `user_domains`, `schedules`, `schedule_users`, `schedule_overrides` (and the schedule tables through `schedule_eval` / `schedule_coverage`). Callers: `webapi/users`. Tests: `tests/test_api_users.py`.

### `overrides.py`

"Use another schedule": a time-boxed override forcing one schedule active for one user, group or device.

| Function | Does |
|---|---|
| `add_override(conn, *, schedule_id, target, duration_minutes, until_time, until_start, household_tz, now_utc)` | end time from `until_start` ("until it starts on its own", needs a start within 24 h) over `until_time` (next wall-clock `HH:MM` in the household zone) over minutes (1 to 1440); the schedule must already target that exact subject (`not_assigned`); replaces the subject's existing override; stores `expires_at` in UTC |
| `cancel_override(conn, override_id)` | deletes it |
| `ScheduleChoices(conn, schedule_id).end_uncovered()` | deletes the overrides of whoever the schedule no longer covers; no commit |
| `next_wall_clock`, `wall_clock_label`, `parse_override_target`, `schedule_targets_selection`, `clear_overrides_for_target` | helpers (`tests/test_service_helpers.py`) |

"Until it starts on its own" judges the schedule with the target's holidays (`holiday_calendar`).

Tables: writes `schedule_overrides`; reads `schedules`, `schedule_users`, `schedule_groups`, `schedule_devices`, `schedule_windows`, the holiday tables. Callers: `webapi/overrides`. Tests: `tests/test_api_overrides.py`.

### `integrations.py`

The Crunchyroll page: every user's show approvals in one place.

| Function | Does |
|---|---|
| `overview(conn)` | every `integration_registry` entry with `enabled`, `people_on` (a count) and `admin_path` |
| `set_enabled(conn, key, enabled)` | the household switch of an integration `integration_switch` manages (Crunchyroll), in one transaction, with an Events row (`source = 'integrations'`) when it changed; `integrations.not_found` otherwise |
| `set_person(conn, key, user_id, enabled)` | one person's switch, with an Events row; `integrations.disabled` (409) while the household switch is off |
| `crunchyroll_view(conn)` | `series` (with their users), `unwatched` (shows nobody switched on still has on their list, `IntegrationAudience.unwatched()`), `known_series`, `users`, `required_domains` (`protected = 1` domains except `yt_policy.EMBED_DOMAIN_PATTERN`) |
| `_rule_in_the_way(conn)` | the parent's older rule for a Crunchyroll address, which decides there instead of the show check |
| `_devices_by_user(conn)` | every filtered device's label under its person's id (`None` for a shared device), split into `decrypted` (SSL-Bump eligible) and `blocked`; bypass devices left out |
| `approve_for_users(conn, user_ids, existing_series_id=, url=, name=)` | an empty user list is refused before the show is looked at; unknown user ids are dropped; upserts `user_shows` |
| `remove_from_all(conn, series_id)`, `remove_from_one(conn, series_id, user_id)` | deletes; `remove_from_all` refuses when nobody had it |
| `keep_unwatched_show(conn, series_id)` | `IntegrationAudience.keep()`: hides a show on the "Nobody is watching these" card for 30 days |

Tables: writes `user_shows`; reads `users`, `domains`. Callers: `webapi/integrations`. Tests: `tests/test_api_integrations.py`.

### `applies_to.py`

`AppliesTo(conn, links, for_everyone=is_global)` reads the names in one `AccessLinks`' three link tables once, for a whole list; `for_everyone` says which rows reach everyone whoever they name. `.of(row)` is `{is_global, users, groups, devices}`, `.names(id)` people, then groups, then devices, and `.text(row)` a CSV cell ("Everyone", the names, or "No one yet"). Tests: `tests/test_sites_list.py` and each area's `test_api_*.py`.

### `sites.py`

`SitesList(conn, target, q).view(page, per_page, rules_only=False)`: one page of every non-protected `domains` row, every Always Allow entry in no group, and every Always Allow group as one row; Everyone's first, then by name. `target` keeps what reaches a person, group or device, by the proxy's own `matching.*_has_domain` and `*_has_allowlist_entry` (Everyone's always included). A `trusted` site counts as Everyone's (`domains.reaches_everyone()`): nothing denies it, and who it names only decides who a category listing it spares. `q` looks in the site as shown and as stored and in its note; a group is found by its name or by a site in it, which `found` then names. `rules_only` leaves Always Allow out, for changing several at once. Reads only. Caller: `webapi/domains`. Tests: `tests/test_sites_list.py`.

### `target_sites.py`

`TargetSites(conn, kind, id)` is `SitesList` for one child's (`"user"`) or `"group"`'s page. `.page(page, per_page, who)`: `named` is what opens for them or for one of their devices and not for everyone, `everyone` the rest; each row has `via`, how it reaches them (by name, or which device). `.count(who)` is how many. `.remove(domain_id)` takes only them off a site's own rule, and refuses where they could still open it: for everyone, or on a device that is named. Writes `user_domains` or `group_domains`. Callers: `webapi/target_sites`, `devices` (the count on the Groups tab). Tests: `tests/test_target_sites.py`.

### `domains.py`

Curated per-site rules (`domains`) and who gets them. `MODES` = `splice`, `bump`, `trusted`.

| Function | Does |
|---|---|
| `add_domain(conn, *, pattern, is_regex, mode, note, access)` | parses the pattern, refuses a normalized duplicate, inserts the row (`kind='generic'`) and its grants in one transaction |
| `delete_domain`, `bulk_delete` | built-in (`kind='crunchyroll'`) and `protected` rows are refused or skipped and counted |
| `_refuse_lent(conn, domain_id)` | `domains.lent` (409) for a mode, access or page rule change, or an approved page, while an integration uses the site and the parent's rule is set aside (Crunchyroll's own page rules stay editable) |
| `replace_domain_access(conn, domain_id, access)` | the whole grant replaced (`is_global` + `user_domains`, `group_domains`, `device_domains`); no commit |
| `update_access`, `bulk_update_access` | one transaction each |
| `approve_page(conn, user_id, url, *, new_rule=False)` | one person + one page: finds the domain, or creates it in bump mode only for `new_rule` (a site's first rule blocks it for everyone else, so a parent agrees to it first; refused when the site already has a rule by then), adds a page rule (query kept minus `utm_*` and `TRACKING_QUERY_KEYS`), grants the user; refuses a non-bump domain |
| `domain_detail`, `update_domain` (mode, note), `add_path` (bump only), `delete_path` | the domain page |
| `export_csv` | non-protected domains |

Tables: writes `domains`, `user_domains`, `group_domains`, `device_domains`, `domain_paths`; reads `users`. Callers: `webapi/domains`. Tests: `tests/test_api_domains.py`.

### `allowlist.py`

Global Always Allow (`adguard_allowlist`) entries and their groups (`allowlist_groups`); the group logic itself is `common/allowlist_groups.py`. Every write is one transaction and its notice carries `apply_note()`.

| Function | Does |
|---|---|
| `group_names(conn)` | the groups a new entry can go in; the entries are listed by `sites.py` |
| `add_entry(conn, *, pattern, is_regex, note, group_name, access)` | refuses a duplicate entry and a domain that has its own Domains row (that row controls both tiers); an existing group name (case-insensitive) decides the scope, a new name creates the group with `access` |
| `entry_detail`, `update_entry` (pattern and note, re-checked), `delete_entry` | an emptied group is deleted with its last member |
| `update_entry_access` | refused for a grouped entry (the group owns the scope) |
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
| `bulk_sync`, `sync_all`, `sync_now` | fetch subscriptions; empty results, failures and manual-only categories are named in chained follow-ups; `sync_all` also answers a download a restore asked the controller for (`category_fetch.answer_request()`) |
| `add_to_schedule`, `remove_from_schedule` | one `schedule_categories` row in its own transaction, never a re-save of the schedule (so a schedule being edited elsewhere keeps its windows, targets and other categories); a deleted schedule is `common.stale_selection`; a category of any size joins any schedule; a full lockout is allowed with a warning; each change is a `system_events` row (source `schedules`, naming the admin) and ends with `dns_apply.apply_note` |
| `detail` (also `schedules`, from `schedule_reach.schedules_with_category`, and `other_schedules`), `access_of`, `domains_page` (SQL `LIMIT`/`OFFSET`, `ORDER BY pattern`, `q` through `patterns.pattern_search_sql`), `add_domain`, `bulk_add_domains` (one transaction, `www.` stripped, stored escaped), `delete_domain` (only `manual` rows), `update_subscription` (drops the old source's synced rows and `last_synced_at`, in one transaction) | the category page |
| `export_csv` | |

Tables: writes `categories`, `category_domains`, `category_users`, `category_groups`, `category_devices`, `schedule_categories`, `system_events`, setting `deleted_category_names`; reads `category_catalog`, `settings`. Callers: `webapi/categories`. Tests: `tests/test_api_categories.py`.

### `filter_lists.py`

Rules → Filters → Filter lists. Every change sets `filter_lists_run_now_requested_at` (`common/filter_lists.RUN_NOW_SETTING`), so the controller updates the compiled files within a minute while the interception profile runs; every notice carries `dns_apply.apply_note()`.

`FilterLists(conn)`:

| Method | Does |
|---|---|
| `view()` | every list with its counts (rules; skipped, also by reason through `common/filter_lists.SkipCounts`; lines left out by `!#if`), last update and last error; `update_requested_at`; `rewrite_scope` (`common/filter_lists.RewriteScope`) |
| `add(name, url, allowlist)` | the category subscription check on the address (`categories.validate_subscription_url`, its errors moved to field `url`); `filter_lists.add.no_name`, `.duplicate` (409) |
| `set_enabled(list_id, enabled)` | `filter_lists.enabled` / `.disabled`; 404 `filter_lists.not_found` |
| `delete(list_id)` | added lists only (`filter_lists.delete.builtin`) |
| `update_now()` | `filter_lists.update.requested` |
| `set_rewrite_scope(scope)` | stores `filter_lists_rewrite_scope` (`own` or `all`; `filter_lists.rewrite_scope.invalid` otherwise); `filter_lists.rewrite_scope.saved`. No list compiles again: the next policy carries it |

Rules → Filters → Custom rules (the lists without an address):

| Name | What it does |
|---|---|
| `LocalRulesEditor(conn).view()` | every list without an address (built-ins first, then by name, as `view()`), with its text and how many rules that holds, and the bounds |
| `.check(text, list_id=None)` | the bounded text's `LocalRules` check as JSON (`list_id`: read as that list; 404 `filter_lists.not_found`, 409 `filter_lists.rules.not_local`) |
| `.save(list_id, text)` | stores the text, sets `filter_lists_run_now_requested_at`; notice `filter_lists.rules.saved` chained with `apply_note`, and the stored text's check |
| `LocalRules(clients).check(text, allowlist)` | the controller's reading of a local list: `ListPreprocessor.expand(text, None)`, then `FilterListParser(diagnostics=True, clients, fetched=False)`; a `RulesCheck` |
| `KeptChecks` | the last `KEPT_CHECKS` (8) checks, by text, reading and `$client` names, so counting a long list's rules costs its check once |
| `RulesCheck` | lines, rules, skipped by reason, excluded, each skipped or left-out line; `to_json()` lists the first `CHECK_SHOWN_MAX` (1,000) |
| `RulesText.bounded(text)` | `filter_lists.rules.not_text` / `.too_big` (`RULES_MAX_KIB`, 2,048) / `.too_many_lines` (`RULES_MAX_LINES`, 50,000), field `rules_text` |

Tables: `filter_lists`. Callers: `webapi/filter_lists`. Tests: `tests/test_api_filter_lists.py`.

### `schedules.py`

Time windows, what they block (categories or a full lockout) and who they apply to.

| Function | Does |
|---|---|
| `windows_json`, `schedule_summary_json`, `coverage_json` | data for the SPA (window labels and gap spans are formatted client-side; gaps as UTC ISO) |
| `format_days`, `window_label`, `valid_time` | English labels for the CSV |
| `WindowInput`, `validate_windows(rows)` | each window needs a day and valid `HH:MM` times; duplicates dropped; 1 to `MAX_SCHEDULE_WINDOWS` (20) |
| `replace_schedule_windows`, `replace_schedule_access` | no commit; access never touches `schedule_categories`, and ends the overrides of whoever the schedule no longer covers (`overrides.ScheduleChoices`) |
| `list_view(conn, household_time_zone)` | items, coverage gaps, `active_overrides` |
| `add_schedule`, `update_schedule`, `copy_schedule`, `delete_schedule`, `bulk_delete`, `bulk_access`, `detail`, `schedule_or_404`, `export_csv` | `update_schedule` is one transaction: `name=None` keeps the name, `category_ids=None` keeps the categories (a lockout hides them); `bulk_access` gives every existing checked schedule the new targets (level error when none exists); `copy_schedule` names it "Copy of X" (`unique_schedule_name`) and copies windows, categories and targets but no override |

Tables: writes `schedules`, `schedule_windows`, `schedule_categories`, `schedule_users`, `schedule_groups`, `schedule_devices`; and deletes from `schedule_overrides`; reads `categories`, `devices`, `users`, `groups`. Uses `schedule_eval` (common) and `schedule_coverage` (dashboard). Callers: `webapi/schedules`. Tests: `tests/test_api_schedules.py`, `tests/test_schedule_fallback.py`.

### `holidays.py`

Holidays and breaks (design): named holidays, their date ranges and who they are for. `common/holiday_calendar.py` is what the schedules evaluate.

| Class | Does |
|---|---|
| `DateInput` | a range as typed: `start`, `end` (`YYYY-MM-DD`), `yearly` |
| `HolidayRecords(conn)` | reads: `holiday_or_404`, `dates_or_404` (only under its own holiday), `access(holiday)` as an `AccessSelection`, `ranges(holiday)` as `(id, HolidayDates)`, `all_holidays` |
| `HolidayView(records, today)` | `list_view`, `detail`; each range's `status` (`current`/`upcoming`/`past`) |
| `HolidayPreview(conn, records)` | `on(holiday_id, day_text)`: one date as the holiday's page previews it: `covered`, the day code used, and the windows starting that day of the schedules that could reach its people (all for Everyone, else those for Everyone or naming one of its people, groups or devices) |
| `household_today(conn, now=None)`, `holiday_today_json(conn, today, **target)` | the household's local date; the holiday a person, group or device is on that day (`{id, name, day_type}` or None), for the pages' note and the Kids Dashboard |
| `HolidayClashes(records)` | `check(holiday, access, ranges)`: refuses (`holidays.dates.clash`, 409) dates covered by another holiday at the same level for a shared target |
| `HolidayEditor(conn, records, clashes)` | `add`, `update` (name, day type and who, in one transaction, clash-checked), `delete`, `add_dates`, `start_today(holiday_id, today, until="")`, `copy_to_next_year`, `delete_dates`; ranges of at most `MAX_HOLIDAY_DAYS` (366) days, a yearly one fewer than 365; every change a `system_events` row (source `holidays`) |

Tables: writes `holidays`, `holiday_dates`, `holiday_users`, `holiday_groups`, `holiday_devices`, `system_events`; reads `schedules`, `schedule_*`. Callers: `webapi/holidays`, `schedule_reach`, `kid_home`. Tests: `tests/test_api_holidays.py`.

### `schedule_reach.py`

Which schedules and categories reach a person, group or device, and through what: one answer for the
category page's Schedules card and the Schedules card the person, group and device pages share. Built on the calls
enforcement makes (`controller/dns_rules.py` `CategoryRules`: `matching.category_applies_to_device`,
or a non-lockout schedule that `matching.schedule_applies_to_device` and `schedule_eval.schedule_is_active_for_device`),
so a page cannot disagree with what is blocked.

| Function | Does |
|---|---|
| `Target.person`, `.group`, `.device`, `.household` | whom a page is about and the devices the answer applies to; `via(conn, links, row)` names the routes (`everyone`, `assigned`, `device` with `device_name`, `person` with `person_name`, `group` with `group_name`); `units(conn, schedule)` is what a schedule's state is evaluated for (each reached device, else the person or group itself, or for the household the people and groups the schedule names) |
| `ScheduleReach(conn, target).at(schedule, moment)` | whether a schedule is in effect for a whole person or group, or only on some of their devices: one `InEffect` for those that follow the person or group, and one with a `device` for each that has it alone (set for that device, or used for now on it). A device that isn't filtered counts for nothing |
| `ends(conn, schedule, units, now, horizon=UNTIL_HORIZON)` | the first moment within 7 days the schedule stops being in effect for every unit (a window closes, a regular schedule takes over from a fallback, a shift ends), or None. The Kids Dashboard's "until" uses it too (`kid_home._schedule_ends`) |
| `targets_json`, `schedule_row(conn, schedule, target, now)` | a schedule as every page draws it: summary, `targets`, `on_now` (override-aware), `on_devices` (names, when it is on for those alone), `until`, `shifted`, `category_ids` |
| `TargetNow(conn, target, now)` | what is on now: `all()`, the whole person's or group's first and then each device's own, with its `device`; `then()`, what follows the first of them for whom that one is |
| `schedules_reaching(conn, target, now)` | every schedule with a non-empty `via` |
| `schedules_with_category(conn, category_id, now)` | the category page's list; "on now" means for anyone in the household |
| `blocking(conn, target, now)` | `{schedules, rows, holiday}` (`holiday`: the one `target.ids()` is on today): a full-lockout schedule first (no category under it), then each category at all times or during a schedule, by name; `note` `empty` (no domains) or null; a category of any size is blocked for whoever it reaches |

Tables: reads only (`schedules`, `schedule_*`, `categories`, `category_*`, `category_domains`, `devices`, `users`,
`groups`, `schedule_overrides`). Callers: `categories`, `users`, `groups`, `devices`, `kid_home`. Tests:
`tests/test_schedule_reach.py` (including a check against the compiled DNS policy itself, `CompiledPolicy`).

### `devices.py`

Who gets filtered at all. Several rules exist because of real lock-outs.

| Function | Does |
|---|---|
| `normalize_mac`, `MAC_ADDRESS_RE` | colon or hyphen hex pairs -> lowercase colon form |
| `device_assignment_value`, `parse_device_assignment`, `assignment_options` | the composite assignment encoding `""`, `"ignored"`, `"user:<id>"`, `"group:<id>"` (a malformed value falls back to unassigned) |
| `list_view(conn, q, owner, page, per_page)` | roster (`DeviceFilter`, in name order) + the unpaginated "New on the network" card (`pending`, with `login_attempts` from `failed_login_attempts`), spoof quarantine, groups, the household pause flag, assignment options; devices whose only bindings are outside `local_network` are hidden (`out_of_lan_device_ids`) |
| `add_device`, `import_csv` | an admin-typed or imported MAC is trusted: `is_authenticated` keeps its schema default of 1; both relink a deleted device's orphaned bindings; import skips known MACs and names bad cells (`preview_list`, 10 max) |
| `update_device` | label, assignment, `bump_enabled`, `bypass_login`; choosing a kid or group sets `is_authenticated = 1`, nothing clears it |
| `bypass_login` | sets `bypass_login = 1` only (skip the login, still filtered) |
| `dismiss_pending` | display-only; the device returns on newer activity |
| `pause_device`, `resume_device`, `bulk_pause`, `bulk_resume` | an ignored device or one in a group that isn't filtered is never paused (BYPASS outranks QUARANTINE) |
| `pause_all(conn, client_ip)`, `resume_all(conn)` | the household pause (settings `household_paused_at`, `household_pause_exempt_device_id`): devices joining later are paused too; the caller's own device stays online; resume clears both settings, every `users.paused_at` and every quarantine |
| `clear_spoof_quarantine(conn, ipv4)` | deletes a `spoof_quarantine` row and logs a `mac_spoof` recovery event |
| `batch_assign_devices_to_group`, `bulk_assign_group`, `bulk_set_ignored`, `bulk_delete`, `delete_device`, `detail`, `device_or_404`, `export_csv` | group assignment clears the user and Ignore and authenticates; Ignore clears user and group |
| `stale_devices(conn, days)` | devices last seen (bindings) more than `days` ago; never a phone the OptiGate app manages; shared by the Settings review table and cleanup |

Tables: writes `devices`, `device_bindings` (relink), `spoof_quarantine`, `users.paused_at`, `settings` (household pause keys), `system_events`; reads `device_bindings`, `groups`, `users`, `system_events` (`captive_portal_login` attempts). Callers: `webapi/devices`. Tests: `tests/test_api_devices.py`.

### `groups.py`

Device groups and their actions.

| Function | Does |
|---|---|
| `add_group` (100 chars, unique), `delete_group` (members become unassigned and `needs_owner`, as one taken out by `remove_device` does), `group_or_404` | |
| `detail(conn, group_id, now_utc)` | what is on for it now (`schedule_reach.TargetNow`), every schedule reaching the group and every category blocked for it (`schedule_reach.blocking`), live override, override-eligible schedules, pause counts, members (as device rows), `addable_devices` |
| `add_devices` | `devices.batch_assign_devices_to_group` |
| `remove_device` | only that membership; the device then follows its own settings |
| `set_bypass_login`, `set_ignored` | group flags, additive with each device's own |
| `pause_group`, `resume_group` | a group that isn't filtered is refused with a level-error notice; ignored members are skipped |

Tables: writes `groups`, `devices`; reads `schedules`, `schedule_groups`, `schedule_overrides`, `group_domains`, `domains`. Callers: `webapi/groups`. Tests: `tests/test_api_groups.py`.

### `health.py`

Interception liveness, the Health page as data, the Overview summary and the sidebar badges.

| Name | Does |
|---|---|
| `HEALTH_STALE_AFTER_SECONDS` (30), `SNI_ROUTER_STALE_AFTER_SECONDS` (90), `HEALTH_MODE_BADGE_CLASS` | staleness thresholds (6x and 3x the reporters' intervals) |
| `is_stale`, `subsystem_stale`, `subsystem_unhealthy`, `subsystem_is_up` | a process that stops reporting is stale whatever its last mode (`last_reported_at`) |
| `get_runtime_row`, `interception_down`, `interception_controller_is_up` | the `interception_runtime` singleton; no row means the interception profile isn't running (no alarm) |
| `pending_approval_count` | Report badge: `access_log` rows with `approval_requested_at` |
| `dns_pinning_view`, `set_dns_pinning_mode` (`off` or `report`) | DNS-pinned connections; setting `dns_pinning_mode`, status setting `dns_pinning_status`, table `dns_unpinned` (50 rows, 180 s staleness) |
| `recent_arp_stall_incidents`, `arp_stall_duration_display` | `arp_stall_incidents` (20 newest) |
| `interception_off_json`, `interception_off_duration`, `turn_interception_off(conn, duration, *, client_ip)`, `turn_interception_on(conn, *, client_ip)`, `record_interception_off_refusal` | interception turned off from the dashboard over `common/interception_off.py`, in one transaction with its Events row (source `interception`); the caller checks the admin password. On Overview, an off shows as filtering `turned_off` (warn), after `fail_open` and `stale` but before `degraded`, since nftables-manager reports `stopped` while off |
| `get_nic_baseline`, `reset_nic_baseline`, `nic_loss`, `format_loss_rate` | NIC counters (`common/nic_health.py`); baseline stored as one JSON setting `nic_health_baseline`; loss judged as a share of packets (`NIC_LOSS_WARN_RATIO` 0.1%, `NIC_LOSS_BAD_RATIO` 1%, only past `NIC_LOSS_MIN_PACKETS` 100,000) |
| `device_view` | the status file from `device_performance` |
| `sni_router_stats_url(browser_host)`, `sni_router_live_stats(conn)` | sni-router's stats page (port 8404) and the backend counters the controller copies into settings |
| `health_view(conn, *, browser_host)` | every card as explicit keys, plus `summary` |
| `health_summary(view)`, `health_counts(conn)` | one plain status per part (`filtering` (when the controller has failed open, by its `still_intercepting`: `nothing_filtered`, `fail_open` = the last rules still apply, or `maybe_unfiltered` when it isn't known; instead of those, `router_changed` while arp-worker refuses a router with another MAC; `fail_open` when only nftables-manager or sni-router has: those keep what they last applied), `dns`, `dns_pinning`, `arp_stalls`, `report_log`, `category_lists` (`none`, `full`, `downloading` for 15 minutes after a restore's request, `empty`), `nic`, `poller`, `device`, `ipv6`, `tuning`, `safety_checker` (`not_needed` while no phone is scanned, `running`, `stopped`, `left_out`; the last two amber)) with tone `ok`/`warn`/`bad`/`off`; counts for `/meta` (built from `_summary_source()`, which skips sni-router's live stats and Technitium's health check) |
| `_dns_json(conn, *, check_reachable)` | the DNS server card; only `health_view` asks Technitium (2 s timeout) |

`services/dns_pinning.py`: `PinBlocking(conn)`: `set_device()`, `set_user()` (the blocking switches; the notice says whether the household check is on), `expected_view()`, `add_expected()`, `remove_expected()` (the allow-list, validated by `parse_network()` and stored by `canonical()`); `RowStatus(conn).of(device_ip, dst_ip)`: `expected`, `blocked` (from a device in the policy's `pin_enforce` now) or `recorded`, for `dns_pinning_view()`'s rows and `counts`. Tests: `tests/test_dns_pinning_blocking.py`.

`services/nic_live.py` `NicLiveMonitor(conn)`: `turn_on()` (409 `health.nic_live.no_collector` without a running poller; sets `nic_live_until` an hour ahead), `turn_off()` (keeps the rows), `summary()` for the Overview and `/meta` (no rows), `view()` for the Network card (`chart`: the newest 30 minutes; `lossy`: every stored second with losses, newest first, at most 500, each `flagged` by `flagged_seconds()`). The rows come from `dashboard/nic_live_recorder.py`. Tests: `tests/test_nic_live.py`.

Tables: writes settings `dns_pinning_mode`, `nic_health_baseline`, `nic_live_until`, `nic_live_started_at`; reads `interception_runtime`, `access_log`, `arp_stall_incidents`, `dns_unpinned`, `device_bindings`, `devices`, `settings`. Non-database inputs (status files and sni-router's files) are described in [side-services.md](side-services.md) and [../server/host-services.md](../server/host-services.md). Callers: `webapi/meta`, `webapi/health`. Tests: `tests/test_api_health.py`, `tests/test_health_summary.py`.

### `technitium.py`

The dashboard's handle on Technitium's loopback API: `TechnitiumEndpoint`, read from the environment. `url` (`http://127.0.0.1:<TECHNITIUM_API_PORT>`, 5380 when unset or not a port), `token_file` (`TECHNITIUM_API_TOKEN_FILE`, default `/auth/api-token`), `client(timeout)`: a `TechnitiumClient` reading that file, or `None` while it holds no usable token (`technitium_client.read_token()`), so nothing is asked without one. `HEALTH_CHECK_TIMEOUT` 2 s. The token stays inside the client. Tests: `tests/test_dns_health.py`.

### `dns_health.py`

The DNS server card. `DNS_DIR` (tests point it at a temp folder), `TONES`, `DnsServerCard(check, configured, controller_up)` (`.state()`, `.to_json()`), `DnsHealthView(conn, now=None)` (`.to_json(*, configured, reachable, controller_up)`, `reachable(client)`). States: the problems of [../server/technitium.md](../server/technitium.md#health-and-statistics), plus `not_running` without the controller, `token_missing` when the token file can't be read while the controller runs (amber, after the server's own problems), `skipped_regex` and `events_dropped`. Reads setting `dns_policy_version`, `/config/dns/status.json`, `policy.json`'s time. Tests: `tests/test_dns_health.py`.

### `dns_activity.py`

Activity's DNS activity section. `report_view(conn, f, client)` → `{traffic, household}`: `traffic` is `traffic_figures.TrafficFigures(conn, f).to_json()`; `household` is `HouseholdNames(client, f.period).view()` (the top `TOP_NAMES` (10) names and blocked names and `cached_entries` from `get_stats_between`, starting no earlier than `STATS_DAYS` (30, Technitium's `maxStatFileDays`) ago: `partial` when cut, `{available: false, reason: "too_old"}` when the period ended before), or `{available: false, reason}` (`not_configured` without a usable token, `unreachable` otherwise) instead of an error. `StatsRows` reads the reply's rows defensively. `clear_cache(client)` → notice `report.dns_cache.cleared`; 503 `report.dns_cache.not_configured` / `.unreachable`. Tests: `tests/test_dns_activity.py`.

### `dns_explain.py`

`DnsExplain(conn, lookup=None)`: `.view(args)` → the view for `GET /dns/explain`; `.answer(request, client)` → the parsed answer (`dns_list_check` uses it). `ExplainRequest.from_args()` (400s), `ExplainClient.of()` (404/409; a device's address is the one it holds at home, else its tunnel peer's), `ExplainLookup(port).ask()` (TCP to `127.0.0.1:DNS_PORT`, 3 s, a plain IPv4 socket; `from_env()` reads `DNS_PORT`), `ExplainText.parse()`, `RuleFeature.of()` (the rule-shape table in [Check a name](../features/check-a-name.md#which-feature-wrote-a-rule)), `ExplainView.build()`; `DNS_DIR` is a module attribute for tests. Reads only.

### `site_check.py`

`PersonSiteCheck(conn, user_id, now=None).view(site)`: for each of the person's devices, `kid_home.SiteCheck.decide(host)`, the decision the Kids Dashboard shows, so there is no second copy of the rules. Devices that agree share an answer. It adds:

- `rule`: the schedule, category, site, person, device, household pause, filter lists or integration that decided it.
- `unsure`: the device has no address now, at home or in the tunnel (`no_address`) or the DNS App didn't answer (`no_answer`; not asked again for the other devices), so the lists weren't checked; or nobody signed in on the device yet (`signing_in`, only where the rules let the site through).
- `inside`: on a page-by-page site that opens, how many of its own pages are allowed, or the integration that decides.
- `allow` (`AllowOffer`): how the person can be given the site: on the site's own rule (`site`), on its Always Allow entry (`entry`), with a new entry (`new`), or through the entry's group (`group`, which the page opens instead). `site` is the name the blocking category lists, which can be a parent of the one asked about, and `category` that category. A name with a rule of its own is always given on that rule, as Always Allow is ignored for it. `None` for a pause, a no-internet schedule, a missing certificate and what an integration decides, where no grant helps.

A category over `matching.MAX_SCOPED_CATEGORY_DOMAINS` is put to the DNS App, which lets any matching Always Allow entry lift it. Reads only: nothing reaches Activity or a count. Tests: `tests/test_site_check.py`.

### `dns_list_check.py`

`FilterLists(conn, client_ip).block(host)` → a `ListBlock` (`category` with the category's name, or `safety_filter` for a filter list) or `None` for anything else (OptiGate's own rules, which `site_policy` explains, SafeSearch, allowed), from the explain query for the caller's address (an unknown device when it has none) and the name's A lookup, waiting at most `TIMEOUT` (2 s). After one failure it raises `FilterListsUnavailable` without asking again. `consulted` is always true.

### `person_devices.py`

`PersonDevices(conn).by_user()`: each person's devices with `bump_eligible`, for the Children part of an integration's page.

### `recent_denials.py`

`RecentDenials(conn, client_ip, since).for_block_page()`: the refusal `/blocked` is about ([routes.md](routes.md#public-routes)).

### `report.py`

Activity: filters, the activity query, and approving or dismissing a blocked row.

| Name | Does |
|---|---|
| `ReportFilters.from_args(conn, args, now=None)` | `target` (wins over legacy `user=<username>`; a vanished target shows everything), `status`, `period` (`time_range.TimeRange.from_args()` in the household zone: `range`, `from`, `to`, or the old `days`), `show_routine`, `show_native_blocks`; `where()` is the one WHERE clause every query uses, the chart included |
| `totals()`, `hidden_counts()`, `retention()`, `activity_bars()` | parts of the page's answer: totals summed from the bars; rows the two switches keep out of this view under the other filters (a switch that is on counts 0); null, or where the period reaches back past `SHORT_RETENTION_DAYS` (routine lookups and filter-list blocks) and `LONG_RETENTION_DAYS` (everything), from `dns_report_sync`'s prune; allowed and blocked per bar of `f.period.bars()`, one grouped query folded in Python |
| `rows_by_id(conn, ids)`, `pending_view(conn)` | log rows as JSON in the order asked; the outstanding requests, for Home |
| `row_json`, `ACCESS_LOG_REASON_LABELS` (the canonical reason list, checked against `report.json`), `UNAPPROVABLE_REASONS`, `DNS_REASONS` | row shape; `approvable` = blocked and not in `UNAPPROVABLE_REASONS` |
| `BlockSources(conn).of(row)` | What blocked a row, by name: `{kind, name}` with `kind` `category` or `filter_list`, else null. The name is the row's `block_source`. A `dns_hard_deny`/`dns_tier_denied` row stores no cause, so a category that lists the site today is looked up, once per site (`matching.category_blocking`); none for a site with its own bump or splice row. To add a reason: add it to `ACCESS_LOG_REASON_LABELS` and to `report.json` `reasons` |
| `traffic_figures.TrafficFigures(conn, f).to_json()` (`services/traffic_figures.py`) | The `traffic` part of `dns_activity.report_view` (`GET /report/dns-activity`). `unwanted {count, regular, pct}`: lookups the household's filter lists blocked, as a share of every lookup the household's rules did not block (`allowed` + `unwanted`; `own_rule` and `system` are in neither side). `own_rules {count}`: `own_rule` lookups plus the proxy's blocks in `PROXY_RULE_REASONS` from `access_log` (one row per 5 minutes for a repeat; rows a child only asked about are left out). `bars` (the period widened to whole UTC hours, `f.period.widened_to_hours()`, in bars never shorter than an hour; `from` is the first hour counted and `unit` the bar size), `by_rule` (top 8: `category` with its name, `site`, `crunchyroll`, `youtube`), `top_unwanted` (top 8 hosts, from `access_log`), `hours` (24 local hours, allowed and blocked lookups), `lookups {count, allowed, unwanted, own_rules, system}` (DNS lookups only; each bar also carries `lookups` and `blocked`), `devices` (top `DEVICE_LIMIT` (10) by lookups, with blocks; unknown addresses and removed devices are one row with `device_id` null). Follows `f.target` and `f.period` only: a person is the devices that are theirs today (`_devices()`), and `status` and the two switches change nothing. Nothing before `counted_from` (the first counted hour) is included, so the proxy's blocks are never shown alone. To count another proxy reason as a household rule, add it to `PROXY_RULE_REASONS` |
| `ReportFilters.who()` | The `access_log` condition for the chosen person, group or device, shared by `where()` and the traffic figures |
| `resolve_series_names(conn, rows)` | Crunchyroll titles: the row, then `user_shows`, then at most `SERIES_TITLE_LOOKUP_CAP` (12) `cr_api.series_title()` calls; results written back to `access_log`. YouTube rows (`yt_*` reasons) are skipped, and an id with no title waits 10 minutes in `missed_titles` before it is asked for again |
| `approve(conn, log_id, scope, widen_to="")` | returns `Approved(notice)`, `ReviewPath(domain_id, prefill_path)`, `ConfirmWiden(host, parent, categories, label, label_kind)` or `InAllowlistGroup(group_id, notice)` |
| `covering_category_parents(conn, host)` | parent domains a small category blocks literally (an exact-host allow can't lift those) |
| `dismiss_request(conn, log_id)` | clears the request flag, grants nothing |

`approve()` in order:

1. Unknown row -> 404 `report.approve.not_found`; scope not in `APPROVE_SCOPES` (`user`, `device`, `global`) -> `bad_scope`.
2. Reason in `UNAPPROVABLE_REASONS` -> `unapprovable`, before the pending flag is touched.
3. Missing subject -> `no_user` / `no_device`.
4. The pending flag is cleared and committed on its own (later refusals leave it cleared).
5. A row with `series_id` -> a show approval for the kid, or every user for `global`; `device` -> `show_needs_person`.
6. `path_not_allowed` -> `ReviewPath` with the path minus its query (never auto-saved); a vanished domain -> 404 `domain_gone`.
7. A DNS-tier reason (`DNS_REASONS`: `dns_category_deny`, `dns_native_filter_deny`, `dns_hard_deny`, `dns_tier_denied`) on a bump-mode domain -> `bump_site`.
8. A DNS-tier reason with no Domains row -> an Always Allow entry scoped to the subject (`ConfirmWiden` when a parent category rule would keep blocking it, `InAllowlistGroup` when the pattern belongs to a group; both keep the request pending).
9. Anything else -> a domain grant (an unknown domain is created in splice mode).

`approve()` doesn't check `allowed` itself: the `approvable` flag on each row (blocked, reason not unapprovable) is what keeps an allowed row out of it. YouTube rows store the video id in `series_id`, so an allowed `yt_unapproved_play` row posted anyway would reach the show branch in step 5.

Tables: writes `access_log` (`approval_requested_at`, `series_name`), `user_shows`, `domains`, `user_domains`, `device_domains`, `adguard_allowlist`, `user_/device_adguard_allowlist`; reads `devices`, `users`, `allowlist_groups`, `categories`, `category_domains`, `settings`. Callers: `webapi/report`. Tests: `tests/test_api_report.py`, `tests/test_i18n_server_codes.py::test_every_report_reason_has_an_english_label`. Reason values: [../database/schema.md](../database/schema.md).

### `activity.py`

The Activity page's answer over `report.py`'s filters. `activity_view(conn, f)` is `GET /report`.

| Name | Does |
|---|---|
| `SiteGroups(conn, f).newest()` | one row per site (or show), person or device, and verdict, over the whole period: the newest log row of each group with `times` and `devices`, the `GROUP_LIMIT` (200) newest groups, and how many there are |
| `SiteGroups(conn, f).times(log_id)` | the log rows of that row's group, the `TIMES_LIMIT` (200) newest, and how many there are |
| `TopSites(conn, f).all()` | the `TOP_SITE_LIMIT` (20) sites with the most rows: how many were blocked, whose they were, whether each may have opened for them (`may_open`: also looks at the allowed rows the filters hide, through the deduplicating index; an ordinary lookup counts only when the DNS server is what blocked), and the row to allow a site from that one person tried and that never opened |

Every other query reads the period's rows through the `ts` index; `+domain` keeps SQLite from picking the deduplicating one instead, which is far slower here. Tests: `tests/test_activity.py`.

### `settings.py` and the `settings_*.py` cards

The Settings page, the SSL-Bump CA, backup/restore and the credential OptiGate hands to sni-router. Nothing here returns a password hash, a stored secret (the YouTube API key, the alert keys, ...), the session secret or the CA key in plain form; a full backup carries them only encrypted. `webapi/settings.py` builds one `SettingsPage(conn, ca_paths)` per request and calls the card it needs.

| Class (module) | Does |
|---|---|
| `SettingsPage` (`settings.py`) | wires every card below on one connection; `view()` is everything the page shows except the troubleshooting status |
| `CaAudit`, `CaPaths`, `CaPair`, `CaStore`, `PrivateFile` (`settings_ca.py`) | `CaAudit.refused()` writes the Events row for a CA change refused for a wrong admin password; `CaPair.problem()` runs the `openssl` checks (X.509, `CA:TRUE`, keyCertSign, unencrypted key, matching public keys), reading the two extensions with `openssl x509 -ext` so a subject that spells them can't pass; `CaStore` has `info()`, `current()`, `holds()`, `replace()` (the previous pair kept as timestamped `.bak` files, `-2`, `-3` added within one second; both new files staged, then renamed key first), `upload()` (`CA_UPLOAD_MAX_BYTES`) and `regenerate()`, which refuses `/`, `+`, `\` and control characters in the subject (`CA_SUBJECT_UNSAFE`); `PrivateFile.write()` writes keys 0600 from creation. Squid reads the CA only at start, so both notices are warnings (`CA_CERT_RESTART_NOTICE`) |
| `BackupExport`, `BackupAudit` (`settings_backup.py`) | `BackupExport.zip(kind, passphrase)`: `common/backup.py`'s JSON export as `config.json` (no usable secret); a `full` backup adds `secrets.enc`, the stored secrets and CA pair sealed by `common/secret_envelope.py` under the passphrase (at least `BACKUP_PASSPHRASE_MIN_LENGTH`). `BackupAudit.downloaded()` and `.refused()` write the Events rows (source `backup`) |
| `BackupRestore`, `OpenedBackup`, `SealedSecrets` (`settings_restore.py`) | `common/backup.py`'s JSON export as `config.json` (no usable secret); a `full` backup adds `secrets.enc`, the stored secrets and CA pair sealed by `common/secret_envelope.py` under the passphrase. `OpenedBackup.read()` opens the envelope (`SealedSecrets`) first (a wrong passphrase restores nothing) and is a full replace; the CA half is validated separately, a changed admin login revokes every session. `BackupRestore.preview()` reads the file the same way and returns the integration switches the restore would flip and which managed phones it keeps or cuts off, with a token (a hash of the file and those lists), writing nothing; `BackupRestore.restore()` given a `preview_token` restores nothing unless it still matches, and records each household switch it flips on the Events page. When any category downloads its list, the notice ends with `settings.restore.categories_downloading`: the restore emptied those lists and asked the controller to download them again. [Backup secrets and encryption](../security/backup-encryption.md) |
| `AdminLogin` (`settings_accounts.py`) | `password_matches()` is the admin-password confirmation a backup download needs; `update(username, password, *, keep_token)`: username without `:` or control characters; a blank password keeps the hash; a new password revokes every other session |
| `StartupSecrets` (`settings_accounts.py`) | run once at dashboard start: `encrypt()` a stored secret still in plain text (not while a controller is running, which may be an older image); `leftover_first_run_passwords(environ)` names the first-run password variables still set in the environment. [Stored secrets and first-run passwords](../security/stored-secrets.md) |
| `FilteringSettings` (`settings_filtering.py`) | `update(safesearch_enabled, block_page_mode, safesearch_engines=None)`: `safesearch_enabled`, `safesearch_engines` (checked against `safesearch_table.shared()`, stored in table order; `None` keeps the choice), `block_page_mode` (`redirect` or `terminate`; anything else refused, never defaulted to the certificate-needing mode); every check runs before the first write |
| `OptiGateRewrite` (`settings_filtering.py`) | the troubleshooting address `<prefix>.home`: `status_view()` is `{status, host, address}`, `status` `live`, `dns_down` (the DNS server has a problem or the controller isn't running) or `no_dashboard_url` (`DASHBOARD_URL` gives no plain IP); local state only, no network call |
| `ResolverCard` (`settings_dns.py`) | `update(*, mode, forwarders, protocol, dnssec_validation, backup)`: the resolver choice through `dns_resolver.ResolverSettings` (codes `settings.resolver.*`, fields mapped to `mode` / `forwarders` / `protocol` / `backup`), saved in one transaction, notice `settings.resolver.saved` with the apply follow-up; `view()` adds the matching preset and every preset |
| `ProtectionsCard` (`settings_dns.py`) | `update(*, aaaa_filter, rebinding, rebinding_allowed)`: `common/dns_protections.ProtectionSettings` validates and saves the three settings in one transaction; the notice carries `apply_note()` |
| `CatalogCard` (`settings_cards.py`) | `refresh()` (`category_catalog_sync.sync_category_catalog`); `set_region_specific()` (setting `show_region_specific_categories`) |
| `LocalNetwork`, `NetworkCard` (`settings_cards.py`) | `LocalNetwork(raw).value`: canonical space-separated IPv4 CIDRs (one bad token saves nothing); `NetworkCard.update()` saves the five network settings in one transaction; `run_sweep()` writes the sweep "run now" timestamp |
| `HouseholdCard` (`settings_cards.py`) | `update()`: `household_time_zone` and `optigate_hostname_prefix` (a DNS label, `OPTIGATE_PREFIX_RE`), then says when the name follows (the next DNS policy, with `dns_apply.apply_note()`), or what stops it (`saved_pending`) |
| `StaleDevicesCard` (`settings_cards.py`) | `set_days()` and `cleanup()`: the outdated-device threshold and its cleanup (exactly `devices.stale_devices()`) |

Settings keys written: `admin_username`, `admin_password_hash`, `safesearch_enabled`, `safesearch_engines`, `block_page_mode`, `dns_upstream_mode`, `dns_forwarders`, `dns_forwarder_protocol`, `dns_dnssec_validation`, `dns_backup_resolver`, `dns_aaaa_filter`, `dns_rebinding_protection`, `dns_rebinding_allowed`, `show_region_specific_categories`, `local_network`, `network_sweep_enabled`, `network_sweep_interval_minutes`, `arp_stall_detector_enabled`, `snat_enabled`, `network_sweep_run_now_requested_at`, `household_time_zone`, `optigate_hostname_prefix`, `device_stale_days`. Also writes `admin_sessions` (revocation), `devices` (cleanup) and, on restore, every table `common/backup.py` covers. Callers: `webapi/settings`, `webapi/reauth` (`AdminLogin.password_matches`); `dashboard.py` at startup (`StartupSecrets`). Tests: `tests/test_api_settings.py`, `tests/test_settings_classes.py`.


### `local_names.py`

System > Settings > Names for things at home. Rows reach devices through `controller/dns_policy.py` and the DNS plugin, only while the interception profile runs, so add and delete notices carry `dns_apply.apply_note()`.

| Class, method | Does |
|---|---|
| `LocalNames(conn).view()` | rows by name, `optigate_hostname`, and `optigate_address` from `DASHBOARD_URL` |
| `LocalNameInput(name, answer).entry` | the `LocalName`, lower case, trailing dots dropped, checked with `common/dns_local_names.py`; `local_names.bad_name`, `.bad_answer`, `.ipv6`. |
| `LocalNames(conn).add(name, answer, note="")` | refuses OptiGate's hostname (`reserved`), a self or covered alias (`self`) and a listed name (`duplicate`, 409, checked inside the insert's transaction) |
| `LocalNames(conn).delete(name_id)` | `local_names.deleted` with the name; 404 `local_names.not_found` |

Tables: `dns_local_names`. Callers: `webapi/local_names`. Tests: `tests/test_api_local_names.py`.

### `technitium_versions.py`

System > Settings > DNS server version. Reads only settings (the controller mirrors the versions volume into them); writes the switch request and the Check for versions press.

`TechnitiumVersions(conn)`; each catalog row is a `VersionRow`.

| Method | Does |
|---|---|
| `view()` | the list from `technitium_versions` with what runs, what is built and how it is trusted, the job, the last switch, whether the controller runs |
| `request_switch(version, from_source=False, by="admin")` | checks the version against the list and what runs, refuses while a switch runs (a request the controller hasn't taken yet, for example while it is stopped, is replaced), stores a `VersionRequest` (with Build from source, never for `bundled`) in one transaction; the notice says whether the controller will act |
| `request_check()` | stores `technitium_versions_check_requested_at` |

`dns_health.DnsHealthView.to_json()` adds `technitium` (`VersionStatus.health_json()`). Callers: `webapi/technitium_versions`. Tests: `tests/test_technitium_versions.py`, `tests/test_api_technitium_versions.py`.

### `youtube.py`

Integrations > YouTube: the household switch, the API key, quota settings, who is switched on, approvals, the block list, kids' requests, "Sync now" and usage. API only. The end-to-end story is [../features/youtube.md](../features/youtube.md).

| Function | Does |
|---|---|
| `view(conn)` | `enabled`, `api_key_set` (never the key), `key_check` (`yt_api.KEY_CHECK.last()`), `watch_url`, settings and their limits, `people` (with each device's `bump_eligible`), `channels` (each with `older_videos` from `_older_videos()`: `complete` once both kinds' `yt_channel_backfill` rows are done, `limit` when the rest stopped at `yt_channel_video_limit`, otherwise `loading`), directly approved `videos`, `requests` (100, pending first), `unwatched` (reconciles first), `blocked`, `sync`, `required_domains` (the embed domain) |
| `pending_request_count(conn)` | for `/meta`; 0 while the switch is off |
| `usage(conn)` | units and searches for the Pacific-time quota day, 14 days of history by purpose, the last failed call |
| `set_api_key` (checked with one 1-unit `videos` call; a rejected key restores the previous one and its check), `clear_api_key`, `update_settings` (`SETTING_FIELDS`, ranges from `yt_policy.INT_SETTINGS`) | |
| `set_enabled(conn, enabled)` | needs a key to turn on; writes `yt_enabled` and calls `yt_policy.sync_embed_domain()` in one transaction; on asks for a sync |
| `update_person(conn, user_id, *, enabled, include_shorts, search_enabled, search_daily_limit)` | refused while the switch is off; `users.youtube_stage` = `curated` or `NULL`; re-syncs the embed domain |
| `add_channel(conn, text, access, content=None)`, `add_video` | parse the pasted link/handle/ID (`yt_urls`), look it up on YouTube before the transaction, refuse anything blocked, upsert and set the scope (`_apply_access`). `add_channel`'s `content` (a `CHANNEL_CONTENT` key) sets `include_videos`/`include_shorts` in the same write as the approval, so a Shorts-only channel never shows its regular videos in between; `None` keeps the channel's setting. `add_video` probes Shorts when the API can't tell |
| `set_channel_access`, `set_channel_content` (`CHANNEL_CONTENT`: `videos`, `both`, `shorts`), `remove_channel`, `set_video_access`, `remove_video`, `remove_approvals` | a removed video keeps its cached row; a removed channel's videos stay until pruned |
| `block(conn, kind, text)`, `unblock(conn, kind, target_id)` | the household block list beats every approval: blocking removes approvals (a channel's videos too) and declines pending requests; a well-formed ID is blocked even when YouTube is unreachable |
| `add_search_bonus` | extra live searches for today only (`yt_search_bonus`, `yt_search_bonus_day`), capped at `MAX_SEARCH_DAILY_LIMIT` (100) |
| `keep_unwatched` | `youtube_audience.keep()` |
| `decide_request(conn, request_id, action, *, note, access, content)` | `decline`, or `approve_channel` / `approve_video` through `add_channel` / `add_video` (scope defaults to the requester; `content` is passed to `add_channel`), then marks the request answered |
| `request_sync` | sets `yt_sync_run_now_requested_at` for `controller/yt_sync.py` |

Tables: writes `settings` (`yt_api_key`, `yt_enabled`, `yt_quota_daily_limit`, `yt_search_quota_daily`, `yt_sync_interval_hours`, `yt_search_retention_days`, `yt_sync_run_now_requested_at`), `users` (YouTube columns), `domains` (the embed domain row), `yt_channels`, `yt_channel_users/groups/devices`, `yt_videos`, `yt_video_users/groups/devices`, `yt_blocked`, `yt_requests`, `yt_unwatched`; reads `yt_searches`, `yt_api_calls`, `yt_search_items`, `devices`, `groups`. Callers: `webapi/youtube`, `webapi/meta`. Tests: `tests/test_api_youtube.py`.

### `watch_viewer.py`, `curated_requests.py`, `youtube_watch.py`, `youtube_audience.py`, `youtube_assets.py`

The Watch page's shared viewer and per-integration checks, kids' requests over a request-table spec (shared with the admin side), the kid-facing Watch page's logic, kids' removals with the admin's "nobody watches these" list, and OptiGate's copy of YouTube's player scripts. Documented function by function in [watch-backend.md](watch-backend.md). Callers: `dashboard/watch_page.py` (watch, assets) and `services/youtube.py` (audience). Tests: `tests/test_watch_viewer.py`, `tests/test_curated_requests.py`, `tests/test_watch_api.py`, `tests/test_youtube_audience.py`, `tests/test_youtube_assets.py`.

## Gotchas

- **`conn.commit()` does not make anything atomic.** Connections are autocommit, so each statement is already committed; only `db.transaction(conn)` groups statements, and it cannot nest. Guard: `tests/test_api_schedules.py::test_update_refusals_change_nothing`, `tests/test_api_domains.py::test_a_deleted_device_leaves_no_domain_behind`.
- **Keep `text` and the server.json entry saying the same thing.** The SPA shows the server.json translation and falls back to `text` only for an unknown code, so a wording change usually means editing both. Guard: `tests/test_api_users.py::test_bad_url_keeps_the_legacy_example`, `tests/test_i18n_server_codes.py::test_every_server_message_code_has_an_english_translation`.
- **A code must be a literal for the i18n test to see it.** `services/youtube._existing()` raises two literal codes instead of an f-string for this reason. Guard: `tests/test_i18n_server_codes.py::test_the_scan_finds_the_codes_it_is_meant_to_find`.
- **A level-error `Notice` is still a success response.** Bulk syncs, imports and pauses report "nothing happened" as `level="error"` with HTTP 200 and a red toast; don't raise `ServiceError` for those, or the partial work looks rolled back. Guard: `tests/test_api_categories.py::test_first_sync_problems_still_add_but_say_so_in_red`.
- **An admin-entered MAC is trusted on purpose.** `add_device` and `import_csv` leave `is_authenticated` at its schema default of 1; "fixing" that locks out browser-less devices. Guard: `tests/test_api_devices.py::test_add_trusts_a_typed_mac_and_normalizes_it`.
- **"Go online without signing in" only skips the login.** `devices.bypass_login` and `update_device` never set `ignored`, which is chosen in the assignment. Guard: `tests/test_api_devices.py::test_bypass_only_skips_the_login`, `::test_bypass_quick_action_never_ignores_and_keeps_an_existing_assignment`.
- **Pausing an ignored device does nothing, so it is refused.** BYPASS outranks QUARANTINE (`common/policy_class.py`); `pause_device` and `pause_group` answer a level-error notice instead of a false "Paused.". Guard: `tests/test_api_devices.py::test_pause_is_refused_for_ignored_and_ignore_mode_group_devices`, `tests/test_api_groups.py::test_pause_is_refused_in_ignore_mode_and_skips_ignored_members`.
- **The household pause must not cut off the admin.** `pause_all` exempts the caller's own active device (found by `client_ip`), which only works when `request.remote_addr` is the real client. Guard: `tests/test_api_devices.py::test_pause_all_keeps_the_admins_own_device_and_excludes_ignored`.
- **A category of any size can be blocked for anyone.** The OptiGate DNS App matches each category's hashed set per client, so neither the category services nor the schedule services refuse a large one. Over `MAX_SCOPED_CATEGORY_DOMAINS` a category works like a filter list (`yields_to_bypass`, no block page), and `controller/dns_rules.CategoryScopeBypassRules` gives an embedded player's hosts to the lifted devices it applies to. Guard: `tests/test_api_categories.py::test_a_category_over_5000_domains_can_be_blocked_for_one_person`, `::test_bulk_access_scopes_categories_of_any_size`, `tests/test_api_schedules.py::test_a_schedule_for_some_people_keeps_a_category_of_any_size`, `integrations/twitch/tests/test_twitch_categories.py::test_a_large_list_blocked_only_for_the_kid_gives_the_kid_the_bypass`.
- **Deleting a category must tombstone its name.** Otherwise the seed brings a starter category back on the next proxy start. Guard: `tests/test_api_categories.py::test_delete_and_bulk_delete_tombstone_the_names`.
- **Subscription URLs are fetched server-side, unattended.** `validate_subscription_url` is the SSRF guard for IP literals and `localhost`; hostname-to-private resolution is only caught at fetch time. Guard: `tests/test_api_categories.py::test_private_subscription_urls_are_refused`.
- **Regexes are checked the way they are used.** `parse_domain_pattern` compiles the pattern wrapped by `matching.domain_suffix_regex_body()` and refuses features a linear-time engine lacks, because the DNS App skips (fails open on) a rule its non-backtracking engine refuses. Guard: `tests/test_api_domains.py::test_regex_checks`.
- **A domain with its own Domains row can't be in Always Allow.** That row controls both tiers; `add_entry` refuses with `allowlist.add.has_domain_row`, and Activity grants the domain instead. Guard: `tests/test_api_allowlist.py::test_refusals`, `tests/test_api_report.py::test_a_dns_block_of_a_curated_splice_site_grants_the_domain`.
- **A grouped Always Allow entry has no scope of its own.** The group decides; per-entry access is refused and Activity answers `in_allowlist_group`. Guard: `tests/test_api_allowlist.py::test_grouped_entry_access_is_refused`, `tests/test_api_report.py::test_pattern_in_an_allowlist_group_keeps_the_request`.
- **Approval from Activity must not lift a bump site's DNS block.** A DNS-tier Always Allow entry would hand a non-bump device the whole site unfiltered. Guard: `tests/test_api_report.py::test_bump_site_is_refused`.
- **Unapprovable reasons are checked before the request flag is cleared.** Otherwise a kid's request vanishes for something no grant fixes. Guard: `tests/test_api_report.py::test_unapprovable_keeps_the_request_pending`.
- **A schedule save replaces targets and windows in one transaction.** A target deleted since the page loaded used to switch the schedule off half-way; `category_ids=None` keeps the categories. Guard: `tests/test_api_schedules.py::test_null_category_ids_keep_the_categories_and_an_empty_list_clears_them`.
- **An override must name a subject the schedule already targets.** Forcing an unassigned schedule turns nothing on and holds back every other schedule the subject has, bedtime included, so an override also ends when its schedule stops covering the subject. Guards: `tests/test_api_overrides.py::test_not_assigned`, `tests/test_api_schedules.py::test_a_child_taken_off_a_schedule_gets_their_bedtime_back`.
- **The YouTube integration must change nothing while it is off.** `set_enabled(False)` removes the embed domain row but keeps approvals and per-person choices; `update_person` is refused while off. Guard: `tests/test_api_youtube.py::test_turning_the_integration_off_undoes_everything_but_keeps_choices_and_approvals`, `::test_switching_a_person_on_creates_the_embed_domain_and_off_removes_it`.
- **The block list beats every approval.** `add_channel`, `add_video` and request approvals refuse a blocked item (`youtube.blocked.unblock_first`); blocking removes existing approvals and declines waiting requests. Guard: `tests/test_api_youtube.py::test_blocking_a_channel_removes_its_approvals_declines_requests_and_refuses_approving`.
- **A new `dashboard/*.py` module imported by a service must be copied into the image.** The image is flat; a missing module only shows as a crash-looping container. Guard: `tests/test_dashboard_dockerfile.py::test_every_local_dashboard_module_that_is_imported_is_copied_into_the_image`.
