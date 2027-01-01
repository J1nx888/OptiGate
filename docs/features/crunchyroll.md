# Crunchyroll show filtering

Per-person, per-show filtering of Crunchyroll end to end: a parent approves a series, and a bump device may then watch only that person's approved series while still browsing every show. Read it before changing `cr_urls.py`, `series_resolve.py`, `cr_api.py`, the Crunchyroll branch of `authz_helper.py`, the seeded Crunchyroll domains, or any show-approval screen.

**Source:** `common/cr_urls.py`, `common/series_resolve.py`, `common/cr_api.py`, `common/matching.py` (`user_has_show`), `proxy/authz_helper.py` (`_decide_crunchyroll`, `_series_name`), `proxy/squid.conf.template`, `defaults/seed_defaults.py`, `common/db.py` (`user_shows`, `series_cache`, the Crunchyroll path migration), `dashboard/services/users.py` (shows), `dashboard/services/integrations.py`, `dashboard/webapi/users.py`, `dashboard/webapi/integrations.py`, `dashboard/services/report.py` (`_approve_show`, `resolve_series_names`), `dashboard/dashboard.py` (`/users/<id>`, `/shows/*`, `/integrations/crunchyroll*`), `spa/src/pages/integrations/CrunchyrollPage.tsx`, `spa/src/pages/users/ShowsCard.tsx`

**Related:** [Proxy helpers](../backend/proxy-helpers.md) · [Squid container](../server/proxy.md) · [Seed data](../backend/seed-data.md) · [Devices and identity](devices-and-identity.md) · [DNS filtering](dns-filtering.md) · [Database schema](../database/schema.md)

## At a glance

- **Off by default, with a household switch and a per-person switch** (design). Setting `crunchyroll_enabled`; the people it manages are rows in `integration_people`. While it is off, none of its rows are in the domain tables: Crunchyroll is a site OptiGate has never heard of, governed only by the household's categories, domains and schedules. Its rows are kept in `integration_stash` and come back exactly when it is switched on again. Approved shows are kept either way. An install that already used Crunchyroll before the switch existed is switched on automatically, for every person, so nobody is restricted less than before; a person added later starts switched off. A backup carries both switches and the stash (format 8); restoring one shows which switches it will flip before anything changes.
- **A person it is switched off for is not checked at all**: no show check, no path check, nothing logged. Their bump devices still decrypt the site. Approving a show for a person switches them on. "Allow for everyone" on Home adds the show only.
- **Switches:** Integrations > Crunchyroll. The household's switch is the last row of the page's Setup tab. Its Children tab has a switch per person and says how many of their devices are ready; "See why" names the ones without SSL-Bump, where Crunchyroll is blocked. Every change opens a popup that says what will happen (who is restricted, which devices are blocked, that nobody is signed out of Crunchyroll) and needs Agree. The sidebar shows On or Off. API: `PUT /api/v1/integrations/crunchyroll/enabled` and `.../people/<id>`.
- **Approvals are per person.** One `user_shows` row per (user, series), series ids upper-case. There is no group, device or "everyone" approval; "Allow for everyone" on Home grants every user that exists at that moment.
- **Watching is gated, browsing isn't.** Watch pages and playback requests need the series approved; a show's page, its episode lists, the "up next" feed and CMS metadata are always allowed, so a kid can look around and ask for a show.
- **Only a bump device can use Crunchyroll.** `crunchyroll\.com` is a global `bump`-mode domain (`kind='crunchyroll'`); the controller's bump hard-deny answers it at DNS for every device that isn't bump-eligible, so on those devices Crunchyroll doesn't load at all.
- **Decision point:** `proxy/authz_helper.py` `_decide_crunchyroll()`, after Squid decrypts the request. It classifies the URL (`cr_urls.classify()`), resolves episode/playback ids to their series (`series_resolve.resolve_series_ids()`, cached in `series_cache`), then checks `user_shows` (`matching.user_has_show()`).
- **Resolution** uses Crunchyroll's own CMS API with its anonymous web-client token (`common/cr_api.py`), never a household account. A resolved id is cached 30 days, a miss 1 hour; when the API is down, an expired positive entry is still served.
- **A device with no person** (group- or device-only) is denied every Crunchyroll request as `show_requires_user`.
- **Its domain rows exist only while it is on** (`common/integration_switch.py`, lists in `common/crunchyroll_defaults.py`): 19 global `splice` domains, 2 `trusted` video CDNs and the `crunchyroll\.com` row with its path rules, all `protected` (can't be deleted from the dashboard, listed on Integrations > Crunchyroll instead of the Domains page). Every proxy start adds any default this release introduced.
- **Admin screens:** a person's page (Children > the child > Sites and shows > Crunchyroll), Integrations > Crunchyroll (all approvals, and the required domains), and Approve on an Activity row. Every show name there opens the show on Crunchyroll in a new tab (the link template is the registry's `admin_links`). On a device behind OptiGate that page is filtered like any other.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Recognise a new Crunchyroll URL shape | `common/cr_urls.py` (a new `*_URL_RE`, `classify()`, `GUARDED_MARKERS`) | `_decide_crunchyroll()` if it needs new treatment; `tests/test_cr_urls.py`, a `test_authz_crunchyroll_*` case in `tests/test_helpers_protocol.py` |
| Gate or un-gate a kind of request | `proxy/authz_helper.py` `_decide_crunchyroll()` | `RequestKind` docs in `cr_urls.py`; reason labels in `dashboard/services/report.py` and `spa/src/i18n/locales/en/report.json`; reason table in [schema](../database/schema.md); `tests/test_helpers_protocol.py` |
| Change how an episode maps to its series | `common/cr_api.py` `series_id_of()`, `SeriesResolver.resolve()` | `tests/test_cr_api.py` |
| Change caching or the outage fallback | `common/series_resolve.py` (`POSITIVE_TTL_SECONDS`, `NEGATIVE_TTL_SECONDS`, `_cache_get()`, `resolve_series_ids()`) | `tests/test_series_resolve.py` |
| Re-derive the anonymous client after Crunchyroll rotates it | `ANON_BASIC_CREDENTIAL`, `TOKEN_URL` in `common/cr_api.py` | `tests/test_cr_api.py` token tests |
| Change the default domains or path rules | `GLOBAL_SPLICE_DOMAINS`, `TRUSTED_DOMAINS`, `CRUNCHYROLL_PATHS` in `common/crunchyroll_defaults.py` | A `_migrate_locked()` step in `common/db.py` when existing installs must lose a row (defaults only add, and a stashed copy is not migrated); `tests/test_integration_switch.py`, `tests/test_seed_idempotent.py`, `tests/test_db_crunchyroll_paths_migration.py` |
| Change what switching on or off does | `common/integration_switch.py` (`set_enabled`, `reconcile`, `_stash`, `_restore`) | `dashboard/services/integrations.py` (`set_enabled`, `set_person`); `tests/test_integration_switch.py` (the "off is identical to never installed" and round-trip tests) |
| Change how a pasted series URL is read or named | `dashboard/services/users.py` `SERIES_URL_RE`, `parse_series_url()`, `resolve_series()` | `shows.bad_url` text; `tests/test_api_users.py::test_show_name_falls_back_to_crunchyroll_then_the_slug`, `::test_bad_url_keeps_the_legacy_example` |
| Change per-person approval actions | `dashboard/services/users.py` `approve_show()`, `remove_show()`; `dashboard/webapi/users.py` | `ShowsCard` in `spa/src/pages/users/ShowsCard.tsx`, `usersApi` in `spa/src/api/endpoints/users.ts`; [API reference](../dashboard/api.md); `tests/test_api_users.py` |
| Change the household-wide page | `dashboard/services/integrations.py`; `dashboard/webapi/integrations.py` | `spa/src/pages/integrations/crunchyroll/`, `spa/src/api/endpoints/integrations.ts`, `crunchyroll.*` in `integrations.json`; `tests/test_api_integrations.py`, `CrunchyrollPage.test.tsx` |
| Change Approve-from-Activity for shows | `dashboard/services/report.py` `approve()`, `_approve_show()` | `tests/test_api_report.py::test_approve_show_for_the_kid`, `::test_approve_show_for_everyone_grants_every_user`, `::test_show_for_a_device_is_refused` |
| Allow shows for groups or devices | `user_shows` in `common/db.py` and the `show_requires_user` branch of `authz_helper.decide()` | `common/backup.py`; Approval from Activity scopes; every admin screen above. A schema change, not a tweak |

## End-to-end flow

1. **Switch on.** `integration_switch.set_enabled()` creates the default rows, or puts back what was stashed: the infrastructure domains, `crunchyroll\.com` (`bump`, `kind='crunchyroll'`, global, protected) and the `CRUNCHYROLL_PATHS` rules. Every proxy start (`defaults/seed_defaults.py` `seed()`) calls `reconcile_all()`, which adds defaults new in this release while it is on and does nothing while it is off. `db._migrate_locked()` also removes two old blanket path rules from existing installs.
2. **Approve.** The admin pastes a series URL (`https://www.crunchyroll.com/series/<ID>/<slug>`) or picks a show already approved for someone. `services/users.py` `resolve_series()` turns it into `(series_id, series_name)`: picked show first; else the URL's id (upper-cased) with the typed name, else `cr_api.series_title()`, else the slug. One `user_shows` row is written per person.
3. **The device must be bump-eligible.** The controller's DNS policy denies `crunchyroll.com` to every device that isn't (`dns_rules.DomainDenyRules`, see [DNS filtering](dns-filtering.md)); `dns_rules.EchStripRules` withholds every name's HTTPS DNS record from those that are, so the browser can't use Encrypted Client Hello and Squid can read the real SNI.
4. **Routing.** The bump device's tcp/443 goes nftables `bump_v4` -> sni-router -> Squid `127.0.0.1:3140`, because `crunchyroll\.com` and the splice domains are in sni-router's bump/splice list (`controller/sni_router_sync.py`). The two `trusted` CDNs are relayed straight to the internet by sni-router and never reach Squid.
5. **Decrypt.** `sni_helper.py bump` answers OK for a `bump` row, so `ssl_bump bump step2` decrypts. The device must trust OptiGate's CA.
6. **Decide.** Each decrypted request runs `authz_helper.decide()`: LAN check (`outside_lan`), device from source IP, plain-HTTP destination check, the `crunchyroll\.com` row, domain assignment (`global_domain`), then for `kind = 'crunchyroll'`: no person -> `show_requires_user`, else `_decide_crunchyroll()` (next section).
7. **Resolve.** For a watch page or playback request, `series_resolve.resolve_series_ids()` maps each object id to its series: cache first, else one CMS call for all unknown ids.
8. **Check and log.** Each id is checked with `matching.user_has_show()` and logged once (`show_approved` / `show_not_approved`) with `series_id` and, when anyone has the show approved, `series_name`.
9. **Denial page.** With `DASHBOARD_URL` set, Squid's `deny_info` (appended by `proxy/entrypoint.sh`) sends a denied request to `https://<optigate hostname>/blocked`, which shows that device's latest denial with a person from the last 30 seconds and offers "Request approval" (`/blocked/request-approval`), putting the row on Activity's pending list.
10. **Approve from Activity.** Approve on a `show_not_approved` row writes `user_shows` for that person (or for every user), named via `cr_api.series_title()`.
11. **Playback.** Once the manifest and playback-token requests pass, the video bytes come from the `trusted` CDNs (`gccrunchyroll\.com`, `crunchyrollcdn\.com`), which are never decrypted, checked or logged: the decision already happened.

## The request decision

`_decide_crunchyroll(conn, user, hostname, path, domain, client_ip)` builds `https://<host><path>` and classifies it with `cr_urls.classify()`. `classify()` first percent-decodes the path, collapses repeated slashes and blocks any `.` / `..` segment, so an encoded or dot-segment variant can't dodge a shape or borrow an approved id. It reads the decoded path, so `_decide_crunchyroll()` also asks `common/sent_path.py` about the path as Squid wrote it: a dot segment in any reading is `blocked_shape` whatever the shape, and a request of no known shape (`OTHER`) is too when its path holds a backslash, `;`, control character, encoded `?` or `#`, or anything encoded twice.

| `RequestKind` | URL shape (`www.crunchyroll.com`) | Decision | Logged |
|---|---|---|---|
| `SERIES_PAGE` | `/series/<id>[/…]` | Allowed (browsing) | No |
| `UP_NEXT` | `/content/v<n>/discover/up_next/<id>` | Allowed (recommendation feed; the id is an episode id) | No |
| `CMS_OBJECTS` | `/content/v<n>/cms/objects/<id>[,<id>…]`, `/content/v<n>/cms/series/<id>[/seasons]`, `/content/v<n>/cms/seasons/<id>/episodes` | Allowed (metadata) | No |
| `WATCH_PAGE` | `/watch/<id>[/…]` | Resolve the id's series, allowed only if approved for the person | Each id: `show_approved` / `show_not_approved`; `resolution_failed` |
| `PLAYBACK` | `/playback/v<n>/[manifest/\|token/]<id>[/…]` | Same as `WATCH_PAGE` | Same |
| `BLOCKED_SHAPE` | Anything containing a guarded marker (`/watch/`, `/playback/`, `/cms/objects/`, `/cms/series/`, `/cms/seasons/`, `/discover/up_next/`) that matches none of the shapes above; an empty URL; a dot segment | Denied | `blocked_shape` |
| `OTHER` | Everything else | The domain's `domain_paths` rules; with no rules only `/` | Denied only: `path_not_allowed` |

The generic path rules apply only to `OTHER`; they never open a watch or playback request.

## Series resolution

`common/series_resolve.py` `resolve_series_ids(conn, object_ids)` returns `{object_id: series_id or None}`, or None when the request must be denied:

| Situation | Result |
|---|---|
| Positive cache hit, not expired (30 days) | Cached series |
| Negative cache hit (`series_id = '__missing__'`), not expired (1 hour) | `None` for that id (denied as `show_not_approved`) |
| Expired entry | Treated as a miss; the row is left in place |
| Misses, resolver succeeds | Each id cached (positive or negative); `cr_resolver_last_error` cleared |
| Misses, resolver fails | Each miss falls back to an expired positive entry; if any id has none, the whole call returns None (`resolution_failed`); the error goes to `cr_resolver_last_error` |

`common/cr_api.py` does the network part. `TokenManager` posts `grant_type=client_id` to `https://www.crunchyroll.com/auth/v1/token` with the public anonymous web client (`ANON_BASIC_CREDENTIAL`, the base64 of `cr_web:`), caching the token until 5 minutes before it expires. `SeriesResolver.resolve()` fetches `https://www.crunchyroll.com/content/v2/cms/objects/<ids>?locale=en-US&ratings=false`, retrying once with a fresh token on HTTP 401, and `series_id_of()` reads `episode_metadata.series_id`, then a top-level `series_id`, then the object's own id when its type is `series`. Requests bypass any environment proxy (the helper must never call back through the Squid waiting for its verdict), time out after 5 s and read at most 2 MB; every failure is a `ResolutionError`. `series_title()` is the dashboard's best-effort title lookup and never raises.

A failing resolver shows on Activity page as the stored `cr_resolver_last_error`; the usual cause is Crunchyroll rotating its anonymous client id, fixed by re-deriving `ANON_BASIC_CREDENTIAL`. Approved shows that were resolved before keep playing on stale cache entries meanwhile.

## Default domains and path rules

`common/crunchyroll_defaults.py`, created by `common/integration_switch.py` when the integration is switched on. Every row below is `is_global = 1` and `protected = 1`; a later start never touches a mode or note an admin edited. A parent's own rule for `crunchyroll\.com` is set aside while the integration is on and put back when it goes off; their own rule for one of the other names stays in force instead of the default row (the stash). A category or schedule that names `crunchyroll.com` blocks it. An older rule for a narrower name, such as `www.crunchyroll.com`, is used instead of the show check there; the Crunchyroll page warns about it (`rule_in_the_way`).

| Group | Patterns | Mode | Why |
|---|---|---|---|
| `GLOBAL_SPLICE_DOMAINS` (19) | `ctfassets\.net`, `vimeo\.com`, `segment\.com`, `braze\.com`, `akamaized\.net`, `auth0\.com`, `firebaseapp\.com`, `ipify\.org`, `ipapi\.co`, `iplocate\.io`, `ipinfo\.io`, `bitmovin\.com`, `litix\.io`, `cookielaw\.org`, `ketchcdn\.com`, `ketchjs\.com`, `jsdelivr\.net`, `onetrust\.com`, `datadoghq\.com` | `splice` | CMS assets, sign-on, consent, player and telemetry the site needs; never decrypted |
| `TRUSTED_DOMAINS` (2) | `gccrunchyroll\.com`, `crunchyrollcdn\.com` | `trusted` | Raw video CDNs; spliced, unchecked, unlogged |
| Crunchyroll | `crunchyroll\.com` (`kind='crunchyroll'`) | `bump` | Decrypted for the show decision |

`CRUNCHYROLL_PATHS` are the `domain_paths` rules on `crunchyroll\.com`, consulted only for `OTHER` requests: the home page (`^/$`, `^/\?`), sign-in and account paths, static assets, `^/discover`, id-free content APIs (`^/content/v[0-9]+/discover/(?!up_next/)`, `^/content/v[0-9]+/[^/]+/watchlist`, playheads, `^/personalization/v[0-9]+/`), the player's DRM licence (`^/license/v[0-9]+/`) and next-episode suggestion (`^/recommendations/v[0-9]+/`), its manifest (`^/playlist/v[0-9]+/manifest/`), and telemetry. There are deliberately no blanket `^/playback/v[0-9]+/` or `^/content/v[0-9]+/` rules: an unrecognised shape under those prefixes must fail closed as `path_not_allowed`. `db._migrate_locked()` deletes those two exact blanket rules from older databases and adds the two narrow replacements. The seed records what it has added in the `seeded_crunchyroll_paths` setting (`_seed_new_items()`), so a path rule an admin deletes isn't re-added on the next start. Path rules are matched with `re.search()` (`matching.path_allowed()`), so a rule without a leading `^` matches anywhere in the path and the query. Two seeded rules did, which made them blanket allows: `/v1/` and any path or query ending in a file extension. Since internal #463 they are `^/v1/` and `STATIC_FILE_PATH` (an extension ending the path itself, never under `/content/` or `/playback/`); `integration_switch._ensure_defaults()` removes the old two once from an install that was given them (`RETIRED_PATHS`), live or stashed. Narrowing `/v1/` stopped every episode playing: the licence and next-episode calls had passed only by that rule, so they now have their own. A licence plays nothing without the manifest.

On 2026-12-14 Crunchyroll moved the web player's manifest from `/playback/v2/manifest/<id>` to `/playlist/v1/manifest/<token>`, which stopped every episode playing until it had its own rule. The token names the account, an asset and an expiry about 24 hours away, but no episode or series, so the manifest itself can no longer be checked by show. The check is on the call before it, `/playback/v<n>/<id>/web/<platform>/play` (`PLAYBACK`). A manifest address copied from an approved episode therefore stays usable until it expires, even if the approval is removed.

## Admin screens and endpoints

| Screen | API (`/api/v1`) | Service function |
|---|---|---|
| A person's page, "Approved Crunchyroll shows" card (SPA `ShowsCard`) | `POST /users/<id>/shows` (`existing_series_id`, `url`, `name`); `DELETE /users/<id>/shows/<series_id>` | `users.approve_show()`, `users.remove_show()` |
| Integrations > Crunchyroll (`CrunchyrollPage.tsx`) | `GET /integrations/crunchyroll`; `POST /integrations/crunchyroll/approvals` (`user_ids`, `existing_series_id`, `url`, `name`); `DELETE /integrations/crunchyroll/shows/<series_id>`; `DELETE /integrations/crunchyroll/shows/<series_id>/users/<user_id>`; `POST /integrations/crunchyroll/unwatched/keep` | `integrations.crunchyroll_view()`, `approve_for_users()`, `remove_from_all()`, `remove_from_one()`, `keep_unwatched_show()` |
| Activity, Allow on a show row; Home, a request for one | `POST /report/approve` (scope `user` or `global`) | `report.approve()` -> `_approve_show()` |

`crunchyroll_view()` lists every approval grouped by series, the shows already on record (for the picker), every user, and the protected domains except the YouTube embed host ("Sites it needs" in Setup). Approving a show a person already has just refreshes its stored name. A child can take a show off their own Kids Dashboard list and put it back (`services/integration_audience.py`, `integration_removed`); the show stays approved and still plays. When nobody switched on still has a show on their list, it appears under "Nobody is watching these" in the page's Waiting tab, where a parent removes the approval or keeps it for 30 days. Approving for a device or group from Activity is refused (`report.approve.show_needs_person`). Endpoint details: [API reference](../dashboard/api.md); page details: [frontend pages](../frontend/pages.md).

## Access-log reasons

The canonical list is the "Access-log reason values" table in [the schema doc](../database/schema.md).

| Reason | Allowed | Approvable from Activity |
|---|---|---|
| `show_approved` | Yes | n/a |
| `show_not_approved` | No | Yes: writes `user_shows` |
| `show_requires_user` | No | No: assign the device to a person first |
| `resolution_failed` | No | No: a temporary lookup failure |
| `blocked_shape` | No | No: never allowed |
| `path_not_allowed` | No | Opens the path-rule review for `crunchyroll\.com` |
| `domain_not_assigned` | No | Yes: a domain grant. Only happens if `crunchyroll\.com` is made non-global |

Show rows carry `series_id`; `_series_name()` fills `series_name` from any `user_shows` row for that series. For a show nobody has approved, Activity and the Kids Dashboard look the title up when they load (`report.resolve_series_names()`, at most 12 lookups per load) and write it back onto the rows. Every row `_decide_crunchyroll()` writes names the device (`device_id`): the Kids Dashboard's "Recently blocked on this device" is read by device, so a row without it can't be asked for there.

## File map

| Scope | File | Role |
|---|---|---|
| backend | `common/cr_urls.py` | URL classification, fail-closed shapes |
| backend | `common/series_resolve.py` | Object id -> series id, cached, with stale fallback |
| backend | `common/cr_api.py` | Anonymous CMS client; `series_title()` for display |
| backend | `common/matching.py` | `user_has_show()`; domain assignment for the `crunchyroll\.com` row |
| backend | `common/crunchyroll_defaults.py`, `common/integration_switch.py` | The default domains and path rules; switching on and off, the stash |
| backend | `controller/dns_rules.py` | Bump hard-deny for `crunchyroll\.com`; the ECH strip covers every name |
| backend | `controller/sni_router_sync.py` | Puts the bump/splice domains on sni-router's list |
| server | `proxy/authz_helper.py` | `show_requires_user` branch, `_decide_crunchyroll()`, `_series_name()` |
| server | `proxy/sni_helper.py` | `bump` / `splice` / `trusted` SNI decisions for these rows |
| server | `proxy/squid.conf.template`, `proxy/entrypoint.sh` | `authz_check`, `ssl_bump` chain, `deny_info` to `/blocked`, seeding at start |
| dashboard | `dashboard/services/users.py` | Series URL parsing, per-person approvals, user detail's `shows` / `other_approved_shows` |
| dashboard | `dashboard/services/integrations.py` | Household-wide approvals and required domains |
| dashboard | `dashboard/webapi/users.py`, `dashboard/webapi/integrations.py` | API routes |
| dashboard | `dashboard/services/report.py` | Approve a show, back-fill show names, reason labels |
| dashboard | `dashboard/services/domains.py` | Refuses deleting `kind='crunchyroll'` or protected domains; hides protected rows from the Domains list |
| dashboard | `dashboard/dashboard.py` | `/blocked` and its request button; the old classic addresses `/users/<id>` and `/integrations/crunchyroll` only redirect to the admin app (`services/ui_links.py`) |
| frontend | `spa/src/pages/integrations/CrunchyrollPage.tsx` | Household-wide page |
| frontend | `spa/src/pages/users/ShowsCard.tsx` | `ShowsCard` on a person's page |
| frontend | `spa/src/api/endpoints/integrations.ts`, `spa/src/api/endpoints/users.ts` | API clients |
| database | `common/db.py` | `user_shows`, `series_cache`, `domains.kind`, the path-rule migration |
| database | `common/backup.py` | `user_shows` backed up; `series_cache` and `cr_resolver_last_error` not |
| tests | `tests/test_cr_urls.py`, `tests/test_series_resolve.py`, `tests/test_cr_api.py` | Classification, caching, API client |
| tests | `tests/test_helpers_protocol.py` (`test_authz_crunchyroll_*`) | The proxy decision |
| tests | `tests/test_api_integrations.py`, `tests/test_api_users.py`, `tests/test_api_report.py` | Admin API and Approval from Activity |
| tests | `tests/test_seed_idempotent.py`, `tests/test_db_crunchyroll_paths_migration.py` | Seeds and the path migration |
| tests | `spa/src/pages/integrations/CrunchyrollPage.test.tsx`, `spa/src/pages/users/UserDetailPage.test.tsx`, `spa/e2e/integrations.spec.ts` | Frontend |

The live trace that shaped several of these rules (bump failing on Android Chrome without the CA in the system store, multi-IP CDN forgery checks, QUIC) is in the 2026-09-10 trace record.

## Gotchas

- **Unrecognised guarded shapes fail closed.** A URL containing a guarded marker that matches no known shape is `BLOCKED_SHAPE`, never `OTHER`, so a new variant of a watch or playback endpoint can't fall through to the looser path rules. Guarded by `tests/test_cr_urls.py::test_blocked_shape_for_malformed_watch_url`, `::test_percent_encoded_guarded_routes_are_classified_like_the_plain_ones` and `::test_dot_segments_are_blocked_not_attributed_to_the_first_id`.
- **Never delete an expired positive cache row before re-resolving.** `_cache_get()` reports it as a miss but leaves it, because the `allow_stale=True` fallback needs it if the live call then fails. Guarded by `tests/test_series_resolve.py::test_resolver_failure_with_stale_positive_cache_serves_stale`.
- **An expired negative entry is never served stale.** It is re-checked, so a show isn't blocked forever by one failed lookup. Guarded by `tests/test_series_resolve.py::test_expired_negative_entry_is_not_served_stale_and_is_rechecked`.
- **No blanket `/playback/` or `/content/` path rules.** Seeding only adds rows, so removing a dangerous seeded rule needs a migration step in `db._migrate_locked()`. Guarded by `tests/test_helpers_protocol.py::test_authz_crunchyroll_content_v2_no_longer_blanket_allowed` and `tests/test_db_crunchyroll_paths_migration.py::test_migrate_removes_the_stale_blanket_rules_and_seeds_the_narrow_replacements`.
- **`up_next` must stay out of the `discover/` path rule.** `UP_NEXT_URL_RE` already gates it, and the negative lookahead keeps an unrecognised up-next variant from matching a path rule. Guarded by `tests/test_helpers_protocol.py::test_authz_crunchyroll_discover_path_rule_negative_lookahead_excludes_up_next`.
- **A device with no person can't use Crunchyroll at all, not even to browse.** `decide()` denies every Crunchyroll request as `show_requires_user` before classifying it, because `user_shows` has no group or device equivalent. Guarded by `tests/test_helpers_protocol.py::test_authz_crunchyroll_denied_when_device_has_no_resolvable_user`.
- **Crunchyroll needs a bump device that trusts OptiGate's CA.** On any other device the bump hard-deny makes it unreachable, and Approval from Activitys for it are refused (`report.approve.bump_site`) because an allow would bypass the show check. Guarded by `tests/test_controller_dns_rule_sources.py::test_a_device_without_ssl_bump_is_denied_even_a_global_bump_domain` and `tests/test_api_report.py::test_bump_site_is_refused`.
- **Series ids are compared upper-case.** `parse_series_url()`, `cr_urls.classify()` and `cr_api` all upper-case, and `user_has_show()` upper-cases its argument. Guarded by `tests/test_matching.py::test_user_has_show_is_case_insensitive_on_series_id`.
- **"Allow for everyone" doesn't cover people added later.** `_approve_show()` writes one row per existing user. Guarded by `tests/test_api_report.py::test_approve_show_for_everyone_grants_every_user`.
- **The infrastructure rows can't be deleted from the dashboard.** `services/domains.py` `_refuse_builtin()` refuses `kind='crunchyroll'` and `protected` rows, and bulk delete skips them. Guarded by `tests/test_api_domains.py::test_builtin_and_protected_domains_cannot_be_deleted`.
- **Crunchyroll decision rows carry no `device_id`.** The `log_access()` calls in `_decide_crunchyroll()` pass the person and IP but not the device, unlike every other decision in `authz_helper.py`, so Activity can't name the device for show rows. No guarding test.
