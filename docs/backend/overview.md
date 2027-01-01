# Backend overview

The Python policy engine: the shared library in `common/`, the two Squid helpers in `proxy/`, the controller in `controller/`, and the seed data in `defaults/`. Read this before adding a module to `common/`, changing how a proxy decision is made, or touching anything more than one container imports.

**Source:** `common/`, `proxy/sni_helper.py`, `proxy/authz_helper.py`, `controller/`, `defaults/`, `proxy/Dockerfile`, `dashboard/Dockerfile`, `controller/Dockerfile`, `proxy/entrypoint.sh`, `tests/conftest.py`
**Related:** [Common library reference](common-library.md), [Squid helpers](proxy-helpers.md), [Controller](controller.md), [Seed data](seed-data.md), [Database schema](../database/schema.md), [Architecture overview](../architecture/overview.md)

## At a glance

- **Four parts.** `common/` (79 flat modules shared by every Python image), `proxy/sni_helper.py` and `proxy/authz_helper.py` (Squid `external_acl_type` helpers), `controller/` (the interception control loop, `interception` compose profile only), `defaults/` (starter data, written by the proxy container on every start).
- **One datastore.** Every process opens the same SQLite file directly: `db.DB_PATH`, from `OG_DB_PATH`, default `/config/optigate.db` on the `optigate_config` volume, WAL mode. The Go `nftables-manager` and `tunnel-manager` read and write the same file; there is no other IPC between Python processes.
- **No cache in the decision path.** Squid asks the helpers with `ttl=0 negative_ttl=0`, and every helper call re-reads SQLite, so a dashboard edit applies to the next connection with no reload.
- **`common/` is not a package.** Each Dockerfile flat-copies `common/*.py` next to its own modules; code imports bare names (`import db`), never `from common import db`.
- **Three interpreters.** The proxy image runs Debian 12's `python3` (3.11) with no pip; the dashboard and controller images run `python:3.12-slim`; CI runs 3.12.
- **Stdlib-only where the proxy can reach it.** Third-party packages exist only in `dashboard/requirements.txt` (flask, waitress, cryptography, tzdata and a few more) and `controller/requirements.txt` (pyroute2, tzdata).
- **Fail closed.** Malformed input, unrecognized request shapes, failed lookups and regex timeouts deny. The few deliberate exceptions are listed under [Fail-closed defaults](#fail-closed-defaults).
- **Logged proxy decisions carry a reason string** in `access_log`, written through `logging_util.log_access()` (some routine allows are never logged); admin-visible operational failures go to `system_events` (the Events page) through `system_events.log_event()`.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add or change a table or column | `common/db.py`: `SCHEMA` plus an idempotent check in `_migrate_locked()` | `common/backup.py` (`_ALL_TABLES` or `EXCLUDED_TABLES`, `tests/test_backup.py::test_every_table_is_backed_up_or_deliberately_excluded`), a `tests/test_db_*_migration.py`, [schema](../database/schema.md) |
| Add a settings key | the owning module, as a constant whose name ends in `_SETTING` | `common/backup.py` `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS` (`tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`), [schema](../database/schema.md) |
| Add a shared module | `common/<name>.py` (see [Adding a module to common/](#adding-a-module-to-common)) | `tests/conftest.py` `block_network` if it makes HTTP calls, [common-library.md](common-library.md), the runtime map below |
| Change the pre-decryption (SNI) decision | `proxy/sni_helper.py` | `tests/test_helpers_protocol.py`, [proxy-helpers.md](proxy-helpers.md) |
| Change the HTTP-layer decision | `proxy/authz_helper.py` `decide()` | `tests/test_helpers_protocol.py`, `tests/test_authz_youtube.py`, [proxy-helpers.md](proxy-helpers.md) |
| Add an `access_log` reason | the code that emits it | `dashboard/services/report.py` `ACCESS_LOG_REASON_LABELS` (and `UNAPPROVABLE_REASONS` if no grant can fix it), `spa/src/i18n/locales/en/report.json` (`tests/test_i18n_server_codes.py::test_every_report_reason_has_an_english_label`), the "Access-log reason values" table in [schema](../database/schema.md) |
| Change who a domain, allowlist entry, category or schedule applies to | `common/matching.py` `device_domain_reason()` and its siblings | `controller/dns_rules.py` (the same rules at the DNS tier), `tests/test_matching.py` |
| Change domain-pattern syntax | `matching.domain_suffix_regex_body()`, `matching.wildcard_to_pattern()` | `controller/dns_rules.py`, `controller/sni_router_sync.py`, `dashboard/services/patterns.py`, `tests/test_wildcard_patterns.py` |
| Change how a client IP becomes a device | `common/device_identity.py` | `tests/test_device_identity.py`, [devices and identity](../features/devices-and-identity.md) |
| Change starter data | `defaults/seed_defaults.py` | `tests/test_seed_idempotent.py`, [seed-data.md](seed-data.md) |
| Change the controller loop | `controller/main.py` | [controller.md](controller.md) |
| Change a Python base image | the image's Dockerfile | the interpreter table below; keep `common/` working on the oldest interpreter |

## Parts and where they run

| Part | Code | Runs in | Started by |
|---|---|---|---|
| Shared library | `common/*.py`, `common/data/` | proxy, dashboard, controller images | imported, never run directly |
| SNI helper | `proxy/sni_helper.py` | proxy container, `/opt/optigate/` | Squid, on demand, up to 10 processes per mode |
| HTTP-layer helper | `proxy/authz_helper.py` | proxy container | Squid, on demand, up to 20 children |
| Seed | `defaults/seed_defaults.py`, `defaults/ai_sites_seed.py` | proxy container, `/opt/optigate/defaults/` | `proxy/entrypoint.sh`, before Squid starts |
| Controller | `controller/*.py` | controller container (`interception` profile) | `python3 main.py`; see [controller.md](controller.md) |
| DNS plugin | `dns-plugin/` (C#; [dns-plugin.md](dns-plugin.md)) | technitium container, `/etc/dns/apps/OptiGate/` | Technitium, at every start (installed by `technitium/entrypoint.sh`) |

Every Python image gets every `common/*.py` (a glob `COPY`), so "where a module runs" means "who calls it". Direct callers by container:

| Module group | Modules | Proxy | Dashboard | Controller |
|---|---|---|---|---|
| Database | `db` | helpers, entrypoint, seed | everything | everything |
| Matching | `matching` | both helpers | `dashboard.py`, `dns_report_sync.py`, `schedule_coverage.py`, services (`allowlist`, `backlinks`, `categories`, `domains`, `patterns`, `report`, `schedules`) | `dns_rules.py`, `sni_router_sync.py`, `main.py` |
| Identity and devices | `device_identity`, `identity`, `policy_class` | both helpers (`device_identity`, which reaches `identity` for its self-heal) | captive portal, block page, the DNS App's Activity rows, Watch page (`device_identity`); YouTube services (`policy_class`) | discovery, rtnetlink listener, move verifier (`identity`); `policy_state.py`, `dns_rules.py` (`policy_class`) |
| Squid plumbing | `squid_helper`, `sent_path`, `logging_util`, `destination_check`, `dns_wire` | both helpers | `logging_util`: block page, Report back-fill, Watch page (searches and its unapproved-play self-check); `dns_wire`: Check a name (`services/dns_explain.py`) | none |
| Crunchyroll | `cr_urls`, `series_resolve`, `cr_api` | authz helper | `cr_api.series_title()` for show names | none |
| YouTube | `yt_policy`, `yt_urls`, `yt_api`, `yt_block` | authz helper (`yt_policy`, `yt_urls`, `yt_api.resolve_video`) | YouTube services, Watch page, `e2e_server.py` | `yt_sync.py`, `dns_rules.py` |
| DNS filtering | `technitium_client`, `technitium_alert`, `dns_layout`, `dns_status`, `dns_versions`, `hashed_set`, `filterlist_preprocess`, `filterlist_parser`, `filter_lists`, `safesearch_table`, `dns_local_names`, `dns_resolver`, `dns_protections`, `optigate_rewrite`, `allowlist_groups`, `blocklist_parser`, `category_fetch`, `category_catalog_sync`, `schedule_eval` | seed only (`category_catalog_sync.resolve_subscription_url()`) | `dashboard.py`, `dns_report_sync.py`, `schedule_coverage.py`, the catalog refresh thread, services (`allowlist`, `categories`, `dns_health`, `dns_activity`, `filter_lists`, `groups`, `overrides`, `schedules`, `settings`, `technitium`, `technitium_versions`, `users`) | `readiness.py`, `sni_router_sync.py`, `technitium_sync.py`, `dns_rules.py`, `dns_policy.py`, `dns_sets.py`, `filter_lists_sync.py`, `technitium_versions.py`, `technitium_switch.py`, `policy_state.py`, `main.py` (category fetch loop) |
| Operations | `auth`, `rate_limit`, `backup`, `system_events`, `sdnotify`, `haproxy_admin_client`, `nic_health`, `oui_lookup`, `atomic_file` | `system_events`, through `yt_api` (the quota event) | `auth`, `rate_limit`, `backup`, `system_events`, `nic_health`, `oui_lookup` | `system_events`, `sdnotify`, `haproxy_admin_client`, `atomic_file` |

Per-module detail and exact consumers: [common-library.md](common-library.md).

## Import model

`common/` has no `__init__.py`. Each image copies it flat:

| Image | `common/*.py` lands in | Own code beside it | `common/data/` |
|---|---|---|---|
| proxy (`proxy/Dockerfile`) | `/opt/optigate/` | `sni_helper.py`, `authz_helper.py` in the same directory; `seed_defaults.py`, `ai_sites_seed.py` in `/opt/optigate/defaults/` | not copied |
| dashboard (`dashboard/Dockerfile`) | `/app/` | the `dashboard/*.py` files named in the `COPY` line, `services/`, `webapi/`, `static/`, the built SPA in `spa_dist/` | `/app/data` |
| controller (`controller/Dockerfile`) | `/app/` | `controller/*.py`, copied after `common/` | `/app/data` |

How each entry point finds the modules:

| Entry point | `sys.path` handling |
|---|---|
| `proxy/sni_helper.py`, `proxy/authz_helper.py` | insert `/opt/optigate` (a no-op outside the container) |
| `defaults/seed_defaults.py` | insert the parent of `defaults/` (`/opt/optigate` in the image); `ai_sites_seed` is found as the script's own directory |
| `dashboard/dashboard.py` | insert its own directory (`/app`) |
| `dashboard/dev_server.py`, `dashboard/e2e_server.py` | insert `../common` (local runs only) |
| `controller/main.py` | insert `../common` only when that directory exists (a checkout); in the image the flat `/app` already works |
| `tests/conftest.py` | insert `common`, `proxy`, `dashboard`, `defaults`, `controller`, each at position 0, so `controller/` ends up searched first |

Consequences:

- **A module name must be unique across `common/`, `controller/` and `dashboard/`.** The flat copy means a same-named file silently replaces the other (the later `COPY` wins in an image; in tests `controller/` wins).
- **Editing any `common/*.py` invalidates all three images.** Rebuild them together. Because `dashboard`, `sni-router` and `controller` each list `proxy` under `depends_on`, `docker compose up -d --build dashboard` after a `common/` edit also recreates the now-stale `proxy` container, briefly restarting Squid.
- **`common/data/` exists only in the dashboard image.** `oui_lookup` and the `category_catalog` bootstrap in `db._migrate_locked()` read from it; elsewhere they find no file and quietly do nothing (see [seed-data.md](seed-data.md)).

```bash
docker compose build proxy dashboard controller   # every image that copies common/
docker compose up -d                               # recreate whatever changed
```

## Interpreters and dependencies

| Image | Base | Python | Third-party packages |
|---|---|---|---|
| proxy | `debian:bookworm-slim` + apt `python3` | 3.11 | none from pip: the image has none (apt installs only `squid-openssl`, `openssl`, `python3`, `python3-cryptography`, `ca-certificates`, `libcap2-bin`) |
| dashboard | `python:3.12-slim` (SPA built in a pinned Node stage) | 3.12 | `flask`, `waitress`, `tzdata`, `cryptography`, `http-ece`, `py-vapid`, `segno`, and their dependencies, each pinned by version and hash (`dashboard/requirements.txt`) |
| controller | `python:3.12-slim` | 3.12 | `pyroute2` (pure Python, rtnetlink parsing), `tzdata`, `cryptography`, pinned by version and hash (`controller/requirements.txt`) |
| tests / CI | `actions/setup-python` | 3.12 | `requirements-dev.txt` (`pytest`, `pytest-xdist`, `tzdata`, `pyyaml`, `cryptography`, `segno`), pinned by version and hash, plus `dashboard/requirements.txt` |

Why stdlib-only: the proxy image has no pip, and the dev and CI sandboxes have no C compiler. A third-party import anywhere the helpers or the seed reach makes that process die at import, which turns every decision through that ACL into a failure. The rest of `common/` keeps the same rule by convention (see the module docstrings of `common/auth.py` and `common/rate_limit.py`), so any module can later be imported by the proxy. The one exception is `cryptography`, which every image has (the proxy through Debian's `python3-cryptography`): `secret_envelope`, `stored_secrets` and `tunnel_key` import it inside their functions, never at the top, so a module that imports them still loads where it is never called. Any other third-party code is imported only from `controller/` and `dashboard/` modules.

Why 3.11 matters: CI and both other images run 3.12, so a 3.12-only construct in `common/` or `proxy/` passes every test and still crashes the Squid helpers. Avoid PEP 695 `type` statements and generic syntax, PEP 701 f-strings (the same quote character, or a backslash, inside a replacement field), and 3.12 library additions such as `itertools.batched`.

## Cross-cutting conventions

### Fail-closed defaults

| Situation | Outcome | Where |
|---|---|---|
| Helper input line with the wrong field count | `ERR` | `squid_helper.run()` |
| Exception inside a decision | `ERR`, message on stderr, loop continues | `squid_helper.run()` |
| Client IP outside the `local_network` setting | deny, `outside_lan` | `matching.ip_in_configured_lan()` (an empty setting disables the check) |
| Client IP with no active `device_bindings` row | deny (`not_authenticated` at the SNI layer, unlogged at the HTTP layer) | `device_identity.resolve_device()` |
| Crunchyroll URL that looks guarded but matches no known shape | `BLOCKED_SHAPE`, deny | `cr_urls.classify()` |
| Crunchyroll id with no positive cache history while the API is down | `None`, deny `resolution_failed` | `series_resolve.resolve_series_ids()` |
| YouTube id malformed, Short status unknown, or lookup failed | deny (`yt_blocked_shape`, treated as a Short, `yt_resolution_failed`) | `yt_policy.decide_video()` |
| Path regex runs longer than 0.5 s | no match, so the path is denied | `matching._search_with_timeout()` |
| `block_page_mode` holds anything but `redirect` | terminate, never decrypt | `sni_helper.handle_block_page()` |
| Plain-HTTP destination unverifiable | deny `address_unverified` | `destination_check.DestinationCheck.check()` |
| No admin account configured | login refused | `auth.verify_admin_credentials()` |

Deliberate exceptions, each documented in its module:

| Case | Behavior | Why |
|---|---|---|
| Domain with no `domains` row | allowed, `unconfigured_domain` | matches the DNS tier's default-allow; enabling SSL-Bump on a device must not turn its whole traffic into allow-list-only |
| `trusted` domain | allowed, never logged | bulk CDN traffic; the real decision happened on the earlier bumped request |
| YouTube playback-stats request | always allowed (an unapproved id is logged) | blocking stats doesn't stop playback; the embed page load is the gate |
| `access_log` write fails with "database is locked" | row dropped, verdict unchanged | logging must never turn an allow into a deny |
| `system_events` write fails | swallowed and logged to stderr | recording a failure must not kill the loop that failed |
| OUI data file missing | no vendor shown | display aid only |

One case fails open by accident rather than by design: a domain pattern that times out in `matching.find_domain()` counts as not matching (see [Gotchas](#gotchas)).

### Decision reasons

Every logged decision has a `reason` (`global_domain`, `domain_not_assigned`, `show_not_approved`, `yt_bad_referer`, ...). Activity page shows them, offers "Approve" for the fixable ones, and refuses it for the ones in `dashboard/services/report.py` `UNAPPROVABLE_REASONS`. `matching.device_domain_reason()` returns the reason string itself rather than a bool, so an allow row says which grant allowed it. The canonical list of values is the "Access-log reason values" table in [schema](../database/schema.md); the helper-emitted ones are explained in [proxy-helpers.md](proxy-helpers.md).

### Live reads, no cached verdicts

Nothing caches a decision. What is cached, and why it is safe:

| Cache | Lifetime | Holder |
|---|---|---|
| Compiled domain and path regexes, keyed by pattern text | process life (`functools.lru_cache`, 1024 and 2048 entries) | `matching` |
| Crunchyroll object id to series id | 30 days positive, 1 hour negative, in the `series_cache` table | `series_resolve` |
| Crunchyroll anonymous access token | its own lifetime minus 300 s | `cr_api.TokenManager` |
| Addresses seen for a hostname | 30 minutes, in memory, at most 5000 names | `destination_check` |
| YouTube video metadata | `yt_videos` table, refreshed by the catalogue sync | `yt_api`, `controller/yt_sync.py` |
| OUI vendor table | loaded once per process | `oui_lookup` |

### Connections and transactions

- `db.get_conn()` opens `sqlite3.connect(DB_PATH, timeout=5.0, isolation_level=None)` and sets `journal_mode=WAL`, `busy_timeout=5000`, `foreign_keys=ON` and `row_factory = sqlite3.Row`. It creates the parent directory if missing.
- `isolation_level=None` means autocommit: each statement commits alone. A multi-statement write uses `db.transaction(conn)` (`BEGIN IMMEDIATE` ... `COMMIT`, `ROLLBACK` on any exception) or an explicit `BEGIN IMMEDIATE`, which takes the write lock up front so check-then-act sequences can't race another process (`identity.record_binding()`, `device_identity.resolve_device()`'s self-heal, `db._migrate()`, `category_fetch.fetch_and_sync_category()`, `backup.restore_config()`).
- Connections never cross threads: the dashboard opens its own per request (`webapi.context.conn()` for the JSON API, closed at teardown), each Squid helper child holds one for its lifetime, and every background loop opens its own lazily on its own thread.
- `db.DB_PATH` is read at call time, so tests monkeypatch it and `controller/main.py` sets it from `--db-path`.
- Schema setup is `db.init_db()`: run `SCHEMA` (all `CREATE ... IF NOT EXISTS`), then `_migrate()` under `BEGIN IMMEDIATE`. It runs in `proxy/entrypoint.sh` (through `seed_defaults.main()` and again in the inline script), at `dashboard.py` import, in `controller/main.py`, and in some background loops. Controller tasks call `db.init_db_once()`, which skips a file this process already set up unless its `schema_version` changed. The Squid helpers never call it: Squid spawns them on demand, and a migration under the write lock would stall answers.

### Time and time zones

- Stored timestamps are `db.now_iso()`: UTC, whole seconds, `YYYY-MM-DDTHH:MM:SSZ`. Fixed width, so code compares them as strings; `db.iso_secs_ago(n)` produces cutoffs in the same format.
- A schedule is evaluated in its own IANA `time_zone` (`schedule_eval`), never the server's zone; a naive datetime is treated as UTC.
- The YouTube quota day is the Pacific date (`yt_api.quota_day()`), with a fixed UTC-8 fallback when the interpreter has no time-zone database.
- In-process expiry (rate limiting, remembered addresses, the Crunchyroll token) uses `time.monotonic()`.
- `zoneinfo` data comes from the `tzdata` package in the dashboard and controller images and in tests. The proxy helpers import none of the zone-dependent modules (`schedule_eval`, `yt_block`).

### Logging channels

| Channel | Written by | Read by |
|---|---|---|
| `access_log` | `logging_util.write_access()`: the Squid helpers (through `common/access_log_writer.py`), `dashboard/block_page_server.py`, `dashboard/dns_report_sync.py`, the Watch page | Report page; the `/blocked` page finds the newest denial by `ip_address` |
| `network_events` | `identity` (binding conflicts, held moves, auto-created devices) | database tooling only, no page; pruned after 90 days by `dashboard/dns_report_sync.py` |
| `system_events` | `system_events.log_event()` and `failure_recovery_callbacks()`; the controller loops, the dashboard, `identity`, `yt_api` | Events page |
| stdout / stderr | Python `logging` (one logger per module); helper exceptions printed by `squid_helper.run()` | `docker compose logs`; Squid's `cache.log` for helper output |

### Outbound clients

Every HTTP client in `common/` builds a module-level opener with `ProxyHandler({})` (`_OPENER`, plus `_PROBE_OPENER` in `yt_api`): proxy environment variables are ignored, so a helper never calls back through the Squid instance waiting for its verdict. Each has a timeout, a response-size cap and its own error type.

| Module | Talks to | Timeout | Size cap | Error |
|---|---|---|---|---|
| `cr_api` | Crunchyroll token and CMS endpoints | 5 s | 2 MiB | `ResolutionError` |
| `yt_api` | YouTube Data API v3; the `/shorts/` probe | 5 s; 3 s | 2 MiB | `YouTubeApiError` and subclasses |
| `category_fetch` | category subscription URLs | 20 s | 64 MiB per file, 256 MiB per include chain | `CategoryFetchError` |
| `category_catalog_sync` | GitHub API, through `category_fetch._fetch()` | 20 s | as above | `CategoryFetchError` |
| `technitium_client` | Technitium's HTTP API on `127.0.0.1` | 5 s | 4 MiB | `TechnitiumError` |
| `destination_check` | raw UDP DNS to Quad9 and AdGuard, or to Technitium's box listener (`127.0.0.153:53`) while Technitium answers the devices | 1.5 s per query | n/a | returns a verdict |
| `haproxy_admin_client` | sni-router's admin UNIX socket | 5 s | n/a | `HAProxyAdminError` |

The autouse `block_network` fixture in `tests/conftest.py` replaces `cr_api._OPENER.open`, `category_fetch._OPENER.open`, `yt_api._OPENER.open`, `yt_api._PROBE_OPENER.open`, `services.youtube_assets._OPENER.open` and `technitium_client._OPENER.open`; a test that exercises one of them must mock it explicitly.

## Adding a module to common/

1. Create `common/<name>.py` with a module docstring. Use only the standard library (`cryptography` only inside a function, as above); if the module needs another third-party package, it belongs in `controller/` or `dashboard/` instead.
2. Pick a name no file in `controller/`, `dashboard/` (or its `services`/`webapi` packages) uses.
3. No Dockerfile edit is needed: all three images copy `common/*.py` by glob. A data file under `common/data/` reaches only the dashboard and controller images; add a `COPY` to another Dockerfile if that image needs it. (`tests/test_dashboard_dockerfile.py` guards `dashboard/*.py` modules, not `common/`.)
4. Keep it importable on Python 3.11.
5. Take a `sqlite3.Connection` as the first argument instead of opening one; leave commits to the caller unless the module owns a whole write (then use `db.transaction()`).
6. For HTTP: a module-level `_OPENER` built with `ProxyHandler({})`, a timeout, a size cap, a module error type, and an entry in `block_network` in `tests/conftest.py`.
7. For a new settings key: a module constant ending in `_SETTING`, plus a decision in `common/backup.py` (`SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS`).
8. Tests in `tests/test_<name>.py`, using the `conn` fixture (a fresh database per test).
9. Document it in [common-library.md](common-library.md) and in the runtime map above, then rebuild every image.

## Adding a decision path end to end

The YouTube embedded-player check (`authz_helper._decide_youtube()`) is the worked example.

1. **Pick the tier.** DNS-level blocking belongs in a rule source in `controller/dns_rules.py` (see [controller.md](controller.md#adding-a-dns-rule-source)). The SNI layer sees only the hostname and must stay cheap. Path- and content-level rules belong in `authz_helper.decide()` and only apply to `bump`-mode domains on bump-enabled devices.
2. **Classify without I/O.** Put URL classification in a pure module (`cr_urls`, `yt_urls`): no network, no state, an enum of request kinds, and an explicit "blocked shape" kind for anything that looks guarded but isn't recognized.
3. **Decide over the database.** Put the policy in a module that takes `conn` and the resolved `devices` row and returns `(allowed, reason)` (`yt_policy.decide_video()` returns a `VideoDecision`). If a lookup may be needed, take it as an injected callable (`resolver=`) so the policy stays testable and the caller decides when network calls are allowed.
4. **Route by hostname, not `domains.kind`.** The `kind` CHECK allows only `generic` and `crunchyroll`; widening it means rebuilding `domains`, and that rebuild cascade-deletes every grant table row.
5. **Wire it into `decide()`** after `matching.device_domain_reason()` has authorized the domain, so the usual domain grant still gates it.
6. **New Squid field?** Add the format code before `%DATA` in the `authz_check` line of `proxy/squid.conf.template`, raise the field count passed to `squid_helper.run()` in `main()`, and add a defaulted parameter before `_data` in the handler. `tests/test_squid_conf_regressions.py::test_authz_helper_field_count_matches_squid_conf_template` checks the counts agree.
7. **Log every outcome** as an `AccessLogEntry` in the returned `Decision`, with `device_id` and `ip_address`, and a distinct reason per outcome; register the reason labels (see the table at the top).
8. **Fail closed** on malformed input and failed lookups, with bounded timeouts; cache lookups in SQLite, not in the helper process.
9. **Test** the pure module, the policy module, and `decide()` end to end with the `conn` fixture, in the style of `tests/test_authz_youtube.py`; then document the path in [proxy-helpers.md](proxy-helpers.md) and the feature doc.

## Gotchas

- **`from common import db` fails in every image.** The images are flat; only bare imports (`import db`) resolve both in containers and in tests.
- **CI cannot catch a 3.12-only construct.** The proxy runs Debian's Python 3.11 while CI and the other images run 3.12; no test runs the code on 3.11.
- **The proxy image has no pip.** A third-party import reachable from `sni_helper.py`, `authz_helper.py` or `seed_defaults.py` kills that process at import.
- **A `common/` edit restarts Squid when you rebuild the dashboard.** All three images contain `common/`, and `dashboard` depends on `proxy`, so Compose recreates `proxy` too.
- **`common/data/` exists only in the dashboard image.** `oui_lookup.vendor_for_mac()` returns `None` in the proxy and controller, and the `category_catalog` bootstrap only happens when the dashboard runs `init_db()`.
- **Never add a verdict cache to the helpers or raise their `ttl`.** "An edit applies to the next connection" depends on `ttl=0 negative_ttl=0` and live reads; no test checks the `ttl` values in `proxy/squid.conf.template`.
- **Squid helpers must not run `db.init_db()`.** The migration takes the write lock while Squid waits for an answer; `proxy/entrypoint.sh` runs it once before Squid starts. No test enforces this.
- **Logging must never change or delay a verdict.** A helper answers Squid first and queues its rows afterwards (`common/access_log_writer.py`). Guards: `tests/test_access_log_writer.py::test_a_log_failure_never_changes_a_verdict`, `::test_a_held_write_lock_does_not_delay_the_reply`.
- **`system_events.log_event()` commits the connection.** Called inside an open transaction it commits that transaction early and releases the write lock; keep it outside `db.transaction()` blocks. `identity._record_binding_locked()` currently calls it inside `record_binding()`'s `BEGIN IMMEDIATE` (device moved, new device), so the statements after it run in autocommit mode.
- **A regex timeout means "no match", which is not always a deny.** For a path rule it denies, but in `matching.find_domain()` a timed-out pattern makes that row look absent, so a hostname can fall through to `unconfigured_domain` (allowed). Admin-entered patterns are the only source of such regexes. Guard for the timeout itself: `tests/test_matching.py::test_find_domain_does_not_hang_on_catastrophic_backtracking`.
- **Widening a CHECK constraint means rebuilding the table.** `ALTER TABLE` can't change a CHECK; a rebuild of a parent table such as `domains` cascade-deletes its child rows under `foreign_keys=ON`. `_migrate_locked()` rebuilds `system_events`, `yt_requests` and `yt_searches` this way (`db._widen_check()`) only because nothing references them. Guard: `tests/test_system_events.py::test_migrate_widens_an_existing_pre_info_table_without_losing_data`.
- **Migrations must be idempotent and race-safe.** Every check in `_migrate_locked()` runs on every `init_db()` call, in several containers at once, under `BEGIN IMMEDIATE`. Guard: `tests/test_db_migration_concurrency.py::test_two_connections_racing_the_same_missing_column_never_crash`.
