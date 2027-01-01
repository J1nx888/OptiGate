# YouTube integration

The optional YouTube integration end to end: how a parent's choices on Integrations > YouTube become DNS policy rules, a per-request decision in the proxy on `www.youtube-nocookie.com/embed/<id>`, and playable tiles on the kid-facing Watch page. Read it before changing anything named `yt_*`, the Watch page, or the YouTube branch of `authz_helper.py`.

**Source:** `common/yt_policy.py`, `common/yt_urls.py`, `common/yt_api.py`, `common/yt_block.py`, `proxy/authz_helper.py` (`_decide_youtube`), `proxy/squid.conf.template` (`authz_check`), `controller/yt_sync.py`, `controller/dns_rules.py` (`EmbeddedPlayerRules`), `dashboard/services/youtube.py`, `dashboard/services/watch_viewer.py`, `dashboard/services/youtube_watch.py`, `dashboard/services/youtube_audience.py`, `dashboard/services/youtube_assets.py`, `dashboard/webapi/youtube.py`, `dashboard/watch_page.py`, `spa/src/pages/integrations/youtube/`, `spa/src/watch/`, `common/db.py` (`yt_*` tables, `users.youtube_stage`, `users.yt_*`), `common/backup.py`

**Related:** [YouTube API key how-to](youtube-api-key.md) · [Watch page backend](../dashboard/watch-backend.md) · [Watch app](../frontend/watch-app.md) · [Proxy helpers](../backend/proxy-helpers.md) · [DNS filtering](dns-filtering.md) · [Database schema](../database/schema.md)

## At a glance

- **Optional and off by default.** One household switch, setting `yt_enabled` (`integration_registry.enabled(conn, integration_registry.YOUTUBE)`). Off means no DNS rule, no embed `domains` row, no proxy check and no catalogue sync; the page's only Data API request while off is the key check. Approvals and per-person choices are kept while off.
- **Per person, never per device.** A person is switched on when `users.youtube_stage = 'curated'` (`yt_policy.STAGE_CURATED`, the only stage; any other stored value means "not switched on"). It covers every device assigned to that person. A device with no person is never affected.
- **One decrypted YouTube host.** Only `www.youtube-nocookie.com` (`yt_policy.EMBED_HOST`) is ever bumped. Its `domains` row (`bump`, global, protected, `kind='generic'`) exists only while the switch is on and at least one person is switched on (`yt_policy.sync_embed_domain()`).
- **DNS side (controller).** A switched-on person's devices are denied exactly `youtube.com`, `www.youtube.com`, `m.youtube.com`, `music.youtube.com`, `youtube.googleapis.com` and `www.youtubeeducation.com`, plus the embed host when the device can't be checked (not bump-eligible) or YouTube is blocked for it right now. Devices the Watch page can play on get a SafeSearch exemption for the embed host. No YouTube Kids host is ever named.
- **Proxy side.** `authz_helper._decide_youtube()` gates `/embed/<id>`: the Referer must be a Watch-page origin, then `yt_policy.decide_video()` decides. The player's playback-stats requests flag unapproved plays as `yt_unapproved_play`.
- **Watch page.** `/watch` (the SPA's second Vite entry, `spa/watch.html`) plus `/watch/api/v1/*`, unauthenticated, identified by source IP, opened at `https://optigate.home/watch` through `kids-tls` on port 443; the old address on the admin port redirects there.
- **Catalogue.** The controller's `yt-sync` thread (`controller/yt_sync.py`) keeps `yt_videos` current for approved channels every `yt_sync_interval_hours` (default 3); `yt_videos` doubles as the play-time lookup cache.
- **Quota.** Every Data API request writes one `yt_api_calls` row. Searches count against their own daily allowance (`yt_search_quota_daily`, default 100); everything else costs 1 unit against `yt_quota_daily_limit` (default 10,000). The quota day is the Pacific-time date. Playing a video costs nothing.
- **Fail closed.** A malformed id, an unknown request shape, a failed lookup or a video of unknown kind where only one kind is approved is denied.
- **Admin UI:** `/app/integrations/youtube` (the old classic address `/integrations/youtube` redirects there). Every channel and video title on it, and a YouTube row's video on Activity, opens on YouTube in a new tab (the registry's `admin_links`). On a device behind OptiGate that page is filtered like any other.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change what "integration off" means | `dashboard/services/youtube.py` `set_enabled()`; `integration_registry.enabled()` | Guards in `yt_policy.effective_stage()`, `dns_rules.EmbeddedPlayerRules`, `yt_sync.sync_once()`, `youtube_audience.reconcile()`, `youtube.pending_request_count()`; `tests/test_api_youtube.py::test_turning_the_integration_off_undoes_everything_but_keeps_choices_and_approvals` |
| Change who is affected | `yt_policy.effective_stage()`, `yt_policy.normalize_stage()`; `services/youtube.py` `update_person()` | `integration_registry` YouTube entry's `people_sql` (read by `dns_rules.EmbeddedPlayerRules`), `youtube_audience._watched()`; `tests/test_yt_policy.py::test_only_the_persons_switch_counts_never_a_legacy_stage` |
| Change which hosts DNS denies | the YouTube entry's `Embed.site_hosts` in `common/integration_registry.py`, `Embed.dns_deny_hosts()` | `dns_rules.EmbeddedPlayerRules`; `tests/test_controller_yt_dns_rules.py`, `tests/test_embedded_player_dns.py`; [security overview](../security/overview.md) |
| Change what "YouTube is blocked right now" means | `common/yt_block.py` `block_reason()` | `youtube_watch.resolve_viewer()`; `not_ready.blocked_by.*` in `spa/src/i18n/locales/en/watch.json`; `tests/test_controller_yt_dns_rules.py::test_a_schedule_blocks_the_player_only_while_it_is_active`, `tests/test_watch_api.py::test_blocked_while_a_category_blocks_youtube_for_the_kid` |
| Change the per-video decision | `yt_policy.decide_video()` | `youtube_watch._visible_videos()` and `video_status()` (the Watch list must agree); `services/report.py` `ACCESS_LOG_REASON_LABELS` / `UNAPPROVABLE_REASONS`; `reasons` in `spa/src/i18n/locales/en/report.json`; reason table in [schema](../database/schema.md); `tests/test_yt_policy.py::test_decide_video_order` |
| Accept or refuse a player request shape | `common/yt_urls.py` `classify()` (`FORBIDDEN_EMBED_PARAMS`, `RESERVED_EMBED_NAMES`, `_STATS_PATHS`, `_STATIC_PREFIXES`) | `authz_helper._decide_youtube()`; `tests/test_yt_urls.py`, `tests/test_authz_youtube.py::test_shapes_that_could_load_other_videos_are_denied` |
| Change the Referer gate or Watch origins | `yt_policy.canonical_watch_origin()`, `watch_origins()`, `referer_origin()` | `watch_page._harden()` (`Referrer-Policy: origin`), `watch_viewer.origin_ok()`; `authz_check` FORMAT in `proxy/squid.conf.template` and `squid_helper.run("authz_helper", 7, ...)`; `tests/test_squid_conf_regressions.py::test_authz_helper_field_count_matches_squid_conf_template` |
| Change Shorts or channel-content rules | `yt_policy.decide_video()`, `channel_content()`; `services/youtube.py` `CHANNEL_CONTENT`, `set_channel_content()` | `youtube_watch._visible_videos()`; `contentOf()` in `ChannelRow.tsx`; `tests/test_yt_policy.py::test_a_channel_can_be_approved_for_videos_shorts_or_both`, `tests/test_watch_api.py::test_a_channel_approved_for_shorts_only_shows_just_its_shorts` |
| Add an admin action | `dashboard/webapi/youtube.py` + `dashboard/services/youtube.py` | `spa/src/api/endpoints/youtube.ts`, the card under `spa/src/pages/integrations/youtube/`, every new `code` in `spa/src/i18n/locales/en/server.json`; [API reference](../dashboard/api.md); `tests/test_api_youtube.py`, `YouTubePage.test.tsx`, `tests/test_i18n_server_codes.py` |
| Add a Watch page feature | `dashboard/watch_page.py` + `dashboard/services/youtube_watch.py` | `spa/src/watch/api.ts`, `spa/src/watch/YouTubeSection.tsx`; [watch backend](../dashboard/watch-backend.md), [watch app](../frontend/watch-app.md); `tests/test_watch_api.py`, `spa/src/watch/WatchApp.test.tsx` |
| Change the catalogue sync, refresh or pruning | `controller/yt_sync.py` | [controller doc](../backend/controller.md); `tests/test_controller_yt_sync.py` |
| Change quota accounting | `common/yt_api.py` (`COSTS`, `SEARCH_METHOD`, `units_used()`, `searches_used()`, `is_exhausted()`, `is_search_exhausted()`, `mark_exhausted()`) | `yt_sync.check_quota_alerts()`, `yt_sync._interval_seconds()`, `services/youtube.py` `usage()`, `UsageCard.tsx`; keep [youtube-api-key.md](youtube-api-key.md), `YouTubeKeyHelpPage.tsx` and its `key_help` strings in step; `tests/test_yt_api.py::test_searches_have_their_own_allowance_separate_from_the_units` |
| Add a YouTube setting | A `*_SETTING` constant in `yt_policy` (plus `INT_SETTINGS` for a number) | `services/youtube.py` `SETTING_FIELDS`; `common/backup.py` `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS`; `FIELDS` in `LimitsForm.tsx`; `youtube.settings.fields` in `integrations.json`; `YouTubeSettings` in `youtube.ts`; `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded` |
| Add a `yt_*` table or column | `common/db.py` `SCHEMA` and `_migrate_locked()` | `common/backup.py` (`_YOUTUBE_TABLES`, `_YOUTUBE_SCOPE_TABLES`, `_BLOCK_TABLES`, `FORMAT_VERSION`, or `EXCLUDED_TABLES`); [schema](../database/schema.md); `tests/test_db_youtube_schema.py`, `tests/test_backup.py::test_every_table_is_backed_up_or_deliberately_excluded`, `tests/test_backup_youtube.py` |
| Change the block list | `services/youtube.py` `block()`, `unblock()`, `_refuse_blocked()`; `yt_policy.blocked_by_parent()`, `NOT_BLOCKED_SQL` | `youtube_watch._annotate()`, `create_request()`; `tests/test_yt_policy.py::test_the_block_list_beats_every_approval`, `tests/test_watch_api.py::test_blocked_things_never_show_and_cannot_be_asked_for` |
| Change the mirrored player scripts or the Watch CSP | `services/youtube_assets.py`; `watch_page.WATCH_CSP` | `API_SCRIPT` / `EMBED_HOST` in `spa/src/watch/youtubePlayer.ts`; `tests/test_youtube_assets.py`, `tests/test_watch_api.py::test_watch_page_has_its_own_csp_and_referrer_policy` |
| Change the "Nobody is watching" card | `services/youtube_audience.py` | `youtube/UnwatchedCard.tsx` over the shared `pages/integrations/UnwatchedCard.tsx`; `tests/test_youtube_audience.py` |

## How the pieces fit

```text
 Admin, /app/integrations/youtube (SPA)
   |  /api/v1/integrations/youtube/*  (webapi/youtube.py)
   v
 services/youtube.py --------> yt_* tables, users.youtube_stage, settings yt_*
   |  lookups (yt_api)           ^ catalogue (yt_sync)      ^ play-time lookup (yt_api.resolve_video)
   v                             |                          |
 YouTube Data API <--------- controller ---------------- proxy/authz_helper.py
                               | dns_policy: youtube.com deny, embed-host deny/exemption
                               v
                             policy.json -> OptiGate DNS App (per-device rules)

 Kid's bump device (OptiGate CA trusted)
   |  https://optigate.home/watch  -> kids-tls (443) -> watch_page.py (Watch app + /watch/api/v1)
   |  iframe https://www.youtube-nocookie.com/embed/<id>, Referer = Watch origin
   v
 nftables bump_v4 -> sni-router -> Squid ssl-bump -> authz_helper._decide_youtube() -> access_log
```

## End-to-end flow

1. **Key.** The admin saves a key in Setup. `PUT /api/v1/integrations/youtube/api-key` runs `services/youtube.py` `set_api_key()`: format check, save, then one `videos.list` check call (see [youtube-api-key.md](youtube-api-key.md)).
2. **Switch on.** `PUT .../enabled` runs `set_enabled(True)`: refuses with `youtube.enable.needs_key` (409) without a key, sets `yt_enabled = '1'`, calls `yt_policy.sync_embed_domain()` and requests a sync.
3. **Person on.** `PUT .../people/<user_id>` runs `update_person()`: sets `users.youtube_stage = 'curated'` plus the person's Watch options, then `sync_embed_domain()` creates the embed row (`bump`, `is_global = 1`, `protected = 1`).
4. **Controller picks it up** (default 30 s cycles): `controller/sni_router_sync.py` adds `www\.youtube-nocookie\.com` to sni-router's bump/splice list, so a bump device's TLS to it reaches Squid. `controller/dns_policy.py` writes the person's DNS rules (`dns_rules.EmbeddedPlayerRules`, every 10 s); `dns_rules.DomainDenyRules` skips the embed pattern; `dns_rules.EchStripRules` strips the embed host's HTTPS record for bump-eligible devices like any global bump domain.
5. **Approve a channel.** With "Add a channel or video" (`AddForm.tsx`), the admin pastes the channel, chooses who and what it shows (`ContentSelect.tsx`: videos, both, or Shorts only), and clicks Approve. `POST .../channels` runs `add_channel()`: `yt_urls.parse_channel_input()`, `yt_api.get_channel()` (1 unit, purpose `approval`), refusal if blocked, the `yt_channels` row with `include_videos` / `include_shorts` set in the same write as the scope rows (`_apply_access()`), and a "Look now" request (`yt_sync_run_now_requested_at`).
6. **Sync.** Within `yt_sync.CHECK_INTERVAL_SECONDS` (300 s) the controller consumes the request: `sync_channel()` pages the channel's `UULF…` (regular) and `UUSH…` (Shorts) playlists newest first, fetches new ids with `videos.list` in batches of 50 and upserts `yt_videos` with `is_short` known. The first run loads at least four pages per kind whatever the quota use; later runs add new uploads, then keep loading the back catalogue (see [Catalogue sync and pruning](#catalogue-sync-and-pruning)).
7. **Kid opens the Watch page.** `GET /watch/api/v1/me` resolves the viewer from the source IP (`youtube_watch.resolve_viewer()`); data routes pass `require_curated()` (known device, person switched on, bump-eligible, not blocked now) before `catalog()` lists approved, embeddable, not-blocked videos.
8. **Kid taps a video.** `PlayerDialog.tsx` loads OptiGate's copy of the IFrame API (`/watch/yt/iframe_api.js`) and creates the player on `https://www.youtube-nocookie.com/embed/<id>`. `Referrer-Policy: origin` makes the iframe request carry the Watch origin as its Referer.
9. **DNS and routing.** The device resolves the embed host normally (no deny for a playable device; the SafeSearch exemption keeps Restricted Mode off for it). Its tcp/443 goes nftables `bump_v4` -> sni-router -> Squid `127.0.0.1:3140`; `sni_helper.py bump` matches the `bump` row and Squid decrypts.
10. **Decision.** `authz_helper.decide()` checks the LAN, resolves the device, finds the embed row (`global_domain`), sees `EMBED_HOST` and calls `_decide_youtube()`: request class `EMBED_PAGE`, Referer origin in `yt_policy.watch_origins()`, then `decide_video(..., resolver=yt_api.resolve_video)`. An uncached video costs one lookup (1 unit, purpose `resolve`). The result is logged with the video id and title in `access_log.series_id` / `series_name`.
    If the device reached the embed host at YouTube's Restricted Mode address (an app's safe-search option, or SafeSearch on the DNS tier, rewrote the answer), a second row, `yt_restricted_mode`, follows the video's own with the same verdict: see [Restricted Mode](#restricted-mode).
11. **Playback.** The player's own requests (`STATIC`, `PLAYER_API`) pass unlogged. `STATS` requests pass, and an unapproved id in them is logged `yt_unapproved_play` from cache only. Video bytes come from `googlevideo.com`, which is not bumped.
12. **What played.** The page posts `play` / `pause` / `progress` (every 30 s) / `end` to `POST /watch/api/v1/events` (`record_event()`: `yt_watch_events`, `yt_watch_progress`). If the player ever shows a different video, the page reloads the approved one and reports `unapproved`, which is logged `yt_unapproved_play`.

### Restricted Mode

Seen in a real household: two approved videos wouldn't play on a tablet whose YouTube Restricted Mode was on, while the rest of its videos played, and the page only said "This video can't play right now." Restricted Mode by DNS answers YouTube's names with the address of `restrict.youtube.com` or `restrictmoderate.youtube.com`; the device still connects with the usual name, so Squid decrypts it and the helper sees the address as `local_ip`.

- **Proxy.** `common/yt_restricted.py` looks both names up through Quad9 (not the household's DNS, which may be what rewrites them) on a background thread, keeps the IPv4 answers 6 hours and tries a failed name again after 10 minutes. Until they have answered it says nothing. For an `EMBED_PAGE` past the Referer gate at one of them, `_decide_youtube()` adds a `yt_restricted_mode` row after the video's own, with the same verdict; the verdict itself never changes. Its `domain` is the Restricted Mode name, because the access-log dedupe doesn't key on the reason.
- **Watch page.** When the player fails, `PlayerDialog.tsx` asks `GET /watch/api/v1/videos/<id>/problem` (`video_problem()`), and asks once more 2 s later if the answer is no, since the proxy's row can land after the player's error. It answers for the caller's own device and any video: yes when the device's newest embed-page row in the last 10 minutes (twice the dedupe window) is a `yt_restricted_mode` one. The page then says Restricted Mode is on and to ask a parent; on no or an error it keeps "This video can't play right now."
- **Not covered:** Restricted Mode set by the `YouTube-Restrict` request header (browser policy, Family Link); the helper doesn't receive that header. A signed-in account's setting doesn't apply: the Watch page plays signed out.
- **Fix on the device:** turn Restricted Mode off in the app or setting that turns it on, or SafeSearch for that device's person (Safe search on the Sites and shows tab of their page).

## Who is affected

| Condition | Effect |
|---|---|
| `yt_enabled` is not `'1'` | Nothing anywhere: `effective_stage()` returns None, no DNS rule, no embed row, no catalogue sync, `pending_request_count()` is 0 |
| Switch on, person's `youtube_stage` is NULL or any value other than `curated` | Person and their devices untouched; on a bump device, embeds on other websites pass unlogged |
| Switch on, person switched on, device bump-eligible, YouTube not blocked now | `youtube.com` / `www` / `m` denied at DNS; Watch page plays; embed host exempt from SafeSearch for this device |
| Same, device not bump-eligible (`policy_class.bump_eligible()` false) | Embed host also denied at DNS; Watch page answers `watch.needs_bump` |
| Same, YouTube blocked right now (`yt_block.block_reason()`) | Embed host also denied at DNS; Watch page answers `watch.blocked_now` and says what blocks it |
| Device has no person, or is a BYPASS (Ignore) device | Never affected (`effective_stage()` needs a person; BYPASS devices are outside `dns_rules.EligibleDevices`) |

`update_person()` refuses with `youtube.disabled` (409) while the switch is off. The page warns before switching on a child with no bump-eligible device (`curated/useConfirmSwitch.ts`), because their YouTube is then simply blocked.

**The YouTube and YouTube Music apps are not covered.** The site deny names only the website hosts and the embedded player's other addresses, and the apps reach YouTube through other names (such as `youtubei.googleapis.com` and `googlevideo.com`). So on a switched-on person's device, with or without the certificate, youtube.com is blocked in the browser but an installed YouTube app keeps working (confirmed for the YouTube app on a tablet without the certificate). To stop an app, remove it or block it on the device itself, for example with Bark's YouTube setting.

## DNS rules

`dns_rules.EmbeddedPlayerRules` adds these to the DNS policy (see [DNS filtering](dns-filtering.md#the-policy-file) for the file as a whole). It adds nothing while the switch is off.

| Rule | Body | Scope | Purpose |
|---|---|---|---|
| Site deny | an exact-name deny of `youtube.com`, `www.youtube.com`, `m.youtube.com`, `music.youtube.com`, `youtube.googleapis.com` and `www.youtubeeducation.com`, with the embed host added to the list when needed | the devices needing that exact host list (`clients`); one rule per distinct list | Keeps a switched-on person off youtube.com in the browser; answered with the block page when a block-page IP is configured |
| Embed exemption | an exact-name bypass of `www.youtube-nocookie.com` for A and AAAA lookups (`qtypes`) | Devices the Watch page may play on | SafeSearch answers the embed host with YouTube's Restricted Mode address, which refuses many approved videos; the proxy still checks every embed |

The embed pattern (`yt_policy.EMBED_DOMAIN_PATTERN`) is skipped by `dns_rules.DomainDenyRules` for `mode = 'bump'`, so devices of people who aren't switched on keep resolving it and embedded videos on other websites keep working. `dns_rules.NativeFreeRules` never frees `youtube.com` or `youtube-nocookie.com` hosts (`dns_rules._NEVER_AUTO_ALLOW`), so the integration's names never lose SafeSearch through a category allow rule.

## "Blocked right now"

The integration decides how YouTube is watched; categories, schedules and Rules → Sites still decide whether. `common/yt_block.py` `block_reason(conn, device, now)` checks `www.youtube.com` and the embed host (`BLOCKING_HOSTS`, the registry's `Embed.blocking_hosts`; the controller asks `SitePolicy.first_block()` over the same list) and returns the first cause found:

| Cause | Returned | When |
|---|---|---|
| Rules → Sites | `("domain", "")` | A `domains` row matches the host and `matching.device_domain_reason()` grants nothing to the device |
| Category | `("category", name)` | A category listing the host applies to the device (`matching.category_applies_to_device()`) |
| Schedule | `("schedule", name)` | A non-lockout schedule gating that category is active for the device now (`schedule_eval.schedule_is_active_for_device()`) and targets it |

A category match is skipped when it is flagged overridden or a Global Always Allow entry with the same normalized pattern applies to the device (`site_policy.SitePolicy._excepted()`). The integration's own youtube.com deny is never counted.

**Categories that block YouTube on the Watch page.** As for any integration watched on the Watch page (`common/integration_categories.py`), Integrations > YouTube lists every category that carries one of YouTube's own domains (`Embed.owned_domains`: `youtube.com`, `youtube-nocookie.com`, `googlevideo.com`, `ytimg.com`, `ggpht.com`; never a YouTube Kids domain), all ticked. A parent can untick one (`PUT /api/v1/integrations/youtube/categories {unticked}`, `services/youtube.set_categories()`, setting `yt_category_skips`): for switched-on people's bump-enabled devices it then stops blocking those domains, so `block_reason()` (with the `CategoryScope`), the controller's player deny and the category's DNS exceptions all let the Watch page play; the rest of the category (YouTube Kids included), youtube.com in the browser (the integration's own deny) and everyone else stay blocked. The YouTube blocked service is the usual reason: blocking it blocks the Watch page until it is unticked here. The card is the shared `pages/integrations/curated/CategoryScopeCard.tsx`. The controller asks `SitePolicy.first_block()` over `Embed.blocking_hosts` for the DNS rule (`dns_rules.EmbeddedPlayerRules`); the Watch page uses `block_reason()` to say why (`me.blocked_by`). The proxy never calls this module.

## The embed check

`proxy/authz_helper.py` routes by hostname: `decide()` sends any request whose host is YouTube's player host (`integration_registry.by_embed_host()`) to `_decide_youtube()` after the normal domain-assignment check. For a person who isn't switched on, every request passes unlogged. For a switched-on person, a path that could be read as another one (`sent_path.SentPath.has_dot_segment()`) is denied, `yt_blocked_shape`; then `yt_urls.classify()` decides the class from the address as YouTube is sent it:

| `YtRequestKind` | Paths | Decision | Logged |
|---|---|---|---|
| `EMBED_PAGE` | `/embed/<one well-formed id>` with none of `playlist`, `list`, `listtype`, `v` in the query, and not `videoseries` / `live_stream` | Referer origin must be in `watch_origins()`, then `decide_video()` with the lookup resolver | Always, with the decision's reason |
| `EMBED_OTHER` | Any other `/embed` form | Denied | `yt_blocked_shape` |
| `PLAYER_API` | `/youtubei/v1/*` (ids are in the POST body, which helpers never see) | Allowed | No |
| `STATS` | `/api/stats/*` (`docid`), `/ptracking` (`video_id`), `/api/timedtext` (`v`) | Allowed | Each unapproved id: `yt_unapproved_play` (allowed row) |
| `STATIC` | `/s/…`, `/yts/…`, `/generate_204`, `/error_204`, `/favicon.ico`, `/robots.txt` | Allowed | No |
| `OTHER` | Anything else | Denied | `yt_blocked_shape` |

The Referer is the helper's sixth field (`%{Referer}>h` in `proxy/squid.conf.template`); `yt_policy.referer_origin()` accepts only an `https` Referer. `watch_origins()` is the kids' origin alone, `https://<optigate_hostname_prefix>.home` with no port; it no longer depends on `DASHBOARD_URL`.

## The video decision

`yt_policy.decide_video(conn, device, video_id, resolver=None)`, in order:

1. Not an 11-character id -> denied, `yt_blocked_shape`.
2. The video or its (cached) channel is on the block list (`yt_blocked`) -> denied, `yt_blocked_by_parent`.
3. Directly approved for the device (`approved_for(conn, "video", ...)`: everyone, the device's person, group or the device itself) -> allowed, `yt_video_approved`.
4. Not in `yt_videos`: with no resolver -> denied, `yt_not_approved`; the resolver (`yt_api.resolve_video()`) raising -> denied, `yt_resolution_failed`; finding nothing -> denied, `yt_not_approved`; found -> the block list is checked again with the now-known channel.
5. Channel not approved for the device -> denied, `yt_not_approved`.
5a. A live stream (`live_state` set: live, upcoming or a past one's recording) -> allowed, `yt_channel_approved`, when the channel's live streams are on for this device (`channel_includes_live(conn, channel_id, device)`: the `live` kind of `SCOPE`), else denied, `yt_live_not_included`. The videos/Shorts choice doesn't apply to streams.
6. A Short (`is_short != 0`, so unknown counts too) unless the channel's `include_shorts` and the person's `yt_include_shorts` are both on -> denied, `yt_short_not_included`.
7. A regular video (`is_short != 1`, so unknown counts too) from a channel with `include_videos = 0` -> denied, `yt_video_not_included`.
8. Otherwise allowed, `yt_channel_approved`.

Only `EMBED_PAGE` passes a resolver. `STATS` checks and the Watch page's `video_status()` are cache-only, so they never spend quota.

### Shorts and channel content

| Channel setting (`set_channel_content()`) | `include_videos` / `include_shorts` | Regular videos | Shorts (need the person's "Include Shorts" too) | Unknown kind |
|---|---|---|---|---|
| `videos` (default) | 1 / 0 | Shown | Not shown | Not shown |
| `both` | 1 / 1 | Shown | Shown | Shown when the person has "Include Shorts" |
| `shorts` | 0 / 1 | Not shown | Shown | Not shown |

A video approved directly is allowed whatever its kind. `yt_api.video_row()` sets `is_short = 0` for anything longer than `yt_policy.SHORTS_MAX_SECONDS` (180); otherwise the sync learns the kind from which playlist listed it, and a direct approval or play-time lookup asks `yt_api.probe_is_short()` (a HEAD on `/shorts/<id>`: 200 = Short, redirect = regular, no quota). A channel's kinds are set with `PUT .../channels/<id>/content`.

### Live streams

A channel's live streams are on per person (design note): `yt_live_access` and its `_users`/`_groups`/`_devices` tables say who, with the same shape as the channel's own approval. No row means off; approving a channel never turns them on. A stream plays only where both the channel and its live streams are on. `yt_channels.include_live` stays as "on for someone", kept in step by `services/youtube.py` `_write_live()`; the sync and the live check below read it. Live covers streams on air, upcoming ones and recordings of past ones. Recordings follow live, upcoming streams are shown with their start time, the live check runs every 15 minutes, and kids' YouTube search includes streams.

| Piece | Where | Behaviour |
|---|---|---|
| Where streams come from | `yt_sync.LIVE` (`UULV<rest>`) | A third playlist kind, read only while `include_live` (on for someone) is set, with its own place in `yt_channel_live` and its own `yt_channel_video_limit`. Which playlist lists a video decides whether it is a stream: a premiere in the uploads playlists stays an upload (`store_page()`) |
| What a stream is | `yt_videos.live_state`, `live_starts_at` | `live`, `upcoming` or `ended` (a recording); NULL for an upload. `yt_api.video_row()` reads `liveStreamingDetails` (no extra cost) and sets `is_short = 0` for every stream: live and upcoming ones report a zero duration and must never be taken for Shorts. `upsert_video()` keeps a stored stream a stream (`ended` once no longer live or upcoming) |
| Freshness | `controller/yt_live.py` `LiveCheck` | Every 15 minutes (`CHECK_EVERY_SECONDS`), only for channels with live on for someone that have streamed (`yt_channel_live.streams = 1`): the newest `UULV` page (1 unit a channel), then every stored live or upcoming stream of those channels, and every directly approved one, again (1 unit per 50). One YouTube no longer returns is marked ended and not embeddable. Opening the Watch home page asks for a check (`youtube_watch.request_live_check()`, `yt_live_check_requested_at`) when the last one is over 5 minutes old; the controller ticks every minute. Stops for the day past 80 % of the units (`STOP_AT_PERCENT`), before the sync slows down |
| Watch page | `youtube_watch.catalog()`, `channel_videos()` | Home: a "Live now" row (`live`). Channel: streams on air and upcoming ones above its list (`live`, first page only); recordings are in the channel's list and in All videos. An upcoming stream's tile shows its start time and can't be played or starred. Nothing carries on from a position while on air |
| Admin | `PUT .../channels/<id>/live` (`access`), `set_channel_live()`; `PUT .../people/<user_id>/live/<id>` (`on`), `set_person_live()` | The approved channels table's Live column is a chip saying who (Off, Everyone, a count) that opens the usual who picker; nobody turns it off; turning it on asks for a sync. A person's page lists their channels and why live is on for them (`person_live()`); on by name can be turned on or off there. `POST .../channels` takes an optional `include_live`: on for the same people the channel is approved for |
| Kids asking | `POST /watch/api/v1/channels/<id>/live-check` (`live_streams()`), request kind `live` | On a channel whose live is off for them, the kid can look (2 units, reused by anyone for 5 minutes, 10 looks per person a day, none past 80 % of the quota) and ask for one stream or all of them. The parent answers "Allow this stream" (a direct approval) or "Allow live streams from the channel" for the asker or everyone who has it (`approve_live`). Waiting live requests head the list; an unanswered upcoming stream's request lapses a day after its start (`expire_stream_requests()`) |

Live chat stays unavailable: it is on `www.youtube.com`, which a switched-on device can't reach. `/embed/live_stream?channel=` stays denied (`EMBED_OTHER`): a stream plays by its own video id like any video.

## The Watch page

`dashboard/watch_page.py` registers a blueprint outside `/api/v1`: no admin session, no CSRF token. Every `/watch/api/v1/*` write must be `application/json` and carry `X-OptiGate-Watch: 1` (`WATCH_HEADER`); a missing header is `watch.bad_request` (403). `request.remote_addr` is the real client because waitress trusts dashboard-tls's `X-Forwarded-For` for one hop. Full routes and payloads: [watch backend](../dashboard/watch-backend.md); the React side: [watch app](../frontend/watch-app.md).

| Route | Service function | Notes |
|---|---|---|
| `GET /watch` | The built `watch.html` (in `spa_host.spa_dist_dir()`) | 503 text when the build has no Watch entry |
| `GET /watch/yt/<name>` | `youtube_assets.get()` | Only `iframe_api.js`, `www-widgetapi.js` |
| `GET /watch/api/v1/me` | `youtube_watch.me()` | Always answers; explains why nothing plays (`known`, `stage`, `bump_ok`, `blocked_now`, `blocked_by`, `origin_ok`, `search`) |
| `GET .../catalog`, `.../catalog/videos/<recent\|shorts>`, `.../catalog/search`, `.../channels/<id>?list=<videos\|shorts>`, `.../channels/<id>/summary` | `catalog()`, `home_videos()`, `search_catalog()`, `channel_videos()`, `channel_summary()` (the channel page's tab counts and its favorites) | Approved, embeddable, not blocked, not hidden by the viewer. The long lists come 48 videos a page (`{videos, next_page}`) and the page draws only the rows near the screen; `catalog()` carries short rows plus `counts` |
| `GET .../videos/<id>`, `.../videos/<id>/description` | `video_status()`, `video_description()` | `video_status()` also answers resume position, watched and favorite, so one tile updates in place; the description is fetched once (1 unit) and kept |
| `GET .../videos/<id>/problem` | `video_problem()` | Asked by the player after it fails: `restricted_mode` when Restricted Mode was seen on this device |
| `POST .../youtube-search` | `youtube_search()` | See [Search](#search) |
| `GET`/`POST .../requests`, `.../requests/<id>/cancel`, `.../requests/<id>/dismiss`, `.../requests/dismiss-answered` | `list_requests()`, `create_request()`, `cancel_request()`, `dismiss_request()`, `dismiss_answered()` | A kid only ever sees their own requests |
| `POST .../favorites` | `set_favorite()` | Needs a person on the device |
| `POST .../removed`, `.../removed/restore` | `remove_from_page()`, `put_back()` | Tidy-up only, see [Nobody is watching](#nobody-is-watching) |
| `POST .../events` | `record_event()` | `play`, `pause`, `end`, `progress`, `unapproved` |

Every data route except `/me` goes through `require_curated()`, which raises `watch.unknown_device`, `watch.not_curated`, `watch.needs_bump` or `watch.blocked_now` (all 403).

Page hardening (`watch_page._harden()`): `WATCH_CSP` allows frames only from `https://www.youtube-nocookie.com` and images only from self, `data:`, `https://i.ytimg.com` and `https://yt3.ggpht.com`; `Referrer-Policy: origin` gives the embed check its Referer. Channel banners are stored only as `yt3.ggpht.com` URLs (`yt_api._banner()`), so the page never loads an image from another host.

`dashboard/services/youtube_assets.py` mirrors YouTube's IFrame Player API so a switched-on device never needs `www.youtube.com`, which it can't resolve: `refresh()` fetches `https://www.youtube.com/iframe_api`, rewrites its widget-script URL to `/watch/yt/www-widgetapi.js` and stores both in `yt_assets`; `get()` refreshes lazily after 24 h and keeps serving the last good copy on failure.

Per the design record, the player also needs `googlevideo.com`, `i.ytimg.com`, `yt3.ggpht.com` and Google's anti-bot and font hosts to resolve; OptiGate doesn't manage those names.

## Search

`youtube_watch.youtube_search()` answers from one of three sources and records every search in `yt_searches` plus an allowed `yt_search` row in `access_log` (domain `www.youtube.com`):

| Source | When | Cost |
|---|---|---|
| `cache` | Same normalized query answered live in the last 24 h (`yt_search_cache`) | None |
| `live` | `search_state()` says live is available | 1 search (`yt_api.search_videos()`: `type=video`, `safeSearch=strict`, `videoEmbeddable=true`, 25 results) |
| `saved` | Live unavailable, or the live call failed | None; word match over `yt_search_items` seen within `yt_search_retention_days` |

| Limit | Value | Where enforced |
|---|---|---|
| Per person per quota day | `users.yt_search_daily_limit` (default 10; the API accepts 0–100) plus today's `yt_search_bonus` | `search_state()`, counting `source` `live` and `link` rows (`SPENT_SOURCES`) |
| Household per quota day | `yt_search_quota_daily` (default 100) | `yt_api.is_search_exhausted()` |
| Query | 100 characters, 6 words for word matching | `MAX_QUERY_LEN`, `MAX_QUERY_WORDS` |
| Search switched off for the person | Search refused outright, even saved results | `watch.search.disabled` |

A YouTube link pasted on the Kids Dashboard's Check page uses one of these searches when its video has to be looked up (`linked_video()`): a `link` row, which is not offered again under "Today's searches". See [kids app](../frontend/kids-app.md#a-youtube-video-link).

`search_state()` reports why live search is unavailable: `disabled`, `daily_limit`, `not_configured` or `quota_exhausted`. Results never include anything on the block list (`_annotate()`). A result from a channel already approved for the viewer that the sync hasn't loaded yet is looked up once (`_learn_results_from_approved_channels()` -> `yt_api.resolve_videos()`, 1 unit per 50, purpose `resolve`) and cached, so it shows Play instead of "Ask"; the channel's videos/Shorts choice still decides, and a failed lookup leaves it asking. Results from other channels are never looked up. "More today" beside a child in Children calls `add_search_bonus()`: grants add up within one quota day, capped at 100.

## Approvals and requests

| Admin action (where on the page) | Endpoint (`/api/v1/integrations/youtube…`) | Service function | Effect |
|---|---|---|---|
| Save / remove key (Setup: Google key) | `PUT` / `DELETE /api-key` | `set_api_key()` / `clear_api_key()` | See [youtube-api-key.md](youtube-api-key.md) |
| Numbers (Setup: Limits and updates) | `PUT /settings` | `update_settings()` | All five `SETTING_FIELDS` (quota, searches, sync interval, search retention, per-channel video limit), range-checked |
| Turn on / Turn off | `PUT /enabled` | `set_enabled()` | Switch plus embed row |
| A child's row (Children) | `PUT /people/<user_id>` | `update_person()` | Stage, Shorts, search on/off, daily number |
| More today (Children) | `POST /people/<user_id>/search-bonus` | `add_search_bonus()` | Extra live searches for today |
| Approve a channel / video (Add a channel or video) | `POST /channels`, `POST /videos` | `add_channel()`, `add_video()` | One lookup each; scope required (`youtube.access.required`); a channel's optional `content` is written with the approval, and leaving it out keeps an approved channel's setting. Approving something already approved **adds** the chosen people to whoever has it (`_grant_access()`); only the Who editor takes people out |
| Block (Add a channel or video) | `POST /blocked` | `block()` | After a confirmation; household-wide; needs no API key for a well-formed id |
| Who (approved tables) | `PUT /channels/<id>/access`, `PUT /videos/<id>/access` | `set_channel_access()`, `set_video_access()` | Replace the scope |
| Shows (approved tables) | `PUT /channels/<id>/content` | `set_channel_content()` | `videos` / `both` / `shorts` |
| Live streams (approved tables) | `PUT /channels/<id>/live` | `set_channel_live()` | On or off; on asks for a sync |
| Remove / remove selected / remove all | `DELETE /channels/<id>`, `DELETE /videos/<id>`, `POST /approvals/remove` | `remove_channel()`, `remove_video()`, `remove_approvals()` | Channel row deleted; a video keeps its cache row but loses its approval |
| Unblock (Blocked for everyone), block (requests, approved rows) | `DELETE /blocked/<kind>/<target_id>`, `POST /blocked` | `unblock()`, `block()` | See below |
| Answer a request | `POST /requests/<id>/decision` | `decide_request()` | `approve_video`, `approve_channel` (with an optional `content`) or `decline`; approval defaults to the requester, who is added to whoever already has it. Each waiting request in the view carries `previous`: who the same video or channel (and, for a video, its channel) was declined for in the last 30 days, how often, the latest date and note, and whether it was declined by blocking (`services/curated_requests.py` `DeclineHistory`). Information only: nothing is refused by it |
| Keep (Nobody is watching) | `POST /unwatched/keep` | `keep_unwatched()` | Hidden for 30 days |
| Sync now | `POST /sync` | `request_sync()` | Needs a key; runs within about 5 minutes |
| (page load) | `GET`, `GET /usage` | `view()`, `usage()` | The key itself is never returned, only `api_key_set` |

A kid asks from the Watch page (`create_request()`): the target must already be known from OptiGate's own tables (a search result or the catalogue), titles are copied from `yt_search_items` / `yt_videos` and never from the request body, a blocked target is refused, and a kid can have at most 20 pending requests. The sidebar's "!" on Integrations > YouTube is `youtube_pending_requests` from `GET /api/v1/meta`.

**Block list.** `block(kind, text)` accepts a link, an @handle or an id; the title comes from OptiGate's own tables when known, else one lookup, and a well-formed id is blocked even when YouTube can't be reached. Blocking removes every approval of the item (a channel: the channel row and every directly approved video of it), declines waiting requests for it, and from then on it can't be played, approved (`youtube.blocked.unblock_first`, 409), asked for or found in a search. `unblock()` restores nothing; the item must be approved again.

## Nobody is watching

`dashboard/services/youtube_audience.py` tracks approvals no switched-on person has on their Watch page any more. A kid can take an approved channel, a directly approved video or a single video inside an approved channel off their own page (`remove_for()`, stored in `yt_user_removed`) and put it back (`restore_for()`); that never changes the approval, other kids' pages or the proxy. `_reconcile()` keeps `yt_unwatched` current (`since` = when it lost its last watcher); `unwatched()` feeds the admin card; `keep()` hides a row for `REMIND_DAYS` (30). Nothing is tracked while the switch is off. The Kids Dashboard's "Yours" list removes and puts back through the same calls, so the two screens agree.

## Catalogue sync and pruning

`controller/yt_sync.py` runs on its own thread when the controller has `--db-path` and no `--no-youtube-sync` (`controller/main.py` `enable_yt_sync`). Each tick (`CHECK_INTERVAL_SECONDS`, 300 s) prunes (at most once an hour), checks quota alerts, then syncs if due or if "Look now" was clicked (`_run_now_requested()`, each timestamp consumed once).

| Step | Function | Behaviour |
|---|---|---|
| New uploads | `sync_channel()` -> `_sync_front()` | `UULF<rest>` and `UUSH<rest>` playlists (and `UULV<rest>` while the channel's live streams are on, see [Live streams](#live-streams)), 50 ids a page, newest first, stopping at the page that reaches a cached id; new ids fetched with `videos.list`; per-channel `last_synced_at`, `sync_error` |
| Back catalogue | `sync_channel()` -> `_backfill()` | Up to `BACKFILL_PAGES_PER_RUN` (10) older pages per kind per run, resumed from `yt_channel_backfill` and saved after every page; stops at the end of the playlist or at `yt_channel_video_limit` videos of that kind (default 5,000; new uploads still arrive past it); waits for the next quota day once units pass `BACKFILL_MAX_PERCENT` (50 %), except a new channel's first `FIRST_SYNC_PAGES` (4) pages; a rejected page token restarts that kind from the newest page. The admin page shows "Loading older videos" or "Limit reached" (`older_videos` in the view) |
| Stale metadata | `refresh_stale()` | Catalogue videos last synced over `REFRESH_AFTER_DAYS` (25) ago, up to `REFRESH_VIDEOS_PER_RUN` (1,000) per run; a video YouTube no longer returns becomes `embeddable = 0` |
| Interval | `_interval_seconds()` | `yt_sync_interval_hours` (default 3, 1–24), at least `SLOW_INTERVAL_HOURS` (6) once units pass `SLOW_DOWN_PERCENT` (90 %) |
| Pruning | `prune()` | `yt_search_items` past retention; `yt_search_cache` past 24 h; `yt_watch_events`, `yt_searches`, `yt_api_calls`, decided `yt_requests` and unapproved, unreferenced `yt_videos` rows past 30 days; approved content is never pruned |
| Alerts | `check_quota_alerts()` | One `yt_quota` Events entry per quota day when searches run out and one when units pass 90 % |
| Errors | `sync_once()` | Records each channel's error, keeps what succeeded, stores `yt_last_sync_error`, raises so the Events page shows a `yt_sync` error |

`sync_once()` does nothing while the switch is off, without a key, or once Google has refused for quota today.

## API quota

`common/yt_api.py` `call()` is the only way to the Data API. It refuses without a key (`NotConfigured`) or after a quota refusal today (`QuotaExceeded`) without touching the network, sends the key in the `X-goog-api-key` header, bypasses environment proxies and writes one `yt_api_calls` row per request.

| Purpose (`PURPOSES`) | Caller | Cost |
|---|---|---|
| `approval` | `get_channel()`, `get_videos()` from `add_channel()`, `add_video()`, `block()`, and the key check | 1 unit per request |
| `sync` | `playlist_video_ids()`, `get_videos()` from `yt_sync` | 1 unit per page / per 50 ids |
| `resolve` | `resolve_video()` (play-time lookup), `video_description()`, `get_channel_banner()` | 1 unit per request |
| `search` | `search_videos()` | 1 search, on the separate allowance |

A request refused for quota (403 `quotaExceeded` / `dailyLimitExceeded`) is recorded with 0 units and marks the day exhausted for its own allowance only (`mark_exhausted(search=...)`), with one `yt_quota` error event per day. A network failure costs 0; other HTTP errors are recorded with their cost. The admin view of all this is the "API usage" card (`usage()`: today, 14 days, by purpose, next reset). The admin how-to, including Google Cloud setup, is [youtube-api-key.md](youtube-api-key.md).

## Data model

Columns, indexes and constraints are in [the schema doc](../database/schema.md); this is what each table is for.

| Table | Holds | Written by | In backups |
|---|---|---|---|
| `yt_channels` | Approved channels, `include_videos` / `include_shorts` / `include_live`, banner, sync status | `services/youtube.py`, `yt_sync`, `youtube_watch.channel_videos()` (banner) | Yes (format 4) |
| `yt_videos` | Catalogue and lookup cache; a direct approval is `everyone = 1` or a scope row | `yt_api.upsert_video()` | Directly approved rows only |
| `yt_channel_users` / `_groups` / `_devices`, `yt_video_users` / `_groups` / `_devices` | Approval scope, same four axes as domain grants | `services/youtube._apply_access()` | Yes (format 4) |
| `yt_channel_backfill` | How far the sync has loaded each channel's older videos, per kind | `yt_sync._backfill()` | No (loading starts again after a restore) |
| `yt_channel_live` | How far the sync has loaded a channel's live streams, and whether it has ever streamed | `yt_sync.PlaylistKind.save()`, `sync_channel()` | No (loading starts again after a restore) |
| `yt_live_access` / `yt_live_users` / `_groups` / `_devices` | Who each channel's live streams are on for | `services/youtube._write_live()` | Yes (format 10) |
| `yt_live_checks` | Kids' on-request looks, for the daily cap | `youtube_watch.live_streams()` | No |
| `yt_blocked` | Household block list | `block()`, `unblock()` | Yes (format 5) |
| `yt_requests` | Kids' requests and the parent's answers | `create_request()`, `decide_request()` | No |
| `yt_user_removed`, `yt_unwatched` | Kids' page tidy-up, approvals nobody has | `youtube_audience` | No |
| `yt_watch_events`, `yt_watch_progress`, `yt_favorites` | What played, where to resume, favorites | `record_event()`, `set_favorite()` | No |
| `yt_searches`, `yt_search_cache`, `yt_search_items` | Search history, 24 h answers, saved results | `youtube_search()` | No |
| `yt_api_calls` | One row per Data API request | `yt_api._record()` | No |
| `yt_assets` | Mirrored IFrame API scripts | `youtube_assets.refresh()` | No |

Per-person columns on `users`: `youtube_stage`, `yt_include_shorts` (default 0), `yt_search_enabled` (default 0), `yt_search_daily_limit` (default 10), `yt_search_bonus`, `yt_search_bonus_day`. A restore of a format 1–3 backup keeps the current YouTube approvals, re-attached by username, group name or MAC; a format 1–4 backup keeps the current block list (`common/backup.py` `restore_config()`).

### Settings keys

| Key | Constant in `yt_policy` | Default (range) | Backed up |
|---|---|---|---|
| `yt_enabled` | `ENABLED_SETTING` | unset = off | Yes |
| `yt_api_key` | `API_KEY_SETTING` | unset | Yes (a secret) |
| `yt_quota_daily_limit` | `QUOTA_LIMIT_SETTING` | 10,000 (100–1,000,000) | Yes |
| `yt_search_quota_daily` | `SEARCH_QUOTA_SETTING` | 100 (1–100,000) | Yes |
| `yt_sync_interval_hours` | `SYNC_INTERVAL_SETTING` | 3 (1–24) | Yes |
| `yt_search_retention_days` | `SEARCH_RETENTION_SETTING` | 5 (1–30) | Yes |
| `yt_channel_video_limit` | `CHANNEL_VIDEO_LIMIT_SETTING` | 5,000 (200–20,000) videos of each kind per channel | Yes |
| `yt_category_skips` | `Embed.category_skips_setting` | `[]`: the ids of the categories unticked for the Watch page (a JSON list) | Yes |
| `yt_quota_exhausted_day` | `QUOTA_EXHAUSTED_SETTING` | quota day Google refused a non-search request | No |
| `yt_search_exhausted_day` | `SEARCH_EXHAUSTED_SETTING` | quota day Google refused a search | No |
| `yt_quota_alert_level` | `QUOTA_ALERT_SETTING` | `<day>:<flags>`, flags `s` (searches) and `u` (units) | No |
| `yt_sync_run_now_requested_at` | `SYNC_RUN_NOW_SETTING` | "Look now" timestamp | No |
| `yt_last_sync_at`, `yt_last_sync_error` | `LAST_SYNC_SETTING`, `LAST_SYNC_ERROR_SETTING` | status | No |
| `yt_key_check` | `KEY_CHECK_SETTING` | whether the key in use worked last time | No |

`yt_policy.int_setting()` clamps a stored number into its range and falls back to the default when unparseable.

### Access-log reasons

The canonical list is the "Access-log reason values" table in [the schema doc](../database/schema.md). Every YouTube deny reason is in `services/report.py` `UNAPPROVABLE_REASONS`, so Activity never offers Approve for them; approvals happen on the YouTube page.

| Reason | Allowed | Written by |
|---|---|---|
| `yt_video_approved`, `yt_channel_approved` | Yes | `_decide_youtube()` for `EMBED_PAGE` |
| `yt_not_approved`, `yt_short_not_included`, `yt_video_not_included`, `yt_resolution_failed`, `yt_blocked_by_parent` | No | `_decide_youtube()` via `decide_video()` |
| `yt_bad_referer` | No | `_decide_youtube()`: Referer not a Watch origin |
| `yt_blocked_shape` | No | `_decide_youtube()`: `EMBED_OTHER` / `OTHER`, or a malformed id |
| `yt_unapproved_play` | Yes (a flag) | `_decide_youtube()` for `STATS`; `record_event()` for `unapproved` |
| `yt_restricted_mode` | The video's own | `_decide_youtube()` for `EMBED_PAGE` at a Restricted Mode address |
| `yt_search` | Yes | `youtube_search()` |

## File map

| Scope | File | Role |
|---|---|---|
| backend | `common/yt_policy.py` | Switch, stage, scope queries, `decide_video()`, DNS host list, Watch origins, embed `domains` row |
| backend | `common/yt_urls.py` | Embed-host request classes; parsing pasted channel and video input |
| backend | `common/yt_api.py` | Data API client, quota day and accounting, Shorts probe, play-time resolver |
| backend | `common/yt_block.py` | "Is YouTube blocked for this device right now" |
| backend | `controller/yt_sync.py` | Catalogue sync, refresh, pruning, quota alerts |
| backend | `controller/dns_rules.py` | `EmbeddedPlayerRules`, embed pattern skipped by `DomainDenyRules` |
| backend | `controller/main.py` | Starts `yt_sync.run_loop()` (`--no-youtube-sync` turns it off) |
| server | `proxy/authz_helper.py` | `_decide_youtube()` |
| server | `proxy/squid.conf.template` | `authz_check` FORMAT with `%{Referer}>h` |
| dashboard | `dashboard/services/youtube.py` | Admin page logic |
| dashboard | `dashboard/webapi/youtube.py` | Admin API routes |
| dashboard | `dashboard/services/youtube_watch.py` | Watch page logic |
| dashboard | `dashboard/services/youtube_audience.py` | Kids' page removals, "Nobody is watching" |
| dashboard | `dashboard/services/youtube_assets.py` | Mirrored IFrame API scripts |
| dashboard | `dashboard/watch_page.py` | `/watch`, `/watch/yt/*`, `/watch/api/v1/*`, CSP |
| dashboard | `dashboard/webapi/meta.py` | `youtube_pending_requests` for the sidebar |
| dashboard | `dashboard/services/report.py` | YouTube reason labels, unapprovable reasons |
| frontend | `spa/src/pages/integrations/youtube/YouTubePage.tsx` | The page, over the shared layout in `../layout/` |
| frontend | `spa/src/pages/integrations/youtube/Setup.tsx`, `KeyForm.tsx`, `LimitsForm.tsx`, `UsageCard.tsx` | Switch, key, its use, settings, Look now |
| frontend | `spa/src/pages/integrations/youtube/Children.tsx`, `AddForm.tsx`, `ContentSelect.tsx`, `Approved.tsx` (`ApprovedRow.tsx`, `ChannelRow.tsx`, `VideoRow.tsx`), `BlockedList.tsx`, `Requests.tsx` (`LiveAnswer.tsx`), `UnwatchedCard.tsx` | What fills the page's tabs; the shared pieces are in `spa/src/pages/integrations/layout/` and `curated/`, which read `youtube.*` text through `youtube/text.ts` ([pages.md](../frontend/pages.md)) |
| frontend | `spa/src/pages/integrations/youtube/YouTubeKeyHelpPage.tsx` | `/app/integrations/youtube/api-key`, mirrors [youtube-api-key.md](youtube-api-key.md) |
| frontend | `spa/src/api/endpoints/youtube.ts` | Admin API client and types |
| frontend | `spa/watch.html`, `spa/src/watch/` (`WatchApp.tsx`, `YouTubeSection.tsx`, `PlayerDialog.tsx`, `youtubePlayer.ts`, `api.ts`, …) | The kid-facing Watch app |
| database | `common/db.py` | `yt_*` tables, `users.yt_*` columns, migrations |
| database | `common/backup.py` | YouTube approvals (format 4) and block list (format 5) in backups |
| tests | `tests/test_yt_policy.py`, `tests/test_yt_urls.py`, `tests/test_yt_api.py` | Policy, classification, API client |
| tests | `tests/test_authz_youtube.py` | The proxy's embed check |
| tests | `tests/test_controller_yt_dns_rules.py`, `tests/test_controller_yt_sync.py` | DNS rules, catalogue sync |
| tests | `tests/test_api_youtube.py`, `tests/test_watch_api.py`, `tests/test_youtube_audience.py`, `tests/test_youtube_assets.py` | Admin API, Watch API, page removals, mirrored scripts |
| tests | `tests/test_db_youtube_schema.py`, `tests/test_backup_youtube.py` | Schema and backup round trips |
| tests | `spa/src/pages/integrations/youtube/*.test.tsx`, `spa/src/watch/*.test.ts(x)`, `spa/e2e/youtube.spec.ts`, `spa/e2e/watch.spec.ts` | Frontend unit and end-to-end tests |

Design history and rationale: design record (read its "Revision" section first; the stage ladder below it is history) and the implementation plan, whose step 12 (verification and rollout) is still open.

## Gotchas

- **Off must change nothing.** Every effect checks `integration_registry.enabled()`, and `sync_embed_domain()` deletes the embed row while the switch is off or nobody is on, so the domain list, sni-router's list and what Squid decrypts match an install without the feature. Guarded by `tests/test_yt_policy.py::test_the_embed_domain_exists_only_while_the_integration_is_on_and_used` and `tests/test_controller_yt_dns_rules.py::test_nothing_while_the_household_switch_is_off_even_for_a_switched_on_person`.
- **Route YouTube by hostname, never by `domains.kind`.** Widening `kind`'s CHECK means rebuilding `domains`, which cascade-deletes every user, group and device grant; the embed row stays `kind='generic'` and `decide()` routes by the registry's player host. Guarded by `tests/test_yt_policy.py::test_ensure_embed_domain_creates_then_repairs_the_row`.
- **Keep the embed pattern out of the bump hard-deny.** `dns_rules.DomainDenyRules` (the `"bump"` set) would otherwise deny it to every non-bump device and break embedded videos on every website for everyone. Guarded by `tests/test_controller_yt_dns_rules.py::test_the_embed_domain_never_gets_a_bump_hard_deny_but_other_bump_domains_still_do`.
- **Deny exact host names only, never a wildcard and never a YouTube Kids host.** The YouTube Kids app uses `s.youtube.com`; a `*.youtube.com` deny would break it. Guarded by `tests/test_controller_yt_dns_rules.py::test_a_switched_on_persons_device_is_denied_exactly_youtubes_hosts`.
- **Devices needing the same hosts share one rule.** Rules are grouped by host list, so the policy stays one rule per list however many devices need it. Guarded by `tests/test_controller_yt_dns_rules.py::test_devices_needing_the_same_hosts_share_one_rule`.
- **The SafeSearch exemption must stay typed `dnstype=A|AAAA`.** An untyped `@@` rule for the embed host would also cancel its HTTPS-record (ECH) strip. Guarded by `tests/test_controller_yt_dns_rules.py::test_a_device_the_watch_page_plays_on_is_exempt_from_safe_search_for_the_player_host`.
- **Stats requests and the Watch page's play checks never trigger a video lookup.** Only `EMBED_PAGE` passes `yt_api.resolve_video` as the resolver; a stream of stats pings for unknown ids would otherwise spend quota. Guarded by `tests/test_authz_youtube.py::test_stats_for_an_unapproved_video_are_allowed_but_flagged_without_spending_quota` and `tests/test_watch_api.py::test_video_status_is_catalog_only`.
- **A video of unknown kind is treated as whichever kind is excluded.** `is_short` NULL fails `!= 0` and `!= 1` checks alike, so it plays only from a channel approved for both kinds. Guarded by `tests/test_yt_policy.py::test_a_channel_can_be_approved_for_videos_shorts_or_both`.
- **The Watch list and the proxy decision are two implementations.** `_visible_videos()` re-expresses the content rules in SQL; change `decide_video()` without it and the page shows tiles that won't play, or hides playable ones. Guarded by `tests/test_watch_api.py::test_catalog_hides_shorts_unless_included` and `::test_a_channel_approved_for_shorts_only_shows_just_its_shorts`.
- **The Referer gate depends on how the page was opened.** A Watch page served from a host outside `watch_origins()` gets every embed denied as `yt_bad_referer`; `me.origin_ok` makes the page offer the right address. Guarded by `tests/test_authz_youtube.py::test_an_embed_not_from_the_watch_page_is_denied` and `::test_neither_the_admin_port_nor_the_boxs_address_is_a_watch_origin`.
- **An approved video can be refused once after a long idle.** Seen twice in a real household: the first player load after a device sat idle for an hour was denied `yt_bad_referer`, and a load seconds later worked. Each refusal now writes `authz yt_bad_referer: device=… video=… referer=…` (origin only) to Squid's `cache.log` (`docker exec optigate-proxy grep yt_bad_referer /var/log/squid/cache.log`), so the next one shows what the browser sent. The `/blocked` page says "didn't start properly" (`report.BLOCK_PAGE_TEXTS`) and offers no Request approval for it. Guarded by `tests/test_authz_youtube.py::test_a_refused_embed_logs_the_referer_origin_only` and `tests/test_public_routes.py::test_blocked_page_offers_no_request_for_a_denial_no_approval_can_fix`.
- **Watch writes need JSON plus `X-OptiGate-Watch: 1`.** No CORS preflight is ever answered, so another site can't make a kid's browser send a request or event. Guarded by `tests/test_watch_api.py::test_writes_need_the_watch_header_and_json`.
- **Titles shown to a parent never come from a kid's request body.** `create_request()` copies them from `yt_search_items` / `yt_videos` and refuses anything OptiGate hasn't seen. Guarded by `tests/test_watch_api.py::test_requests_use_stored_titles_never_the_body_and_dedupe`.
- **The block list beats every approval, including a restored one.** Blocking removes approvals, approving a blocked item is refused, and a pre-format-5 backup leaves the current block list in place. Guarded by `tests/test_yt_policy.py::test_the_block_list_beats_every_approval` and `tests/test_backup_youtube.py::test_a_version_4_backup_leaves_the_current_block_list_alone`.
- **The key never appears in a URL or a response.** `call()` sends it as `X-goog-api-key`, and `view()` returns only `api_key_set`. Guarded by `tests/test_yt_api.py::test_the_key_travels_in_a_header_never_in_the_url` and `tests/test_api_youtube.py::test_view_never_contains_the_key_and_reports_defaults`.
- **Deleting a person doesn't re-run `sync_embed_domain()`.** Only `set_enabled()` and `update_person()` call it, so deleting the last switched-on person leaves the embed row until the next switch or person change. No guarding test.
- **Activity's show-name lookup also sees YouTube rows.** YouTube rows reuse `access_log.series_id`, and `services/report.py` `resolve_series_names()` sends any untitled `series_id` (up to `SERIES_TITLE_LOOKUP_CAP`, 12, per page load) to `cr_api.series_title()`, a Crunchyroll lookup that can't succeed for a video id and is retried on every load. No guarding test.
