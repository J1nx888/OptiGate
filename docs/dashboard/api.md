# Dashboard JSON API (`/api/v1`)

The JSON API the admin SPA (`/app/`) calls: its conventions (blueprint, guards, envelopes, validation, message codes) and every endpoint, grouped by `dashboard/webapi/` module. Read it before adding or changing an endpoint, or when an SPA call fails and you need to trace it to the server.

**Source:** `dashboard/webapi/` (23 modules), `dashboard/admin_sessions.py`, the API wiring in `dashboard/dashboard.py` (`app.extensions["optigate"] = Deps(...)`, `_ADMIN_LOGIN_LIMITER`, `_current_admin_session`, `MAX_CONTENT_LENGTH`, `_reject_cross_origin_writes`), `spa/src/api/` (`client.ts`, `errors.ts`, `types.ts`, `endpoints/*.ts`), `spa/src/i18n/locales/en/server.json`
**Related:** [Dashboard overview](overview.md) · [Services layer](services.md) · [Watch page backend](watch-backend.md) · [Classic routes](routes.md) · [Frontend overview](../frontend/overview.md) · [Security](../security/overview.md)

## At a glance

- One Flask blueprint named `api`, mounted at `/api/v1` (`webapi.API_PREFIX`) in the dashboard process (waitress on `127.0.0.1:8788`, behind dashboard-tls on `:8787`). `webapi.create_api_blueprint()` builds it fresh for every app from the 16 modules in `ROUTE_MODULES`.
- Route modules are thin: read the body with `webapi/payload.py`, call one `dashboard/services/` function, wrap the result with `webapi/responses.py`. Rules, wording and transactions live in the services ([services.md](services.md)).
- Auth is the `og_session` cookie backed by the `admin_sessions` table (`dashboard/admin_sessions.py`). Every endpoint except `POST /auth/login` requires it. It is the only admin sign-in: the classic interface's HTTP Basic auth was removed in SPA step 20c (2026-10-15), and a Basic header opens nothing.
- Writes (POST, PUT, PATCH, DELETE) also need the `X-CSRF-Token` header and a JSON body (`multipart/form-data` for the three upload endpoints). The app-wide Origin/Referer check runs before the API's own guard.
- Success bodies: `{"notice": ...}` for actions (201 for creates), a plain object for page and detail reads, `{"items": [...]}` or `{"items", "page"}` for lists. Failures: `{"error": {"code", "text", "params", "field"?}}` with a 4xx or 5xx status.
- `code` is a stable i18n key. Every code a service or webapi module can return needs English text in `spa/src/i18n/locales/en/server.json` (`tests/test_i18n_server_codes.py`).
- One SQLite connection per request (`webapi.context.conn()`), in autocommit mode, closed at teardown.
- No response contains a password hash, the AdGuard password, the Flask secret, a session token hash or the YouTube API key (`tests/test_api_no_secrets.py`). A backup ZIP carries password hashes; its other secrets are encrypted (full backup) or absent (configuration only).
- Every API response is `Cache-Control: no-store`. No CORS headers are ever sent.
- Request bodies over 64 MB are refused app-wide (413); upload endpoints have tighter caps.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add an endpoint to an existing area | the service function in `dashboard/services/<area>.py`, then a view inside `register()` in `dashboard/webapi/<area>.py` | `tests/test_api_<area>.py`; `spa/src/api/endpoints/<area>.ts`; new codes in `spa/src/i18n/locales/en/server.json`; this doc |
| Add a new API area | new `dashboard/webapi/<area>.py` with `register(bp)`; import it and append it to `ROUTE_MODULES` in `dashboard/webapi/__init__.py` | new `tests/test_api_<area>.py`; new `spa/src/api/endpoints/<area>.ts`; this doc |
| A service or webapi module imports a new top-level `dashboard/*.py` module | the module `COPY` line in `dashboard/Dockerfile` | `tests/test_dashboard_dockerfile.py` fails until it is copied |
| Change session lifetime, cap or cookie flags | `IDLE_TIMEOUT`, `ABSOLUTE_LIFETIME`, `MAX_SESSIONS`, `set_cookie()` in `dashboard/admin_sessions.py` | `tests/test_api_auth.py`; [../security/overview.md](../security/overview.md) |
| Change the login rate limit | `_ADMIN_LOGIN_LIMITER` in `dashboard/dashboard.py` (reaches the API through `Deps.login_limiter`) | `tests/test_api_auth.py` |
| Change method, content-type or CSRF rules | `dashboard/webapi/guards.py` | `tests/test_api_foundation.py`, `tests/test_api_auth.py`; security doc |
| Make an endpoint reachable without a session | `PUBLIC_ENDPOINTS` in `dashboard/webapi/guards.py` (blueprint-qualified name, e.g. `api.auth_login`) | a test proving it; security doc |
| Change the error envelope or status mapping | `dashboard/webapi/errors.py` | `ApiError.from()` in `spa/src/api/errors.ts` (also used by `spa/src/watch/api.ts`); `tests/test_api_foundation.py` |
| Add a body validator | `Body` in `dashboard/webapi/payload.py` | any new `validation.*` code in server.json |
| Add or reword a user-facing message | the `Notice` or `ServiceError` in the service | the English text in server.json (what the SPA shows) |
| Change page sizes | `LIST_PAGE_SIZE_OPTIONS`, `DEFAULT_LIST_PAGE_SIZE` in `dashboard/services/pagination.py` | `tests/test_api_categories.py::test_domains_page_size_and_page_are_sanitized`, `tests/test_api_devices.py::test_roster_pagination` |
| Add a field to a read | the service's dict builder (explicit keys) | the TypeScript interface in `spa/src/api/endpoints/<area>.ts`; never a secret |
| Add a GET that needs a query parameter | the webapi module | `SAMPLE_QUERY` in `tests/test_api_no_secrets.py` |
| Change upload or paste caps | `MAX_IMPORT_BYTES` (`webapi/devices.py`), `MAX_PASTE_CHARS` (`webapi/categories.py`), `CA_UPLOAD_MAX_BYTES` and `BACKUP_UPLOAD_MAX_BYTES` (`services/settings.py`), `MAX_CONTENT_LENGTH` (`dashboard/dashboard.py`) | the area tests |
| Change the sidebar badges (`GET /meta`) | `dashboard/webapi/meta.py` | `spa/src/api/endpoints/meta.ts`; the MSW default in `spa/src/test/msw/handlers.ts`; `tests/test_health_summary.py` |

## Module map

| Module | Role |
|---|---|
| `webapi/__init__.py` | `API_PREFIX`, `ROUTE_MODULES` (registration order), `create_api_blueprint()`: installs `guards`, `errors`, the `context.close_conn` teardown, then calls each module's `register(bp)` |
| `webapi/context.py` | `Deps` (what only `dashboard.py` owns: `login_limiter`, `log_failed_login`, `ca_paths`, `current_session`), `deps()`, per-request `conn()` and `close_conn()` |
| `webapi/guards.py` | `install(bp)`: method allowlist, body type, session, CSRF (`before_request`); `Cache-Control: no-store` (`after_request`); `PUBLIC_ENDPOINTS` |
| `webapi/errors.py` | `ApiError`, `error_body()`, blueprint error handlers (`install`), JSON 404/405 for unmatched `/api/` URLs (`install_app_handlers`) |
| `webapi/payload.py` | `json_body()` and the typed `Body` accessors |
| `webapi/responses.py` | `notice()`, `items()`, `paginated()` |
| `webapi/serializers.py` | `row(..., only=...)`, `ts()`, `flag()`: not imported by any module today; services build explicit dicts with `services.timefmt.iso_utc()` instead |
| `auth_routes.py`, `meta.py`, `settings.py`, `events.py`, `health.py`, `users.py`, `overrides.py`, `integrations.py`, `domains.py`, `allowlist.py`, `categories.py`, `schedules.py`, `devices.py`, `groups.py`, `report.py`, `youtube.py` | route modules, one per area (see [Endpoint reference](#endpoint-reference)) |

## Request lifecycle

```text
SPA (axios, baseURL /api/v1, cookie og_session, X-CSRF-Token on writes)
  -> dashboard-tls :8787 (TLS) -> waitress 127.0.0.1:8788 (trusts one X-Forwarded-For/-Proto hop)
  -> app.before_request  _reject_cross_origin_writes    dashboard.py; 403 text/plain if Origin/Referer host != Host
  -> api.before_request  guards._guard
       1. method is GET/HEAD/POST/PUT/PATCH/DELETE        else 405 http.405 (no CORS preflight answered)
       2. a write is JSON or multipart (bodyless DELETE ok) else 415 request.json_required
       3. endpoint in PUBLIC_ENDPOINTS                     -> skip 4 and 5
       4. deps().current_session()                         else 401 auth.required; stored in g.admin_session
       5. a write's X-CSRF-Token == session csrf_token     else 403 auth.csrf
  -> view in webapi/<area>.py: payload.json_body() + Body accessors (400/415)
  -> services/<area>.py with context.conn(): returns Notice / dict / dataclass, or raises ServiceError
  -> responses.notice()/items()/paginated(), jsonify(...), or an errors.py handler
  -> api.after_request (Cache-Control: no-store) -> app.after_request (X-Frame-Options: DENY, default CSP frame-ancestors)
  -> teardown: context.close_conn()
```

`deps().current_session` is `dashboard._current_admin_session()`, which calls `admin_sessions.lookup()` on the request's own connection. `Deps.ca_paths` is a lambda that reads `dashboard.CA_CERT_PATH` and `CA_KEY_PATH` at call time, so tests that monkeypatch them take effect.

## Authentication and sessions

| Setting | Value | Where |
|---|---|---|
| Cookie | `og_session`: HttpOnly, `SameSite=Strict`, `Path=/`, `Max-Age` 7 days, `Secure` when `request.is_secure` (true behind dashboard-tls) | `COOKIE_NAME`, `set_cookie()` |
| Idle timeout | 12 hours since `last_seen_at` | `IDLE_TIMEOUT` |
| Absolute lifetime | 7 days since creation | `ABSOLUTE_LIFETIME` |
| `last_seen_at` refresh | at most once per minute | `TOUCH_INTERVAL` |
| Live sessions kept | 50 most recent | `MAX_SESSIONS` |
| Stored | SHA-256 of the token, the CSRF token, timestamps, `client_ip`, `user_agent` (200 chars) | `admin_sessions` table ([schema](../database/schema.md)) |

- **Login** (`auth_routes.login`): rate-limit check on `request.remote_addr` (5 failures per 60 s, `dashboard._ADMIN_LOGIN_LIMITER`) -> `auth.verify_admin_credentials()` against settings `admin_username` / `admin_password_hash` -> on failure: count it, log a warning, write a `dashboard_admin_login` Events row through `Deps.log_failed_login`, answer 401 -> on success: clear the counter, revoke whatever session the browser's cookie named (rotation), create a new one, set the cookie.
- **Session JSON** (login and `GET /auth/session`): `{username, csrf_token, expires_at, idle_timeout_seconds}`. The SPA keeps `csrf_token` in memory and fetches it again from `/auth/session` after a reload (`spa/src/api/client.ts` `configureAuth()`).
- **Revocation**: logout revokes the current session; a new admin password revokes every other session (`admin_sessions.revoke_all(keep_token=...)` from `services/settings.update_admin`); a backup restore that changes the admin login revokes all; `lookup()` deletes an expired row it finds; `create()` prunes expired rows and the oldest beyond 50.
- **SPA reaction**: a 401 from any call except `/auth/login` triggers the `onUnauthorized` hook (back to sign-in).
- The API never sends `WWW-Authenticate`, so a browser never shows its own sign-in prompt. Guard: `tests/test_api_auth.py::test_basic_auth_opens_nothing_even_with_the_right_password`.

## Cross-site request protection

| Layer | Code | What it stops |
|---|---|---|
| `SameSite=Strict` cookie | `admin_sessions.set_cookie()` | the cookie is never sent on a request started by another site |
| Origin/Referer host check | `dashboard._reject_cross_origin_writes` (app-wide) | any write whose `Origin` (else `Referer`) host differs from `Host`; answers a plain-text 403 |
| JSON body requirement | `guards._require_body_type`, `payload.json_body` | HTML forms (they can only send urlencoded, multipart or plain text); uploads instead rely on the next layer |
| `X-CSRF-Token` header | `guards._require_csrf` (`hmac.compare_digest`) | any write without the session's token; a cross-site form cannot set headers |
| No CORS | `guards._guard` | `OPTIONS` answers 405 and no `Access-Control-*` header is ever sent |

## Request bodies

`payload.json_body()` requires mimetype `application/json` (else 415 `request.json_required`) and a JSON object (else 400 `request.bad_json`). Actions that take no parameters still call it, so they need an explicit `{}` body (the SPA always sends one). Every `Body` error is an `ApiError(400, ...)` whose `field` and `params.field` are the body key, so the SPA can highlight the input.

| `Body` method | Accepts | Error codes |
|---|---|---|
| `text(name, required=False, strip=True, max_len=None, default="")` | a string (absent or `null` -> `default`), stripped unless `strip=False` | `validation.invalid` (not a string), `validation.required`, `validation.too_long` |
| `optional_text(name, ...)` | like `text`, but `None` when absent or `null` ("leave unchanged") | as `text` |
| `flag(name, default=False)` | a JSON boolean | `validation.invalid` |
| `integer(name, required=True, minimum=None, maximum=None)` | a JSON integer, never a boolean | `validation.required`, `validation.invalid`, `validation.out_of_range` |
| `id_set(name)` | a list of positive integers (absent -> empty) -> `set[int]` | `validation.invalid` |
| `text_list(name, max_items=1000)` | a list of strings | `validation.invalid`, `validation.too_many` |
| `object_list(name, max_items=1000)` | a list of objects, each wrapped as a `Body` | `validation.invalid`, `validation.too_many` |
| `choice(name, options, default=None)` | one of `options` | `validation.invalid` (the text lists the options) |
| `access(name="access")` | `{is_global, user_ids, group_ids, device_ids}` -> `services.access.AccessSelection` | `validation.required` when missing or not an object, then the `flag`/`id_set` codes |
| `raw(name)` | the untyped value, `None` when absent (for absent-versus-present checks) | none |
| `has(name)` | whether the key is present | none |

Upload endpoints read `request.files` instead and never call `json_body()`; `webapi/settings.py` `_read_upload()` reads at most `limit + 1` bytes so an oversized file is never buffered whole.

## Responses

| Shape | Helper | Used for |
|---|---|---|
| `{"notice": Notice, ...extra}` | `responses.notice(notice, status=200, **extra)` | every action; 201 for creates; extras such as `id` (schedule create and copy) and `admin_username` |
| `{"items": [...], ...extra}` | `responses.items(rows, **extra)` | `GET /users` |
| `{"items": [...], "page": PageInfo, ...extra}` | `responses.paginated(rows, info, **extra)` | the paginated lists below |
| plain object | `flask.jsonify(service_result)` | page and detail reads |
| file | `flask.Response` | CSV exports (`text/csv`, `Content-Disposition: attachment; filename=<area>.csv`) and the backup ZIP |

Notice JSON (`services.result.Notice.to_json()`): `{code, text, params, level, followup?}`. `level` is `success`, `warning` or `error`; `error` means the action ran but the outcome is bad (for example every subscription failed to sync) and is still HTTP 200. `followup` is a second sentence with its own code, chained by `services.result.chain()` (for example `adguard.apply.soon` after an Always Allow change). The SPA type is `Notice` in `spa/src/api/types.ts`.

## Errors

Envelope: `{"error": {"code": str, "text": str, "params": {...}, "field"?: str}}`, always `Cache-Control: no-store`.

| Raised as | Where | Status and code |
|---|---|---|
| `ApiError(status, code, text, params=, field=, headers=)` | webapi layer: guards, payload, login | its own status; `headers` added (e.g. `Retry-After`) |
| `ServiceError(code, text, params=, status=400, field=)` | services, and a few webapi modules for type checks | `status` (default 400) |
| `services.result.not_found(code, text)` | services | 404 |
| Werkzeug `HTTPException` | e.g. a body over `MAX_CONTENT_LENGTH` | its status, code `http.<status>`, text = the exception's description |
| any other exception | a bug | 500 `server.internal`; traceback logged on the `dashboard.api` logger, never in the body |
| no route matched under `/api/` | `errors.install_app_handlers` | 404 `http.404` or 405 `http.405` as JSON (HTML everywhere else) |
| cross-origin write | `dashboard._reject_cross_origin_writes` | 403 plain text `Cross-origin request blocked.`, not the envelope |

| Status | Meaning in this API |
|---|---|
| 400 | malformed body or a business-rule refusal |
| 401 | no valid session (`auth.required`), or a wrong login (`auth.invalid_credentials`) |
| 403 | CSRF (`auth.csrf`) or the cross-origin check |
| 404 | the row no longer exists, or no such endpoint |
| 405 | method not allowed (including `OPTIONS`) |
| 409 | conflict: a duplicate, a stale selection, or a state that forbids the action (`youtube.disabled`) |
| 413 | body over 64 MB |
| 415 | write without a JSON (or multipart) body |
| 429 | login rate limit (`Retry-After: 60`) |
| 500 | bug, or `settings.ca.generate_failed` |
| 502 | an upstream couldn't be reached (AdGuard, the category catalog source, a YouTube lookup) |
| 503 | YouTube quota exhausted for today |

API-level and shared codes (area codes are listed per endpoint):

| Code | Status | Raised by |
|---|---|---|
| `auth.required` | 401 | `guards` |
| `auth.csrf` | 403 | `guards` |
| `auth.invalid_credentials` | 401 | `auth_routes.login` |
| `auth.rate_limited` | 429 | `auth_routes.login` |
| `request.json_required` | 415 | `guards`, `payload.json_body` |
| `request.bad_json` | 400 | `payload.json_body` |
| `validation.required`, `.invalid`, `.too_long`, `.too_many`, `.out_of_range` | 400 | `payload.Body`, `categories.lookup_category_domain` |
| `http.404`, `http.405`, `http.<status>` | as named | `errors` |
| `server.internal` | 500 | `errors` |
| `common.no_selection` | 400 | bulk actions with an empty `ids` (`params.what`) |
| `common.stale_selection` | 409 | a write whose user, group, device or category vanished since the page loaded (foreign key failure inside one transaction; nothing saved) |

Client side, `ApiError.from()` (`spa/src/api/errors.ts`) parses the envelope; a failure without it becomes `http.unexpected` (status kept) or `network.unreachable` (status 0). The SPA's own fallback codes (`client.unexpected`, `http.unexpected`, `network.unreachable`) have entries in server.json too; `request.too_large` there has no producer.

## Message codes and translations

- Codes read `<area>.<action>.<outcome>` (`users.add.duplicate`, `report.approve.bump_site`), plus the shared `common.*`, `validation.*`, `http.*` families.
- `text` is plain English (the retired classic pages' wording). The SPA shows `code` translated with `params` (`useServerText()` in `spa/src/i18n/useServerText.ts`) and falls back to `text` only for an unknown code. It renders a param named `*_at` that holds an ISO UTC string in the household time zone, and joins `followup` sentences.
- YouTube and Watch messages keep `{placeholder}` braces in `text` (never formatted), so their server.json entries are what users see.
- `tests/test_i18n_server_codes.py` scans every `dashboard/services/*.py` and `dashboard/webapi/*.py` file's AST for `Notice(...)`, `ServiceError(...)` and `not_found(...)` (code = first positional argument) and `ApiError(...)` (second). Every code must exist in `spa/src/i18n/locales/en/server.json` (nested keys flatten with dots; `_one`/`_other` plural suffixes collapse), and every `{{placeholder}}` in its English text must be a key of the literal params dict sent with it (`count` is always allowed; `validation.*` are exempt).
- So: pass the code as a string literal, positionally, and params as a literal dict. An f-string code or a params variable is invisible to the scan (see `services/youtube._existing()`).
- Access-log reasons are not message codes: `services/report.py` `ACCESS_LOG_REASON_LABELS` and `UNAPPROVABLE_REASONS` keys must exist in `spa/src/i18n/locales/en/report.json` (`reasons`, `unapprovable`), checked by `test_every_report_reason_has_an_english_label`.

## Lists, pagination and search

`services/pagination.parse_pagination()`: `?page=` is an integer of at least 1 (anything else -> 1) and is clamped to the last page by `PageInfo.clamp()`; `?per_page=` must be one of `LIST_PAGE_SIZE_OPTIONS` (25, 50, 100, 250), else `DEFAULT_LIST_PAGE_SIZE` (50). The `page` object is `{page, per_page, total, total_pages, per_page_options}`; `total_pages` is at least 1. The SPA type is `Paginated<T>` in `spa/src/api/types.ts`.

| Endpoint | Search | Filter | How it pages |
|---|---|---|---|
| `GET /domains` | `q`: substring of the pattern (as shown or as stored) or the note, across every page | `target` (or legacy `user_id`/`group_id`/`device_id`) | in Python (the filter evaluates the proxy's own `matching.*_has_domain()` per row) |
| `GET /devices` | `q` (200 chars): LIKE over MAC, label, person, group and any binding's IPv4 | none | SQL `LIMIT`/`OFFSET`; the `pending` card ignores `q` and page |
| `GET /users/<user_id>/domains` | none | none | SQL |
| `GET /groups/<group_id>/domains` | none | none | SQL |
| `GET /categories/<category_id>/domains` | `q` (200 chars): substring of the pattern as shown (`pattern_display`) or as stored; `%` and `_` are plain characters | none | SQL, `ORDER BY pattern` (a subscription can pass 900,000 rows) |

Capped lists that don't paginate: `GET /events` (200, `EVENT_DISPLAY_LIMIT`), `GET /report` rows (200, `ACTIVITY_ROW_LIMIT`; `pending` is uncapped), the Report's top domains (8), YouTube requests (100).

`target` uses the combined picker encoding `user:<id>`, `group:<id>`, `device:<id>` and wins over the legacy ids. On `GET /domains` a stale id is a 404 (`users.not_found`, `groups.not_found`, `devices.not_found`); on `GET /report` a stale target shows everything.

## Timestamps and time zones

- Timestamps are stored in UTC (`db.now_iso()`, `YYYY-MM-DDTHH:MM:SSZ`, or the older `datetime('now')` form) and sent as `YYYY-MM-DDTHH:MM:SSZ` by `services.timefmt.iso_utc()`: empty -> `null`, an unparseable value passes through unchanged.
- The SPA formats them in the household zone, `GET /meta` -> `household_time_zone` (setting `household_time_zone`, default `UTC`).
- Server-side zone use: the Report's `daily` buckets are local calendar days (`timefmt.household_tz()`); an override's `until_time` is household wall-clock time; schedule windows are wall-clock `HH:MM` in each schedule's own `time_zone`; coverage gaps are sent as UTC ISO `start`/`end`.
- Dates, not timestamps: Report `daily[].date`, YouTube `quota_day` and `history[].day` (the Pacific-time quota day).
- A few values are sent as stored (already ISO): categories' `last_synced_at`, schedules' `active_overrides[].expires_at`, YouTube's own `published_at`.
- Zone names are validated against the server's `zoneinfo.available_timezones()`; `GET /lookups/time-zones` offers exactly that list so the browser's own (different) list is never used.

## Secrets never leave the server

- Responses are built from explicit key lists or hand-written dicts; never `dict(row)` of a `users`, `settings` or `admin_sessions` row (`webapi/serializers.py` docstring states the rule).
- `tests/test_api_no_secrets.py` sets a YouTube key, then calls every parameterless `GET /api/v1/...` route (except `.csv`) and fails if the body contains a `"password_hash"`, `"admin_password_hash"`, `"adguard_password"`, `"secret_key"`, `"token_hash"`, `"yt_api_key"` or `"api_key"` key. Each route must answer 200 (`SAMPLE_QUERY` supplies a query where one is needed).
- Area tests repeat the check for detail endpoints: `test_api_settings.py::test_view_never_carries_a_secret`, `test_api_health.py::test_no_secret_leaves_through_health`, `test_api_meta.py::test_entity_lookups_never_send_password_hashes`, `test_api_youtube.py::test_view_never_contains_the_key_and_reports_defaults`.
- Write-only values: the admin password (`PUT /settings/admin`), the YouTube API key (`PUT /integrations/youtube/api-key`; reads only say `api_key_set`). The AdGuard password is never set through the API.
- `POST /settings/backup` returns the backup zip. It needs the admin password again in the body (403 `settings.backup.wrong_password`, rate-limited with the login), is sent `Cache-Control: no-store` and writes an Events row. `config.json` holds `admin_password_hash` and the users' hashes but never `adguard_password`, `yt_api_key` or `secret_key`; a full backup adds `secrets.enc`, encrypted with the `passphrase` from the body. See [Backup secrets and encryption](../security/backup-encryption.md).

## Size limits

| Limit | Value | Where | Error |
|---|---|---|---|
| Any request body | 64 MB | `app.config["MAX_CONTENT_LENGTH"]` in `dashboard/dashboard.py` | 413 `http.413` |
| Backup restore upload | 50,000,000 bytes | `services/settings.BACKUP_UPLOAD_MAX_BYTES` | 400 `settings.restore.too_large` |
| CA certificate or key upload | 64,000 bytes each | `services/settings.CA_UPLOAD_MAX_BYTES` | 400 `settings.ca.too_large` |
| Device CSV import | 1,000,000 bytes | `webapi/devices.MAX_IMPORT_BYTES` | 400 `devices.import.too_large` |
| Pasted category domains | 1,000,000 characters | `webapi/categories.MAX_PASTE_CHARS` | 400 `validation.too_long` |
| Schedule windows | 100 rows per request, 20 per schedule | `webapi/schedules._windows`, `services/schedules.MAX_SCHEDULE_WINDOWS` | `validation.too_many`, `schedules.windows.over_limit` |
| YouTube bulk removal | 500 ids, 64 characters each | `webapi/youtube._ids` | 400 `youtube.approvals.bad_ids` |
| Text fields | per field `max_len` (see the tables) | `payload.Body.text` | 400 `validation.too_long` |

## Endpoint reference

Paths are relative to `/api/v1`. Every endpoint can also answer the common errors: 401 `auth.required`; on writes 403 `auth.csrf`, 415 `request.json_required`, 400 `request.bad_json` and `validation.*`. `{}` means the endpoint takes no parameters but needs an empty JSON object. "Handler -> service" names the view function in the module, then the service functions it calls (`services.<module>.<function>`). SPA clients live in `spa/src/api/endpoints/<file>.ts`; CSV exports are plain links rendered by `DownloadButton` (`spa/src/components/DownloadButton.tsx`).

### Sign-in (`webapi/auth_routes.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `POST /auth/login` (no session) | `login` (endpoint `api.auth_login`) -> `auth.verify_admin_credentials`, `admin_sessions.revoke`, `.create`, `.set_cookie` | `username` (text, 200), `password` (text, 1024, not stripped) | session JSON + `og_session` cookie | 401 `auth.invalid_credentials`; 429 `auth.rate_limited` | `login` / `useLoginMutation` (`auth.ts`) |
| `GET /auth/session` | `current_session` | none | session JSON | 401 | `fetchSession` / `useSessionQuery` |
| `POST /auth/logout` | `logout` -> `admin_sessions.revoke`, `.clear_cookie` | `{}` | notice `auth.logout.done`; cookie cleared | none | `logout` / `useLogoutMutation` |

### App metadata and pickers (`webapi/meta.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /meta` | `meta` -> `health.health_counts`, `health.pending_approval_count`, `health.interception_down`, `youtube.pending_request_count` | none | `household_time_zone`, `pending_approval_count`, `interception_down`, `integrations` (`{key: on}` for every registry entry, internal #172), `health_problems`, `health_warnings`, `youtube_pending_requests`, `admin_links` (`integration_registry.admin_links()`, internal #228) | none | `useMetaQuery` (`meta.ts`, polls every 30 s) |
| `GET /lookups/entities` | `lookup_entities` (direct SQL, no service) | none | `users: [{id, label, username}]`, `groups: [{id, label, ignored}]`, `devices: [{id, label, mac_address}]` | none | `useEntityLookups` (`lookups.ts`) |
| `GET /lookups/origin` | `lookup_origin` -> `backlinks.resolve_origin` | query `from` = `<kind>:<id>` | `{kind, id, name}` or `null` | none (invalid or gone -> `null`) | `useOrigin` |
| `GET /lookups/time-zones` | `lookup_time_zones` | none | `{items: [zone names]}` | none | `useTimeZones` |

`/meta` feeds the SPA shell: `health_problems` and `health_warnings` count the red and amber parts of Health -> Overview, `youtube_pending_requests` is 0 while the YouTube integration is off. `origin` kinds are `user`, `group`, `device`, `schedule`, `category`, `domain`, `allowlist_group`, `allowlist`; the SPA builds the link from `kind`, never from the query.

### Settings (`webapi/settings.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /settings` | `settings_page_data` -> `settings.settings_view` (`browser_host=request.host`) | none | `ui`, `security`, `catalog`, `filtering`, `network`, `household`, `devices` | none | `useSettingsQuery` (`settings.ts`) |
| `GET /settings/optigate-rewrite-status` | `settings_rewrite_status` -> `settings.rewrite_status` | none | `{live, status, host}` | none (asks AdGuard live) | `useRewriteStatusQuery` |
| `PUT /settings/admin` | `settings_update_admin` -> `settings.update_admin` (`keep_token` = this cookie) | `admin_username` (200), `admin_password` (1000, blank keeps the hash) | notice `settings.admin.saved` + follow-ups `settings.admin.save_password_again` or `settings.sni.applied` / `.pending` / `.rejected` / `.failed`; top-level `admin_username` | 400 `settings.admin.username_required`, `.username_invalid` | `settingsApi.saveAdmin` (long timeout: up to about 6 s) |
| `POST /settings/ca-cert/regenerate` | `settings_regenerate_ca` -> `settings.regenerate_ca` | `ca_org`, `ca_common_name` (500 each) | notice `settings.ca.regenerated` (warning) | 400 `settings.ca.fields_required`, `.no_slash`; 500 `settings.ca.generate_failed` | `settingsApi.regenerateCa` |
| `POST /settings/ca-cert/upload` | `settings_upload_ca` -> `settings.upload_ca` | multipart `ca_cert_file`, `ca_key_file` | notice `settings.ca.replaced` (warning) | 400 `settings.ca.pick_both`, `.too_large`, `.not_x509`, `.not_ca`, `.no_cert_sign`, `.bad_key`, `.mismatch` | `settingsApi.uploadCa` |
| `POST /settings/backup` | `settings_backup` -> `settings.backup_zip` | `kind` (`full`/`config`), `admin_password`, `passphrase` | `application/zip`, `optigate-backup-<UTC stamp>.zip` or `optigate-config-only-<UTC stamp>.zip` | 400 `settings.backup.passphrase_short`, `validation.invalid` (`kind`); 403 `settings.backup.wrong_password`; 429 `auth.rate_limited` | `settingsApi.downloadBackup` |
| `POST /settings/backup/restore/preview` | `settings_restore_preview` -> `settings.preview_restore` | multipart `backup_file`, optional `passphrase` | `{format_version, carries_switches, changes: [{integration, name, enabled, person}], token}`: the integration switches the restore would flip (`person` null for the household switch) and the token that agrees to them. Writes nothing (internal #172) | the same 400s as the restore below, raised before anything is read further | `settingsApi.previewRestore` |
| `POST /settings/backup/restore` | `settings_restore` -> `settings.restore_backup` | multipart `backup_file`, optional `passphrase`, `preview_token` (the preview's `token`) | notice `settings.restore.done` + follow-ups (`settings.restore.ca_invalid`, `.ca_unchanged`, `.ca_replaced`, `.login_changed`, `.no_secrets`, `.youtube_key_missing`, `.unprotected`, `settings.adguard.sync_pending`, `.sync_failed`, `.switched`) | 400 `settings.restore.no_file`, `.too_large`, `.not_zip`, `.missing_config`, `.corrupt`, `.invalid`, `.passphrase_required`, `.wrong_passphrase`, `.secrets_unreadable`, `.preview_required` (no token); 409 `settings.restore.preview_changed` (the changes would differ now, or the token is for another file) | `settingsApi.restore` |
| `PUT /settings/filtering` | `settings_update_filtering` -> `settings.update_filtering` | `adguard_url` (500), `safesearch_enabled` (bool), `block_page_mode` (`terminate` default, or `redirect`) | notice `settings.filtering.saved` | 400 `settings.filtering.bad_mode` | `settingsApi.saveFiltering` |
| `POST /settings/adguard/refresh` | `settings_refresh_adguard` -> `settings.refresh_adguard` | `{}` | notice `settings.adguard.refreshed` or `.up_to_date`, + `settings.adguard.rewrite_problem` | 400 `settings.adguard.not_configured`; 502 `settings.adguard.unreachable` | `settingsApi.refreshAdguard` |
| `POST /settings/category-catalog/refresh` | `settings_refresh_catalog` -> `settings.refresh_catalog` | `{}` | notice `settings.catalog.refreshed` | 502 `settings.catalog.unreachable` | `settingsApi.refreshCatalog` |
| `PUT /settings/category-catalog` | `settings_update_catalog` -> `settings.set_region_specific` | `show_region_specific_categories` (bool) | notice `settings.catalog.saved` | none | `settingsApi.saveCatalog` |
| `PUT /settings/network` | `settings_update_network` -> `settings.update_network` | `local_network` (2000), `network_sweep_enabled`, `arp_stall_detector_enabled`, `snat_enabled` (bools), `network_sweep_interval_minutes` (int or numeric string) | notice `settings.network.saved` / `.saved_no_lan` / `.saved_sweep_off` | 400 `settings.network.bad_network`, `.ipv6`, `.bad_interval` | `settingsApi.saveNetwork` |
| `POST /settings/network-sweep/run` | `settings_run_sweep` -> `settings.run_network_sweep` | `{}` | notice `settings.sweep.requested` or `.queued_not_running` (warning) | none | `settingsApi.runSweep` |
| `PUT /settings/household` | `settings_update_household` -> `settings.update_household` | `household_time_zone` (64), `optigate_hostname_prefix` (63; blank = default) | notice `settings.household.saved_live` or `.saved_pending` (level error) | 400 `settings.household.bad_zone`, `.bad_prefix` | `settingsApi.saveHousehold` |
| `PUT /settings/device-stale-days` | `settings_update_stale_days` -> `settings.set_device_stale_days` | `device_stale_days` (int, numeric string or `null` = off) | notice `settings.stale.saved` / `.off` | 400 `settings.stale.invalid` | `settingsApi.saveStaleDays` |
| `POST /devices/cleanup-stale` | `settings_cleanup_stale` -> `settings.cleanup_stale_devices` | `{}` | notice `settings.stale.cleaned` / `.nothing` | 400 `settings.stale.no_threshold` | `settingsApi.cleanupStale` |

`GET /settings` sub-objects: `security {admin_username, ca_cert: {subject, expires, fingerprint} or null}`; `catalog {show_region_specific_categories, last_synced_at}`; `filtering {adguard_url, adguard_configured, adguard_username, adguard_ui_url, safesearch_enabled, block_page_mode}`; `network {local_network, network_sweep_enabled, network_sweep_interval_minutes, arp_stall_detector_enabled, snat_enabled, sweep_status {last_run_at, host_count}, interception_controller_is_up}`; `household {household_time_zone, household_time_zone_unset, optigate_hostname_prefix}`; `devices {device_stale_days, stale_devices [{id, mac_address, label, assignment, network_last_seen}]}`. The rewrite status is a separate call because it reaches AdGuard over the network.

### Events (`webapi/events.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /events` | `list_events` -> `events.recent_events(conn, EVENT_DISPLAY_LIMIT)` | none | `{items: [{id, ts, source, severity, message}], limit}` newest first | none | `useEventsQuery` (`events.ts`, polls every 60 s) |

`severity` is `error`, `info` or `recovery`; `message` is stored English shown as data; the `detail` column is not sent.

### Health (`webapi/health.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /health` | `get_health` -> `health.health_view` (`browser_host=request.host`) | none | `summary`, `stale_after_seconds`, `sni_router_stale_after_seconds`, `interception` (or `null`), `sni_router_extras`, `dns_pinning`, `arp_stalls`, `report_log` (`dropped`, `last_dropped_at`), `nic`, `diagnostic_poller`, `device_performance`, `ipv6`, `host_tuning`, `thresholds` | none | `useHealthQuery` (`health.ts`, polls every 15 s) |
| `POST /health/dns-pinning` | `post_dns_pinning` -> `health.set_dns_pinning_mode` | `mode` (`off` or `report`, required) | notice `health.dns_pinning.on` / `.off` | 400 `health.dns_pinning.unknown_mode` | `setDnsPinningMode` |
| `POST /health/nic-baseline` | `post_nic_baseline` -> `health.reset_nic_baseline` | `{}` | notice `health.nic.reset` (`interface`) | 400 `health.nic.unavailable` | `resetNicBaseline` |

`interception` is `null` when there is no `interception_runtime` row (the `interception` compose profile isn't running); otherwise `controller`, `nftables` and `sni_router`, each `{mode, stale, up, badge, last_healthy_at}` plus their reason fields. `summary` is one `{area, tone, state, count, items, params, page, anchor}` per part of the box (`health.health_summary()`). Diagnostic strings from other processes are sent in English and localised by the SPA ([../frontend/pages.md](../frontend/pages.md)).

### Users (`webapi/users.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /users` | `list_users` -> `users.list_users`, `users.cert_banner_dismissed` | none | `{items: [{id, username, display_name, paused_at, domain_count, show_count}], cert_banner_dismissed}` | none | `useUsersQuery` (`users.ts`) |
| `POST /users` | `create_user` -> `users.add_user` | `username` (64), `display_name` (100), `password` (1024) | 201 notice `users.add.done` | 400 `users.add.required`, `.invalid_username`; 409 `users.add.duplicate` | `usersApi.create` |
| `DELETE /users/<user_id>` | `delete_user` -> `users.delete_user` | none | notice `users.delete.done` | none (unknown id also succeeds) | `usersApi.remove` |
| `POST /users/bulk-delete` | `bulk_delete_users` -> `users.bulk_delete_users` | `ids` | notice `users.bulk_delete.done` (`count`) | 400 `common.no_selection` | `usersApi.bulkDelete` |
| `POST /users/bulk-pause` | `bulk_pause_users` -> `pausing.bulk_pause_users` | `ids` | notice `users.bulk_pause.done` (`count` = devices) | 400 `common.no_selection` | `usersApi.bulkPause` |
| `POST /users/bulk-resume` | `bulk_resume_users` -> `pausing.bulk_resume_users` | `ids` | notice `users.bulk_resume.done` | 400 `common.no_selection` | `usersApi.bulkResume` |
| `GET /users/export.csv` | `export_users` -> `users.export_csv` | none | CSV `users.csv` | none | `DownloadButton` (`UsersPage.tsx`) |
| `POST /users/cert-banner/dismiss` | `dismiss_banner` -> `users.dismiss_cert_banner` | `{}` | notice `users.cert_banner.dismissed` | none | `usersApi.dismissCertBanner` |
| `GET /users/<user_id>` | `get_user` -> `users.user_detail` (`now_utc`, household zone) | none | `user`, `active_schedules`, `schedules`, `schedule_gaps`, `active_override`, `override_schedules`, `pause`, `devices`, `global_domains`, `shows`, `other_approved_shows`, `blocked_categories`; `schedules` (every schedule that reaches them, each with `via`, `targets`, `on_now`, `until`, `shifted`, `category_ids`) and `blocked_categories` (one row per reason: `{category {id, name} or null for a full lockout, schedule_id or null for at all times, via, now, until, note: null, "empty" or "too_large"}`; `services/schedule_reach.blocking`, internal #256) | 404 `users.not_found` | `useUserDetailQuery` |
| `GET /users/<user_id>/domains` | `get_user_domains` -> `users.require_user`, `users.assigned_domains_page` | `page`, `per_page` | paginated `[{pattern, pattern_display, is_regex, mode}]` | 404 | `fetchUserDomains` |
| `PUT /users/<user_id>/password` | `put_password` -> `users.require_user`, `users.reset_password` | `password` (1024) | notice `users.password.done` | 400 `users.password.required`; 404 | `usersApi.setPassword` |
| `POST /users/<user_id>/pause` | `pause` -> `users.require_user`, `pausing.pause_user` | `{}` | notice `users.pause.done` (`count`) | 404 | `usersApi.pause` |
| `POST /users/<user_id>/resume` | `resume` -> `users.require_user`, `pausing.resume_user` | `{}` | notice `users.resume.done` (`count`) | 404 | `usersApi.resume` |
| `POST /users/<user_id>/shows` | `add_show` -> `users.require_user`, `users.approve_show` | `existing_series_id` (64), `url` (500), `name` (200) | 201 notice `shows.approve.done` (`name`) | 400 `shows.not_on_record`, `shows.bad_url`; 404 | `usersApi.approveShow` (long timeout: Crunchyroll title lookup) |
| `DELETE /users/<user_id>/shows/<series_id>` | `remove_show` -> `users.remove_show` | none | notice `shows.remove.done` | none | `usersApi.removeShow` |

`domain_count` is explicit assignments plus every global non-protected domain, which is what the Domains page's user filter shows. A picked existing show wins over a URL; a URL's title is `name`, else Crunchyroll's, else the URL slug.

### Shift mode now (`webapi/overrides.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `POST /schedule-overrides` | `create_override` -> `overrides.add_override` (`household_tz`, `now_utc`) | `schedule_id` (int, required), `target` (`user:<id>`, `group:<id>` or `device:<id>`, required), `duration_minutes` (int, optional), `until_time` (`HH:MM`), `until_start` (bool) | 201 notice `overrides.add.done` (`name`, `expires_at`) | 404 `schedules.not_found`; 400 `overrides.already_running`, `.no_start_within_day`, `.bad_until_time`, `.bad_duration` (1 to 1440), `.no_target`, `.not_assigned` | `overridesApi.create` (`overrides.ts`) |
| `DELETE /schedule-overrides/<override_id>` | `delete_override` -> `overrides.cancel_override` | none | notice `overrides.cancel.done` | none (unknown id also succeeds) | `overridesApi.cancel` |

Precedence: `until_start` over `until_time` over the minutes. One override per target: a new one replaces the old.

### Integrations and Crunchyroll (`webapi/integrations.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /integrations` | `integrations_overview` -> `integrations.overview` | none | `integrations: [{key, name, content_type, enabled, people_on, admin_path}]`, in registry order (internal #172) | none | none yet (step 3 of internal #172) |
| `PUT /integrations/<key>/enabled` | `integration_set_enabled` -> `integrations.set_enabled` | `enabled` (flag) | notice `integrations.switch.on` / `.off` with the AdGuard apply follow-up; an Events row when the state changed | 404 `integrations.not_found` (unknown key, or one not switched here). `youtube` never reaches this route: its own `PUT /integrations/youtube/enabled` matches first | none yet |
| `PUT /integrations/<key>/people/<user_id>` | `integration_set_person` -> `integrations.set_person` | `enabled` (flag) | notice `integrations.person.on` / `.off`; an Events row when the state changed | 404 `integrations.not_found`, `integrations.person.not_found`; 409 `integrations.disabled` while the household switch is off | none yet |
| `GET /integrations/crunchyroll` | `crunchyroll` -> `integrations.crunchyroll_view` | none | `enabled` (the household switch), `has_stash`, `devices_decrypted` (a count) and `devices_blocked` (labels; every filtered device without SSL-Bump, shared ones included), `series: [{series_id, series_name, users: [{id, name}]}]`, `unwatched: [{kind, target_id, title, since, days, reminder, removed_by}]` (internal #226), `known_series`, `users`, `required_domains` | none | `useCrunchyrollQuery` (`integrations.ts`) |

Each entry of `users` is `{id, display_name, enabled, shows, devices_decrypted, devices_blocked}`: the person's own switch, how many shows are approved for them, and their filtered devices by label (ignored devices are left out). The confirmation popups are built from these.
| `POST /integrations/crunchyroll/approvals` | `crunchyroll_approve` -> `integrations.approve_for_users` | `user_ids` (ids), `existing_series_id`, `url`, `name` | 201 notice `integrations.crunchyroll.approved` (`name`, `count`) | 400 `integrations.crunchyroll.no_users` (checked first), `shows.bad_url`, `shows.not_on_record`, `integrations.crunchyroll.users_gone` | `crunchyrollApi.approve` (long timeout) |
| `DELETE /integrations/crunchyroll/shows/<series_id>` | `crunchyroll_remove_all` -> `integrations.remove_from_all` | none | notice `integrations.crunchyroll.removed_all` (`count`) | 400 `integrations.crunchyroll.not_approved` | `crunchyrollApi.removeAll` |
| `DELETE /integrations/crunchyroll/shows/<series_id>/users/<user_id>` | `crunchyroll_remove_one` -> `integrations.remove_from_one` | none | notice `integrations.crunchyroll.removed_from_user` | none | `crunchyrollApi.removeOne` |
| `POST /integrations/crunchyroll/unwatched/keep` | `crunchyroll_keep_unwatched` -> `integrations.keep_unwatched_show` | `target_id` (required, 64) | notice `integrations.unwatched.kept` (`days`) | 404 `integrations.unwatched.not_found` | `crunchyrollApi.keepUnwatched` |

`required_domains` are the `protected = 1` domains except the YouTube embed domain (listed on the YouTube page instead).

### Domains (`webapi/domains.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /domains` | `list_domains` -> `filters.resolve_target_filter`, `domains.list_domains` | `target` (or `user_id`/`group_id`/`device_id`), `q`, `page`, `per_page` | paginated `[{id, pattern, pattern_display, is_regex, mode, is_global, note}]` + `filter` (`{kind, id, label, target}` or `null`), `any_domains_exist` | 404 `users.not_found`, `groups.not_found`, `devices.not_found` | `useDomainsQuery` (`domains.ts`) |
| `POST /domains` | `create_domain` -> `domains.add_domain` | `pattern` (500), `is_regex` (bool), `mode` (`splice` default, `bump`, `trusted`), `note` (500), `access` | 201 notice `domains.add.done` | 400 `patterns.*`; 409 `domains.add.duplicate` (`existing`), `.already_configured`, `common.stale_selection` | `domainsApi.create` |
| `DELETE /domains/<domain_id>` | `delete_domain` -> `domains.delete_domain` | none | notice `domains.delete.done` | 400 `domains.delete.crunchyroll_builtin`, `.protected` (unknown id succeeds) | `domainsApi.remove` |
| `POST /domains/bulk-delete` | `bulk_delete` -> `domains.bulk_delete` | `ids` | notice `domains.bulk_delete.done` or `.skipped` (`count`, `skipped`; level error when nothing was deletable) | 400 `common.no_selection` | `domainsApi.bulkDelete` |
| `POST /domains/bulk-access` | `bulk_access` -> `domains.bulk_update_access` | `ids`, `access` | notice `domains.bulk_access.done` (`count`) | 400 `common.no_selection`; 409 `common.stale_selection` | `domainsApi.bulkAccess` |
| `GET /domains/export.csv` | `export_domains` -> `domains.export_csv` | none | CSV `domains.csv` (Pattern, Mode, Access, Note) | none | `DownloadButton` (`DomainsPage.tsx`) |
| `POST /domains/approve-page` | `approve_page` -> `domains.approve_page` | `user_id` (int, required), `url` (required, 2000) | 201 notice `domains.approve_page.done` (`host`, `page`) | 400 `domains.approve_page.no_user`, `.bad_url`, `.wrong_mode` (`host`, `mode`); 404 `users.not_found` | `domainsApi.approvePage` |
| `GET /domains/<domain_id>` | `get_domain` -> `domains.domain_detail` | none | `domain` (row + `kind`, `protected`), `access`, `paths: [{id, pattern}]` | 404 `domains.not_found` | `useDomainQuery` |
| `PATCH /domains/<domain_id>` | `patch_domain` -> `domains.domain_detail`, `domains.update_domain` | `mode` (20), `note` (500) | notice `domains.update.done` | 400 `domains.invalid_mode`; 404 | `domainsApi.update` |
| `PUT /domains/<domain_id>/access` | `put_access` -> `domains.domain_detail`, `domains.update_access` | `access` | notice `domains.access.done` (a whole replace) | 404; 409 `common.stale_selection` | `domainsApi.setAccess` |
| `POST /domains/<domain_id>/paths` | `add_path` -> `domains.add_path` | `path` (a path or a pasted URL, 2000) | 201 notice `domains.paths.add.done` (`pattern`) | 400 `domains.paths.required`, `.too_long` (500), `.not_bump`; 404 | `domainsApi.addPath` |
| `DELETE /domain-paths/<path_id>` | `delete_path` -> `domains.delete_path` | none | notice `domains.paths.delete.done` | 404 `domains.paths.not_found` | `domainsApi.removePath` |

Patterns travel as `pattern` (stored regex body), `pattern_display` (the wildcard form an admin types) and `is_regex` (`services.patterns.pattern_json()`). Pattern errors (`field: "pattern"`): `patterns.required`, `.too_long` (200), `.looks_like_url`, `.bad_regex`, `.regex_unsupported`, `.bad_wildcard`. The list never shows `protected = 1` domains. A filtered list is the subject's own grants plus every global domain.

### Global Always Allow (`webapi/allowlist.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /allowlist` | `overview` -> `allowlist.overview` | none | `groups: [{id, name, scope, members}]`, `ungrouped: [{..., scope}]`, `group_names` | none | `useAllowlistQuery` (`allowlist.ts`) |
| `POST /allowlist` | `create_entry` -> `allowlist.add_entry` | `pattern` (500), `is_regex`, `note` (500), `group` (a group name, new or existing, 200), `access` | 201 notice `allowlist.add.done` or `.done_in_group` (`pattern`, `group`) + apply follow-up | 400 `patterns.*`; 409 `allowlist.add.duplicate`, `.has_domain_row`, `.already_present`, `common.stale_selection` | `allowlistApi.create` |
| `GET /allowlist/<entry_id>` | `get_entry` -> `allowlist.entry_detail` | none | `entry`, `group` (or `null`), `all_groups`, `access` | 404 `allowlist.not_found` | `useAllowlistEntryQuery` |
| `PATCH /allowlist/<entry_id>` | `patch_entry` -> `allowlist.update_entry` | `pattern`, `is_regex`, `note` | notice `allowlist.update.done` + apply follow-up | 400 `patterns.*`; 404; 409 `allowlist.update.duplicate`, `.already_present` | `allowlistApi.update` |
| `PUT /allowlist/<entry_id>/access` | `put_entry_access` -> `allowlist.update_entry_access` | `access` | notice `allowlist.access.done` + apply follow-up | 404; 409 `allowlist.access.in_group`, `common.stale_selection` | `allowlistApi.setAccess` |
| `PUT /allowlist/<entry_id>/group` | `put_entry_group` -> `allowlist.put_in_group` | `group_id` (int) | notice `allowlist.group.joined` (`name`) + apply follow-up | 404 `allowlist.group.gone` | `allowlistApi.putInGroup` |
| `DELETE /allowlist/<entry_id>/group` | `delete_entry_group` -> `allowlist.take_out_of_group` | none | notice `allowlist.group.left` (an emptied group is deleted) | 404 | `allowlistApi.takeOutOfGroup` |
| `DELETE /allowlist/<entry_id>` | `delete_entry` -> `allowlist.delete_entry` | none | notice `allowlist.delete.done` (`pattern`) + apply follow-up | 404 | `allowlistApi.remove` |
| `GET /allowlist-groups/<group_id>` | `get_group` -> `allowlist.group_detail` | none | `group`, `access`, `members` | 404 `allowlist_groups.not_found` | `useAllowlistGroupQuery` |
| `PATCH /allowlist-groups/<group_id>` | `patch_group` -> `allowlist.rename_group` | `name` (200; whitespace collapsed, cut to 80) | notice `allowlist_groups.rename.done` | 400 `allowlist_groups.rename.required`; 404; 409 `allowlist_groups.rename.taken` | `allowlistApi.renameGroup` |
| `PUT /allowlist-groups/<group_id>/access` | `put_group_access` -> `allowlist.update_group_access` | `access` | notice `allowlist_groups.access.done` (`count`) + apply follow-up | 404; 409 `common.stale_selection` | `allowlistApi.setGroupAccess` |
| `DELETE /allowlist-groups/<group_id>` | `delete_group` -> `allowlist.delete_group` | none | notice `allowlist_groups.delete.done` (`name`, `count`) + apply follow-up | 404 | `allowlistApi.removeGroup` |

`scope` is `{is_global, users, groups, devices}` as names. The "apply follow-up" is `adguard.apply.soon` when the interception controller is up, else `adguard.apply.not_running` (level warning): only `controller/adguard_sync.py` writes AdGuard's rules.

### Categories (`webapi/categories.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /categories` | `list_categories` -> `categories.list_view` | none | `items: [{id, name, domain_count, is_global, subscription_url, last_synced_at}]`, `max_scoped`, `catalog: [{slug, label, url}]`, `show_region_specific` | none | `useCategoriesQuery` (`categories.ts`) |
| `GET /categories/lookup` | `lookup_category_domain` -> `categories.lookup` | query `domain` (required, 253) | `{domain, results: [{category: {id, name}, pattern, pattern_display, is_regex, overridden}]}` | 400 `validation.required`, `validation.too_long` | `useCategoryLookupQuery` |
| `POST /categories` | `create_category` -> `categories.add_category` | `name` (200), `subscription_url` (2000) | 201 notice `categories.add.done`, `.done_synced` (`count`), `.sync_failed` (error), `.sync_empty` (error) | 400 `categories.add.required`, `categories.url.invalid`, `categories.url.private`; 409 `categories.add.duplicate` | `categoriesApi.create` (long timeout) |
| `DELETE /categories/<category_id>` | `delete_category` -> `categories.category_or_404`, `categories.delete_category` | none | notice `categories.delete.done` | 404 `categories.not_found` | `categoriesApi.remove` |
| `POST /categories/bulk-delete` | `bulk_delete_categories` -> `categories.bulk_delete` | `ids` | notice `categories.bulk_delete.done` (`count`) | 400 `common.no_selection` | `categoriesApi.bulkDelete` |
| `POST /categories/bulk-access` | `bulk_access_categories` -> `categories.bulk_access` | `ids`, `access` | notice `categories.bulk_access.done` (`count`) + `.skipped_too_large` (`names`) | 400 `common.no_selection`; 409 `common.stale_selection` | `categoriesApi.bulkAccess` |
| `POST /categories/bulk-sync` | `bulk_sync_categories` -> `categories.bulk_sync` | `ids` | notice `categories.bulk_sync.done` (`count`, `total`) + `.empty`, `.failed`, `.manual_only` (`names`) | 400 `common.no_selection` | `categoriesApi.bulkSync` (long timeout) |
| `POST /categories/sync-all` | `sync_all_categories` -> `categories.sync_all` | `{}` | notice `categories.sync_all.done` (`count`, `total`) + `.empty` | none | `categoriesApi.syncAll` (long timeout) |
| `GET /categories/export.csv` | `export_categories` -> `categories.export_csv` | none | CSV `categories.csv` | none | `DownloadButton` (`CategoriesPage.tsx`) |
| `GET /categories/<category_id>` | `get_category` -> `categories.detail` | none | `category`, `domain_count`, `over_threshold`, `max_scoped`, `access`, `schedules` (the schedules it is in, each with `windows`, `time_zone`, flags, `targets {everyone, users, groups, devices}`, `on_now` (in effect for anyone), `until`, `shifted`), `other_schedules [{id, name, lockout_all, is_fallback, is_global}]` (internal #256) | 404 | `useCategoryQuery` |
| `GET /categories/<category_id>/domains` | `list_category_domains` -> `categories.domains_page` | `q`, `page`, `per_page` | paginated `[{id, pattern, pattern_display, is_regex, source}]` | 404 | `useCategoryDomainsQuery` |
| `PUT /categories/<category_id>/access` | `put_category_access` -> `categories.category_or_404`, `categories.update_access` | `access` | notice `categories.access.done` | 400 `categories.access.too_large` (`max`); 404; 409 `common.stale_selection` | `categoriesApi.setAccess` |
| `POST /categories/<category_id>/schedules` | `add_category_to_schedule` -> `categories.add_to_schedule` | `schedule_id` | notice `categories.schedules.added` (`name`, `schedule`) + `.lockout_note` (warning, a full lockout) + `adguard.apply.*`, or `.already_in`; one `system_events` row (source `schedules`) | 400 `validation.required`; 404 `categories.not_found`; 409 `common.stale_selection` (schedule deleted), `categories.schedules.too_large` (over the size limit, schedule not for Everyone) | `categoriesApi.addToSchedule` |
| `DELETE /categories/<category_id>/schedules/<schedule_id>` | `remove_category_from_schedule` -> `categories.remove_from_schedule` | none | notice `categories.schedules.removed` + `adguard.apply.*`, or `.not_in` | 404; 409 `common.stale_selection` | `categoriesApi.removeFromSchedule` |
| `POST /categories/<category_id>/domains` | `add_category_domain` -> `categories.add_domain` | `pattern` (500), `is_regex` | 201 notice `categories.domains.add.done` | 400 `patterns.*`; 404 | `categoriesApi.addDomain` |
| `POST /categories/<category_id>/domains/bulk` | `bulk_add_category_domains` -> `categories.bulk_add_domains` | `patterns` (one per line, not stripped, `MAX_PASTE_CHARS`) | 201 notice `categories.domains.bulk_add.done` (`count`) | 400 `categories.domains.bulk_add.none_usable`, `validation.too_long`; 404 | `categoriesApi.bulkAddDomains` |
| `DELETE /category-domains/<category_domain_id>` | `delete_category_domain` -> `categories.delete_domain` | none | notice `categories.domains.delete.done` (only `manual` rows are removed) | 404 `categories.domains.not_found` | `categoriesApi.removeDomain` |
| `POST /categories/<category_id>/sync` | `sync_category` -> `categories.sync_now` | `{}` | notice `categories.sync.done` (`count`), `.failed` (`detail`), `.empty` (both error level) | 404 | `categoriesApi.sync` (long timeout) |
| `PUT /categories/<category_id>/subscription` | `put_category_subscription` -> `categories.update_subscription` | `subscription_url` (2000; blank clears) | notice `categories.subscription.no_change`, `.set`, `.cleared` | 400 `categories.url.invalid`, `.private`; 404 | `categoriesApi.setSubscription` |

A category blocks its domains for whoever it is assigned to. Over `max_scoped` (`matching.MAX_SCOPED_CATEGORY_DOMAINS`) domains it can only be blocked for Everyone, at all times or on a schedule set for Everyone, enforced in the service on both the category and the schedule routes. Calls that fetch a subscription block the request (20 s per source in `category_fetch`); the SPA gives them `LONG_TIMEOUT_MS` (180 s). There are no per-category override routes (`test_there_are_no_per_category_override_routes`).

### Schedules (`webapi/schedules.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /schedules` | `list_schedules` -> `schedules.list_view` | none | `items` (schedule summaries), `household_time_zone`, `coverage_gaps`, `active_overrides: [{id, schedule_name, target_label, target_kind, expires_at}]` | none | `useSchedulesQuery` (`schedules.ts`) |
| `POST /schedules` | `create_schedule` -> `schedules.add_schedule` | `name` (200), `windows`, `time_zone` (64, default `UTC`), `lockout_all`, `is_fallback` (bools) | 201 notice `schedules.add.done` (`name`) + `id` | 400 `schedules.name.required`, `schedules.windows.no_day`, `.no_time`, `.none`, `.over_limit`, `schedules.time_zone.invalid`; 409 `schedules.add.duplicate` | `schedulesApi.create` |
| `DELETE /schedules/<schedule_id>` | `delete_schedule` -> `schedules.schedule_or_404`, `schedules.delete_schedule` | none | notice `schedules.delete.done` | 404 `schedules.not_found` | `schedulesApi.remove` |
| `POST /schedules/<schedule_id>/copy` | `copy_schedule` -> `schedules.copy_schedule` | `{}` | 201 notice `schedules.copy.done` (`source`, `name`) + `id` | 404 | `schedulesApi.copy` |
| `POST /schedules/bulk-delete` | `bulk_delete_schedules` -> `schedules.bulk_delete` | `ids` | notice `schedules.bulk_delete.done` (`count`) | 400 `common.no_selection` | `schedulesApi.bulkDelete` |
| `POST /schedules/bulk-access` | `bulk_access_schedules` -> `schedules.bulk_access` | `ids`, `access` | notice `schedules.bulk_access.done` (`count`; level error when none applied) + `.skipped_too_large` (`names`, `max`: schedules left out because they block a category over the size limit and `access` isn't Everyone) | 400 `common.no_selection`; 409 `common.stale_selection` | `schedulesApi.bulkAccess` |
| `GET /schedules/export.csv` | `export_schedules` -> `schedules.export_csv` | none | CSV `schedules.csv` | none | `DownloadButton` (`SchedulesPage.tsx`) |
| `GET /schedules/<schedule_id>` | `get_schedule` -> `schedules.detail` | none | `schedule`, `access`, `category_ids`, `all_categories [{id, name, over_threshold}]`, `max_scoped`, `coverage_gaps` | 404 | `useScheduleQuery` |
| `PUT /schedules/<schedule_id>` | `put_schedule` -> `schedules.schedule_or_404`, `schedules.update_schedule` | `name` (`null` or absent = unchanged), `windows`, `time_zone`, `lockout_all`, `is_fallback`, `access`, `category_ids` (ids, or `null`/absent = unchanged) | notice `schedules.update.done` | 400 as create; 404; 409 `schedules.name.taken`, `common.stale_selection`, `schedules.categories.too_large` (`names`, `max`: the schedule would keep a category over the size limit, sent or kept, without being for Everyone; lockout or not) | `schedulesApi.update` |

A window is `{days: ["mon", ...], start_time: "HH:MM", end_time: "HH:MM"}`; an end before the start runs past midnight, equal start and end means all day. A schedule summary is `{id, name, time_zone, lockout_all, is_fallback, is_global, category_count, windows}`. The update is one atomic save ([services.md](services.md)).

### Devices (`webapi/devices.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /devices` | `list_devices` -> `devices.list_view` | `q`, `page`, `per_page` | paginated roster + `pending` (with `login_attempts`), `spoof_quarantine`, `groups`, `household_paused_at`, `any_devices_exist`, `assignment_options` | none | `useDevicesQuery` (`devices.ts`) |
| `POST /devices` | `create_device` -> `devices.add_device` | `mac_address` (40), `label` (200), `assignment` (40) | 201 notice `devices.add.done` (`mac`) | 400 `devices.mac.invalid`; 409 `devices.add.duplicate` | `devicesApi.create` |
| `POST /devices/import` | `import_devices` -> `devices.import_csv` | multipart `csv_file` | notice `devices.import.done` (`count`; level error when 0) + `.duplicates`, `.invalid` (`names`) | 400 `devices.import.no_file`, `.too_large`, `.not_text`, `.empty` | `devicesApi.importCsv`, `settingsApi.importDevices` |
| `GET /devices/export.csv` | `export_devices` -> `devices.export_csv` | none | CSV `devices.csv` | none | `DownloadButton` (`DevicesPage.tsx`) |
| `GET /devices/<device_id>` | `get_device` -> `devices.detail` | none | `device`, `assignment` (encoded string), `assignment_options`, `schedules` (every schedule that reaches them, each with `via`, `targets`, `on_now`, `until`, `shifted`, `category_ids`) and `blocked_categories` (one row per reason: `{category {id, name} or null for a full lockout, schedule_id or null for at all times, via, now, until, note: null, "empty" or "too_large"}`; `services/schedule_reach.blocking`, internal #256) | 404 `devices.not_found` | `useDeviceQuery` |
| `PATCH /devices/<device_id>` | `patch_device` -> `devices.device_or_404`, `devices.update_device` | `label` (200), `assignment` (40), `bump_enabled`, `bypass_login` (bools) | notice `devices.update.done` | 404 | `devicesApi.update` |
| `DELETE /devices/<device_id>` | `delete_device` -> `devices.device_or_404`, `devices.delete_device` | none | notice `devices.delete.done` | 404 | `devicesApi.remove` |
| `POST /devices/<device_id>/bypass-login` | `device_bypass_login` -> `devices.bypass_login` | `{}` | notice `devices.bypass.done` | 404 | `devicesApi.bypassLogin` |
| `POST /devices/<device_id>/dismiss-pending` | `device_dismiss_pending` -> `devices.dismiss_pending` | `{}` | notice `devices.dismiss.done` | 404 | `devicesApi.dismissPending` |
| `POST /devices/<device_id>/pause` | `device_pause` -> `devices.pause_device` | `{}` | notice `devices.pause.done`, or `devices.pause.ignored` (level error) | 404 | `devicesApi.pause` |
| `POST /devices/<device_id>/resume` | `device_resume` -> `devices.resume_device` | `{}` | notice `devices.resume.done` | 404 | `devicesApi.resume` |
| `POST /devices/pause-all` | `devices_pause_all` -> `devices.pause_all(conn, request.remote_addr)` | `{}` | notice `devices.pause_all.done` (`count`) + `devices.pause_all.exempt` when the caller's own device stays online | none | `devicesApi.pauseAll` |
| `POST /devices/resume-all` | `devices_resume_all` -> `devices.resume_all` | `{}` | notice `devices.resume_all.done` (`count`) | none | `devicesApi.resumeAll` |
| `POST /devices/bulk-assign-group` | `devices_bulk_assign_group` -> `devices.bulk_assign_group` | `ids`, `group_id` (int, optional) | notice `devices.bulk_group.done` (`count`, `group`) | 400 `devices.bulk_group.no_group`, `common.no_selection`; 404 `groups.not_found` | `devicesApi.bulkAssignGroup` |
| `POST /devices/bulk-ignore` | `devices_bulk_ignore` -> `devices.bulk_set_ignored` | `ids`, `ignored` (bool) | notice `devices.bulk_ignore.on` / `.off` (`count`) | 400 `common.no_selection` | `devicesApi.bulkIgnore` |
| `POST /devices/bulk-pause` | `devices_bulk_pause` -> `devices.bulk_pause` | `ids` | notice `devices.bulk_pause.done` (`count`) | 400 `common.no_selection` | `devicesApi.bulkPause` |
| `POST /devices/bulk-resume` | `devices_bulk_resume` -> `devices.bulk_resume` | `ids` | notice `devices.bulk_resume.done` | 400 `common.no_selection` | `devicesApi.bulkResume` |
| `POST /devices/bulk-delete` | `devices_bulk_delete` -> `devices.bulk_delete` | `ids` | notice `devices.bulk_delete.done` | 400 `common.no_selection` | `devicesApi.bulkDelete` |
| `DELETE /spoof-quarantine/<ipv4>` | `clear_spoof_quarantine` -> `devices.clear_spoof_quarantine` | none | notice `devices.spoof.cleared` (`ip`) | 404 `devices.spoof.not_found` (also for a malformed address) | `devicesApi.clearSpoof` |

A device row carries `assignment {kind: none|ignored|user|group, id, label}`, `ignored`, `group_ignored`, `effective_ignored`, `bump_enabled`, `bypass_login`, `group_bypass_login`, `paused_at`, `pending`, plus binding-derived `current_ip`, `current_hostname`, `network_last_seen`, `binding_source` and the OUI `manufacturer`. Assignment values are encoded as `""` (unassigned), `"ignored"`, `"user:<id>"`, `"group:<id>"` (`assignment_options` lists them). Devices whose only bindings are outside `local_network` are hidden. `POST /devices/cleanup-stale` lives in `webapi/settings.py`.

### Device groups (`webapi/groups.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `POST /groups` | `device_group_create_group` -> `groups.add_group` | `name` (200; the service allows 100) | 201 notice `groups.add.done` | 400 `groups.name.required`, `.too_long`; 409 `groups.add.duplicate` | `groupsApi.create` (`devices.ts`) |
| `DELETE /groups/<group_id>` | `device_group_delete_group` -> `groups.group_or_404`, `groups.delete_group` | none | notice `groups.delete.done` | 404 `groups.not_found` | `groupsApi.remove` |
| `GET /groups/<group_id>` | `device_group_get_group` -> `groups.detail` | none | `group`, `active_schedules`, `active_override`, `override_schedules`, `pause {device_count, paused_count}`, `members`, `addable_devices`, `global_domains`, `schedules` (every schedule that reaches them, each with `via`, `targets`, `on_now`, `until`, `shifted`, `category_ids`) and `blocked_categories` (one row per reason: `{category {id, name} or null for a full lockout, schedule_id or null for at all times, via, now, until, note: null, "empty" or "too_large"}`; `services/schedule_reach.blocking`, internal #256) | 404 | `useGroupQuery` |
| `GET /groups/<group_id>/domains` | `device_group_get_group_domains` -> `groups.assigned_domains_page` | `page`, `per_page` | paginated assigned domains | 404 | `fetchGroupDomains` |
| `POST /groups/<group_id>/devices` | `device_group_add_group_devices` -> `groups.add_devices` | `device_ids` | notice `groups.add_devices.done` (`count`, `group`) | 400 `common.no_selection`; 404 | `groupsApi.addDevices` |
| `DELETE /groups/<group_id>/devices/<device_id>` | `device_group_remove_group_device` -> `groups.group_or_404`, `groups.remove_device` | none | notice `groups.remove_device.done` (`name`) | 404 `groups.not_found`, `groups.remove_device.not_member` | `groupsApi.removeDevice` |
| `PUT /groups/<group_id>/bypass-login` | `device_group_put_group_bypass_login` -> `groups.set_bypass_login` | `enabled` (bool) | notice `groups.bypass.on` / `.off` | 404 | `groupsApi.setBypassLogin` |
| `PUT /groups/<group_id>/ignored` | `device_group_put_group_ignored` -> `groups.group_or_404`, `groups.set_ignored` | `enabled` (bool) | notice `groups.ignored.on` / `.off` | 404 | `groupsApi.setIgnored` |
| `POST /groups/<group_id>/pause` | `device_group_pause_group` -> `groups.group_or_404`, `groups.pause_group` | `{}` | notice `groups.pause.done` (`count`), or `groups.pause.ignored` (level error) | 404 | `groupsApi.pause` |
| `POST /groups/<group_id>/resume` | `device_group_resume_group` -> `groups.group_or_404`, `groups.resume_group` | `{}` | notice `groups.resume.done` (`count`) | 404 | `groupsApi.resume` |

View names carry a `device_group_` prefix because `webapi/allowlist.py` already has `get_group`, `delete_group` and friends on the same blueprint.

### Report (`webapi/report.py`)

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /report` | `report_page` -> `report.ReportFilters.from_args`, `report.report_view` | `target`, `user` (legacy username), `status` (`blocked`, `allowed`), `days` (1, 7, 14, 30; else 7), `show_routine`, `show_native_blocks` | `filters`, `resolver_error`, `totals {total, allowed, blocked, blocked_pct}`, `hidden {routine, native_blocks}` (rows each switch keeps out of this view, internal #144), `daily [{date, allowed, blocked}]`, `traffic {counted_from, unwanted {count, regular, pct}, own_rules {count}, daily [{date, unwanted, regular, own_rules}], by_rule [{rule, name, count}], top_unwanted [{domain, count}], hours [{hour, allowed, blocked}]}` (internal #145; follows `target` and `days` only), `top_domains`, `rows`, `row_limit`, `pending` (each row carries `reason`, plus `outcome` and `outcome_name`: the group the Result column shows and its category or AdGuard list) | none | `useReportQuery` (`report.ts`, polls every 30 s) |
| `POST /report/approve` | `report_approve` -> `report.approve` | `log_id` (int), `scope` (`user` default, `device`, `group`, `global`), `widen_to` (253) | one of: `{outcome: "approved", notice}`, `{outcome: "review_path", domain_id, prefill_path}`, `{outcome: "confirm_widen", host, parent, categories, label, label_kind}`, `{outcome: "in_allowlist_group", group_id, notice}` | 404 `report.approve.not_found`, `.domain_gone`; 400 `report.approve.bad_scope`, `.unapprovable` (`reason`), `.no_user`, `.no_device`, `.no_group`, `.show_needs_person`, `.bump_site` (`domain`) | `reportApi.approve` |
| `POST /report/dismiss` | `report_dismiss` -> `report.dismiss_request` | `log_id` (int) | notice `report.dismiss.done` | none | `reportApi.dismiss` |

Rows are `{id, ts, approval_requested_at, username, user_id, device_id, device_label, device_mac, ip_address, domain, path, series_id, series_name, item, allowed, reason, approvable}`; `item` is `{integration, kind}` for a row whose `series_id` names a YouTube video (a `yt_` reason) or a Crunchyroll show, else null (`report.item_of()`, internal #228), so the SPA links the name to the service; `pending` lists every row with an outstanding approval request, whatever the filter. `confirm_widen` and `in_allowlist_group` keep the request pending; re-post with `widen_to` = `parent` to allow the parent domain. Approval success codes: `report.approve.show_done`, `.show_done_everyone`, `.allowed`, `.allowed_everyone`, `.allowed_group`, `.allowed_parent`, `.allowed_parent_everyone`, `.allowed_parent_group` (each with the AdGuard apply follow-up), `.domain_done`, `.domain_done_everyone`, `.domain_done_group`. The decision tree is in [services.md](services.md); reason values are in [../database/schema.md](../database/schema.md).

### YouTube (`webapi/youtube.py`)

All paths start with `/integrations/youtube`.

| Endpoint | Handler -> service | Request | Response | Errors | SPA client |
|---|---|---|---|---|---|
| `GET /integrations/youtube` | `youtube_view` -> `youtube.view` | none | `enabled`, `api_key_set`, `watch_url`, `settings`, `setting_limits`, `people`, `channels` (each with `include_videos`, `include_shorts` and `older_videos`: `loading`, `complete` or `limit`), `videos`, `requests`, `unwatched`, `blocked`, `sync`, `required_domains` | none | `useYouTubeQuery` (`youtube.ts`) |
| `GET .../usage` | `youtube_usage` -> `youtube.usage` | none | `quota_day`, `units_used`, `daily_limit`, `percent`, `exhausted`, `searches_used`, `search_limit`, `search_exhausted`, `next_reset_at`, `by_purpose`, `history` (14 days), `last_error` | none | `useYouTubeUsageQuery` |
| `PUT .../api-key` | `youtube_set_key` -> `youtube.set_api_key` | `api_key` (required, 100) | notice `youtube.api_key.saved`, or `.saved_unchecked` (warning) | 400 `youtube.api_key.invalid`, `.rejected` (`reason`; previous key kept) | `youtubeApi.setKey` (long timeout) |
| `DELETE .../api-key` | `youtube_clear_key` -> `youtube.clear_api_key` | none | notice `youtube.api_key.cleared` | none | `youtubeApi.clearKey` |
| `PUT .../settings` | `youtube_settings` -> `youtube.update_settings` | `quota_daily_limit`, `search_quota_daily`, `sync_interval_hours`, `search_retention_days`, `channel_video_limit` (ints, all required; ranges in `yt_policy.INT_SETTINGS`) | notice `youtube.settings.saved` | 400 `youtube.settings.out_of_range` (`min`, `max`; `field` = the setting) | `youtubeApi.saveSettings` |
| `PUT .../enabled` | `youtube_set_enabled` -> `youtube.set_enabled` | `enabled` (bool) | notice `youtube.enable.on` / `.off` + apply follow-up | 409 `youtube.enable.needs_key` | `youtubeApi.setEnabled` |
| `PUT .../people/<user_id>` | `youtube_person` -> `youtube.update_person` | `enabled`, `include_shorts`, `search_enabled` (bools), `search_daily_limit` (int, 0 to 100) | notice `youtube.person.saved` (`name`) + apply follow-up | 404 `youtube.person.not_found`; 400 `youtube.search_limit.out_of_range`; 409 `youtube.disabled` | `youtubeApi.savePerson` |
| `POST .../people/<user_id>/search-bonus` | `youtube_search_bonus` -> `youtube.add_search_bonus` | `extra` (int, 1 to 100) | notice `youtube.search_bonus.added` (`name`, `extra`, `total`) | 400 `youtube.search_bonus.out_of_range`; 404 `youtube.person.not_found` | `youtubeApi.addSearchBonus` |
| `POST .../channels` | `youtube_add_channel` -> `youtube.add_channel` | `channel` (a link, `@handle` or channel ID; required, 300), `access`, `content` (optional: `videos`, `both` or `shorts`, written with the approval; left out, a new channel covers its videos and an approved one keeps its setting) | 201 notice `youtube.channel.approved` (`title`) | 400 `youtube.channel.bad_input`, `.not_found`, `youtube.access.required`, `validation.invalid` (an unknown `content`; the service's own `youtube.channel.bad_content` is a backstop); 409 `youtube.blocked.unblock_first` + the lookup errors | `youtubeApi.addChannel` (long timeout) |
| `PUT .../channels/<channel_id>/access` | `youtube_channel_access` -> `youtube.set_channel_access` | `access` | notice `youtube.access.saved` (`title`) | 400 `youtube.access.required`; 404 `youtube.channel.gone` | `youtubeApi.setAccess` (`kind: "channels"`) |
| `PUT .../channels/<channel_id>/shorts` | `youtube_channel_shorts` -> `youtube.set_channel_shorts` | `include_shorts` (bool) | notice `youtube.channel.shorts_on` / `.shorts_off` | 404 `youtube.channel.gone` | `youtubeApi.setChannelShorts` |
| `PUT .../channels/<channel_id>/content` | `youtube_channel_content` -> `youtube.set_channel_content` | `content` (`videos`, `both` or `shorts`) | notice `youtube.channel.content_videos` / `.content_both` / `.content_shorts` | 404 `youtube.channel.gone` | `youtubeApi.setChannelContent` |
| `PUT .../channels/<channel_id>/live` | `youtube_channel_live` -> `youtube.set_channel_live` | `include_live` (bool) | notice `youtube.channel.live_on` (asks for a sync) / `.live_off` | 404 `youtube.channel.gone` | `youtubeApi.setChannelLive` |
| `DELETE .../channels/<channel_id>` | `youtube_remove_channel` -> `youtube.remove_channel` | none | notice `youtube.channel.removed` | 404 `youtube.channel.gone` | `youtubeApi.remove` (`kind: "channels"`) |
| `POST .../videos` | `youtube_add_video` -> `youtube.add_video` | `video` (a link or video ID; required, 300), `access` | 201 notice `youtube.video.approved` (+ `youtube.video.not_embeddable` warning) | 400 `youtube.video.bad_input`, `.not_found`, `youtube.access.required`; 409 `youtube.blocked.unblock_first` + the lookup errors | `youtubeApi.addVideo` (long timeout) |
| `PUT .../videos/<video_id>/access` | `youtube_video_access` -> `youtube.set_video_access` | `access` | notice `youtube.access.saved` | 400 `youtube.access.required`; 404 `youtube.video.gone` | `youtubeApi.setAccess` (`kind: "videos"`) |
| `DELETE .../videos/<video_id>` | `youtube_remove_video` -> `youtube.remove_video` | none | notice `youtube.video.removed` (the cached video row stays) | 404 `youtube.video.gone` | `youtubeApi.remove` (`kind: "videos"`) |
| `POST .../approvals/remove` | `youtube_remove_approvals` -> `youtube.remove_approvals` | `channel_ids`, `video_ids` (string lists), `all` (bool) | notice `youtube.approvals.removed` (`channels`, `videos`) | 400 `youtube.approvals.bad_ids`, `.none_selected` | `youtubeApi.removeApprovals` |
| `POST .../unwatched/keep` | `youtube_keep_unwatched` -> `youtube.keep_unwatched` -> `youtube_audience.keep` | `kind` (`video` or `channel`), `target_id` (required, 64) | notice `youtube.unwatched.kept` (`days`) | 404 `youtube.unwatched.not_found` | `youtubeApi.keepUnwatched` |
| `POST .../blocked` | `youtube_block` -> `youtube.block` | `kind` (`video` or `channel`), `target` (a link or ID; required, 300) | 201 notice `youtube.blocked.channel_added` / `.video_added` (`title`) | 400 `youtube.channel.bad_input`, `.not_found`, `youtube.video.bad_input`; lookup errors only when a handle must be resolved | `youtubeApi.block` (long timeout) |
| `DELETE .../blocked/<kind>/<target_id>` | `youtube_unblock` -> `youtube.unblock` | none | notice `youtube.blocked.removed` (not approved again) | 404 `youtube.blocked.not_found` | `youtubeApi.unblock` |
| `POST .../requests/<request_id>/decision` | `youtube_decide` -> `youtube.decide_request` | `action` (`approve_video`, `approve_channel` or `decline`), `note` (300), `access` (optional; default = the requester), `content` (optional, for `approve_channel`, as on `POST .../channels`) | the approval's notice, or `youtube.request.declined` | 404 `youtube.request.not_found`; 409 `youtube.request.already_decided`; 400 `youtube.request.no_channel`, `.bad_action` + the approval's own errors | `youtubeApi.decide` (long timeout) |
| `POST .../sync` | `youtube_sync` -> `youtube.request_sync` | `{}` | notice `youtube.sync.requested` | 409 `youtube.api_key.missing` | `youtubeApi.syncNow` |

The household switch (`enabled`) is off by default; while it is off nothing is enforced and nobody can be switched on (`409 youtube.disabled`). The API key is write-only. A lookup on YouTube answers `409 youtube.api_key.missing`, `503 youtube.quota_exceeded` or `502 youtube.lookup_failed` when it can't complete; lookups run before the write transaction. The end-to-end behaviour is in [../features/youtube.md](../features/youtube.md); key setup is in [../features/youtube-api-key.md](../features/youtube-api-key.md).

## Adding an endpoint

1. **Service function** in `dashboard/services/<area>.py`: takes `conn` first plus plain parameters (never `request`), validates, writes in one `db.transaction()` when it touches more than one statement, returns a `Notice` or a dict and raises `ServiceError` / `not_found` with literal codes and literal params dicts ([services.md](services.md)).
2. **View** inside `register(bp)` in `dashboard/webapi/<area>.py`: parse with `payload.json_body()` and `Body` (give every text field a `max_len`), call the service with `context.conn()`, return `responses.notice(...)` (status 201 for a create) or `jsonify(...)`. Give the view a function name unique across all webapi modules.
3. **New module only**: import it in `dashboard/webapi/__init__.py` and append it to `ROUTE_MODULES`. The Dockerfile already copies the whole `webapi/` and `services/` directories.
4. **New top-level module only** (a `dashboard/<name>.py` the code imports): add it to the module `COPY` line in `dashboard/Dockerfile`.
5. **Tests** in `tests/test_api_<area>.py`: use the `signed_in` fixture (adds the CSRF header and a JSON body to every write), seed rows with `tests/api_factories.py`, assert status, `notice.code`/`error.code` and the database effect, and add the session/CSRF checks the area files already have. A GET that needs a query parameter goes into `SAMPLE_QUERY` in `tests/test_api_no_secrets.py`.
6. **SPA client** in `spa/src/api/endpoints/<area>.ts`: a typed function or React Query hook on `api` from `spa/src/api/client.ts`; pass `LONG_TIMEOUT_MS` for calls that wait on the network.
7. **Message codes**: add every new code's English text to `spa/src/i18n/locales/en/server.json` (placeholders `{{name}}` matching the params).
8. **Docs**: this file's endpoint table, plus [services.md](services.md) for a new service function.

```bash
pytest tests/test_api_<area>.py tests/test_i18n_server_codes.py tests/test_api_no_secrets.py tests/test_dashboard_dockerfile.py
cd spa && yarn verify
```

For a manual check, run `python dashboard/dev_server.py` from the repo root (throwaway database; sign in as `admin` / `devpassword123`) and `yarn dev` in `spa/`.

## SPA host

`dashboard/spa_host.py` serves the built SPA at `/app/` (not part of the API): `/app/assets/<file>` with a one-year immutable cache, any other `/app/<path>` as `index.html` with `no-store`, the SPA's own CSP on every response, and a plain-text 503 when the image has no build (`OG_SPA_DIST` overrides the build directory). See [../frontend/overview.md](../frontend/overview.md).

## Gotchas

- **The cross-origin 403 is plain text, not the JSON envelope.** `dashboard._reject_cross_origin_writes` runs before the API guard and answers `Cross-origin request blocked.`; the SPA sees it as `http.unexpected`. Guard: `tests/test_api_foundation.py::test_cross_origin_write_is_blocked_by_the_existing_origin_check`.
- **Every write needs a JSON body, even with no parameters.** `guards._require_body_type` answers 415 to a POST/PUT/PATCH without `application/json` (or multipart); only a bodyless DELETE is exempt, so the SPA sends `{}`. Guard: `tests/test_api_foundation.py::test_write_without_json_content_type_is_refused_before_auth_is_even_checked`.
- **Upload endpoints must never call `payload.json_body()`.** The guard lets multipart through, but `json_body()` itself refuses anything but JSON; read `request.files` with a capped read instead. Guard: `tests/test_api_settings.py::test_ca_upload`, `tests/test_api_devices.py::test_import_names_duplicates_and_bad_cells`.
- **View function names are endpoint names on one shared blueprint.** Two modules defining the same function name make `create_api_blueprint()` fail at registration, which breaks every API test; that is why `webapi/groups.py` prefixes its views with `device_group_`. Guard: every test using the `api_app` fixture.
- **`create_api_blueprint()` must build a new Blueprint each call.** The tests `importlib.reload(dashboard)` for every test and Flask refuses to add routes to an already-registered blueprint. Guard: the `api_app` fixture in `tests/conftest.py`.
- **`text` is not what the SPA shows.** Changing a service's English `text` only changes the fallback; the SPA renders the server.json entry for `code`. Add or edit both. Guard: `tests/test_i18n_server_codes.py::test_every_server_message_code_has_an_english_translation`.
- **Codes and params must be literals to be checked.** The i18n test reads the AST; a code built with an f-string or params passed as a variable are silently unchecked. Guard: `tests/test_i18n_server_codes.py::test_the_scan_finds_the_codes_it_is_meant_to_find`.
- **Every parameterless GET must answer 200 in the no-secrets scan.** A new GET that needs a query parameter fails `test_no_parameterless_get_endpoint_returns_a_secret` until it is added to `SAMPLE_QUERY`; one that would reach the network fails on the `block_network` fixture. Guard: `tests/test_api_no_secrets.py`.
- **Some DELETEs succeed for an unknown id.** `DELETE /users/<id>`, `/users/<id>/shows/<series_id>`, `/domains/<id>`, `/schedule-overrides/<id>` and the per-user Crunchyroll removal keep the retired classic routes' behaviour of reporting success; the other deletes answer 404. Don't rely on 404 to detect a stale row there. Guard: `tests/test_api_users.py::test_unknown_user_is_404` (per-user actions), `tests/test_api_overrides.py::test_cancel`.
- **Some GETs write.** `GET /report` writes resolved series names back into `access_log`, `GET /integrations/youtube` reconciles `yt_unwatched`, and any request with a session cookie may touch `admin_sessions.last_seen_at` (at most once a minute). Expect a write lock on these reads. Guard: `tests/test_api_report.py::test_series_name_from_user_shows_and_written_back`, `tests/test_youtube_audience.py::test_an_approval_is_listed_once_everyone_it_is_for_has_removed_it`.
- **`GET /meta` must stay cheap.** The SPA polls it every 30 s per open tab and it already runs the whole Health summary (`health.health_counts()` reads status files); `_summary_source()` deliberately leaves out sni-router's live stats. Never add a network call to it. Guard: `tests/test_health_summary.py::test_meta_counts_red_and_amber_parts`.
- **Long calls block a waitress thread.** Category syncs (20 s per source), the sni-router password wait (about 6 s), YouTube and Crunchyroll lookups run inside the request; the SPA uses `LONG_TIMEOUT_MS` for them and waitress has 8 threads (`dashboard._waitress_options`). Guard: `tests/test_api_settings.py::test_admin_save_commits_before_waiting_for_sni_router` (no lock held while waiting).
- **`request.remote_addr` is the real client only behind dashboard-tls.** Waitress trusts exactly one `X-Forwarded-For` hop from 127.0.0.1; the login rate limiter and `POST /devices/pause-all` (which keeps the caller's own device online) depend on it. Guard: `tests/test_api_devices.py::test_pause_all_keeps_the_admins_own_device_and_excludes_ignored`.
- **The login rate limit is in memory.** `_ADMIN_LOGIN_LIMITER` (5 failures per minute per IP) resets on a restart. Guard: `tests/test_api_auth.py::test_sixth_attempt_within_a_minute_is_rate_limited_even_with_the_right_password`.
- **Unmatched `/api/` URLs get JSON, but only under `/api/`.** `errors.install_app_handlers` checks the path prefix; a typo'd path under `/watch/api/v1/` gets Werkzeug's HTML 404. Guard: `tests/test_api_foundation.py::test_unknown_api_path_is_a_json_404_not_an_html_page`, `test_legacy_404_pages_are_unchanged`.
- **`webapi/serializers.py` is not wired in.** Its `row(..., only=...)` helper states the no-secrets rule but no module imports it; the protection comes from services building explicit dicts. Don't assume a response passed through it. Guard: `tests/test_api_no_secrets.py`.
