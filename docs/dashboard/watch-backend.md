# Watch page backend

The server side of the kid-facing Watch page: how `dashboard/watch_page.py` serves `/watch`, OptiGate's copy of YouTube's player scripts and the `/watch/api/v1` JSON API, how a caller is identified without signing in, and what `services/youtube_watch.py`, `youtube_audience.py` and `youtube_assets.py` decide. Read it before changing anything a kid sees or can do on the Watch page.

**Source:** `dashboard/watch_page.py`, `dashboard/services/watch_viewer.py`, `dashboard/services/youtube_watch.py`, `dashboard/services/youtube_audience.py`, `dashboard/services/youtube_assets.py`; the identity and policy helpers they call in `common/` (`device_identity.py`, `yt_policy.py`, `yt_block.py`, `yt_api.py`, `policy_class.py`); `dashboard/e2e_server.py` (`seed_watch`); `spa/src/watch/api.ts` (the client)
**Related:** [YouTube integration](../features/youtube.md) · [Watch app (frontend)](../frontend/watch-app.md) · [Admin JSON API](api.md) · [Services layer](services.md) · [Security](../security/overview.md) · [Database schema](../database/schema.md)

## At a glance

- Same Flask app and origin as the admin dashboard (`https://<prefix>.home:8787` by default, through dashboard-tls). Blueprint `watch`, built by `watch_page.create_blueprint()` and registered by `watch_page.register(app)` in `dashboard/dashboard.py`, right after `spa_host.register(app)`.
- Three surfaces: `GET /watch` (the built Watch app, `watch.html`), `GET /watch/yt/<name>` (OptiGate's copies of YouTube's IFrame Player API scripts), `/watch/api/v1/...` (17 JSON endpoints).
- No sign-in. The caller is its source IP -> active `device_bindings` row -> `devices` row -> the device's person. Only a device whose person the YouTube integration is switched on for (stage `curated`), that is bump-eligible and for which YouTube isn't blocked right now gets content; everyone else gets a 403 with a reason code. `GET /watch/api/v1/me` always answers, so the page can explain why.
- Writes need `Content-Type: application/json` **and** `X-OptiGate-Watch: 1`, else 403 `watch.bad_request`. No CORS preflight is ever answered.
- Every answer is the viewer's own: approvals for their device's person, group and device, minus what they took off their page; their own requests, favorites and history. Display titles always come from OptiGate's tables, never from a request body.
- The page is not the security gate. The proxy's embed check (`proxy/authz_helper.py`, `yt_policy.decide_video()`) decides what actually plays; the Watch API only decides what is offered.
- YouTube Data API quota is spent from here only by live searches (the day's search allowance), a channel banner lookup (once per channel) and a description lookup (once per video). Catalogue, catalogue search and video status never call YouTube.
- Error bodies use the admin API's envelope (`{"error": {code, text, params, field?}}`, `webapi/errors.install()`); Watch-specific codes are `watch.*` keys in `spa/src/i18n/locales/en/server.json`, alongside the shared `validation.*`, `request.bad_json` and `server.internal`.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add or change a Watch endpoint | the view in `watch_page.create_blueprint()` + a function in `services/youtube_watch.py` | `tests/test_watch_api.py`; `spa/src/watch/api.ts`; new `watch.*` codes in `spa/src/i18n/locales/en/server.json`; this doc |
| Change who may use the page | `watch_viewer.resolve_viewer()`, `require_curated()`, YouTube's `WatchSection` and `Viewer` in `youtube_watch`; `yt_policy.effective_stage()`, `policy_class.bump_eligible()`, `yt_block.block_reason()` | `tests/test_watch_api.py`; [../security/overview.md](../security/overview.md); the DNS side in `controller/dns_rules.py` (`EmbeddedPlayerRules`) |
| Change what the home page lists | `youtube_watch.catalog()`, `_visible_videos()`, `_kept()` | `Catalog` in `spa/src/watch/api.ts`; `tests/test_watch_api.py::test_catalog_hides_shorts_unless_included` |
| Change what may play | `yt_policy.decide_video()` (shared with the proxy) | `tests/test_yt_policy.py::test_decide_video_order`, `tests/test_authz_youtube.py` |
| Change search budgets, caching or fallbacks | `youtube_watch.search_state()`, `youtube_search()`, `SEARCH_CACHE_SECONDS`; ranges in `yt_policy.INT_SETTINGS` | `tests/test_watch_api.py` search tests; the admin settings in [api.md](api.md) |
| Change request rules | shared: `services/curated_requests.py` (`create()`, the cap in `RequestTable.max_pending`); YouTube's: `youtube_watch.REQUESTS`, `_request_target()`, `_refuse_request()`; the parent side `services/youtube.decide_request()` | `tests/test_curated_requests.py`; `tests/test_watch_api.py::test_requests_use_stored_titles_never_the_body_and_dedupe` |
| Change resume or "watched" rules | `youtube_watch._save_progress()`, `RESUME_MIN_SECONDS`, `FINISH_TAIL_SECONDS` | `tests/test_watch_api.py::test_a_video_carries_on_where_it_was_left_and_starts_over_once_finished` |
| Change kids' removals or the admin's "unwatched" list | `services/youtube_audience.py` | `tests/test_youtube_audience.py` |
| Change response headers or the CSP | `WATCH_CSP` (its `img-src` and `frame-src` come from the registry's embedded integrations), `_harden()` in `dashboard/watch_page.py` | `tests/test_watch_api.py::test_watch_page_has_its_own_csp_and_referrer_policy`; security doc |
| Change the player-script mirror | `services/youtube_assets.py` | `tests/test_youtube_assets.py`; the `block_network` fixture in `tests/conftest.py` patches its opener |
| Change the e2e Watch data | `seed_watch()` in `dashboard/e2e_server.py` | `spa/e2e/watch.spec.ts` |

## Registration and serving

```text
dashboard.py: watch_page.register(app) -> app.register_blueprint(create_blueprint())
create_blueprint():
  Blueprint("watch")              no url_prefix; every route carries its full path
  api_errors.install(bp)          ApiError / ServiceError / HTTPException / Exception -> JSON envelope
  before_request _guard           only for paths under /watch/api/v1/: a non-GET/HEAD request needs
                                  mimetype application/json AND X-OptiGate-Watch: 1, else 403 watch.bad_request
  teardown_request _close         closes g.watch_conn
  routes                          /watch, /watch/yt/<name>, API_PREFIX + "/..."
```

App-wide hooks in `dashboard.py` run too: `_reject_cross_origin_writes` (403 for a write whose Origin/Referer host isn't this host) runs before `_guard`; `_no_store_html` adds `X-Frame-Options: DENY` and makes HTML `no-store, must-revalidate`. The Watch page is never framed (it frames YouTube's player), so both are harmless.

Per request, `request_conn()` opens one connection (`g.watch_conn`) and `request_viewer()` resolves the viewer once (`g.watch_viewer`); `_curated()` runs `require_curated()` on it.

| Constant | Value |
|---|---|
| `API_PREFIX` | `/watch/api/v1` |
| `WATCH_HEADER` | `X-OptiGate-Watch` (value `1`) |
| `WATCH_CSP` | `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://i.ytimg.com https://yt3.ggpht.com; font-src 'self' data:; connect-src 'self'; frame-src https://www.youtube-nocookie.com; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'` |

`_harden(response)` sets `WATCH_CSP`, `Referrer-Policy: origin` and `X-Content-Type-Options: nosniff` on the page and the scripts. JSON answers use `json_response()` (`Cache-Control: no-store`). An integration folder's `watch.py` adds its routes in `create_blueprint()` and uses `request_conn()`, `request_viewer()` and `json_response()` ([integration folders](../architecture/integration-folders.md)).

### The HTML entry: `GET /watch`

`watch_page()` serves `watch.html` from `spa_host.spa_dist_dir()` (app config or env `OG_SPA_DIST`, else a `spa_dist` directory next to `spa_host.py`, which is `/app/spa_dist` in the image). The file is the SPA project's second Vite entry (`spa/watch.html` + `spa/src/watch/`), built into the same `dist/` as the admin app ([../frontend/watch-app.md](../frontend/watch-app.md)). Without it: a hardened plain-text 503 `The Watch page isn't included in this build.`.

Why `Referrer-Policy: origin`, not the admin SPA's `same-origin`: the embedded player iframe on `www.youtube-nocookie.com` must receive the Watch page's origin as its Referer. That is what the proxy's embed check compares against `watch_origin.watch_origins()` (`yt_bad_referer` otherwise), and YouTube refuses an embed with no Referer (its error 153). `same-origin` sends nothing cross-origin.

`img-src` allows `i.ytimg.com` (video thumbnails) and `yt3.ggpht.com` (channel avatars and banners; `yt_api._banner()` rewrites YouTube's `yt3.googleusercontent.com` banner URLs to it and drops anything else). `frame-src` allows only the privacy-enhanced embed host, `yt_policy.EMBED_HOST`. Both lists are built from `integration_registry.embedded()`, so another embedded integration's player and picture hosts join them; with YouTube alone the policy is the string above (`tests/test_integration_folders.py`).

### The player scripts: `GET /watch/yt/<name>`

`watch_script(name)`: `name` must be in `youtube_assets.NAMES` (`iframe_api.js`, `www-widgetapi.js`), else a plain 404. The body comes from `youtube_assets.get()`; `None` -> plain-text 503 `YouTube's player couldn't be fetched.`. Success: `text/javascript; charset=utf-8`, `Cache-Control: no-cache`, hardened. Served locally because a Curated device's DNS denies `www.youtube.com`, where YouTube hosts these scripts.

## Identity: who is watching

The shared part lives in `services/watch_viewer.py`, used by every integration watched on the page. Each integration registers a `WatchSection` (its key, how a person is switched on, what blocks it right now, and the code and text of its two own refusals) and gets the same checks in the same order. `watch_viewer.resolve_viewer()` does steps 1-4 and 6 below; `access(conn, viewer, key)` runs one section's switch and block checks. YouTube's section is registered by `youtube_watch` at import.

`youtube_watch.resolve_viewer(conn, request.remote_addr)` returns YouTube's `Viewer` (the shared one plus steps 5, 7 and 8) or `None`:

1. No client IP -> `None`.
2. `device_identity.resolve_device(conn, ip)`: the device of the most recent **active** `device_bindings` row for that IPv4. An active binding whose device was deleted is healed on the spot (a new PREAUTH device, or the re-added device with that MAC), so even a GET can write here. No active binding -> `None`.
3. The device row is re-read with its group: `bypass_login` is the device's or its group's, `group_ignored` the group's Ignore flag.
4. `user` = `device_identity.resolve_user_for_device()`: the device's own person, or `None` (group-only or unassigned devices).
5. `stage` = `yt_policy.effective_stage()`: `curated` only when the household switch (setting `yt_enabled`) is on **and** the device's person has `users.youtube_stage = 'curated'`; a device with no person is never affected (shared devices are out of scope). Read fresh on every request.
6. `bump_ok` = `policy_class.bump_eligible(device, group_ignored)`: `bump_enabled` and the device classifies as AUTHENTICATED (not ignored, not in a group that isn't filtered, not paused, logged in or bypass-login).
7. `options` = `yt_policy.user_options()`: the person's `yt_include_shorts`, `yt_search_enabled`, `yt_search_daily_limit`.
8. `blocked_by` = `yt_block.block_reason()`: `("category", name)`, `("schedule", name)` or `("domain", "")` when `www.youtube.com` or the embed host is blocked for this device right now by a category (assigned to it, or through a schedule active for it now) or by the Domains page (a managed domain row the device isn't granted). A Global Always Allow entry for the same pattern that applies to the device, or a category override, exempts it from a category's block. The integration's own DNS deny of youtube.com doesn't count.

`require_curated(viewer)` (`watch_viewer.require_curated(viewer, viewer.access)`) turns that into an answer for every endpoint except `me`, the page and the scripts. The second and fourth codes are the section's own; the others are shared:

| Condition, checked in order | Status and code |
|---|---|
| no viewer (unknown address, or a device with no active binding) | 403 `watch.unknown_device` |
| stage isn't `curated` (switch off, person not switched on, no person) | 403 `watch.not_curated` (`params.name`) |
| not bump-eligible | 403 `watch.needs_bump` |
| YouTube blocked right now | 403 `watch.blocked_now` |

Because a Curated device always has a person, every request and search a working page records is keyed by `user_id`; the device-keyed branches (`Viewer.requester` returning a device id, `watch.favorite.no_person`) are defensive.

The DNS side matches: for a switched-on person's devices the DNS policy (`dns_rules.EmbeddedPlayerRules`) denies `youtube.com`, `www.youtube.com`, `m.youtube.com`, `music.youtube.com`, `youtube.googleapis.com` and `www.youtubeeducation.com` (never a YouTube Kids host), plus the embed host when the device isn't bump-eligible or YouTube is blocked for it now (`yt_policy.dns_deny_hosts()`). See [../features/youtube.md](../features/youtube.md).

### The address the page was opened at

`watch_origin.canonical_watch_origin()` is `https://<optigate_hostname_prefix>.home`, the kids' origin `kids-tls` serves on port 443, and `watch_origins()` is that origin alone. `watch_viewer.origin_ok(conn, request.host)` tells the page whether it was opened there. `GET /watch` on the admin port (a request `dashboard-tls` marked, `kids_front.KidsFront`) answers 302 to the canonical address, so an old bookmark still works. A page opened elsewhere (another name, `127.0.0.1` in e2e) would have every embed refused by the proxy, so `me` returns `origin_ok: false` and the canonical `watch_url`, and the app shows a link instead of redirecting (a Host-based redirect would loop behind proxies and break the e2e server).

## Endpoint reference

All JSON endpoints are under `/watch/api/v1`. Common answers: the four 403 codes above on everything except `me`; on writes, 403 `watch.bad_request` (no JSON content type or no `X-OptiGate-Watch: 1`), 400 `request.bad_json`, and the admin API's `validation.*` codes from `webapi/payload.Body` (`field` names the key). A path or method that doesn't exist gets Werkzeug's HTML 404/405 (the JSON handlers in `webapi/errors.install_app_handlers` cover only `/api/`). Client functions are in `spa/src/watch/api.ts`.

| Method and path | Handler -> service | Request | Response | Notable errors | Client |
|---|---|---|---|---|---|
| `GET /watch` | `watch_page` | none | `watch.html` | 503 text (no build) | browser |
| `GET /watch/yt/<name>` | `watch_script` -> `youtube_assets.get` | `name`: `iframe_api.js` or `www-widgetapi.js` | JavaScript | 404 / 503 text | the player loader |
| `GET /me` | `watch_me` -> `youtube_watch.me` | none | `watch_url`, `origin_ok`, `integrations` (per registered section: `available`, `reason` -- `unknown`, `not_curated`, `needs_bump`, `blocked_now` or `null`, in `require_curated()`'s order -- and `blocked_by`), `known`; when known also `name`, `stage`, `bump_ok`, `blocked_now`, `blocked_by` (`{kind, name}` or `null`), `include_shorts`, `search` | never (always 200) | `useMeQuery` |
| `GET /catalog` | `watch_catalog` -> `youtube_watch.catalog` | `sort`: `newest` (default) or `oldest` | `channels`, `recent`, `shorts`, `counts {recent, shorts}`, `approved_videos`, `favorites`, `history`, `syncing`, `removed {channels, videos}` | 403s | `useCatalogQuery` |
| `GET /catalog/videos/<name>` | `watch_home_videos` -> `youtube_watch.home_videos` | `name`: `recent` or `shorts`; `page` (digits, default 0), `sort` | a video page: `{videos, next_page}` (48 a page; `next_page` is `null` at the end; `shorts` is always empty unless the person's Shorts option is on) | 404 `watch.list.unknown` | `useHomeVideosQuery` |
| `GET /catalog/search` | `watch_catalog_search` -> `youtube_watch.search_catalog` | `q`, `page`, `sort` | a video page: `{videos, next_page}` (empty for a blank query) | 403s | `useCatalogSearchQuery` |
| `GET /channels/<channel_id>/summary` | `watch_channel_summary` -> `youtube_watch.channel_summary` | `sort` | `counts {videos, shorts}` (how long each list is) and `favorites` (the viewer's favorites from this channel, up to 48): the channel page's tabs | 404 `watch.channel.not_approved` | `useChannelSummaryQuery` |
| `GET /channels/<channel_id>` | `watch_channel` -> `youtube_watch.channel_videos` | `page` (digits, default 0), `sort`, `list` (`videos`, the default, or `shorts`; `CHANNEL_LISTS`, the home page's split) | `channel {channel_id, title, thumbnail_url, banner_url, synced, live_off, live_requested}` (live off for the viewer, and whether they asked for all of it), `live` (its streams on air or upcoming; first page only) plus a video page: `videos` (48), `next_page` | 404 `watch.channel.not_approved`, `watch.list.unknown` | `useChannelQuery` |
| `POST /channels/<channel_id>/live-check` | `watch_channel_live_check` -> `youtube_watch.live_streams` | `{}` (JSON) | `{streams: [video + requested, approved], live_requested}`: its streams on air or coming up. A look by anyone in the last 5 minutes is reused; otherwise 2 quota units, at most 10 looks per person a day, none past 80 % of the quota | 404 `watch.channel.not_approved` (not the viewer's, or blocked); 429 `watch.live.limit`; 503 `watch.live.unavailable` | `watchActions.liveCheck` |
| `GET /videos/<video_id>` | `watch_video` -> `youtube_watch.video_status` | none | `{video_id, resume_seconds, watched, favorite, playable, reason}` | 403s | `refreshLoadedVideo` (updates one tile in place after the player closes) |
| `GET /videos/<video_id>/description` | `watch_video_description` -> `youtube_watch.video_description` | none | `{video_id, description}` (`""` when none or unreachable) | 404 `watch.video.not_approved` | `useDescriptionQuery` |
| `GET /videos/<video_id>/problem` | `watch_video_problem` -> `youtube_watch.video_problem` | none | `{video_id, restricted_mode}`: whether this device's newest embed-page row in the last `RESTRICTED_MODE_WINDOW_SECONDS` (10 min) is `yt_restricted_mode`. Own device only, any video | 404 `watch.video.not_found` (malformed id); 403s | `restrictedModeSeen` (after the player fails) |
| `POST /youtube-search` | `watch_youtube_search` -> `youtube_watch.youtube_search` | `q` (required, 100) | `{source, results, search}`; `source` is `live`, `cache` or `saved` | 403 `watch.search.disabled`; 400 `watch.search.empty` | `watchActions.youtubeSearch` |
| `GET /requests` | `watch_requests` -> `youtube_watch.list_requests` | none | `{items: [request]}` (50 newest, not dismissed) | 403s | `useRequestsQuery` |
| `POST /requests` | `watch_create_request` -> `youtube_watch.create_request` | `kind` (`video`, `channel` or `live`: all live streams from an approved channel), `target_id` (required, 64) | 201 `{notice}`: `watch.request.sent`, or `watch.request.already_pending` | 404 `watch.request.unknown`; 403 `watch.request.blocked`; 409 `watch.request.already_approved`; 429 `watch.request.limit_reached` | `watchActions.request` |
| `POST /requests/<request_id>/cancel` | `watch_cancel_request` -> `youtube_watch.cancel_request` | `{}` | `{notice: watch.request.cancelled}` | 404 `watch.request.not_found`; 409 `watch.request.already_answered` | `watchActions.cancelRequest` |
| `POST /requests/<request_id>/dismiss` | `watch_dismiss_request` -> `youtube_watch.dismiss_request` | `{}` | `{notice: watch.request.dismissed}` | 404 `watch.request.not_found`; 409 `watch.request.still_waiting` | `watchActions.dismissRequest` |
| `POST /requests/dismiss-answered` | `watch_dismiss_answered` -> `youtube_watch.dismiss_answered` | `{}` | `{notice: watch.request.dismissed_all}` | 403s | `watchActions.dismissAnswered` |
| `POST /favorites` | `watch_favorite` -> `youtube_watch.set_favorite` | `video_id` (required, 16), `favorite` (bool) | `{video_id, favorite}` | 404 `watch.video.not_approved` (adding only) | `watchActions.setFavorite` |
| `POST /removed` | `watch_remove` -> `youtube_watch.remove_from_page` -> `youtube_audience.remove_for` | `kind` (`video` or `channel`), `target_id` (required, 64) | `{notice: watch.removed.done}` | 404 `watch.removed.not_yours` | `watchActions.remove` |
| `POST /removed/restore` | `watch_put_back` -> `youtube_watch.put_back` -> `youtube_audience.restore_for` | `kind`, `target_id` | `{notice: watch.removed.restored}` | 403s | `watchActions.putBack` |
| `POST /events` | `watch_event` -> `youtube_watch.record_event` | `video_id` (required, 16), `event` (`play`, `pause`, `end`, `progress`, `unapproved`), `position` (number or `null`) | `{ok: true}` | 400 `watch.event.bad` (malformed video id) | `watchActions.event` (`fetch` with `keepalive`) |

Object shapes:

| Name | Fields |
|---|---|
| video (`video_json`) | `video_id`, `title`, `channel_id`, `channel_title`, `thumbnail_url`, `published_at`, `duration_seconds`, `is_short` (1, 0 or `null` = unknown); in every listed row except `removed.videos` also `resume_seconds` (0 = from the start), `watched`, `favorite` |
| live search result | `video_id`, `title`, `channel_id`, `channel_title`, `thumbnail_url`, `published_at`, `approved` (playable now), `requested`, `channel_requested`, plus `resume_seconds`, `watched`, `favorite` |
| `search` (search state) | `enabled`, `daily_limit` (own limit + today's bonus), `remaining_today`, `live_available`, `reason` (`disabled`, `daily_limit`, `not_configured`, `quota_exhausted` or `null`), `retention_days`, `today` (up to 20 distinct queries that reached YouTube today, newest first) |
| request | `id`, `kind`, `target_id`, `title`, `channel_title`, `thumbnail_url`, `status` (`pending`, `approved`, `declined`), `parent_note`, `created_at`, `decided_at` |
| video status | `video_id`, `resume_seconds`, `watched`, `favorite` (where the viewer left it), `playable` (allowed by `yt_policy.decide_video()` without a lookup **and** an embeddable catalogue row), `reason` (the decision's access-log reason code) |
| video page (`_video_page`) | `videos` (up to `VIDEO_PAGE` = 48, with progress), `next_page` (the next page number, or `null` at the end) |

## What a kid sees (`services/youtube_watch.py`)

### The visible set

`_visible_filter(conn, viewer, where, params)` builds the WHERE clause behind every list: `_visible_videos()` pages it (the home page's `recent`, `shorts`, `favorites` and `history` rows, the long home lists, channel pages and the catalogue search), and `_visible_count()` counts it for the catalog's `counts` (`approved_videos` and `removed` have their own small queries). Every long list goes through `_video_page()`, which asks for `VIDEO_PAGE + 1` rows to know whether a next page exists. A video is visible when it is in `yt_videos` with `embeddable = 1`, neither it nor its channel is on the household block list (`yt_policy.NOT_BLOCKED_SQL`), the kid hasn't hidden it, and one of these holds:

| Source | Rule |
|---|---|
| an approved channel with `include_videos` | regular videos (`is_short = 0`) |
| an approved channel with `include_shorts`, and the person's own Shorts option on | Shorts (`is_short = 1`) |
| a channel approved for both, Shorts option on | also videos not yet known to be either (`is_short` NULL) |
| a directly approved video | always, Short or not |

"Approved" means for everyone, the device's person, its group or the device itself (`yt_policy.approved_ids()`), minus what the person took off their own page (`_kept()` = `approved_ids` minus `youtube_audience.removed_ids()`). The hidden-video clause is omitted entirely when nothing is hidden (`NOT IN (NULL)` would match no row).

### The home page: `catalog(conn, viewer, sort)`

| Key | Contents |
|---|---|
| `channels` | the kept approved channels (`channel_id`, `title`, `thumbnail_url`), by title |
| `recent` | up to 24 (`CATALOG_ROW`) visible regular videos from every kept channel and the direct approvals, by `VIDEO_SORTS[sort]` (date, undated last); the full list pages through `GET /catalog/videos/recent` (`home_videos()`, `HOME_LISTS`) |
| `shorts` | up to 24 visible Shorts; `[]` unless the person's Shorts option is on; the full list is `GET /catalog/videos/shorts` |
| `counts` | how many videos `recent` and `shorts` hold in all, for the tab labels (`shorts` is 0 while the Shorts option is off) |
| `approved_videos` | the kept directly approved videos (embeddable, not blocked), by title |
| `favorites` | up to 48 (`LIBRARY_ROW`) of the person's `yt_favorites` that are still visible, in the chosen order |
| `history` | up to 48 videos from `yt_watch_progress`, most recently watched first, still visible (something since removed or blocked drops out without being forgotten) |
| `syncing` | true when a kept channel was approved but its videos haven't been fetched yet (no `last_synced_at`, no videos), so the page says so instead of looking empty |
| `removed` | what the person took off their page and can put back: removed channels still approved for them, removed direct approvals, and single videos hidden inside a still-approved channel |

`channels`, `approved_videos` and `removed` come from `kept_channels()`, `kept_videos()` and `removed_items()`, which the Kids Dashboard's YouTube list also reads (`services/approved_lists.py`), so the two screens cannot disagree.

### Channels, video status and descriptions

- `channel_videos(conn, viewer, channel_id, page, sort)`: 404 `watch.channel.not_approved` unless the channel is kept for the viewer. The channel plus one `_video_page()` (48, `VIDEO_PAGE`), `next_page` when more exist. Streams on air or upcoming come in `live` above the list; the list has everything else, recordings of past streams included. A channel approved before banners were stored gets one `yt_api.get_channel_banner()` lookup (1 unit), saved to `yt_channels.banner_url`; a failure shows no banner and retries on the next visit.
- `video_status(conn, viewer, video_id)`: `yt_policy.decide_video()` with no resolver (never a YouTube lookup) plus the catalogue's `embeddable` flag, with the viewer's `resume_seconds`, `watched` and `favorite` so the page can update one tile in place instead of fetching its lists again. It ignores the kid's own removals: hiding a video is a tidy-up, not a block.
- `video_description(conn, viewer, video_id)`: only for a playable video (404 otherwise). Read from `yt_videos.description`; a video without one gets a single `yt_api.get_videos(..., purpose="resolve")` lookup (1 unit) whose result is stored; a failure answers `""` and stores nothing.

### Searching

| Kind | Function | Spends quota | Rules |
|---|---|---|---|
| Approved catalogue | `search_catalog(conn, viewer, query, page, sort)` | no | every word (up to 6, `MAX_QUERY_WORDS`) must appear in the title or channel title (`LIKE`, wildcards escaped); paged and sorted on the server through `_video_page()` (48 a page) |
| YouTube | `youtube_search()` | one search, only on a live call | below |

`youtube_search(conn, viewer, raw_query, ip=)`:

1. Search switched off for the person -> 403 `watch.search.disabled`, even for saved results.
2. `normalize_query()`: lowercase, whitespace collapsed, cut to 100 characters (`MAX_QUERY_LEN`); empty -> 400 `watch.search.empty` (field `q`).
3. A `yt_search_cache` row for that normalized query fetched in the last 24 h (`SEARCH_CACHE_SECONDS`) -> `source: "cache"`, free. The cache is household-wide.
4. Else, when `search_state()` says live is available -> `yt_api.search_videos()` (strict SafeSearch, embeddable videos only, 25 results); results are upserted into `yt_search_items` and cached -> `source: "live"`. A YouTube error falls through to saved results.
5. Else -> `source: "saved"`: `yt_search_items` seen within `yt_search_retention_days` (default 5) matching every word, newest first.
6. Always: one `yt_searches` row (`quota_day`, person, raw and normalized query, `source`, `result_count`) and one `access_log` row with reason `yt_search` (domain `www.youtube.com`, path `/results?search_query=<query>`), so searches show on Activity.
7. Results drop anything blocked (video or channel), then carry `approved`, `requested`, `channel_requested` and the progress fields.

`search_state()` decides "live available": the person's limit is `yt_search_daily_limit` (default 10, 0 to 100) plus today's parent-granted bonus (`bonus_today()`: `yt_search_bonus` when `yt_search_bonus_day` is today's quota day); searches today are counted from `yt_searches` with `source` `live` or `link` (`SPENT_SOURCES`; `link` is a video looked up for a link pasted on the Kids Check page, [kids app](../frontend/kids-app.md#a-youtube-video-link)). `reason` is the first of: `disabled`, `daily_limit`, `not_configured` (no API key), `quota_exhausted` (`yt_api.is_search_exhausted()`: the household's daily search allowance is used up or Google refused a search for quota today).

### Requests

Requests go through `services/curated_requests.py`, shared by every curated integration: each describes its request table once (`RequestTable`: table, kinds, the display columns copied from the target, what a target belongs to, the pending cap, the parent side's two refusals) and passes its own target lookup and refusals. YouTube's table is `youtube_watch.REQUESTS`. The kid-side `watch.request.*` codes are the shared module's.

- `create_request(conn, viewer, kind, target_id)` (`curated_requests.create()`): the title, channel and thumbnail come from `yt_search_items` or `yt_videos` (`_request_target()`), never from the body; something never seen -> 404 `watch.request.unknown` ("search for it first"). Then: blocked (video or its channel) -> 403 `watch.request.blocked`; a video already playable or a channel already approved -> 409 `watch.request.already_approved`; already pending -> notice `watch.request.already_pending` (no new row); 20 pending already (`REQUESTS.max_pending`) -> 429 `watch.request.limit_reached`; else a `pending` `yt_requests` row and notice `watch.request.sent`.
- `list_requests()`: the viewer's own, not dismissed, newest 50.
- `cancel_request()`: only the viewer's own pending request; the row is deleted, so it leaves the parent's list too. `dismiss_request()`: only an answered one; sets `kid_dismissed`. `dismiss_answered()`: every answered one. Someone else's request is always 404 (`curated_requests._own()`), so a kid can't learn about it.
- Parents answer on Integrations > YouTube (`services/youtube.decide_request()`, [api.md](api.md)).

### Favorites, history and carrying on

- `set_favorite(conn, viewer, video_id, favorite)`: adding needs a playable video (404 `watch.video.not_approved`), removing always works.
- `record_event(conn, viewer, video_id, event, position, ip=)`: an unknown event or malformed video id -> 400 `watch.event.bad`; a position outside 0 to 86,400 s is dropped. Every event is a `yt_watch_events` row. `play`, `pause`, `end` and `progress` also update `yt_watch_progress` through `_save_progress()` for a video the catalogue knows: finished when the event is `end` or the position is at or past the later of 95% of the duration and 15 s before the end (`FINISH_TAIL_SECONDS`); the stored resume position is 0 when finished or under 10 s (`RESUME_MIN_SECONDS`), else the position (listed as whole seconds). `unapproved` (the page saw an unapproved video playing) also writes an `access_log` row with reason `yt_unapproved_play` for the embed host.

### Taking things off one's own page (`services/youtube_audience.py`)

A kid can remove an approved channel or a directly approved video from their own page, or hide one video inside an approved channel, and put it back. It changes nothing about the approval, anyone else's page or what the proxy allows.

| Function | Does |
|---|---|
| `removed_ids(conn, user_id, kind)` | the person's `yt_user_removed` targets (`kind` `channel` or `video`) |
| `remove_for(conn, user_id, device, kind, target_id)` | only something approved for the device, or a video whose channel is: else 404 `watch.removed.not_yours`; inserts the removal and reconciles in one transaction |
| `restore_for(conn, user_id, kind, target_id)` | deletes the removal and reconciles |
| `reconcile(conn, now=None)` / `_reconcile()` | keeps `yt_unwatched` in line: a row appears (with `since`) when an approval loses its last switched-on watcher, goes when it gains one or the approval goes; removals of approvals that no longer exist are dropped (a hidden video stays hidden while its channel is approved); does nothing while the household switch is off |
| `unwatched(conn, now=None)` | the admin page's "Nobody is watching these" list: reconciles, then every row never kept or kept at least 30 days ago (`REMIND_DAYS`, `reminder: true`), with `title`, `channel_id`, `channel_title`, `since`, `days`, `removed_by` (names) |
| `keep(conn, kind, target_id, now=None)` | the parent keeps it: `kept_at` set, hidden for 30 days; 404 `youtube.unwatched.not_found` |

"Has it" means: approved for a switched-on person by name, or through one of their non-ignored devices or that device's group, and not removed by them. Called from the Watch API (`/removed`, `/removed/restore`) and the admin API (`GET /api/v1/integrations/youtube` reconciles; `POST .../unwatched/keep`).

### OptiGate's copy of the player scripts (`services/youtube_assets.py`)

| Name | Value or behaviour |
|---|---|
| `LOADER_URL` | `https://www.youtube.com/iframe_api` |
| `NAMES` | `iframe_api.js` (the loader), `www-widgetapi.js` (the versioned widget script) |
| `refresh(conn)` | fetches the loader, finds the one escaped widget URL in it (`_WIDGET_URL`), fetches the widget, rewrites the loader to load `/watch/yt/www-widgetapi.js`, stores both in `yt_assets` in one transaction; `AssetError` when the loader's shape changed |
| `get(conn, name)` | unknown name -> `None`, never fetched; missing or older than a day (`REFRESH_SECONDS`) -> one refresh at a time (`_refresh_lock`, non-blocking: others serve what's stored); a failed refresh is logged and the last good copy served |
| limits | 512 KiB per file (`MAX_BYTES`), 10 s timeout, `_OPENER` built with `ProxyHandler({})` so an environment proxy is never used |

The fetch runs inside a `GET /watch/yt/...` request, at most about once a day.

## Rate and quota concerns

| Resource | Spent by | Limit |
|---|---|---|
| YouTube search allowance (per Pacific-time day, `yt_api.quota_day()`) | a live `POST /youtube-search` | household: `yt_search_quota_daily` (default 100); person: `yt_search_daily_limit` (default 10) + today's bonus; a cache hit and saved results are free |
| YouTube units (per Pacific-time day) | a channel banner lookup (1, once per channel), a description lookup (1, once per video) | `yt_quota_daily_limit` (default 10,000), shared with approvals and the catalogue sync |
| Requests | `POST /requests` | 20 pending per person (429) |
| Query size | searches | 100 characters, 6 words for the catalogue search |
| Player scripts | `GET /watch/yt/...` | one refresh a day, no quota |

`yt_api.call()` records every Data API call in `yt_api_calls` and refuses once Google has said the quota is exhausted for the day (`QuotaExceeded`); the admin page shows usage ([api.md](api.md)). There is no per-client request throttle on `/watch/api/v1`: it is LAN-only, unauthenticated, and its writes are small rows. `prune()` in `controller/yt_sync.py` deletes `yt_watch_events`, `yt_searches` and `yt_api_calls` older than 30 days, answered requests decided more than 30 days ago, saved search items past the retention window and cache rows older than 24 h; it runs with the interception profile ([../backend/controller.md](../backend/controller.md)).

## Tables touched

| Table | Read | Written by |
|---|---|---|
| `devices`, `device_bindings`, `groups`, `users` | identity | `device_identity.resolve_device()` heals orphaned bindings |
| `yt_channels`, `yt_channel_users/groups/devices`, `yt_videos`, `yt_video_users/groups/devices`, `yt_blocked` | approvals, catalogue, block list | `channel_videos()` (`banner_url`), `video_description()` (`description`) |
| `yt_user_removed`, `yt_unwatched` | removals | `youtube_audience` |
| `yt_requests` | own requests | `create_request`, `cancel_request`, `dismiss_*` |
| `yt_favorites`, `yt_watch_progress`, `yt_watch_events` | favorites, history, resume | `set_favorite`, `record_event` |
| `yt_searches`, `yt_search_cache`, `yt_search_items` | budget, cache, saved results | `youtube_search` |
| `yt_api_calls`, `settings` (`yt_*`) | quota state | `yt_api` |
| `access_log` | none | `youtube_search` (`yt_search`), `record_event` (`yt_unapproved_play`) |
| `yt_assets` | script bodies | `youtube_assets.refresh` |
| `categories`, `category_domains`, `schedules`, `domains`, `adguard_allowlist` and their grant tables | `yt_block.block_reason()` | none |

Columns and keys: [../database/schema.md](../database/schema.md).

## Tests

```bash
pytest tests/test_watch_api.py tests/test_youtube_audience.py tests/test_youtube_assets.py tests/test_yt_policy.py
cd spa && yarn e2e      # includes e2e/watch.spec.ts against dashboard/e2e_server.py
```

- `tests/test_watch_api.py`: the `kid` fixture makes a Curated person whose device is bound to `127.0.0.1` (the test client's address) with one approved channel and three videos; covers identity refusals, the header rule, catalogue rules, both searches and their budgets, requests, events and resume, favorites and history, banners, descriptions, the CSP and the missing-build 503.
- `tests/test_youtube_audience.py`: removals from the Watch side and the admin's unwatched list.
- `tests/test_youtube_assets.py`: the loader rewrite, keeping the last good copy, unknown names.
- `tests/test_yt_policy.py`, `tests/test_device_identity.py`, `tests/test_authz_youtube.py`: the shared policy, identity and the proxy's enforcement.
- `dashboard/e2e_server.py` `seed_watch()` (`E2E_SEED=watch`): a Curated kid on `127.0.0.1`, a stub IFrame API stored in `yt_assets`, and both quotas marked used up so search can never reach the network.

## Gotchas

- **The Watch API is not what stops an unapproved video.** The proxy's embed check is; `video_status` and the catalogue only decide what is offered, and never call YouTube. Guard: `tests/test_watch_api.py::test_video_status_is_catalog_only`.
- **Writes need both the JSON content type and `X-OptiGate-Watch: 1`.** That pair is the CSRF protection for an unauthenticated API: a cross-site page can't send either without a preflight, which is never answered. A new write endpoint is covered automatically by `_guard`, but only under `API_PREFIX`. Guard: `tests/test_watch_api.py::test_writes_need_the_watch_header_and_json`.
- **Never store display text from a request body.** Requests take titles from `yt_search_items` / `yt_videos`; extra body fields are ignored. Guard: `tests/test_watch_api.py::test_requests_use_stored_titles_never_the_body_and_dedupe`.
- **`Referrer-Policy: origin` is load-bearing.** Changing it to the admin SPA's `same-origin` breaks every embed (the proxy sees no Watch-page Referer, YouTube shows error 153). Guard: `tests/test_watch_api.py::test_watch_page_has_its_own_csp_and_referrer_policy`.
- **The page must be opened at a Watch origin.** Embeds from any other address are refused by the proxy; `me.origin_ok` reports it rather than redirecting. Guard: `tests/test_watch_api.py::test_me_answers_for_anyone_and_explains_the_address`, `tests/test_watch_origin.py::test_the_only_watch_origin_is_the_kids_origin_on_port_443`.
- **A block anywhere else blocks the Watch page.** A category, an active schedule or a Domains-page rule that blocks youtube.com or the embed host for the device makes every endpoint answer `watch.blocked_now`, and `me.blocked_by` says which. Guard: `tests/test_watch_api.py::test_blocked_while_a_category_blocks_youtube_for_the_kid`.
- **Nothing works while the household switch is off.** `effective_stage()` is `None` for everyone then. Guard: `tests/test_watch_api.py::test_nothing_while_the_household_switch_is_off`.
- **`watch.needs_bump` covers every reason a device isn't bump-eligible.** Bump turned off, not yet logged in, paused or ignored all answer it, because `bump_eligible()` requires an AUTHENTICATED device. Guard: `tests/test_watch_api.py::test_a_device_without_bump_gets_nothing`.
- **Shorts need three switches.** A channel-approved Short shows only when the channel includes Shorts and the person's Shorts option is on; a directly approved Short always shows; a "Shorts only" channel hides its regular videos. Guard: `tests/test_watch_api.py::test_catalog_hides_shorts_unless_included`, `::test_a_channel_approved_for_shorts_only_shows_just_its_shorts`.
- **Search off means no search at all.** Even saved results are refused, so a parent's "search off" is absolute. Guard: `tests/test_watch_api.py::test_search_is_refused_when_switched_off_even_for_saved_results`.
- **Only live calls count against a kid's budget.** Cache hits and saved results are free and the cache is shared by the household; `today` lists only queries whose answer is cached. Guard: `tests/test_watch_api.py::test_live_search_costs_quota_is_cached_and_counts_against_the_cap`, `::test_extra_searches_granted_for_today_raise_the_cap_and_lapse_tomorrow`.
- **The block list hides things everywhere.** Blocked videos and channels never appear in the catalogue, either search, favorites or history, and can't be requested. Guard: `tests/test_watch_api.py::test_blocked_things_never_show_and_cannot_be_asked_for`.
- **Hiding is not blocking.** A kid's removal leaves the approval, other kids' pages and the proxy unchanged, and a hidden video is still `playable` by status. Guard: `tests/test_youtube_audience.py::test_a_kid_hides_one_video_inside_a_channel_and_puts_it_back`, `::test_one_kids_removal_does_not_touch_anothers_page`.
- **Some GETs write.** Identity resolution can heal an orphaned binding into a new device row, `/channels/<id>` stores a looked-up banner and `/videos/<id>/description` a description. Guard: `tests/test_device_identity.py::test_resolve_device_self_heals_an_orphaned_binding`, `tests/test_watch_api.py::test_the_description_is_fetched_once_kept_and_only_for_a_playable_video`.
- **Banner and thumbnail hosts must stay inside the CSP.** Only `i.ytimg.com` and `yt3.ggpht.com` load; `yt_api._banner()` rewrites YouTube's banner host and drops any other URL. Guard: `tests/test_watch_api.py::test_a_channels_banner_is_looked_up_once_and_only_ever_from_the_allowed_image_host`.
- **No test may reach YouTube.** The `block_network` fixture patches `services.youtube_assets._OPENER.open` and the `yt_api` openers; a Watch test that searches or fetches must monkeypatch `yt_api.search_videos` / `get_videos` / `call` or the opener. Guard: `tests/test_youtube_assets.py::test_a_failed_refresh_keeps_the_last_good_copy`.
- **A wrong path under `/watch/api/v1/` gets an HTML 404.** The app-level JSON 404/405 handlers only match `/api/`; the Watch client sees `http.unexpected`. No test guards this.
