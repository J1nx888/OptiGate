# Dashboard overview

The Flask application in `dashboard/`: what runs inside the dashboard container, how a request travels through the app, how admins authenticate, and where new code belongs. Read it before changing anything under `dashboard/`; the URL-by-URL reference is [routes.md](routes.md), the admin API is [api.md](api.md).

**Source:** `dashboard/dashboard.py`, `dashboard/admin_sessions.py`, `dashboard/spa_host.py`, `dashboard/watch_page.py` (registration only), `dashboard/services/ui_links.py`, `dashboard/dev_server.py`, `dashboard/e2e_server.py`, `dashboard/Dockerfile`, `dashboard/requirements.txt`, `dashboard/static/`, the `dashboard` service in `docker-compose.yml`

**Related:** [routes.md](routes.md), [side-services.md](side-services.md), [api.md](api.md), [services.md](services.md), [../frontend/overview.md](../frontend/overview.md), [../security/overview.md](../security/overview.md)

## At a glance

- One Python process (`python3 dashboard.py` → `main()`) in the `optigate-dashboard` container: `network_mode: host`, runs as Debian's `proxy` user (uid 13), only extra capability `NET_BIND_SERVICE`.
- The Flask `app` is served by waitress on `127.0.0.1:8788` (compose sets `DASHBOARD_HOST`/`DASHBOARD_PORT`). The LAN-facing port 8787 belongs to the `dashboard-tls` HAProxy front, which terminates HTTPS and forwards here.
- The same process runs the block-page server on `:80` and the landing page behind `kids-tls` on `127.0.0.1:8789` (both only when `DASHBOARD_URL` is set), the captive portal on `:3131`, and twelve background daemon threads; see [Processes and threads](#processes-and-threads).
- One Flask app, six URL spaces: the admin app at `/app/` (the React SPA in `spa/`, served by `spa_host.py`) and the JSON API it calls at `/api/v1` (`dashboard/webapi/`); a handful of public routes and old-address redirects in `dashboard.py`; the kid-facing Watch page at `/watch` (`watch_page.py`); the Kids Dashboard at `/kids` (`kids_page.py`, [../frontend/kids-app.md](../frontend/kids-app.md)); and the OptiGate app's API at `/managed/api/v1` (`managed_api.py`). The last three are reached only through `kids-tls` on port 443 (`kids_front.py`).
- The server-rendered classic interface, its form posts and its HTTP Basic sign-in were removed in 2.0. Its page addresses still redirect to the same pages in the admin app ([routes.md](routes.md#old-classic-addresses)).
- Business logic lives in `dashboard/services/`; the API is a thin layer over it.
- Data: the shared SQLite file (`OG_DB_PATH`, default `/config/optigate.db`) through `db.get_conn()`. `db.init_db()` and `bootstrap_admin()` run once, at import time.
- Admin authentication: a server-side session (`og_session` cookie) created by `POST /api/v1/auth/login` against the `admin_username` / `admin_password_hash` settings. After five failed sign-ins within 60 s from one client IP, further attempts get 429, even with the right password.
- Every POST/PUT/PATCH/DELETE passes `_reject_cross_origin_writes()` (Origin/Referer host check); API writes also need JSON (or a multipart upload) and the session's `X-CSRF-Token`. Every response carries `X-Frame-Options: DENY` and a `frame-ancestors 'none'` CSP; HTML is `Cache-Control: no-store`.
- The runtime image is flat (`/app`): each top-level `dashboard/*.py` module is copied by name in `dashboard/Dockerfile`.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add an admin feature, field or page | `dashboard/services/<area>.py`, `dashboard/webapi/<area>.py`, `spa/src/pages/` | [api.md](api.md), [services.md](services.md), [../frontend/pages.md](../frontend/pages.md); English text for every new notice/error code in `spa/src/i18n/locales/en/server.json` (`tests/test_i18n_server_codes.py`); `tests/test_api_<area>.py` |
| Fix a business rule | `dashboard/services/<area>.py` | [services.md](services.md); `tests/test_api_<area>.py` (pure helpers: `tests/test_service_helpers.py`) |
| Add a top-level module under `dashboard/` | the module, plus the `COPY dashboard/... /app/` line in `dashboard/Dockerfile` | `tests/test_dashboard_dockerfile.py` |
| Start a new background thread or server | a `start()` function in its module, called from `main()` in `dashboard/dashboard.py` | the Dockerfile COPY line; [side-services.md](side-services.md); the table in [Processes and threads](#processes-and-threads) |
| Change admin authentication | `dashboard/webapi/auth.py`, `dashboard/webapi/guards.py`, `dashboard/admin_sessions.py`, `dashboard/webapi/sign_in_limits.py`; `_ADMIN_SIGN_IN_LIMITS` and `_log_failed_admin_login()` in `dashboard/dashboard.py` | [../security/overview.md](../security/overview.md); `tests/test_api_auth.py` |
| Change response headers (framing, CSP, caching) | `_no_store_html()` in `dashboard/dashboard.py`; `SPA_CSP` in `dashboard/spa_host.py`; `WATCH_CSP` in `dashboard/watch_page.py` | `tests/test_api_foundation.py::test_every_kind_of_response_forbids_framing`, `::test_pages_of_the_new_interface_are_never_cached_but_static_files_can_be` |
| Change the cross-origin write check | `_reject_cross_origin_writes()` | `tests/test_api_foundation.py::test_cross_origin_write_is_blocked_by_the_existing_origin_check`, `::test_same_origin_and_origin_less_writes_pass_the_origin_check`; `tests/test_public_routes.py::test_request_approval_from_another_site_is_refused` |
| Change the bind address, port or proxy trust | `main()` and `_waitress_options()`; the `dashboard` environment block in `docker-compose.yml` | `tests/test_dashboard_tls_front.py`; [../server/dashboard-tls.md](../server/dashboard-tls.md), [../server/deployment.md](../server/deployment.md) |
| Seed a new first-run setting | `bootstrap_admin()` | classify the key in `common/backup.py` (`SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS`; `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`); [../database/schema.md](../database/schema.md) |
| Change where an old classic address leads | `dashboard/services/ui_links.py` | `tests/test_classic_redirects.py`, `tests/test_ui_links.py`; [routes.md](routes.md#old-classic-addresses) |
| Change the PWA files | `dashboard/static/sw.js` (bump `CACHE`), `dashboard/static/manifest.webmanifest`, `service_worker()` | `tests/test_public_routes.py`, `tests/test_classic_redirects.py::test_the_installed_app_opens_at_root` |
| Add a Python dependency | `dashboard/requirements.txt` | it must install from a wheel (no C compiler in the dev/CI sandbox); CI installs this file for the tests |
| Change the local launchers | `dashboard/dev_server.py`, `dashboard/e2e_server.py` | [../testing/overview.md](../testing/overview.md); `spa/` Playwright config if the e2e port or seeds change |

## Processes and threads

Everything below runs in the one dashboard process. `main()` starts them in this order, after `logging.basicConfig(level=logging.INFO)`.

| Component | Entry | Listens on / writes | Cadence | Started when |
|---|---|---|---|---|
| Admin web app | `main()` → `waitress.serve(app, **_waitress_options(host, port))` | `127.0.0.1:8788`, 8 worker threads | per request | always |
| Block-page server | `block_page_server.start(host="0.0.0.0", port=80)` | `0.0.0.0:80`, thread `block-page-server` | per request | `DASHBOARD_URL` is non-empty |
| Landing page behind kids-tls | `block_page_server.start_behind_front()` | `127.0.0.1:8789` (`LANDING_FRONT_PORT`), for `https://optigate.home/` | per request | `DASHBOARD_URL` is non-empty |
| DNS event reader | `dns_report_sync.DnsReportLoop().start()` | thread `dns-report-sync` → `access_log`, `device_bindings.last_seen_at`, `traffic_counts`; deletes `/config/dns/events/*.jsonl` and `/config/dns/counts/*.jsonl` | every 5 s (first run 5 s after start); pruning hourly | always |
| Captive portal | `captive_portal_server.start(host="0.0.0.0", port=3131)` | `0.0.0.0:3131`, thread `captive-portal-server` | per request | unless `CAPTIVE_PORTAL_DISABLED` is non-empty |
| Category catalog refresh | `category_catalog_sync.start()` (a `common/` module) | thread `category-catalog-sync` → `category_catalog` | at start, then every 24 h | always |
| Diagnostic poller watch | `diagnostic_poller_status.start()` | thread `diagnostic-poller-status` → `system_events` | at start, then every 60 s | always |
| NIC live recorder | `nic_live_recorder.start()` | thread `nic-live-recorder` → the live NIC counters, from `/diagnostics-log` | every 2 s, recording only while live NIC monitoring is on | always |
| Host tuning watch | `host_tuning_status.start()` | thread `host-tuning-status` → `system_events` | at start, then every 60 s | always |
| Device performance watch | `device_performance.start()` | thread `device-performance` → `system_events` | at start, then every 60 s | always |
| IPv6 watch | `ipv6_watch.start()` | thread `ipv6-watch` → `system_events` | at start, then every 60 s | always |
| Schedule coverage | `schedule_coverage.start()` | thread `schedule-coverage` → `system_events` | at start, then every 10 min | always |
| Alert sender | `alert_sender.start()` | thread `alert-sender` → Web Push to the children's devices | every 20 s | always |
| Safety sweep | `safety_sweep.start()` | thread `safety-sweep` → deletes findings after 14 days, retries refused pushes | every 5 min | always |
| Safety transcriber | `safety_transcriber.start()` | thread `safety-transcriber` → hands `safety-worker` one job at a time through `/safety-jobs` | every 10 s | always |
| Dashboard HTTPS certificate | `dashboard_tls.start(CA_CERT_PATH, CA_KEY_PATH)` | thread `dashboard-tls-cert` → `/tls/dashboard.pem` | at start, then every 5 min | always |

- Every thread is a daemon thread that opens its own SQLite connection lazily on its own thread (sqlite3 connections are single-thread) and logs and retries a failed cycle; nothing in this table can stop the process. The loops run on `common/periodic.py`'s `PeriodicTask.in_background()`, which always runs the first round.
- Each module's inputs, outputs and failure handling: [side-services.md](side-services.md). The catalog refresh belongs to `common/category_catalog_sync.py`: [../backend/common-library.md](../backend/common-library.md).

```text
LAN browser ──:8787 HTTPS (plain HTTP redirected, except /ca-cert)──> dashboard-tls (HAProxy)
                                                                         │ 127.0.0.1:8788, X-Forwarded-For/-Proto
                                                                         v
                                                       waitress (8 threads) ──> Flask app
Device sent here by the DNS App's answer, or visiting optigate.home ──:80──> block_page_server
PREAUTH device, plain HTTP redirected by nftables ──:3131──> captive_portal_server
```

## Module map

| Path | Role |
|---|---|
| `dashboard/dashboard.py` | The Flask `app`; request hooks (`_reject_cross_origin_writes`, `_no_store_html`); the public routes (`/sw.js`, `/ca-cert`, `/blocked`, `/blocked/request-approval`) and `BLOCKED_BODY`; the old-address redirects (`classic_page_moved()`); the login rate limiter; app assembly (API blueprint, `spa_host`, `watch_page`, `kids_page`); `bootstrap_admin()`; `main()` |
| `dashboard/services/` | Business logic: one module per area plus `access.py`, `result.py` (`Notice`, `ServiceError`), `pagination.py`, `timefmt.py`, `csvexport.py`, `backlinks.py`, `ui_links.py`. See [services.md](services.md) |
| `dashboard/webapi/` | The JSON API blueprint at `/api/v1` (`create_api_blueprint()`), its guards, error format and route modules. See [api.md](api.md) |
| `dashboard/admin_sessions.py` | Server-side admin sessions: the `admin_sessions` table and the `og_session` cookie |
| `dashboard/spa_host.py` | Serves the built admin app at `/app/` with `SPA_CSP` |
| `dashboard/watch_page.py` | The Watch page blueprint (`/watch`, `/watch/yt/<name>`, `/watch/api/v1/...`). See [watch-backend.md](watch-backend.md) |
| `dashboard/kids_page.py` | The Kids Dashboard blueprint (`/kids`, `/kids/api/v1/home`, the alerts routes and `/kids/push-worker.js`); its answers come from `services/kid_home.py` and `services/kids_alerts.py`. See [../frontend/kids-app.md](../frontend/kids-app.md) |
| `dashboard/block_page_server.py`, `dashboard/captive_portal_server.py` | Stdlib `ThreadingHTTPServer`s on ports 80, 3131 and (the landing page behind `kids-tls`) `127.0.0.1:8789` |
| `dashboard/kids_front.py` | `KidsFront`: the paths reachable on port 443 through `kids-tls`, and the app's own refusal of anything else arriving from it |
| `dashboard/ca_download.py` | `PublicCertificate`: the certificate blocks of a file, all that may be published of it. `CaDownload`: the CA certificate's path, file name and content type, shared by the app's `/ca-cert` and the port-80 server |
| `dashboard/dns_report_sync.py`, `dashboard/dashboard_tls.py`, `dashboard/diagnostic_poller_status.py`, `dashboard/host_tuning_status.py`, `dashboard/device_performance.py`, `dashboard/ipv6_watch.py`, `dashboard/schedule_coverage.py`, `dashboard/alert_sender.py` | Background threads (`start()`) and the helpers the Health, Schedules and Report views read; `alert_sender.py` sends alerts to the children's devices |
| `dashboard/dev_server.py`, `dashboard/e2e_server.py` | Local launchers; not copied into the image |
| `dashboard/static/` | `icons/`, `manifest.webmanifest`, `sw.js` |
| `common/*.py`, `common/data/` | Shared modules (`db`, `auth`, `matching`, `schedule_eval`, ...) flat-copied into `/app` next to `dashboard.py`. See [../backend/common-library.md](../backend/common-library.md) |

```text
dashboard.py ──> webapi/ ──> services/* ──> common/*.py (db, matching, schedule_eval, auth, ...)
     │                          └─> side modules (health → host watchers; settings → *_config_sync, admin_sessions;
     │                                            schedules/users → schedule_coverage)
     ├──> spa_host, watch_page, kids_page ──> services/youtube_watch, services/kid_home, ...
     ├──> side modules (start() threads and servers) ──> common/*.py
     └──> services/settings_accounts, settings_filtering (startup housekeeping), services/ui_links (old-address redirects)
```

- Nothing imports `dashboard.py` except the tests and the two launchers. `services/` never imports `dashboard.py` or `webapi/`.
- `webapi/` gets what only `dashboard.py` owns through `app.extensions["optigate"]`, a `webapi.context.Deps`: the login rate limiter, `_log_failed_admin_login`, the CA paths and the current-session lookup. The lambdas read module globals at call time, so a test's monkeypatch of `dashboard.CA_CERT_PATH` takes effect.
- Imports are bare (`import db`, `from services import users`), never `from common import db`: `sys.path.insert(0, str(Path(__file__).parent))` at the top of `dashboard.py` makes the flat `/app` layout work, and `tests/conftest.py` puts `common/` and `dashboard/` on `sys.path` the same way.

## App construction

Module import builds the whole app; `main()` only starts servers and threads.

1. `app = Flask(__name__)`; `app.config["MAX_CONTENT_LENGTH"] = ADMIN_MAX_BODY_BYTES` (8 MB; a larger body is refused with 413). The restore routes and the app upload raise their own limit, `KidsFront` lowers it to 1 MB on the kids' paths, and dashboard-tls and kids-tls refuse the same sizes before waitress stores a body; waitress's own `max_request_body_size` is the app upload's limit. `KidsFront().guard(app)` goes first, ahead of every other hook.
2. Hooks: `_reject_cross_origin_writes` (`before_request`), `_no_store_html` (`after_request`).
3. The public routes, then one `classic_page_moved` rule per old classic page address.
4. `app.extensions["optigate"] = api_context.Deps(...)`, then `app.register_blueprint(webapi.create_api_blueprint())` and `api_errors.install_app_handlers(app)` (JSON 404/405 under `/api/`, Werkzeug's HTML pages elsewhere).
5. `spa_host.register(app)` adds `/app/` and `/app/<path:subpath>`; `watch_page.register(app)` and `kids_page.register(app)` add their blueprints.
6. `db.init_db()` (schema and migrations, once per process), then `bootstrap_admin()`. There is no `app.secret_key`: nothing uses Flask's signed `session`.

`create_api_blueprint()` and `watch_page.create_blueprint()` build a fresh Blueprint on every call because the tests `importlib.reload(dashboard)` per test, and Flask refuses to register an already-registered blueprint twice.

## Request lifecycle

```text
dashboard-tls ──> waitress worker thread
   1  trusted-proxy rewrite: remote_addr <- X-Forwarded-For, scheme <- X-Forwarded-Proto (from 127.0.0.1, one hop)
   2  app before_request: KidsFront guard, _reject_cross_origin_writes      (every URL space)
   3  blueprint before_request: webapi.guards._guard  |  watch_page _guard
   4  view: API view | spa_host.spa | Watch / Kids view | public route | old-address redirect
         (reading a body over the path's limit raises 413)
   5  blueprint after_request: webapi.guards._no_store (Cache-Control: no-store)
   6  app after_request: _no_store_html
   7  teardown: webapi.context.close_conn | watch_page _close
```

| Hook | Registered in | Applies to | Does |
|---|---|---|---|
| `_reject_cross_origin_writes` | `dashboard.py`, `before_request` | every request | For POST/PUT/PATCH/DELETE: if `Origin` (else `Referer`) is present and its host differs from `request.host`, returns `403` with the plain body "Cross-origin request blocked.". A request with neither header passes. |
| `guards._guard` | `webapi/guards.py`, blueprint `before_request` | `/api/v1/*` | Method allowlist, JSON-or-multipart bodies for writes, session required (except `api.auth_login`), `X-CSRF-Token` on writes. See [api.md](api.md). |
| `_guard` | `watch_page.py`, blueprint `before_request` | `/watch/api/v1/*` | Writes must be JSON and carry `X-OptiGate-Watch: 1`, else `403 watch.bad_request`. See [watch-backend.md](watch-backend.md). |
| `_no_store` | `webapi/guards.py`, blueprint `after_request` | `/api/v1/*` | `Cache-Control: no-store` on every API response. |
| `_no_store_html` | `dashboard.py`, `after_request` | every response | `text/html` → `Cache-Control: no-store, must-revalidate` + `Pragma: no-cache`; always `X-Frame-Options: DENY`; `Content-Security-Policy` set to `frame-ancestors 'none'` only if the view didn't set its own (`setdefault`). |
| `close_conn` | `webapi/__init__.py`, blueprint `teardown_request` | `/api/v1/*` | Closes the per-request connection from `webapi.context.conn()`. |
| `_close` | `watch_page.py`, blueprint `teardown_request` | `/watch*` | Closes `g.watch_conn`. |

Flask runs app-level `before_request` hooks before blueprint ones, and blueprint `after_request` hooks before app-level ones (app-level in reverse registration order).

### Database connections

- `get_db()` is `db.get_conn(durable=True)`: a new autocommit (`isolation_level=None`) connection with WAL, `busy_timeout=5000` and `foreign_keys=ON`, row factory `sqlite3.Row`. Schema setup is not repeated per connection. `dashboard.py` uses it for bootstrap, the failed-login event and `/blocked`.
- Multi-row writes use `db.transaction(conn)` (`BEGIN IMMEDIATE` … `COMMIT`, `ROLLBACK` on any exception) inside the service functions.
- The API and the Watch page use one connection per request, cached on `flask.g` and closed at teardown.

### Errors

- Under `/api/` and `/watch/api/v1/`, `webapi/errors.py` maps `ApiError`, `ServiceError`, `HTTPException` and any other exception to the JSON error format.
- Elsewhere an error is Werkzeug's HTML page (404, 405, 500).

## Authentication

Threat model, password hashing and session security are covered in [../security/overview.md](../security/overview.md); this is the mechanics. Sessions are the only admin sign-in: the classic interface's HTTP Basic auth went with it, and a Basic `Authorization` header opens nothing (`tests/test_api_auth.py::test_basic_auth_opens_nothing_even_with_the_right_password`).

### Sign-in and the rate limit

1. `POST /api/v1/auth/login` (`webapi/auth_routes.py`) with `{username, password}`. If `Deps.sign_in_limits` refuses the address (5 failures in 60 s) or the account (10 in 15 minutes, from any address; a browser with a valid `og_known_browser` cookie has its own 10 instead, `webapi/known_browser.py`), the answer is `429` with `Retry-After: 60` or `900`, before the body is read and without checking the password. The body is capped at 16 KB.
2. `sign_in_limits.start(client_ip, right_username=...)` counts the attempt before the password is checked, or answers the same `429` (the account counts only a guess that named the admin username). Then `auth.verify_admin_credentials()` against the `admin_username` and `admin_password_hash` settings (always runs the password check; constant-time username compare).
3. On failure: `attempt.failed()` (True when this one locked the account, which sends the alert), a warning log, and `_log_failed_admin_login()` writes a `system_events` row (source `dashboard_admin_login`, severity `error`, username truncated to 100 characters, never the password). The answer is `401` with no `WWW-Authenticate` header, so no browser prompt.
4. On success: `attempt.succeeded()` (only this address starts over; the account gets this one attempt back), a new session, the known-browser cookie, and the CSRF token in the body.

The guess that locks the account sends one alert (`services/sign_in_alert.AccountLockAlert`): an Events row and, when ntfy is set up, a push.

- `_ADMIN_SIGN_IN_LIMITS = AdminSignInLimits.standard()` lives in `dashboard.py` and reaches the API through `Deps.sign_in_limits`; every "enter your admin password again" check (`webapi/reauth.py`) counts against it too. It is in memory and resets on restart. The captive portal has its own limiters.
- A signed-out read (any API call without a session) never counts against the limit or logs an event.
- `client_ip` is `request.remote_addr`, the real client only because waitress trusts dashboard-tls's `X-Forwarded-For` (see [Gotchas](#gotchas)).

### SPA sessions: `admin_sessions.py`

| Item | Value |
|---|---|
| Cookie | `og_session`: random `secrets.token_urlsafe(32)`, `HttpOnly`, `SameSite=Strict`, `Path=/`, `Secure` when `request.is_secure`, `max_age` 7 days |
| Stored | only the token's SHA-256 (`token_hash`), a per-session `csrf_token`, timestamps, client IP, user agent (200 characters) |
| Lifetime | `IDLE_TIMEOUT` 12 h, `ABSOLUTE_LIFETIME` 7 days, `last_seen_at` written at most every `TOUCH_INTERVAL` (1 min); at most `MAX_SESSIONS` (50), the least recently seen dropped first; expired sessions are deleted on lookup and at every login |
| Created | `POST /api/v1/auth/login` (rotates: the browser's previous session is revoked) |
| Ended | `POST /api/v1/auth/logout`; `revoke_all(keep_token=...)` when the admin password changes (the admin who changed it stays signed in); every session when a backup restore changes the admin login |

- API writes need the session's `X-CSRF-Token` on top of the `SameSite=Strict` cookie and the Origin check.

### Bootstrap

`bootstrap_admin()` runs at import time and only fills settings that are absent (`db.set_setting_if_absent`), so it never overwrites an admin's later changes:

| Setting | Seeded from |
|---|---|
| `admin_username` | `DASHBOARD_USER`, else `admin` |
| `admin_password_hash` | `auth.hash_password(DASHBOARD_PASSWORD)`; if unset, a generated `secrets.token_urlsafe(12)` password is printed once to stderr (`docker compose logs dashboard`) |
| `local_network` | `LOCAL_NETWORK`, else `192.168.1.0/24` |
| `household_time_zone` | `HOUSEHOLD_TIME_ZONE`, only when the variable is non-empty |
| `safesearch_enabled`, `arp_stall_detector_enabled`, `snat_enabled` | `0`, `1`, `0` |

## The admin app and the old addresses

- The admin interface is the SPA in `spa/`, built into `spa_dist/` and served at `/app/` by `spa_host.py`; its data comes from `/api/v1`. Messages are localized from the services' notice codes (`spa/src/i18n/`). Details: [../frontend/overview.md](../frontend/overview.md).
- The classic interface (inline Jinja2 templates in `dashboard.py`, HTTP Basic sign-in, form posts) ran beside it while the SPA was built, and was removed before 2.0 with Basic auth and the `ui_default` switch. The plan and the record are in `spa/`.
- Every old classic page address still answers, with a 302 to its page in the admin app ([routes.md](routes.md#old-classic-addresses)); `/` opens `/app/report`.
- The `ui_default` settings row can still be in an older database; nothing reads it, and backups leave it out (`EXCLUDED_SETTINGS`).

## Static assets and PWA

| File | Purpose |
|---|---|
| `dashboard/static/icons/` | `favicon.ico`, `apple-touch-icon.png`, `icon-192.png`, `icon-512.png` |
| `dashboard/static/manifest.webmanifest` | PWA manifest: `start_url` and `scope` `/`, `display: standalone` |
| `dashboard/static/sw.js` | Served at `/sw.js` (root scope) with `Cache-Control: no-cache` by `service_worker()`. Exists for installability: network-first for same-origin `/static/` only (cache `pp-static-v5`), never answers a navigation or a POST |

Flask's own `static` endpoint serves `/static/<path:filename>` without authentication. The admin app ships its own assets under `/app/assets/` (see [../frontend/overview.md](../frontend/overview.md)).

## Configuration

### Environment variables

| Variable | Read by | Default in code | Effect |
|---|---|---|---|
| `OG_DB_PATH` | `common/db.py` (`DB_PATH`) | `/config/optigate.db` | The SQLite file |
| `OG_CA_CERT_PATH` | `dashboard.py` (`CA_CERT_PATH`) | `/config/ssl_cert/ca_cert.pem` | `/ca-cert`, CA management, backups, HTTPS certificate issuance |
| `OG_CA_KEY_PATH` | `dashboard.py` (`CA_KEY_PATH`) | `ca_key.pem` next to the certificate | CA key; not set by compose |
| `OG_SPA_DIST` | `spa_host.spa_dist_dir()` (also `app.config["OG_SPA_DIST"]`) | `spa_dist/` next to `spa_host.py` (`/app/spa_dist` in the image) | Where the built SPA is |
| `OG_DASHBOARD_TLS_PATH` | `dashboard_tls.py` | `/tls/dashboard.pem` | The HTTPS certificate file for dashboard-tls |
| `OG_DIAGNOSTICS_DIR` | the four host watchers | `/diagnostics` | Directory of the host poller's reports |
| `DASHBOARD_HOST`, `DASHBOARD_PORT` | `main()` | `127.0.0.1`, `8787` | waitress bind; compose sets `127.0.0.1` and `8788` |
| `DASHBOARD_URL` | `main()`, `dashboard_tls`, `services/settings_filtering.py`, `services/settings_cards.py`, `common/yt_policy.py` | unset | Starts the block-page server; its host is the block-page IP the DNS App answers hard-denied names with and the `optigate.home` answer (must be a plain IPv4 for those), and a name in the HTTPS certificate |
| `SAFETY_CHECKER` | `services/safety_checker.SafetyChecker` | unset | `yes` when this box should have safety scanning's checker: a silent one then shows as stopped, otherwise as left out |
| `TECHNITIUM_API_PORT` | `services/technitium.TechnitiumEndpoint.url` | 5380 | Technitium's loopback API port |
| `TECHNITIUM_API_TOKEN_FILE` | `services/technitium.TechnitiumEndpoint.token_file` | `/auth/api-token` | Where Technitium's API token is (compose mounts `optigate_technitium_auth` read-only and doesn't set this). Without a usable token the DNS server card can't ask Technitium (`token_missing`) and the DNS activity card says "not configured" |
| `DASHBOARD_USER`, `DASHBOARD_PASSWORD` | `bootstrap_admin()` | `admin`, generated | First-run admin login only |
| `LOCAL_NETWORK` | `bootstrap_admin()` | `192.168.1.0/24` | First-run `local_network` only |
| `HOUSEHOLD_TIME_ZONE` | `bootstrap_admin()` | unset | First-run `household_time_zone` when non-empty; compose passes it blank when `.env` doesn't set it |
| `CAPTIVE_PORTAL_DISABLED` | `main()` | unset | Non-empty skips the captive portal; not passed through by `docker-compose.yml` |

Every variable's deployment meaning: [../server/deployment.md](../server/deployment.md).

### Settings keys the dashboard process reads

Configuration lives in the `settings` table, edited from Settings; the canonical list with types is [../database/schema.md](../database/schema.md).

| Key | Read by | Default when absent |
|---|---|---|
| `admin_username`, `admin_password_hash` | API sign-in | seeded |
| `household_time_zone` | Report, Schedules default zone, schedule coverage | `UTC` |
| `optigate_hostname_prefix` | `db.optigate_hostname()`: block-page server, HTTPS certificate names, rewrite | `optigate` (`.home` is fixed) |
| `block_page_mode`, `safesearch_enabled`, `local_network`, `network_sweep_enabled`, `network_sweep_interval_minutes`, `arp_stall_detector_enabled`, `snat_enabled` | Settings (enforced by other containers) | `terminate`, `0`, seeded, `1`, `60`, `1`, `0` |
| `device_stale_days`, `show_region_specific_categories` | Settings, Categories | unset, `0` |
| `household_paused_at`, `cr_resolver_last_error`, `sni_router_relay_problem` | Devices banner, Report banner, Health card | unset |

## Container image

`dashboard/Dockerfile` has two stages:

1. **`spa-build`** (`node:24-bookworm-slim`, pinned by digest): `corepack enable`, copy `spa/package.json`, `yarn.lock`, `.yarnrc.yml`, `.npmrc`, `yarn install --immutable`, copy `spa/`, `yarn build`. A type error fails the image build.
2. **Runtime** (`python:3.12-slim`, `WORKDIR /app`):
   - `pip install --require-hashes -r requirements.txt`: `flask`, `waitress`, `tzdata`, `cryptography`, `http-ece`, `py-vapid`, `segno` and their dependencies, each pinned by version and hash.
   - `COPY common/*.py /app/` and `COPY common/data /app/data` (OUI prefixes, category catalog seed).
   - One explicit `COPY` of the dashboard's top-level modules: `dashboard.py`, `ca_download.py`, `kids_front.py`, `kids_page.py`, `managed_api.py`, `block_page_server.py`, `captive_portal_server.py`, `dns_report_sync.py`, `dashboard_tls.py`, `diagnostic_poller_status.py`, `nic_live_recorder.py`, `host_tuning_status.py`, `device_performance.py`, `ipv6_watch.py`, `schedule_coverage.py`, `traffic_counts.py`, `spa_host.py`, `admin_sessions.py`, `watch_page.py`, `landing_page.py`, `alert_sender.py`, `safety_sweep.py`, `safety_transcriber.py`.
   - `COPY dashboard/services /app/services`, `dashboard/webapi /app/webapi`, `dashboard/static /app/static`, `dashboard/phone_setup /app/phone_setup` (the phone setup kit's scripts), `integrations/ /app/integrations/` (every integration folder, found by `common/integration_folders.py`), and `COPY --from=spa-build /spa/dist /app/spa_dist`.
   - apt (sources forced to HTTPS): `libcap2-bin` and `openssl` (the CA and certificate code shells out to `openssl`); `setcap cap_net_bind_service=+ep` on the real `python3` binary, because the compose capability alone doesn't reach a non-root process.
   - `/config` and `/tls` created and owned by `proxy`; `USER proxy`; `EXPOSE 8788 80 3131` (documentation only under host networking; 8789 is loopback and left out); `CMD ["python3", "dashboard.py"]`.

Compose service (`docker-compose.yml`): `network_mode: host`, `cap_add: [NET_BIND_SERVICE]`, `depends_on: [proxy]` (the proxy's entrypoint fixes `/config` ownership and creates the CA first). Volumes: `optigate_config:/config` (database and CA), `optigate_sni_router:/config/sni_router`, `optigate_dns:/config/dns`, `optigate_technitium_auth:/auth:ro`, `optigate_dashboard_tls:/tls`, `optigate_secrets:/secrets`, `/var/lib/optigate/diagnostics:/diagnostics:ro` and `/var/log/optigate:/diagnostics-log:ro`. Full service map: [../server/overview.md](../server/overview.md).

## Local development

| Launcher | Command | What it sets up |
|---|---|---|
| `dashboard/dev_server.py` | `python dashboard/dev_server.py` (repo root) | Puts `common/` on `sys.path`; defaults `OG_DB_PATH`, `OG_CA_CERT_PATH`, `OG_DASHBOARD_TLS_PATH` into `<tempdir>/optigate_dashboard_dev/`; a throwaway admin login (`DASHBOARD_USER`/`DASHBOARD_PASSWORD` defaults in the file); `127.0.0.1:8787`; `LOCAL_NETWORK=""`. Then calls `dashboard.main()`, so every thread and the captive portal start too (the catalog refresh reaches GitHub; the HTTPS certificate loop logs until a CA exists). |
| `dashboard/e2e_server.py` | started by `yarn e2e` in `spa/` | Fresh temp-dir database, `OG_SPA_DIST=spa/dist`, forced empty `LOCAL_NETWORK`, e2e-only admin login. Serves `dashboard.app` with waitress on `127.0.0.1:${E2E_PORT:-8799}` (4 threads) **without** calling `main()`: no threads, no block page, no captive portal, no network. Rows the API can't create: `E2E_SEED=watch` seeds the Watch data at start; `POST /e2e-only/seed/<report|old-device>` seeds per spec attempt; `POST /e2e-only/forget-failed-logins` clears the login limiter. These routes exist only in this launcher. |

- With `dev_server.py` running, `yarn dev` in `spa/` serves the SPA on `http://127.0.0.1:5173/app/` and proxies `/api` to port 8787. `/app/` on the Flask port answers 503 unless `OG_SPA_DIST` points at a build.
- Neither launcher is copied into the image.
- Tests import `dashboard` directly after pointing `db.DB_PATH` at a temporary file (fixtures `api_app`, `api_client` and `signed_in` in `tests/conftest.py`).

## Adding a route or endpoint

- **New admin functionality: an API endpoint and an SPA page.** Put the rule in a service function in `dashboard/services/<area>.py` (returning a `Notice`, raising `ServiceError` with a stable code), expose it in `dashboard/webapi/<area>.py` (see [api.md](api.md)), add English text for its codes to `spa/src/i18n/locales/en/server.json`, and build the UI in the SPA ([../frontend/pages.md](../frontend/pages.md)).
- **No new server-rendered admin pages.** A route in `dashboard.py` is only for something that must work without the admin app: a deliberately public route needs a comment saying why, like `/ca-cert` and `/blocked` have, and a test in `tests/test_public_routes.py`.
- Any new top-level module needs its Dockerfile `COPY` entry.

## Gotchas

- **A new top-level `dashboard/*.py` module must be added to the Dockerfile's explicit COPY line.** The image copies dashboard modules by name; a missing one only shows up as a crash-looping container (`ModuleNotFoundError`). Guarded by `tests/test_dashboard_dockerfile.py::test_every_local_dashboard_module_that_is_imported_is_copied_into_the_image` (scans `dashboard.py`, `services/`, `webapi/`) and `tests/test_host_tuning_status.py::test_dashboard_dockerfile_copies_every_dashboard_module_the_app_imports` (top-level imports of `dashboard.py`). A module imported only by another side module is not checked.
- **Importing `dashboard` has side effects.** It creates or migrates the database at `db.DB_PATH`, seeds settings, may print a generated admin password, and registers blueprints. Point `db.DB_PATH` somewhere safe before importing it, as the test fixtures do.
- **`request.remote_addr` is the real client only behind dashboard-tls.** `_waitress_options()` trusts `X-Forwarded-For`/`-Proto` from `127.0.0.1`, one hop, and clears untrusted proxy headers. The login rate limiter, the `/blocked` correlation, `request_approval` and the whole-house pause exemption all key on it; with `network_mode: host`, another local process could set those headers (accepted). Guarded by `tests/test_dashboard_tls_front.py::test_dashboard_trusts_forwarded_headers_only_from_the_local_front`.
- **The code default port 8787 collides with dashboard-tls.** In compose, `DASHBOARD_PORT=8788` and dashboard-tls owns 8787; `request.is_secure` (and so the session cookie's `Secure` flag) depends on the forwarded `X-Forwarded-Proto`. Guarded by `tests/test_dashboard_tls_front.py::test_compose_keeps_the_ca_key_out_of_dashboard_tls`.
- **The cross-origin check passes requests with neither `Origin` nor `Referer`.** A non-browser client has no ambient credentials to abuse. It runs before every blueprint, so it also covers `/api/v1`, `/watch/api/v1` and the public `/blocked/request-approval`. Guarded by `tests/test_api_foundation.py::test_same_origin_and_origin_less_writes_pass_the_origin_check` and `::test_cross_origin_write_is_blocked_by_the_existing_origin_check`.
- **Routes without their own CSP only get `frame-ancestors 'none'`.** `_no_store_html` uses `setdefault`, so the admin app and Watch keep their stricter policies. Guarded by `tests/test_api_foundation.py::test_every_kind_of_response_forbids_framing`.
- **The login rate limit is in memory.** It resets on a restart. Guarded by `tests/test_api_auth.py::test_sixth_attempt_within_a_minute_is_rate_limited_even_with_the_right_password`.
- **Don't hold a write transaction across a slow call.** `services/settings_accounts.AdminLogin.update()` commits before waiting up to 6 s for sni-router.
- **The browser time-zone auto-detect on Settings only runs while `household_time_zone` is absent.** A non-empty `HOUSEHOLD_TIME_ZONE` seeds the setting at first start, so the detect never runs; `setup.sh` writes the host's zone, and compose has no fallback so an install without it gets the detect. Guarded by `tests/test_api_settings.py::test_view_shape_and_defaults` and `tests/test_setup_script.py::test_household_time_zone_has_no_compose_fallback`.
- **`CAPTIVE_PORTAL_DISABLED` is not in the compose environment block.** Setting it in `.env` alone does nothing; it has to be added to the `dashboard` service's `environment`.
- **The service worker must never handle navigations, and must only list files that exist.** It intercepts same-origin `/static/` only; `cache.addAll()` fails the whole install on one 404. Change `CACHE` when the cached asset list changes. Guarded by `tests/test_public_routes.py::test_service_worker_is_revalidated_and_never_caches_navigations` and `::test_every_asset_the_service_worker_installs_exists`.
- **A new settings key must be classified for backups.** `common/backup.py` keeps an allowlist; an unclassified key fails `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`.
- **Every notice and error code a service returns needs English text in the SPA.** Guarded by `tests/test_i18n_server_codes.py`.
