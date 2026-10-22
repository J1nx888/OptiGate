# Kids Dashboard

The OptiGate Kids Dashboard (`/kids`): a small React app, built from the same `spa/` project as the admin SPA and the Watch app, where a child sees whose device this is, what applies to it right now and what changes next, the services a parent turned on, and whether a site is blocked, and can ask a parent for it. This page also covers its backend, which is small. Read it before changing anything under `spa/src/kids/`, `dashboard/kids_page.py` or `dashboard/services/kid_home.py`.

**Source:** `spa/kids.html`, `spa/src/kids/`, `spa/src/i18n/locales/en/kids.json`, `spa/e2e/kids.spec.ts`; `dashboard/kids_page.py`, `dashboard/services/kid_home.py`, `dashboard/landing_page.py` (the Troubleshooting Page, which reads the same service); `common/site_policy.py`; `common/schedule_eval.py` `change_points()`; `common/integration_registry.py` `tiles_for_user()`
**Related:** [watch-app.md](watch-app.md), [overview.md](overview.md), the internal design notes (the design and what is not built yet), [../server/dashboard-tls.md](../server/dashboard-tls.md#the-kids-front-kids-tls), [../dashboard/side-services.md](../dashboard/side-services.md), [../security/overview.md](../security/overview.md)

## At a glance

- Third Vite entry: `spa/kids.html` → `spa/src/kids/main.tsx` → `KidsApp`. Built into `spa/dist/kids.html`; served at `GET /kids` by `dashboard/kids_page.py`, reached at `https://optigate.home/kids` through `kids-tls` on port 443.
- No sign-in, no admin session, no admin API. The server identifies the caller by source address and answers about that device only; no endpoint takes a person, device or address as input.
- Four screens, Home, New, Check and Requests, behind a section bar at the bottom. Installation is a later step of the design.
- `GET /kids/api/v1/home`, which the app asks again every minute and when the page comes back into view, because schedules change by the minute; `POST /kids/api/v1/check`, the site check; `GET` and `POST /kids/api/v1/requests`, what was recently blocked and what was asked for; and `GET /kids/api/v1/news` with `POST .../news/seen` and `.../news/clear`, the "New for you" list. None changes what a device may reach: asking only marks a request for a parent.
- "My Content" is the bottom-bar section (owner, 2026-10-16: the child is the reader). It shows a "!" mark, not a count, while something is new. Its screen has two parts, "New" and "My Content".
- "New" (internal #224, design) lists what a parent newly approved for the person, from every integration, with "N new" on each service tile. Opening it marks everything seen; the entries that were new keep their "New" mark until the screen is opened again.
- The "My Content" part (internal #226, design) follows on the same screen: one collapsed section per service tile, with counts in its heading ("YouTube 12 channels, 3 videos"). Opening a section loads its items, 48 at a time ("Show more"), sorted by title. Each item links where it is used, unless the service is blocked right now; an item the child removed stays listed as "Hidden" with Put back. An item whose "New for you" entry was unseen when the screen opened is marked "New" too. `ApprovedSections.tsx` knows nothing about any one service.
- A request is the Report's own request mark on a denied `access_log` row, so a parent answers it on the Report with every other request. A site the child only typed gets a row marked "asked from the Kids Dashboard".
- The site check answers from `common/site_policy.py` `SitePolicy`, the same evaluation the Watch page's "YouTube is blocked right now" uses, held equal to the controller's DNS rules by parity tests. What those rules allow is then put to AdGuard's own lists (`services/filter_lists.py`, internal #208). It never resolves or fetches what was typed.
- The same service, `services/kid_home.py`, tells the server-rendered Troubleshooting Page who the device is and how it is treated, so the two pages cannot disagree.
- "Now and next" asks `schedule_eval` the question enforcement asks, at now and at every moment a window or a parent's shift could change the answer.
- Service tiles come from the integration registry (internal #172): one per integration switched on for the household and for the person.
- Every visible string is in `kids.json`. Coverage threshold 70 % lines / 60 % branches on `src/kids/**`.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change what Home shows | `HomeScreen`, `RulesCard`, `Tiles` in `spa/src/kids/KidsApp.tsx` | `kids.json`; `KidsApp.test.tsx`; `spa/e2e/kids.spec.ts` |
| Change the wording of a schedule state | `kids.json` `rules.*`; `RulesCard` / `NextChange` | `KidsApp.test.tsx` |
| Change what the server says about "now and next" | `NowAndNext` in `dashboard/services/kid_home.py` | `RulesInEffect` in `spa/src/kids/api.ts`; `tests/test_kid_home.py` |
| Change when a schedule counts as active | `common/schedule_eval.py` (not here) | every caller; [../features/dns-filtering.md](../features/dns-filtering.md) |
| Change how a device's status is decided | `KidDevice.status` | it must keep matching `controller/policy_state.py`; `_STATUS_WORDS` in `landing_page.py`; `kids.json` `device.status.*`; `tests/test_kid_home.py` |
| Add a service tile | the integration's entry in `common/integration_registry.py` | an icon for a new content type in `TYPE_ICONS` and `kids.json` `tiles.type.*` |
| Add an API call | `KidsPage.blueprint()` in `dashboard/kids_page.py`, a class in `services/kid_home.py` | `spa/src/kids/api.ts`; any new `code` in `server.json`. A new path prefix must be in both `dashboard/kids_front.py` and `dashboard-tls/kids.cfg` |
| Change what the checker says | `SiteCheck._answer()` in `services/kid_home.py`; `Answer` in `spa/src/kids/CheckScreen.tsx` | `kids.json` `check.*`; `CheckAnswer` in `api.ts`; `tests/test_kid_home.py`, `CheckScreen.test.tsx` |
| Change what AdGuard's lists mean to the checker | `FilterLists.block()` in `dashboard/services/filter_lists.py` (`TIMEOUT`, which reasons block, category or safety filter) | `SiteCheck._by_the_lists()`, `KidRequests._blocked_by_a_category_list()`; `kids.json` `check.blocked.safety_filter`, `check.unknown.*`; `tests/test_filter_lists.py`, `tests/test_kid_home.py` |
| Change when a site counts as blocked | `common/site_policy.py` `SitePolicy` | it must keep matching `controller/adguard_sync.py`: `tests/test_site_policy.py` (parity). `yt_block.block_reason()` uses it too. Rebuild proxy, dashboard and controller together |
| Change what can be asked for, or the limits | `KidRequests` in `services/kid_home.py` (`_askable()`, `_still_blocked()`, `MAX_WAITING`, `RETRY_AFTER`, `RECENT`) | `kids.json` `ask.*`, `recent.*`, `requests.*`; `server.json` `kids.ask.*`; `tests/test_kid_home.py` |
| Change how a parent's answer is recorded | `approve()`, `_dismiss()`, `_keep_pending()` in `dashboard/services/report.py` | `KidRequests._request_json()`; [../database/schema.md](../database/schema.md) `access_log`; `tests/test_kid_home.py`, `tests/test_api_report.py` |
| Change what counts as a site address | `SiteAddress` in `services/kid_home.py` | `tests/test_kid_home.py::test_anything_that_is_not_a_site_name_is_refused` |
| Change the checker's rate limit | `CHECKS_PER_MINUTE` in `dashboard/kids_page.py` | `tests/test_kid_home.py::test_check_is_limited_per_device` |
| Change the page's headers | `KIDS_CSP`, `KidsPage._harden()` | `tests/test_kid_home.py::test_the_kids_page_has_its_own_strict_policy`; [../security/overview.md](../security/overview.md) |
| Change "New for you" | `NewsScreen.tsx`; `common/integration_news.py` | `kids.json` `news.*`, `tiles.new`, `nav.news*`; `NewsItem` in `api.ts`; `tests/test_integration_news.py`, `NewsScreen.test.tsx` |
| Change the "My Content" list | `ApprovedSections.tsx`; `dashboard/services/approved_lists.py` | `kids.json` `mine.*`; `ApprovedSection`, `ApprovedItem` in `api.ts`; `tests/test_approved_lists.py`, `ApprovedSections.test.tsx` |
| List a new integration under "My Content" | `approved_kinds` on its registry entry, and an `ApprovedSource` subclass in `ApprovedLists.SOURCES` | `kids.json` `mine.count.<kind>`, `mine.kind.<kind>`; `tests/test_approved_lists.py::test_every_integration_with_a_list_has_a_source` |
| Make a new integration's approvals news | call `IntegrationNews.record()` where it grants access; `item_links` and `image_hosts` on its registry entry | `kids.json` `news.item.<kind>`; the grant-path test in `tests/test_integration_news.py` finds a path that forgets |
| Change the Troubleshooting Page | `LandingPage` in `dashboard/landing_page.py` | `tests/test_landing_page.py`; [../dashboard/side-services.md](../dashboard/side-services.md) |

## Serving and identity

| Piece | Detail |
|---|---|
| `GET /kids` | `dist/kids.html` with `KIDS_CSP` and `Cache-Control: no-store`; a plain 503 when the build lacks it. On the admin port (a request `dashboard-tls` marked) it answers 302 to `https://<optigate hostname>/kids` |
| `http://optigate.home/kids` | 302 to the HTTPS address (`block_page_server.py`): the app is HTTPS only |
| Assets | hashed JS and CSS under `/app/assets/`, shared with the other two apps |
| `GET /kids/api/v1/home` | `KidHome(conn, request.remote_addr).to_json()`, `no-store` |
| `POST /kids/api/v1/check` | body `{"site": "..."}`; `SiteCheck(conn, device).check(site)`. 403 `kids.unknown_device` for an address no device holds, 400 `kids.check.not_a_site`, 429 `kids.check.too_many` |
| `GET /kids/api/v1/requests` | `KidRequests.to_json()`: `recent`, `requests`, `youtube_waiting`. 403 for an unknown device |
| `POST /kids/api/v1/requests` | body `{"log_id": n}` (a row from `recent`) or `{"site": "..."}` (a typed site); 201 `{"site", "ask": "waiting"}`. 404 `kids.ask.not_found`, 409 `kids.ask.cannot`, `kids.ask.declined`, `kids.ask.limit` |
| `GET /kids/api/v1/news` | `IntegrationNews(conn, person).items()`: `{"items": [...]}`, newest first, only from integrations switched on for the person. 403 for an unknown device |
| `POST /kids/api/v1/news/seen`, `.../news/clear` | body `{}`; marks the caller's person's list seen, or empties it. 200 `{"ok": true}` |
| `GET /kids/api/v1/approved` | `ApprovedLists(conn, device, ip).sections()`: `{"sections": [{integration, service, counts: [{kind, count}], url, external, blocked}]}`, one per service tile with a list; none for a device with no person. 403 for an unknown device |
| `GET /kids/api/v1/approved/<integration>/<kind>?page=N` | `{"items": [...], "next_page"}`, 48 a page. 404 `kids.approved.not_found` for an integration that is unknown, off, or not on for the person |
| `POST /kids/api/v1/approved/remove`, `.../approved/put-back` | body `{integration, kind, target_id}`; the source's own removal (YouTube's is the Watch page's). 404 `kids.approved.not_yours`, `watch.removed.not_yours` |
| Writes | any `POST` under `/kids/api/v1/` must be `application/json` and carry `X-OptiGate-Kids: 1`, else 403 `kids.bad_request`: a form on another site can send neither |
| Development | `http://127.0.0.1:5173/app/kids.html`; Vite proxies `/kids/api` to Flask |
| Identity | `KidDevice.at(conn, client_ip)`: `device_identity.resolve_device()`, then the device's person and group |

`KIDS_CSP` is the Watch page's without the YouTube frame hosts: `default-src 'self'`, `script-src 'self'`, `frame-ancestors 'none'`, `base-uri 'none'`, `form-action 'self'`. `img-src` allows `'self'`, `data:` and every registered integration's `image_hosts` (the pictures on "New for you"), built from the registry.

## The Home answer

```text
{ "known": false }                       an address no device holds

{ "known": true,
  "person": "Alex" | null,
  "device": { "name", "status", "group" },
  "time_zone": "America/New_York",        the household's, for showing times
  "rules": { "now": RULES, "shifted": bool, "until": UTC | null, "next": RULES | null },
  "tiles": [ { "key", "name", "content_type", "url", "external", "blocked" } ] }

RULES = { "kind": "paused" | "not_filtered" | "lockout" | "schedules" | "none",
          "schedules": [ { "name", "blocks": [category names] } ] }
```

It never carries the device's IP or MAC address (those stay on the Troubleshooting Page), another person's name, or anything about a schedule that does not reach this device.

### Device status (`KidDevice.status`)

| Status | When |
|---|---|
| `not_filtered` | the device or its group is ignored |
| `paused` | the device is paused, or its person is, or the whole house is and this is not the device that paused it. The same three cases `controller/policy_state.py` turns into the firewall's quarantine set |
| `signing_in` | not signed in at the captive portal yet |
| `filtered` | everything else |

### Now and next (`NowAndNext`)

1. Take every schedule that reaches the device (`matching.schedule_applies_to_target()`, with the ids enforcement uses: the device's own `user_id`, `group_id` and id).
2. "Now" is `schedule_eval.active_schedules_for_target()` at the current time, which already accounts for a parent's shift and for fallback schedules. A lockout hides the ordinary schedules beside it; none active is `none`.
3. Collect every moment in the next 24 hours at which something could change: `schedule_eval.change_points()` for each schedule's windows (each start, each end and each midnight, in the schedule's own time zone), and the shift's expiry.
4. Ask the same question at each moment in order. The first one where the answer differs is `until`, and that answer is `next`.

A paused or ignored device gets `until` and `next` as null: a pause has no end time in the data, and no schedule applies to an ignored device.

`change_points()` returns more moments than can matter (a window's start on a day it does not run). That is deliberate: each one is checked against the real evaluation, so the extra ones cost a lookup and can never produce a wrong answer.

### Tiles (`ServiceTiles`)

`integration_registry.tiles_for_user()` for the device's person, while the device is `filtered` or its internet is off (a pause or a lockout). While it is off every tile has `blocked: {"kind": "off"}`: shown as "Off right now", leading nowhere. A tile for the Watch page gets the relative address `/watch` (same origin); any other gets the service's own site and `external: true`, and opens in a new tab so the Kids Dashboard stays open behind it. `blocked` is filled for YouTube from `yt_block.block_reason()`, so its tile can say "Blocked during School" and lead nowhere; other services get it with the site check of the design's next step.

## The site check

### What is typed (`SiteAddress`)

Only the host name is kept: a scheme, path, query, fragment and port are dropped, the name is lower-cased and converted to its ASCII (IDNA) form. Refused with `kids.check.not_a_site`: nothing at all, whitespace inside, more than 2,048 characters, a user name (`user@host`), a single label (`localhost`), an IP address, a label that is not letters, digits and inner hyphens, a name over 253 characters.

### The answer (`SiteCheck`)

```text
{ "host", "enforced": bool, "lists_checked": bool,
  "verdict": "allowed" | "blocked" | "blocked_now" | "watch_page" | "not_filtered" | "unknown",
  "cause": { "kind", "name", "category" } | null,
  "until": UTC | null,
  "service", "url" }                      only for "watch_page"
```

The first that applies:

| Order | When | Verdict | Cause |
|---|---|---|---|
| 1 | the device is ignored | `not_filtered` | |
| 2 | the device is paused | `blocked` | `paused` |
| 3 | a lockout schedule is active | `blocked_now` | `lockout`, the schedule's name, `until` |
| 4 | `SitePolicy.block()` finds a schedule blocking a category the site is in | `blocked_now` | `schedule`, its name, the category, `until` |
| 5 | `SitePolicy.block()` finds a category assigned to the device | `blocked` | `category`, its name |
| 6 | `SitePolicy.block()` finds a managed domain the device was not given | `blocked` | `domain` |
| 7 | the site is YouTube's and YouTube is switched on for the person | `watch_page` | |
| 8 | the site is a domain with show or path rules and the device's traffic does not go through the proxy | `blocked` | `needs_certificate` |
| 9 | AdGuard does not answer (`FilterListsUnavailable`) | `unknown` | |
| 10 | a list in AdGuard that is one of the household's categories blocks it | `blocked` | `category`, its name |
| 11 | any other list in AdGuard blocks it | `blocked` | `safety_filter` |
| 12 | otherwise | `allowed` | |

A block on YouTube itself (rows 4 to 6) comes before the Watch page pointer, because the Watch page is blocked then too. `until` for a schedule is the first moment within a day at which the schedule no longer applies to the device (`_schedule_ends()`): its window closes, or a parent's shift ends it.

`enforced` is `services/health.interception_controller_is_up()`. The DNS rules are only written while interception runs, so with it off the app adds "Filtering isn't running at the moment".

`lists_checked` says whether there was an AdGuard to ask (rows 9 to 11). With none configured the answer is `allowed` by OptiGate's own rules and the app keeps the older wording, "A safety filter can still block some sites".

The endpoint adds `ask` to the answer: `"can"`, `"waiting"`, `"declined"`, or null when the block cannot be asked around.

### AdGuard's own lists (`FilterLists`, internal #208)

Two kinds of block are in AdGuard and not in OptiGate's tables: a category too large to be written as rules, which is subscribed in AdGuard as a list (`sync_category_subscriptions()`), and AdGuard's own lists (advertising, trackers, malware). `services/filter_lists.py` `FilterLists(conn, client_ip).block(host)` asks AdGuard's `GET /control/filtering/check_host` with the caller's address as `client` and returns a `ListBlock` or `None`:

| AdGuard's `reason` | Result |
|---|---|
| not one of `adguard_report_sync.NATIVE_BLOCK_REASONS` (not filtered, allow-listed, any rewrite, safe search) | `None`. A rewrite is one of OptiGate's own rules, which `SitePolicy` explains, or safe search, which blocks nothing |
| a block by the custom rules (filter 0: the anti-DoH baseline, a rule an admin added by hand) | `safety_filter` |
| a block by a list whose address is a category's `subscription_url` (`adguard_report_sync.native_block_source()`, the Report's own resolution) | `category`, the category's name |
| a block by any other list, safe browsing, parental control or a blocked service | `safety_filter` |

- The filter list (`get_filters_status()`) is read only when a list blocks, once per request.
- Each call waits at most `TIMEOUT` (2 s). After one failure the instance raises `FilterListsUnavailable` without asking again, so a request never waits twice.
- With no AdGuard address or password stored, `consulted` is false and nothing is asked.
- Checked on AdGuard Home v0.107.79 (2026-10-10, test VM): a `$client=`-scoped rule answers for the clients it names and for no other; no query-log entry is written; a call takes about 45 ms.
- Safe browsing and parental control are off in OptiGate's AdGuard. If a household turns them on in AdGuard's own UI, AdGuard looks up a hash prefix of the name with its own service, as it would when the device visits the site. The site itself is never contacted.

### What it does not know

- **What an integration decides inside a site**: a specific YouTube video or Crunchyroll show. Checker depth is site level by decision.

### `SitePolicy` (`common/site_policy.py`)

`block(device, host, now)` returns the first rule that blocks the host for the device, or `None`:

1. the first matching `domains` row (`matching.find_domain()`), unless it is `trusted`, when the device has no grant for it (`matching.device_domain_reason()`): `domain`;
2. each category the host is in (`matching.find_categories_for_hostname()`), skipping an entry taken out of the category (`category_overrides`) and an entry the device is excepted from. The exception follows `build_category_deny_rules()`: when the entry's pattern is also a managed domain, the domain's own grants decide; otherwise a Global Always Allow entry for that exact pattern does;
3. for a category that is left: `category` when it is assigned to the device, its person, its group or everyone; `schedule` when a non-lockout schedule that blocks it is active for the device now.

Before this class existed `yt_block.block_reason()` held a copy of these rules for YouTube's two host names. It now asks `SitePolicy`, and gained the managed-domain exception in step 2 with it: a category entry that is also a managed domain given to the person no longer counts as blocking YouTube, which is what the DNS rules already did.

## Asking a parent (`KidRequests`)

Everything is scoped to the device's person, or to the device itself when it has none.

### What can be asked for

| Blocked by | Can be asked for |
|---|---|
| a category assigned to the person, or a managed domain they were not given | yes |
| a category subscribed in AdGuard as a list | yes: it is the household's own choice, like any category. Approving adds an Always Allow entry |
| a show or page the proxy refused (a recent block only) | yes |
| a schedule, a lockout, a pause | no: these are not asked around (as for YouTube, internal #149) |
| AdGuard's own lists (a safety filter), or a reason the Report cannot approve (`UNAPPROVABLE_REASONS`) | no, and not listed |
| nothing known, because AdGuard did not answer (`unknown`) | no |
| a YouTube video or channel | on the Watch page, which has its own requests; `youtube_waiting` counts them for a link |

### Recently blocked on this device (`recent`)

**Only what a person opened is listed** (owner, 2026-10-10, after the list on a real tablet was mostly hosts such as `geller-pa.googleapis.com`). Apps look up API, logging and asset hosts in the background; they are blocked like anything else, but a child did not try to open them. A bare name lookup is listed only for a site's front door (`FrontDoor`): the site's own name (`roblox.com`, `bbc.co.uk`) or its `www.` or `m.` form. A show or a page the proxy refused is always listed. A site that lives on another subdomain (`play.example.com`) is therefore not listed; it can still be typed into Check and asked for from there.

The device's own denied `access_log` rows of the last 24 hours, newest first, one per site or show, at most 20. Each is checked again now and left out when it is no longer blocked (approved since, or its schedule ended): a show against `user_shows`, a site with `SitePolicy.block()`. A `dns_category_deny` row that `SitePolicy` no longer explains is a category list's block: AdGuard is asked whether it still blocks the site (`_blocked_by_a_category_list()`), and the row is left out when it does not or when AdGuard does not answer. A row blocked by a schedule is listed with its reason and `ask: null`. This is the dependable place to ask for a Crunchyroll show (internal #143): the block is listed whether or not the service's own page showed a prompt.

### Asking

| Call | Does |
|---|---|
| `ask_for_recent(log_id)` | the row must be in the caller's own `recent` and askable; sets `approval_requested_at` on it, exactly as `/blocked` does |
| `ask_for_site(text)` | runs the site check; the verdict must be `blocked` by a category or a managed domain. Marks the device's own recent denial of that site when there is one; otherwise inserts a row with `asked_from_kids = 1`, no path, and the blocking rule as its reason (`dns_category_deny` with the category in `block_source`, or `domain_not_assigned`), so the Report's Approve works as for a visited site |

Limits, checked in this order: already waiting for the same site or show answers `waiting` again and writes nothing; turned down within 7 days is refused (`kids.ask.declined`); 10 waiting requests per person is refused (`kids.ask.limit`).

### What became of a request (`requests`)

The person's rows that are waiting, or were answered in the last 30 days: `waiting`, `approved` or `declined`. The Report clears `approval_requested_at` when a parent acts, so the answer is kept in `access_log.approval_answer` and `approval_answered_at`: `dismissed` by Dismiss, `approved` only when Approve really granted something. A refusal ("this is a decrypted site"), a path to review, or a question back to the parent leaves no answer.

On the Report a typed-site request reads "Asked from the Kids Dashboard, not visited" under its domain (`asked_from_kids` in the row).

## Installing as an app

`GET /kids/manifest.webmanifest` (`InstallManifest` in `dashboard/kids_page.py`) is what a browser reads to put the Kids Dashboard on a home screen: name "OptiGate Kids", start `/kids`, scope `/`, standalone, the two icons under `/static/icons/`. `spa/kids.html` links it and names the touch icon and title iPad uses. The policy carries `manifest-src 'self'`.

- **Scope `/`** keeps the Watch page and the Troubleshooting Page inside the installed app. The parents' dashboard is another origin (port 8787) and opens in the browser.
- **There is no service worker.** Chrome and Safari install without one, and with none no answer can come from a cache. Away from home the installed app shows the browser's "can't connect" page.
- The browser offers installation only where it trusts the certificate, so only on devices that have OptiGate's.
- The Watch page links back to `/kids`, since the installed app has no address bar.

## App structure

```text
KidsApp                       GET /home (every minute, and on focus)
 ├─ pending → skeleton;  error → "can't be reached" + the Troubleshooting link
 ├─ known false → UnknownDevice ("This device isn't set up yet"), no section bar
 ├─ section 'home' → HomeScreen
 │     h1 "Hi, <person>" (or the app's name) · device name · status chip
 │     RulesCard   (region "Right now": now, until, what it blocks, the shift note, next)
 │     Tiles       (region "Your services": a list of links, or the empty text)
 ├─ arriving at /kids#check or /kids#check=<site> (a block page's link, internal #210) opens on
 │     'check'; a named site is looked up once and the # is then removed (readArrival())
 ├─ section 'check' → CheckScreen (CheckScreen.tsx)
 │     h1 "Is it blocked?" · a search form (one text box, Check)
 │     Answer      (an alert by verdict; the reason; "It ends at 3:00 PM"; the not-enforced note;
 │                  AskControl: "Ask a parent", "Waiting for a parent" or "A parent said no")
 │     RecentBlocks (region "Recently blocked on this device", hidden when empty; GET /requests)
 ├─ section 'requests' → RequestsScreen (RequestsScreen.tsx)
 │     h1 "My requests" · each with Waiting for a parent / Approved / Not approved
 │     "You have 2 YouTube requests waiting. See them on the Watch page"
 ├─ "Something not working?" → /   (the Troubleshooting Page)
 └─ SectionBar  (nav "Kids Dashboard sections": Home, Check, Requests (n waiting); fixed to the bottom)
```

Times are shown in the household time zone with `formatTimeIn()` from `spa/src/datetime/`. Lists of names use `Intl.ListFormat`. Tile icons are Font Awesome, one per content type (`TYPE_ICONS`), decorative; the link's accessible name is "Open YouTube" or "Open Crunchyroll (its own site)".

## Tests

- `tests/test_site_policy.py`: one test per cause, the exceptions, no socket opened, and parity: the controller's rule builders and `SitePolicy` over the same household, every device and host, at two times and under a shift.
- `tests/test_kid_home.py`: the address parser (accepted and refused inputs), the site check's verdicts, the check endpoint (own device only, the write guard, the rate limit, no socket), device status in every case, now and next (an active window, across midnight, a lockout before and during, a shift, a fallback, a schedule for everyone, another person's schedule never shown, a pause, no schedules), `change_points()`, the tiles, and the page and API (own device only, nothing taken from the request, the policy header, the kids' front, the admin-port redirect).
- `tests/test_filter_lists.py`: nothing asked without an AdGuard, the caller's address and the 2 s limit, a category list, every other kind of list, allowed and rewritten names, the filter list read once and only when needed, and an AdGuard that does not answer (asked once).
- `tests/test_kid_home.py` also covers the lists in the check: a safety filter (blocked, not askable), a category list (named, askable, the row it writes), `unknown`, the household's own rules answering without AdGuard, and the recent list with and without an answer.
- `tests/test_landing_page.py`: the Troubleshooting Page's status row, the Kids Dashboard link, no Watch card, no script.
- `tests/test_kid_home.py` also covers asking: the recent list (own device, deduped, still blocked), asking for a row and for a typed site, another device's row refused, the three limits, a dismissed and a refused request, requests across a person's devices, and that asking grants nothing.
- `spa/src/kids/RequestsScreen.test.tsx`: asking from the checker and from the recent list, the waiting and turned-down states, the server's refusal, the Requests screen and the count in the section bar.
- `spa/src/kids/CheckScreen.test.tsx`: each verdict's wording, the end time in the household zone, the empty box, the server's refusal, and moving between sections.
- `spa/src/kids/KidsApp.test.tsx`: every state's wording, times in the household zone, tile links, a blocked tile, the unknown device, the error state.
- `spa/e2e/kids.spec.ts`: Home, Check and asking a parent on desktop and phone with axe, and the YouTube tile opening the Watch page. The blocked site comes from `seed_kids()` in `dashboard/e2e_server.py`.

## Gotchas

- **Asking must never grant anything.** It only sets the request mark (and, for a typed site, writes a denied row). Guard: `tests/test_kid_home.py::test_asking_grants_nothing`.
- **"Approved" is recorded only when something was granted.** `report.approve()` clears the request before it knows the outcome, as it always did; the answer is written afterwards and only for an `Approved` outcome. Guard: `tests/test_kid_home.py::test_a_request_the_report_refuses_is_not_shown_as_approved`.
- **A server message code must not end in `_one`, `_other` or `_many`** when it carries a `count`: i18next reads that as a plural form. The limit's code is `kids.ask.limit` for that reason.

- **The checker must never resolve or fetch what was typed.** It is an unauthenticated endpoint: a lookup would let any LAN device make the box send requests. Guards: `tests/test_kid_home.py::test_check_opens_no_socket`, `tests/test_site_policy.py::test_no_socket_is_opened_to_answer`.
- **`SitePolicy` and the DNS rule builders are two implementations of one rule.** A change to either needs the other. Guard: the parity tests in `tests/test_site_policy.py`, which fail when either side moves alone.
- **The checker's rate limit is in memory and per process**, like the login limiters: a dashboard restart resets it.
- **A refused address spends the budget too**, so the limit cannot be sidestepped with malformed input.

- **A paused or locked-out device reaches this page and the Troubleshooting Page, and nothing else** (design step 5). The firewall lets it reach the box's ports 80 and 443 and DNS; AdGuard answers every name with the box, so over plain http any site it opens shows the Troubleshooting Page with the pause or the lockout schedule as its status (`block_page_server.py`, `LandingPage.internet_off`). An https site still fails in the browser: the box holds no certificate for it. Checked live on the test VM (the design record's V6). See [../server/interception.md](../server/interception.md).
- **"Now and next" must keep using the enforcement functions.** Re-deriving window arithmetic here would drift from what the controller enforces. Guard: the cases in `tests/test_kid_home.py` run against real `schedule_windows` rows.
- **Do not add a service worker without a reason to.** One that cached an API answer would show a child a schedule or a block that is no longer true. Guards: `TestInstallManifest::test_the_page_registers_no_service_worker` and the e2e install test.
- **A new kids' path needs both lists.** `dashboard/kids_front.py` and `dashboard-tls/kids.cfg`; otherwise it works in development and answers the landing page on port 443. Guard: `tests/test_kids_front.py::test_the_fronts_path_list_is_the_dashboards_own`.
- **The Crunchyroll tile follows approved shows, not a switch**, until internal #172's next step gives Crunchyroll one.
