# Dashboard routes

Every URL the Flask app answers outside the JSON API: the public routes in `dashboard/dashboard.py`, the redirects that keep old classic-interface addresses working, the admin app's host, the Kids Dashboard and the Watch page. Use it to go from a URL to its handler, or to check which routes are public and why. The admin API itself is [api.md](api.md).

**Source:** `dashboard/dashboard.py`, `dashboard/services/ui_links.py`, `dashboard/spa_host.py`, `dashboard/kids_page.py`, `dashboard/watch_page.py`

**Related:** [overview.md](overview.md), [api.md](api.md), [services.md](services.md), [watch-backend.md](watch-backend.md), [../frontend/kids-app.md](../frontend/kids-app.md), [../security/overview.md](../security/overview.md)

## At a glance

- The admin interface is the single-page app at `/app/` and the `/api/v1` JSON API it calls. The server-rendered classic interface, its form posts and its HTTP Basic sign-in were removed in 2.0.
- `dashboard.py` answers four public routes (`/sw.js`, `/ca-cert`, `/blocked`, `/blocked/request-approval`) and 22 redirect rules for the old classic page addresses (`ui_links.CLASSIC_PAGE_RULES` plus `/logout`).
- Outside `dashboard.py`: Flask's `/static/<path:filename>` (icons and the web app manifest), the SPA host at `/app/` (`spa_host.py`), the Kids Dashboard under `/kids` (`kids_page.py`), the Watch page under `/watch` (`watch_page.py`), the OptiGate app's API under `/managed/api/v1` (`managed_api.py`) and the `/api/v1` blueprint. The kid-facing ones and the phone API answer only through `kids-tls` (`KidsFront.PREFIXES`, `kids_front.py`); the box's own landing page at `https://optigate.home/` is not a Flask route but `block_page_server.start_behind_front()` on `127.0.0.1:8789`.
- Every POST, PUT, PATCH or DELETE anywhere in the app first passes the Origin/Referer check `_reject_cross_origin_writes()`; the API adds its own session and CSRF checks ([api.md](api.md)).
- Every response carries `X-Frame-Options: DENY` and a `frame-ancestors 'none'` policy, and every HTML response `Cache-Control: no-store` (`_no_store_html()`).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add a URL for a new admin feature | an API endpoint in `dashboard/webapi/<area>.py` and a page in `spa/src/pages/` | [api.md](api.md); [overview.md](overview.md#adding-a-route-or-endpoint) |
| Make a route public | the route itself, with a comment saying why | [Public routes](#public-routes); [../security/overview.md](../security/overview.md) |
| Change where an old classic address leads | `CLASSIC_PAGE_RULES`, `_ROUTES`, `KEPT_QUERY_KEYS` in `dashboard/services/ui_links.py` | `tests/test_classic_redirects.py`, `tests/test_ui_links.py` |
| Change the admin app's serving or headers | `register()`, `SPA_CSP` in `dashboard/spa_host.py` | `tests/test_api_foundation.py` |
| Change a Watch route | `dashboard/watch_page.py`, `dashboard/services/youtube_watch.py` | [watch-backend.md](watch-backend.md); `tests/test_watch_api.py` |
| Change the blocked page or request-approval flow | `blocked()`, `request_approval()`, `BLOCKED_BODY` | `tests/test_public_routes.py`, `tests/test_kids_front.py`; [../features/dns-filtering.md](../features/dns-filtering.md) |
| Change the service worker | `dashboard/static/sw.js` (bump `CACHE`) | `tests/test_public_routes.py` |

## Public routes

| Method | Path | Handler | Why public | Behaviour |
|---|---|---|---|---|
| GET | `/sw.js` | `service_worker` | Browsers fetch service workers without credentials | `static/sw.js` from the root path (so its scope is the whole app), `Cache-Control: no-cache` |
| GET | `/ca-cert` | `ca_cert` | A public certificate every device must fetch before it trusts the box | `CA_CERT_PATH` as an attachment `optigate-ca.crt` (`application/x-x509-ca-cert`); plain-text 404 until the proxy container has generated it. Reachable on the kids' origin too (`KidsFront.CA_CERT`), and over plain HTTP from dashboard-tls and from the port-80 server (`CaDownload` in `dashboard/ca_download.py`) |
| GET | `/blocked` | `blocked` | Shown to the blocked child, who has no admin login | Served at `https://<optigate hostname>/blocked` through `kids-tls`; a request that came through the admin port is redirected there (302). Status 403 with `BLOCKED_BODY`. Waits `BLOCKED_ROW_SETTLE_SECONDS` (0.4) before it looks, and up to `BLOCKED_ROW_WAIT_SECONDS` (0.9) in all when it finds nothing, because the proxy writes its row about a quarter second after Squid redirects the device; only `BLOCKED_PAGE_WAITERS` (2) requests wait at once, so the page can't take the admin app's threads, and any more look straight away. Looks up the newest denied `access_log` row with a `user_id`, from this client's IP (`ip_address = request.remote_addr`), in the last `BLOCKED_REQUEST_LOOKBACK_SECONDS` (30). When no approval can fix that one's reason and the page has no wording for it (`BLOCK_PAGE_TEXTS`), the newest one that can be asked for, at the same host and for the same person within the same 30 s, comes first (`RecentDenials`). Offers "Request approval" for it, or says the request was sent. A recognized device also gets a link to the Kids Dashboard's Check screen (`KidsDashboardLink`) |
| POST | `/blocked/request-approval` | `request_approval` | Pressed by the blocked child; worst case is one extra pending request | `log_id`: sets `approval_requested_at` only on a denied row from the same IP with no request yet, whose reason isn't in `report.UNAPPROVABLE_REASONS`, within the Kids Dashboard's own limits (`kid_home.AskLimits`): nothing more while the same site waits, nothing for a week after a parent said no, and no more than 10 waiting for the person. Redirects to `/blocked`, with `?ask=declined` or `?ask=limit` when it sent nothing; the page then shows one of its own two texts (`BLOCKED_ASK_REFUSALS`), never the parameter. Through the admin port it writes nothing and redirects (303) to the kids' origin |
| GET | `/static/<path:filename>` | Flask `static` | Icons and the web app manifest; no data | — |
| GET | `/app/`, `/app/<path:subpath>` | `spa` (`spa_host.py`) | The admin app's shell and hashed assets hold no data; it signs in through the API | See [SPA shell](#spa-shell-spa_hostpy) |
| GET, POST | `/kids`, `/kids/api/v1/...` | Kids blueprint (`kids_page.py`) | Kid-facing; the device is identified by source IP | [../frontend/kids-app.md](../frontend/kids-app.md) |
| GET, POST | `/watch`, `/watch/yt/<name>`, `/watch/api/v1/...` | Watch blueprint (`watch_page.py`) | Kid-facing; the viewer is identified by source IP and only a Curated, bump-eligible device gets content | See [Watch page](#watch-page-watch_pagepy) |
| GET, POST | `/managed/api/v1/...` | Managed blueprint (`managed_api.py`) | The OptiGate app on a managed phone; no cookies, each request signed by the phone's own key | [api.md](api.md#managed-phones-webapimanaged_devicespy-managed_apipy) |

The API's only session-free endpoint, `POST /api/v1/auth/login`, is documented in [api.md](api.md).

## Old classic addresses

Bookmarks, browser history and an installed app's old start address still point at the classic pages, so each of their addresses answers a `302` (never `301`, which a browser caches for good) to the same page in the admin app. One view, `classic_page_moved()`, is registered for every rule in `ui_links.CLASSIC_PAGE_RULES` plus `/logout`, GET only. No sign-in check: the redirect reveals nothing and the admin app asks for the sign-in itself. The target comes from `ui_links.spa_url_for()`'s fixed route table, and only the query keys in `KEPT_QUERY_KEYS` are carried over (never the old `message`/`error` flash keys), so it can't be an open redirect.

| Old address | Opens |
|---|---|
| `/`, `/report` | `/app/report` |
| `/users`, `/users/<id>` | `/app/users`, `/app/users/<id>` |
| `/domains`, `/domains/<id>` | `/app/domains`, `/app/domains/<id>` |
| `/adguard-allowlist/<id>`, `/allowlist-groups/<id>` | `/app/allowlist/<id>`, `/app/allowlist-groups/<id>` |
| `/categories`, `/categories/<id>` | `/app/categories`, `/app/categories/<id>` |
| `/schedules`, `/schedules/<id>` | `/app/schedules`, `/app/schedules/<id>` |
| `/devices`, `/devices/<id>`, `/groups/<id>` | `/app/devices`, `/app/devices/<id>`, `/app/groups/<id>` |
| `/integrations`, `/integrations/crunchyroll`, `/integrations/youtube` | the same path under `/app` |
| `/health`, `/events`, `/settings` | `/app/health`, `/app/events`, `/app/settings` (the admin app's router picks the sub-page) |
| `/logout` | `/app/` |

Everything else the classic interface answered (its form posts, the CSV and backup downloads) is gone: a 404, or a 405 for a POST to an address above. The installed app's manifest keeps `start_url: "/"`, which this table sends on to Activity.

## Routes outside dashboard.py

### SPA shell (`spa_host.py`)

| Method | Path | Endpoint | Behaviour |
|---|---|---|---|
| GET | `/app/` (`/app` redirects here) | `spa` | `index.html` with `Cache-Control: no-store`, so a deploy shows on the next navigation |
| GET | `/app/<path:subpath>` | `spa` | `assets/...` → the hashed file with `public, max-age=31536000, immutable` (a missing file or `../` escape is a 404, never `index.html`); any other path → `index.html` for the client-side router |

Every response carries `SPA_CSP`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: same-origin`. Without a build (`spa_dist/index.html` missing) every `/app/` URL answers a plain-text 503. Details: [../frontend/overview.md](../frontend/overview.md).

### Watch page (`watch_page.py`)

Unauthenticated, identified by source IP, outside the admin API. Writes must be JSON with `X-OptiGate-Watch: 1`. Full reference: [watch-backend.md](watch-backend.md).

| Method | Path |
|---|---|
| GET | `/watch` (the built `watch.html`, `WATCH_CSP`, `Referrer-Policy: origin`; 503 without a build) |
| GET | `/watch/yt/<name>` (OptiGate's copies of YouTube's IFrame API scripts; other names 404) |
| GET | `/watch/api/v1/me`, `/catalog`, `/catalog/videos/<name>`, `/catalog/search`, `/channels/<channel_id>`, `/videos/<video_id>`, `/videos/<video_id>/description`, `/videos/<video_id>/problem`, `/requests` |
| POST | `/watch/api/v1/youtube-search`, `/requests`, `/requests/<int:request_id>/cancel`, `/requests/<int:request_id>/dismiss`, `/requests/dismiss-answered`, `/favorites`, `/removed`, `/removed/restore`, `/events` |

### JSON API

Everything under `/api/v1` is the `api` blueprint from `webapi.create_api_blueprint()`: [api.md](api.md). A 404 or 405 under `/api/` is JSON (`api_errors.install_app_handlers`); everywhere else it is Werkzeug's HTML page.

## Gotchas

- **`/` is public and only redirects.** It opens `/app/report`; the retired `ui_default` setting is never read, and an install that still has the row is not affected. Guarded by `tests/test_classic_redirects.py::test_root_ignores_the_retired_interface_switch`.
- **The redirects answer without a build too.** There is no classic page to fall back to any more; `/app/` itself answers a plain-text 503 when the build is missing.
- **`/blocked` correlates by recency and source IP, not by the blocked URL.** It picks the newest denied row with a `user_id` from the same IP within 30 s, or an older one that can be asked for (the table above); without the IP condition another device's DNS block was offered instead. Guarded by `tests/test_public_routes.py::test_blocked_page_only_attaches_the_requesting_devices_own_denial`.
- **`sw.js` must only list files that exist.** `cache.addAll()` fails the worker's whole install on one 404, which would leave browsers on the old worker; 20c removed two classic files from the list and bumped `CACHE` to `pp-static-v5`. Guarded by `tests/test_public_routes.py::test_every_asset_the_service_worker_installs_exists`.
