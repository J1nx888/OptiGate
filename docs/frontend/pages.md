# Admin pages

Every route of the admin SPA (`/app/…`): the page module and its child components, the API calls it makes, its key behaviors, its i18n namespace and its tests. Read this to find the file behind a screen, or to see what else a change to one page touches.

**Source:** `spa/src/router.tsx`, `spa/src/navigation.ts`, `spa/src/pages/`, `spa/src/auth/LoginPage.tsx`, `spa/src/api/endpoints/`, `spa/e2e/*.spec.ts`
**Related:** [overview.md](overview.md), [components.md](components.md), [../dashboard/api.md](../dashboard/api.md), [../features/youtube.md](../features/youtube.md), [../features/crunchyroll.md](../features/crunchyroll.md), [../features/devices-and-identity.md](../features/devices-and-identity.md)

## At a glance

- 29 page routes, the login page, a catch-all Not found page and 5 redirects, all declared in `spa/src/router.tsx` under `basename: '/app'`. Paths below are router-relative (`/users/3` is `/app/users/3` in the browser).
- Every page is a named export loaded lazily through `page()`; one chunk per module. `HealthPages.tsx`, `SettingsPages.tsx` and `AllowlistPages.tsx` hold several pages each.
- Pages read through `use…Query` hooks from `spa/src/api/endpoints/` and write through `useActionMutation` with an area invalidation list; HTTP paths below are relative to `/api/v1`. Endpoint semantics: [../dashboard/api.md](../dashboard/api.md).
- Server-paged lists keep their state in the URL (`?q`, `?page`, `?per_page`, plus `?target` on Domains and `?domain` on the category lookup); client-filtered lists keep it in component state.
- Detail pages start with `BackLink` (honours `?from=<kind>:<id>`) and show `NotFoundNotice` or an equivalent alert on a 404 instead of the classic flash-redirect.
- Each area has one or two Vitest files next to its pages and at least one Playwright spec in `spa/e2e/` that runs on desktop and phone with an axe check.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add a page or route | the recipe in [components.md](components.md#adding-a-new-page) | the route map below |
| Rename a page's title | `nav.json` (`<key>` and `titles.<key>`) | e2e title assertions (`spa/e2e/events.spec.ts`) |
| Move a page between nav groups | `NAV_ITEMS` in `spa/src/navigation.ts`, path in `spa/src/router.tsx` | a redirect route for the old path |
| Change what a Report row can approve | `ActionCell` in `spa/src/pages/report/ReportTables.tsx`, `useApprove()` | `report.json` `reasons` / `unapprovable`; `tests/test_i18n_server_codes.py::test_every_report_reason_has_an_english_label` |
| Add a column to a list | the page's `columns: Column<T>[]` | the endpoint type in `spa/src/api/endpoints/<area>.ts`; the page test |
| Add a Settings card | `spa/src/pages/settings/<Topic>Cards.tsx`, wire it in `SettingsPages.tsx` | `settings.json`, `settingsApi` in `spa/src/api/endpoints/settings.ts`, `SettingsPages.test.tsx` |
| Add a Health area | `spa/src/pages/health/HealthPages.tsx` (`AreaSection`) | `AreaKey` in `spa/src/api/endpoints/health.ts`, `health.json` `overview.areas` / `overview.states`, the hand-kept list in `HealthOverview.test.tsx` |
| Change the YouTube key instructions | `spa/src/pages/integrations/youtube/YouTubeKeyHelpPage.tsx` | [../features/youtube-api-key.md](../features/youtube-api-key.md) (same steps, keep in step), `integrations.json` `youtube.key_help` |
| Change a page's back-link target kinds | `ORIGIN_PATH` in `spa/src/components/BackLink.tsx` | `dashboard/services/backlinks.py` and `GET /api/v1/lookups/origin` ([../dashboard/services.md](../dashboard/services.md)) |

## Route map

Nav groups follow `NAV_ITEMS` in `spa/src/navigation.ts`. Unit tests are in the page's folder under `spa/src/pages/` unless noted; e2e specs are in `spa/e2e/`.

| Path | Page export (module) | Title key | Nav group | Unit test | e2e spec |
|---|---|---|---|---|---|
| `/login` | `LoginPage` (`auth/LoginPage.tsx`) | — | — | `auth/LoginPage.test.tsx` | `shell.spec.ts`, `global.setup.ts` |
| `/` (index) | redirect → `/report` | — | — | — | — |
| `/report` | `ReportPage` (`report/ReportPage.tsx`) | `report` | top level | `ReportPage.test.tsx` | `report.spec.ts` |
| `/users` | `UsersPage` (`users/UsersPage.tsx`) | `users` | top level | `UsersPage.test.tsx` | `users.spec.ts` |
| `/users/:userId` | `UserDetailPage` (`users/UserDetailPage.tsx`) | `users` | (Users) | `UserDetailPage.test.tsx` | `users.spec.ts` |
| `/domains` | `DomainsPage` (`domains/DomainsPage.tsx`) | `domains` | top level | `DomainsPage.test.tsx` | `domains.spec.ts` |
| `/domains/:domainId` | `DomainDetailPage` (`domains/DomainDetailPage.tsx`) | `domains` | (Domains) | `DomainDetailPages.test.tsx` | `domains.spec.ts` |
| `/allowlist/:allowlistId` | `AllowlistEntryPage` (`domains/AllowlistPages.tsx`) | `domains` | (Domains) | `DomainDetailPages.test.tsx` | `domains.spec.ts` |
| `/allowlist-groups/:groupId` | `AllowlistGroupPage` (`domains/AllowlistPages.tsx`) | `domains` | (Domains) | `DomainDetailPages.test.tsx` | `domains.spec.ts` |
| `/categories` | `CategoriesPage` (`categories/CategoriesPage.tsx`) | `categories` | top level | `CategoriesPage.test.tsx` | `categories.spec.ts` |
| `/categories/:categoryId` | `CategoryDetailPage` (`categories/CategoryDetailPage.tsx`) | `categories` | (Categories) | `CategoryDetailPage.test.tsx` | `categories.spec.ts` |
| `/schedules` | `SchedulesPage` (`schedules/SchedulesPage.tsx`) | `schedules` | top level | `SchedulesPages.test.tsx` | `schedules.spec.ts` |
| `/schedules/:scheduleId` | `ScheduleDetailPage` (`schedules/ScheduleDetailPage.tsx`) | `schedules` | (Schedules) | `SchedulesPages.test.tsx` | `schedules.spec.ts` |
| `/devices` | `DevicesPage` (`devices/DevicesPage.tsx`) | `devices` | top level | `DevicesPages.test.tsx` | `devices.spec.ts` |
| `/devices/:deviceId` | `DeviceDetailPage` (`devices/DeviceDetailPage.tsx`) | `devices` | (Devices) | `DevicesPages.test.tsx` | `devices.spec.ts` |
| `/groups/:groupId` | `GroupDetailPage` (`devices/GroupDetailPage.tsx`) | `devices` | (Devices) | `DevicesPages.test.tsx` | `devices.spec.ts` |
| `/integrations` | redirect → `/integrations/crunchyroll` | — | Integrations | — | — |
| `/integrations/crunchyroll` | `CrunchyrollPage` (`integrations/CrunchyrollPage.tsx`; the setup card, Turn off and People switches in `CrunchyrollSwitch.tsx`, internal #172) | `crunchyroll` | Integrations | `CrunchyrollPage.test.tsx` | `integrations.spec.ts` |
| `/integrations/youtube` | `YouTubePage` (`integrations/youtube/YouTubePage.tsx`) | `youtube` | Integrations | `YouTubePage.test.tsx` | `youtube.spec.ts` |
| `/integrations/youtube/api-key` | `YouTubeKeyHelpPage` (`integrations/youtube/YouTubeKeyHelpPage.tsx`) | `youtube` | (YouTube, not in the nav) | `YouTubeKeyHelpPage.test.tsx` | `youtube.spec.ts` |
| `/health` | redirect → `/health/overview` | — | Health | — | `health.spec.ts` |
| `/health/overview` | `HealthOverviewPage` (`health/HealthPages.tsx`) | `health_overview` | Health | `HealthOverview.test.tsx` | `health.spec.ts` |
| `/health/interception` | `HealthInterceptionPage` (`health/HealthPages.tsx`) | `health_interception` | Health | `HealthPage.test.tsx`, `HealthOverview.test.tsx` | `health.spec.ts` |
| `/health/host` | `HealthHostPage` (`health/HealthPages.tsx`) | `health_host` | Health | `HealthPage.test.tsx` | `health.spec.ts` |
| `/health/events` | `EventsPage` (`events/EventsPage.tsx`) | `events` | Health | `EventsPage.test.tsx` | `events.spec.ts` |
| `/events` | redirect → `/health/events` (old bookmarks) | — | — | — | `events.spec.ts` |
| `/settings` | redirect → `/settings/general` | — | Settings | — | `settings.spec.ts` |
| `/settings/general` | `SettingsGeneralPage` (`settings/SettingsPages.tsx`) | `settings_general` | Settings | `SettingsPages.test.tsx` | `settings.spec.ts`, `shell.spec.ts` |
| `/settings/security` | `SettingsSecurityPage` | `settings_security` | Settings | `SettingsPages.test.tsx` | `settings.spec.ts` |
| `/settings/filtering` | `SettingsFilteringPage` | `settings_filtering` | Settings | `SettingsPages.test.tsx` | `settings.spec.ts` |
| `/settings/network` | `SettingsNetworkPage` | `settings_network` | Settings | `SettingsPages.test.tsx` | `settings.spec.ts` |
| `/settings/troubleshooting` | `SettingsTroubleshootingPage` | `settings_troubleshooting` | Settings | `SettingsPages.test.tsx` | `settings.spec.ts` |
| `/settings/devices` | `SettingsDevicesPage` | `settings_devices` | Settings | `SettingsPages.test.tsx` | `settings.spec.ts` |
| `/settings/backup` | `SettingsBackupPage` | `settings_backup` | Settings | `SettingsPages.test.tsx` | `settings.spec.ts` |
| `*` | `NotFoundPage` (`pages/NotFoundPage.tsx`) | — (app name only) | — | — | `shell.spec.ts` |

The shell (`AppShell`, `TopBar`, `SideNav`) polls `GET /meta` every 30 s for the nav badges and household zone; `RequireAuth` reads `GET /auth/session` once per load ([overview.md](overview.md#authentication-flow)).

## Shared page conventions

- **Load states.** A page wraps each query in `QueryState` (spinner, then an error alert with Retry, then the content). Cards use `SectionCard` (an `h2` card) and `Hint` text.
- **Invalidation lists.** Each area defines what a write refreshes: `DOMAIN_INVALIDATE` (domains, allowlist, users), `CATEGORY_INVALIDATE` (categories, users), `SCHEDULE_INVALIDATE` (schedules, users), `DEVICE_INVALIDATE` (devices, users, schedules, entity lookups), `SETTINGS_INVALIDATE` (settings), `REPORT_INVALIDATE` (report, domains, allowlist, users, Crunchyroll). `useActionMutation` always adds the `meta` query.
- **Bulk actions.** A selectable `DataTable` feeds a `BulkToolbar` whose buttons stay disabled until a row is checked; "Manage access" opens an `AccessSelector` panel that closes by itself when nothing is checked. List cards are keyed on filter/search/page, so a change clears the selection.
- **Confirmations.** Destructive actions call `useConfirm()` first; the confirm body names what is affected.
- **Rich text.** Each area has a `RICH` map (`<code>`, `<strong>`, sometimes `<em>`) for `<Trans components>`; links inside translations are `AppLink` elements.
- **CSV downloads.** `DownloadButton` links to `/api/v1/<area>/export.csv` (users, domains, categories, schedules, devices); the session cookie authorises the download.
- **Back links.** Links from one detail page to another carry `?from=<kind>:<id>` (`user`, `group`, `device`, `schedule`, `category`, `domain`, `allowlist_group`, `allowlist`); `BackLink` resolves it through `GET /lookups/origin`.

## Report

| Item | Value |
|---|---|
| Route | `/report` (nav: Report, badge = pending approval count) |
| Files | `pages/report/ReportPage.tsx` (`ReportPage`, `ResolverErrorBanner`, `ReportFilterCard`, `StatStrip`/`StatTile`, `WidenDialog`), `ReportTables.tsx` (`PendingRequestsCard`, `RecentActivityCard`, cells), `ReportCharts.tsx` (`ActivityChart`, `TopDomainsChart`), `ReportTraffic.tsx` (`TrafficFigures`: the unwanted-traffic and own-rules cards with trend lines, `RulesChart`, `TopUnwantedChart`, `HoursChart`), `useApprove.ts` (`useApprove`, `REPORT_INVALIDATE`) |
| Reads | `useReportQuery` → `GET /report` with only the set params among `target`, `user`, `status`, `days`, `show_routine`, `show_native_blocks` (polls every 30 s, keeps the previous data while refetching); `useEntityLookups` → `GET /lookups/entities` |
| Writes | `reportApi.approve` → `POST /report/approve` `{log_id, scope, widen_to?}`; `reportApi.dismiss` → `POST /report/dismiss` `{log_id}` |
| Namespaces | `report`, `domains` (filter option wording) |

- **Filter in the URL.** `ReportFilterCard` edits who (`target` = `user:<id>` / `group:<id>` / `device:<id>` via `EntityPicker`), status (all/blocked/allowed), days (`day_options` from the server; default 7 is left out of the URL), "Show ordinary allowed browsing" (`show_routine`) and "Show ads and trackers AdGuard blocked" (`show_native_blocks`). The hint under them says how many rows each one is hiding (`hidden`, internal #144). Apply writes every value at once; the legacy `?user=` param is read but dropped on Apply. "Clear" appears when `filters.is_default` is false.
- **Stat tiles.** Shown, Allowed, Blocked, Blocked %. Allowed and Blocked link to the same filter with that status (keeping who and days).
- **Charts** (`@mui/x-charts` `BarChart`): stacked allowed/blocked per household-zone day (`daily`), and the busiest domains under the filter (`top_domains`, horizontal). Each shows the empty text instead of an empty chart.
- **Traffic figures** (`TrafficFigures`, internal #145; from `traffic`): "Unwanted traffic" (the share of DNS lookups that AdGuard's own lists blocked, out of every lookup the household's rules did not block) and "Blocked by your own rules" (a count), each with a `SparkLineChart` of the period's days; then "What your rules blocked", "Top unwanted domains" and "Busiest hours" (lookups per hour of the day). They follow who and the period, never the Result filter or the two switches. Before the first count the section is one card saying so; when counting began inside the period the hint says when.
- **Pending requests card** (only when `pending` is non-empty; independent of the filter): rows a kid sent with "Request approval". A `path_not_allowed` row offers "Review path"; others offer Approve (scope `user`) and Approve for everyone (scope `global`); every row offers Dismiss.
- **Recent activity card**: time (two lines, household zone), user, device (link to `/devices/<id>`, or the IP with an "unknown device" link to `/devices`), domain, show or path (series name with id, else path; the name opens the show or video on its service when the row's `item` says which, through `ItemLink`, internal #228), result chip with a short message from `report.json` `outcomes.<outcome>` ("Blocked due to category Games", "Blocked by AdGuard", "Blocked via Crunchyroll integration"; internal #144) whose tooltip is the longer `reasons.<reason>` text, plus the list name for an AdGuard block (a row with no outcome shows the reason text, or the raw code if that is unknown too), and an action. Allowed rows have no action; a non-approvable block shows a note whose tooltip comes from `unapprovable.<reason>`; a row with a user approves with scope `user`, a device-only row with scope `device`.
- **Approve outcomes** (`useApprove`): `approved` (toast), `review_path` (navigate to `/domains/<id>?prefill_path=<path>`), `confirm_widen` (opens `WidenDialog`, titled "Allow <host>?", offering all of the parent domain for that person, group or everyone; confirming re-posts with `widen_to`), `in_allowlist_group` (toast and navigate to `/allowlist-groups/<id>`). An `report.approve.unapprovable` error is toasted with the specific `report:unapprovable.<reason>` text.
- `resolver_error` (the Crunchyroll title resolver failing) shows a red banner at the top.

## Users

### Users list

| Item | Value |
|---|---|
| Route | `/users` |
| Files | `pages/users/UsersPage.tsx` |
| Reads | `useUsersQuery` → `GET /users` |
| Writes | `usersApi.create` → `POST /users` `{username, display_name, password}`; `remove` → `DELETE /users/<id>`; `bulkDelete` / `bulkPause` / `bulkResume` → `POST /users/bulk-delete` / `bulk-pause` / `bulk-resume` `{ids}`; `dismissCertBanner` → `POST /users/cert-banner/dismiss`; download `/users/export.csv` |
| Namespaces | `users`, `common` |

- A CA-certificate banner (link to `/ca-cert`) shows until dismissed.
- Bulk Enable (resume), Disable (pause) and Delete (confirmed); single Delete names the user; a client-side filter over username and display name (search syntax tips under the box).
- The "N assigned" link opens `/domains?target=user:<id>`; Manage opens `/users/<id>`.
- Add form: username (required, `^[A-Za-z0-9_.-]+$`), display name, password (required); server field errors land on `username`, `display_name` or `password`. Writes invalidate `userKeys.all` and the entity lookups.

### User detail

| Item | Value |
|---|---|
| Route | `/users/:userId` |
| Files | `pages/users/UserDetailPage.tsx`; `ScheduleCards.tsx` (`ActiveNowCard`, `UserSchedulesCard`: the shared `ScheduleReachCard` with the coverage gaps as its footer); `DeviceCards.tsx` (`UserPauseCard`, `UserDevicesCard`); `SitesAndShowsCards.tsx` (`AssignedSitesCard`, `ShowsCard`, `ChangePasswordCard`); shared `ActiveOverrideCard`, `ShiftModeForm`, `GlobalSitesCard`, `PagedSitesCard`, `BackLink` |
| Reads | `useUserDetailQuery` → `GET /users/<id>`; `fetchUserDomains` → `GET /users/<id>/domains?page&per_page` |
| Writes | `usersApi.pause` / `resume` → `POST /users/<id>/pause` / `resume`; `approveShow` → `POST /users/<id>/shows` (long timeout); `removeShow` → `DELETE /users/<id>/shows/<seriesId>`; `setPassword` → `PUT /users/<id>/password`; `overridesApi.create` → `POST /schedule-overrides`; `overridesApi.cancel` → `DELETE /schedule-overrides/<id>` |
| Namespaces | `users`, `schedules`, `common` |

- A 404 shows the back link and a warning with a link to the list (no flash-redirect).
- Cards in order: active right now; schedules that reach this person (the shared schedule columns, `schedules/scheduleColumns.tsx`: links carry `?from=user:<id>`, window labels, Full lockout / Fallback chips by the name; Blocks names each category the schedule blocks, linked with `?from=user:<id>` and flagged "(not enforced)" or "(empty)" from the server's `note`, or "Everything" for a full lockout; "via" lines; "Active now" with until when; above the table one "Blocked at all times:" line naming those categories, with how each reaches them unless it is assigned to them; coverage-gap hints). This is `ScheduleReachCard`, shared with the group and device pages; there is no separate Categories card: the owner found one row per reason too long (internal #256); either the active override (with Cancel) or "Shift mode now" (when `override_schedules` is non-empty, target `user:<id>`); pause (confirm before pausing, paused-since text); devices (links carry `?from=user:<id>`, Ignored/Paused/Active chips); the person's own sites (paginated in card state, table id `userSitesTable`); global sites; Crunchyroll shows; change password.
- Shows: each name opens the show on Crunchyroll (`ItemLink`, internal #228); picking a show already approved for someone else (`other_approved_shows`) wins over URL + name; Remove is confirmed; field errors land on `existing_series_id`, `url` or `name`.

## Domains and Global Always Allow

### Domains list

| Item | Value |
|---|---|
| Route | `/domains` |
| Files | `pages/domains/DomainsPage.tsx` (`DomainsPage`, `DomainFilterCard`, `DomainListCard`), `AddDomainCards.tsx` (`AddDomainCard`, `ApprovePageCard`, `RegexCheckbox`), `AlwaysAllowCard.tsx`, `useDomainFilter.ts`, `shared.tsx` (`MODES`, `DOMAIN_INVALIDATE`, `RICH`) |
| Reads | `useDomainsQuery` → `GET /domains?target&q&page&per_page`; `useAllowlistQuery` → `GET /allowlist`; `useEntityLookups` |
| Writes | `domainsApi.create` → `POST /domains` `{pattern, is_regex, mode, note, access}`; `remove` → `DELETE /domains/<id>`; `bulkDelete` → `POST /domains/bulk-delete`; `bulkAccess` → `POST /domains/bulk-access` `{ids, access}`; `approvePage` → `POST /domains/approve-page` `{user_id, url}`; `allowlistApi.create` → `POST /allowlist`; `allowlistApi.remove` → `DELETE /allowlist/<id>`; `allowlistApi.removeGroup` → `DELETE /allowlist-groups/<id>`; download `/domains/export.csv` |
| Namespaces | `domains`, `common` |

- **Filter.** One picker over everyone, each user, group and device sets `?target=<kind>:<id>` (and clears `q` and the legacy params). `useDomainFilter` also accepts the classic `?user_id=`, `?group_id=`, `?device_id=` links and writes only `target`. While filtered, a hint names the subject with a "show all" link.
- **List.** Mode legend chips (splice/bump/trusted), pattern with a regex chip, Everyone/scoped, note; Manage → `/domains/<id>`; Delete confirmed; bulk Delete and "Manage access" (allow-variant `AccessSelector`). Server search through `SearchBox` (`?q`) and `PaginationBar` (`?page`, `?per_page`); paging controls appear only when the total exceeds the smallest page size.
- **Add a domain.** The filtered subject is preselected in the access selector and can be removed. Field errors land on `pattern`, `mode` or `note` (a pasted URL is refused with a field error).
- **Approve a page** card appears only when filtering by a user.
- **Global Always Allow** (`AlwaysAllowCard`): groups as `RememberedAccordion`s (id `allowGroupBox<id>`, closed by default, remembered per browser) with Manage group and Remove group (confirm names the member count); entries in no group with their "applies to" text; an add form with pattern, regex, a free-text group (existing names offered, max 80 characters, a new name creates the group), note and access.

### Domain detail

| Item | Value |
|---|---|
| Route | `/domains/:domainId` |
| Files | `pages/domains/DomainDetailPage.tsx` (`DomainDetailPage`, `DomainCards`, `ModeCard`, `AccessCard`, `PathsCard`, and the exported `NotFoundNotice` wrapper reused by the allowlist pages) |
| Reads | `useDomainQuery` → `GET /domains/<id>` |
| Writes | `domainsApi.update` → `PATCH /domains/<id>` `{mode, note}`; `setAccess` → `PUT /domains/<id>/access` `{access}`; `addPath` → `POST /domains/<id>/paths` `{path}`; `removePath` → `DELETE /domain-paths/<pathId>` |
| Namespaces | `domains` |

- A `protected` domain (owned by the Crunchyroll integration) shows a link back to `/integrations/crunchyroll` instead of `BackLink`, with an explanatory hint; a `kind: 'crunchyroll'` domain has its own hint.
- The access card always saves the whole selection.
- The paths card exists only in `bump` mode. `?prefill_path=` (set by the Report's "Review path") pre-fills the path field and adds a hint.
- A deleted domain shows the server's 404 message with a link to the list.

### Global Always Allow entry and group

| Item | Value |
|---|---|
| Routes | `/allowlist/:allowlistId`, `/allowlist-groups/:groupId` |
| Files | `pages/domains/AllowlistPages.tsx` (`AllowlistEntryPage`/`EntryCards`, `AllowlistGroupPage`/`GroupCards`, `AccessForm`) |
| Reads | `useAllowlistEntryQuery` → `GET /allowlist/<id>`; `useAllowlistGroupQuery` → `GET /allowlist-groups/<id>` |
| Writes | entry: `allowlistApi.update` → `PATCH /allowlist/<id>` `{pattern, is_regex, note}`, `setAccess` → `PUT /allowlist/<id>/access`, `putInGroup` → `PUT /allowlist/<id>/group` `{group_id}`, `takeOutOfGroup` → `DELETE /allowlist/<id>/group`; group: `renameGroup` → `PATCH /allowlist-groups/<id>` `{name}`, `setGroupAccess` → `PUT /allowlist-groups/<id>/access`, `removeGroup` → `DELETE /allowlist-groups/<id>` |
| Namespaces | `domains` |

- Entry: pattern/regex/note form (field errors on `pattern`, `note`); a grouped entry links to its group (`?from=allowlist:<id>`) with "take out", and its "applies to" card says the group sets it instead of showing a selector; an ungrouped entry can be put into an existing group.
- Group: rename (max 80 characters; a name conflict lands on the `name` field), access for every member, members with Edit links (`?from=allowlist_group:<id>`), and Remove group (confirmed with the member count, then back to `/domains`).

## Categories

### Categories list

| Item | Value |
|---|---|
| Route | `/categories` |
| Files | `pages/categories/CategoriesPage.tsx` (`CategoryListCard`, `AddCategoryCard`, `LookupCard`, `LookupResults`, `RefreshCard`), `shared.tsx` (`CATEGORY_INVALIDATE`, `RICH`) |
| Reads | `useCategoriesQuery` → `GET /categories` (rows, `max_scoped`, `catalog`, `show_region_specific`); `useCategoryLookupQuery` → `GET /categories/lookup?domain=` (only while `?domain` is set) |
| Writes | `categoriesApi.create` → `POST /categories` `{name, subscription_url}` (long timeout); `remove` → `DELETE /categories/<id>`; `bulkDelete` / `bulkAccess` / `bulkSync` → `POST /categories/bulk-delete` / `bulk-access` / `bulk-sync` (sync uses the long timeout); `syncAll` → `POST /categories/sync-all` (long); download `/categories/export.csv` |
| Namespaces | `categories`, `common` |

- Rows: name, domain count (an "everyone-only" chip when it exceeds `max_scoped`), blocked for Everyone/scoped, last synced (or "manual only" without a subscription). Per-row Delete and bulk Delete use `BusyButton` ("Deleting…" with a spinner on that row only). Bulk Sync shows a pending state. "Manage access" uses the block-variant `AccessSelector`. A client-side name filter never triggers the domain lookup.
- Add: picking a catalog entry (`EntityPicker` over `catalog`) fills name and URL; while a subscription is being downloaded a status hint says so; field errors land on `name` or `subscription_url`. The region-specific catalog hint links to Settings.
- Lookup ("Find a domain across categories") writes `?domain=` (bookmarkable) and lists each match linking to its category, with an "overridden" chip when an exception applies.
- The "Refresh subscriptions" card appears only when at least one category has a subscription URL.

### Category detail

| Item | Value |
|---|---|
| Route | `/categories/:categoryId` |
| Files | `pages/categories/CategoryDetailPage.tsx` (`CategoryCards`, `SubscriptionCard`, `BlockedForCard`, `DomainsCard`, `AddCategoryDomainForm`, `BulkAddForm`); `CategorySchedulesCard.tsx` (`CategorySchedulesCard`, `AddToScheduleForm`); `shared.tsx` (`CATEGORY_INVALIDATE`, `CATEGORY_SCHEDULE_INVALIDATE`); `RegexCheckbox` from `pages/domains/AddDomainCards.tsx` |
| Reads | `useCategoryQuery` → `GET /categories/<id>`; `useCategoryDomainsQuery` → `GET /categories/<id>/domains?q&page&per_page` |
| Writes | `categoriesApi.sync` → `POST /categories/<id>/sync` (long); `setSubscription` → `PUT /categories/<id>/subscription`; `setAccess` → `PUT /categories/<id>/access`; `addDomain` → `POST /categories/<id>/domains` `{pattern, is_regex}`; `bulkAddDomains` → `POST /categories/<id>/domains/bulk` `{patterns}` (raw pasted text); `removeDomain` → `DELETE /category-domains/<id>`; `addToSchedule` → `POST /categories/<id>/schedules` `{schedule_id}`; `removeFromSchedule` → `DELETE /categories/<id>/schedules/<scheduleId>` |
| Namespaces | `categories`, `schedules`, `common` |

- Subscription card: the URL, last synced with the domain count, Sync now; the add/change-URL accordion starts open only for a manual-only category.
- Blocked-for card: under the size limit the full block-variant selector; over it (`over_threshold`) only "Block for Everyone", and scoped ids are never sent. The card re-mounts when the threshold flips after a sync.
- Schedules card (internal #256), after Blocked for and kept apart from it (blocked during a schedule, not at all times): the schedules it is in with the shared schedule columns (name with Full lockout / Fallback chips, links carrying `?from=category:<id>`; windows and zone; Applies to: "Everyone" or the people, groups and devices, linked; Active now with until when and a shifted note), and Remove per row. The "Add to a schedule" picker lists `other_schedules` with their flags; a full lockout gets a "no effect" note; over the size limit only a schedule for Everyone can be picked and a row for any other is flagged "not enforced". With no schedules at all it links to the Schedules page. A change refreshes the category, schedule, user and device queries (`CATEGORY_SCHEDULE_INVALIDATE`): the schedule page's categories are the same table.
- Domains card: server search (`?q`, matching the text the Pattern column shows) and paging; a source chip (manual/subscription); Remove only on manual rows (a subscription row would come back on the next sync); add one pattern; paste many in the "bulk" accordion.
- The exceptions card points at the Domains page (exceptions are domain rules).

## Schedules

### Schedules list

| Item | Value |
|---|---|
| Route | `/schedules` |
| Files | `pages/schedules/SchedulesPage.tsx` (`ScheduleListCard`, `AddScheduleCard`, `GapsCard`, `ShiftCard`, `OverridesCard`; exports `WindowLines`, `ScheduleFlags`, `GapsCard`), `WindowEditor.tsx`, `TimeZoneSelect.tsx`, `shared.tsx` (`SCHEDULE_INVALIDATE`, `RICH`); shared `ShiftModeForm`, `CoverageGapsHint` |
| Reads | `useSchedulesQuery` → `GET /schedules` (items, `household_time_zone`, `coverage_gaps`, `active_overrides`); `useEntityLookups`; `useTimeZones` → `GET /lookups/time-zones` |
| Writes | `schedulesApi.create` → `POST /schedules` (answers `{notice, id}`); `remove` → `DELETE /schedules/<id>`; `copy` → `POST /schedules/<id>/copy` (answers `{notice, id}`); `bulkDelete` / `bulkAccess` → `POST /schedules/bulk-delete` / `bulk-access`; `overridesApi.create` / `cancel`; download `/schedules/export.csv` |
| Namespaces | `schedules`, `common` |

- Rows: name, When (one `windowLabel` line per window, then the zone), effect (Full lockout chip or category count, Fallback chip), applies to; Manage, Copy (navigates to the new copy), Delete (confirmed); bulk Delete and block-variant "Manage access"; client-side name filter.
- Add form: one starting window (no days, 21:00–06:00), the household zone preselected, Full lockout, Fallback; `WindowEditor` keeps 1–20 windows; field errors land on `name`, `windows` or `time_zone`.
- Coverage gaps card (when any), "Shift mode now" (who-picker over users, groups and devices; required) and active overrides with Cancel.

### Schedule detail

| Item | Value |
|---|---|
| Route | `/schedules/:scheduleId` |
| Files | `pages/schedules/ScheduleDetailPage.tsx` (`ScheduleForm`) |
| Reads | `useScheduleQuery` → `GET /schedules/<id>` |
| Writes | `schedulesApi.update` → `PUT /schedules/<id>` (name, windows, time zone, flags, access and `category_ids` in one save); `schedulesApi.copy` |
| Namespaces | `schedules` |

- One form, one atomic save. While Full lockout is ticked the categories card says so and `category_ids: null` is sent, so the saved categories survive; unticking shows them again.
- A category over the size limit (`over_threshold`) on a schedule not set for Everyone (the form's live `access`): unticked, its box is disabled and chipped "too large: Everyone only"; ticked, it is chipped "not enforced" and a warning asks to untick it or set the schedule for Everyone, since the save is refused (internal #256). During a full lockout a warning links each saved one to its category page, where it can be taken off.
- No categories yet → a link to `/categories`. Name conflicts land on the name field.

## Devices and groups

### Devices list

| Item | Value |
|---|---|
| Route | `/devices` |
| Files | `pages/devices/DevicesPage.tsx` (`SpoofCard`, `PendingCard`, `GroupsCard`, `PauseAllCard`, `DeviceListCard`, `AddDeviceCard`, `AssignedCell`, `StatusCell`, `useRowActions`), `AssignmentPicker.tsx`, `status.ts` (`deviceStatus`), `shared.tsx` (`DEVICE_INVALIDATE`, `RICH`) |
| Reads | `useDevicesQuery` → `GET /devices?q&page&per_page` (also `pending`, `spoof_quarantine`, `groups`, `household_paused_at`, `assignment_options`) |
| Writes | `devicesApi`: `create` → `POST /devices` `{mac_address, label, assignment}`; `remove` → `DELETE /devices/<id>`; `bypassLogin` / `dismissPending` / `pause` / `resume` → `POST /devices/<id>/bypass-login` / `dismiss-pending` / `pause` / `resume`; `pauseAll` / `resumeAll` → `POST /devices/pause-all` / `resume-all`; `bulkAssignGroup` → `POST /devices/bulk-assign-group` `{ids, group_id}`; `bulkIgnore` → `POST /devices/bulk-ignore` `{ids, ignored}`; `bulkPause` / `bulkResume` / `bulkDelete` → `POST /devices/bulk-pause` / `bulk-resume` / `bulk-delete`; `clearSpoof` → `DELETE /spoof-quarantine/<ip>`; `groupsApi.create` → `POST /groups`; `groupsApi.remove` → `DELETE /groups/<id>`; download `/devices/export.csv` |
| Namespaces | `devices`, `common` |

- Cards in order: spoof quarantine (only when non-empty; Clear per address), devices awaiting login (only when non-empty; login-attempt chip, Manage, Bypass, Ignore (confirmed), Dismiss), groups (anchor `#groups`; Ignore-mode and Skips-login chips; Manage, Manage domains, Delete; add a group), pause the whole house (confirmed; Resume), the device roster, add a device.
- Roster columns: MAC, manufacturer, hostname, IP (IP-aware sort), label, assigned (Ignored chip, user, group chip or "Unassigned"), status (`deviceStatus()`: paused unless effectively ignored, then awaiting login, then nothing for ignored/bypassing devices, else authenticated), Bump, Bypass (own or via group), last seen. Row actions: Manage, Domains (`/domains?target=device:<id>`), Bypass (pending only), Ignore/Unignore (not offered when the group ignores it), Pause/Resume (not for ignored devices), Delete.
- Bulk Enable (resume), Disable (pause), Delete, Ignore (confirmed), Unignore, and Manage → assign to a group. Server search and paging as on Domains.
- The add form's `AssignmentPicker` sends the composite `assignment` string: `""` (unassigned), `"ignored"`, `"user:<id>"` or `"group:<id>"`.

### Device detail

| Item | Value |
|---|---|
| Route | `/devices/:deviceId` |
| Files | `pages/devices/DeviceDetailPage.tsx` (`DeviceCards`, `DevicePauseCard`, `DeviceSettingsCard`), `AssignmentPicker.tsx` |
| Reads | `useDeviceQuery` → `GET /devices/<id>` |
| Writes | `devicesApi.update` → `PATCH /devices/<id>` `{label, assignment, bump_enabled, bypass_login}`; `pause` / `resume` |
| Namespaces | `devices` |

- An info table (MAC, IP, last seen, seen via); the shared `ScheduleReachCard` (internal #256), the same Schedules card as the person page: a "Blocked at all times:" line naming those categories, then every schedule that reaches it with the categories it blocks named in Blocks, how it reaches it and "Active now"; a warning when it is ignored ("via" its person, its group or itself); the pause card is hidden for an effectively ignored device (an ignored device can't be paused, internal #77).
- Ticking SSL-Bump first asks about the CA certificate (non-destructive confirm) and stays unticked if cancelled.

### Group detail

| Item | Value |
|---|---|
| Route | `/groups/:groupId` |
| Files | `pages/devices/GroupDetailPage.tsx` (`GroupCards`, `SkipLoginCard`, `IgnoreModeCard`, `GroupPauseCard`, `MembersCard`); shared `ActiveOverrideCard`, `ShiftModeForm`, `PagedSitesCard`, `GlobalSitesCard` |
| Reads | `useGroupQuery` → `GET /groups/<id>`; `fetchGroupDomains` → `GET /groups/<id>/domains?page&per_page` |
| Writes | `groupsApi`: `setBypassLogin` → `PUT /groups/<id>/bypass-login` `{enabled}`; `setIgnored` → `PUT /groups/<id>/ignored` `{enabled}`; `pause` / `resume` → `POST /groups/<id>/pause` / `resume`; `addDevices` → `POST /groups/<id>/devices` `{device_ids}`; `removeDevice` → `DELETE /groups/<id>/devices/<device_id>`; `overridesApi.create` / `cancel` |
| Namespaces | `devices`, `schedules`, `common` |

- Skip-login toggle; Ignore mode (turning it on is confirmed; it replaces the pause controls); active schedules; the shared `ScheduleReachCard` (internal #256), the same Schedules card as the person page: a "Blocked at all times:" line naming those categories, then every schedule that reaches it with the categories it blocks named in Blocks, how it reaches it and "Active now"; a warning when it is ignored ("via" the group or a member device); active override or "Shift mode now" (target `group:<id>`); pause/resume (confirmed); members (links carry `?from=group:<id>`; Remove warns about the login only when the group is what lets that device skip it); add devices from `addable_devices`; the group's own sites (table id `groupSitesTable`) and the global sites.

## Integrations

### Crunchyroll

| Item | Value |
|---|---|
| Route | `/integrations/crunchyroll` (also the target of `/integrations`) |
| Files | `pages/integrations/CrunchyrollPage.tsx` (`UnwatchedShowsCard` over the shared `UnwatchedCard.tsx`, `ApprovedShowsCard`, `ApproveShowCard`, `RequiredDomainsCard`); `CrunchyrollSwitch.tsx` (setup card, Turn off, `CrunchyrollPeopleCard`) |
| Reads | `useCrunchyrollQuery` → `GET /integrations/crunchyroll` (`series`, `unwatched`, `known_series`, `users`, `required_domains`) |
| Writes | `crunchyrollApi.approve` → `POST /integrations/crunchyroll/approvals` `{user_ids, existing_series_id? \| url?, name?}` (long timeout: a pasted URL triggers a title lookup); `removeOne` → `DELETE /integrations/crunchyroll/shows/<seriesId>/users/<userId>`; `removeAll` → `DELETE /integrations/crunchyroll/shows/<seriesId>`; `keepUnwatched` → `POST /integrations/crunchyroll/unwatched/keep` `{target_id}` |
| Namespaces | `integrations`, `common` |

- Every show name (approved, nobody watching) opens the show on Crunchyroll through the shared `ItemLink` (internal #228).
- Approved shows: one chip per person with a labelled "×" that removes the show for that person only; "Remove from everyone" is confirmed with the show and person count. Series ids are URL-encoded.
- Approve form: a known show picked from `known_series` wins over URL + name; person checkboxes; field errors land on `existing_series_id`, `url`, `name` or `user_ids` (the "no users picked" error shows under the checkboxes). With no users yet, a hint links to `/users` instead of the form.
- People card: a switch per person, what applies to them, and the shared Devices column (`devicesColumn.tsx` over `DevicesReady.tsx`, internal #227): "N of M devices ready" from `devices_decrypted` and `devices_blocked`, a "won't work" chip naming the devices without SSL-Bump, "Not affected" when the person is switched off, "No devices yet" when they have none. It sorts by how many won't work. The YouTube People card uses the same column.
- Required domains list each pattern/mode/note with a Manage link to `/domains/<id>`. Writes also invalidate the Users queries (show counts). Feature context: [../features/crunchyroll.md](../features/crunchyroll.md).

### YouTube

| Item | Value |
|---|---|
| Route | `/integrations/youtube` (nav badge "!" while a kid's request waits) |
| Files | `pages/integrations/youtube/YouTubePage.tsx`; cards `SetupCard.tsx`, `KeyForm.tsx`, `RequestsCard.tsx`, `UnwatchedCard.tsx`, `PeopleCard.tsx`, `ApproveCard.tsx` (Approve-or-block), `ApprovedTables.tsx`, `BlockedCard.tsx`, `UsageCard.tsx`, `KeyAndSettingsCard.tsx`; `ContentSelect.tsx` (videos / both / Shorts only, shared by the approve card, requests and the approved tables) |
| Reads | `useYouTubeQuery` → `GET /integrations/youtube`; `useYouTubeUsageQuery` → `GET /integrations/youtube/usage` |
| Writes | see the table below; all invalidate `youtubeKeys.view` (whose prefix also covers `usage`) |
| Namespaces | `integrations` |

Every channel and video title (approved tables, requests and their channel, blocked, nobody watching) opens it on YouTube through the shared `ItemLink` (internal #228).

| Function | Request | Used by |
|---|---|---|
| `setEnabled` | `PUT /integrations/youtube/enabled` `{enabled}` | `SetupCard` (turn on), `YouTubePage` (turn off, confirmed) |
| `setKey` / `clearKey` | `PUT` / `DELETE /integrations/youtube/api-key` (`{api_key}`, long timeout) | `KeyForm` |
| `saveSettings` | `PUT /integrations/youtube/settings` (`quota_daily_limit`, `search_quota_daily`, `sync_interval_hours`, `search_retention_days`, `channel_video_limit`) | `KeyAndSettingsCard` |
| `syncNow` | `POST /integrations/youtube/sync` `{}` | `KeyAndSettingsCard` |
| `savePerson` | `PUT /integrations/youtube/people/<userId>` `{enabled, include_shorts, search_enabled, search_daily_limit}` | `PeopleCard` |
| `addSearchBonus` | `POST /integrations/youtube/people/<userId>/search-bonus` `{extra}` | `PeopleCard` ("More today") |
| `decide` | `POST /integrations/youtube/requests/<id>/decision` `{action, note, content?}` (long; `content` for `approve_channel`) | `RequestsCard` |
| `block` / `unblock` | `POST /integrations/youtube/blocked` `{kind, target}` (long) / `DELETE /integrations/youtube/blocked/<kind>/<target_id>` | `block`: `ApproveCard`, `RequestsCard`, `ApprovedTables`; `unblock`: `BlockedCard` |
| `keepUnwatched` | `POST /integrations/youtube/unwatched/keep` `{kind, target_id}` | `UnwatchedCard` |
| `removeApprovals` | `POST /integrations/youtube/approvals/remove` `{channel_ids?, video_ids?, all?}` | `ApprovedTables`, `UnwatchedCard` |
| `addChannel` / `addVideo` | `POST /integrations/youtube/channels` `{channel, access, content?}` / `videos` `{video, access}` (long) | `ApproveCard` |
| `setAccess` / `remove` | `PUT /integrations/youtube/<channels\|videos>/<id>/access` / `DELETE …/<channels\|videos>/<id>` | `ApprovedTables` |
| `setChannelContent` | `PUT /integrations/youtube/channels/<id>/content` `{content: 'videos'\|'both'\|'shorts'}` | `ApprovedTables` |
| `setChannelShorts` | `PUT /integrations/youtube/channels/<id>/shorts` | not used by any page |

- **Off (the default):** the page is only `SetupCard`: what turning it on changes, the API key form, and "Turn on YouTube integration" (disabled until a key is saved). Approvals kept from before are counted.
- **On:** a title card with "Turn off" (confirmed), then requests (pending only; per-row note; Approve video, Approve channel, Decline, Block the video or channel, Block the video's channel; titles link to youtube.com in a new tab), approvals nobody is watching (only when non-empty; Keep or Remove), people (per-person switch, confirmed when none of their devices is bump-eligible; Shorts; search with a per-day limit saved on blur; "More today" dialog for 1–100 extra searches; a ready/won't-work device summary naming the non-bump devices), approve or block (one card: paste a channel or video once, then Approve for the chosen people, with a channel's content chosen there, or Block household-wide after a confirmation; Approve needs a key, Block doesn't), approved channels and videos (virtual tables that draw only the rows near the screen, `DataTable` `virtual`; type-to-filter, content select per channel, "Loading older videos" or "Limit reached" under a channel's video count, Edit access dialog, Remove, Block, Remove selected, Remove all), the block list (its entries and Unblock), usage (quota and search bars, per-purpose counts, stacked daily history, last error) and key/settings (numbers with server-sent limits, Sync now, last sync, the Watch page URL, required domains).
- Feature context: [../features/youtube.md](../features/youtube.md); the kid side is [watch-app.md](watch-app.md).

### YouTube API key help

| Item | Value |
|---|---|
| Route | `/integrations/youtube/api-key` (linked from `KeyForm`; not in the nav) |
| Files | `pages/integrations/youtube/YouTubeKeyHelpPage.tsx` |
| Reads / writes | none |
| Namespaces | `integrations` (`youtube.key_help.*`) |

Static instructions in cards: what the key is used for, five steps (project, enable the API, create the key, restrict it, paste it), why a key is rejected, keeping it safe, and usage. The Google URLs live in the `GOOGLE` constant in code, not in the translation file, so a translation can't redirect a link; external links open in a new tab with `rel="noopener noreferrer"`. The same steps are in [../features/youtube-api-key.md](../features/youtube-api-key.md); keep both in step.

## Health and Events

All three Health pages read `useHealthQuery` → `GET /health` (polls every 15 s; one shared query). The sidebar's Health "!" comes from `/meta` (`health_problems`, `health_warnings`, `interception_down`), computed by the same server rules as the Overview.

### Health overview

| Item | Value |
|---|---|
| Route | `/health/overview` |
| Files | `pages/health/HealthPages.tsx` (`HealthOverviewPage`, `AreaTile`, `ProblemList`, `AffectedList`), `healthSummary.ts` (`areaStatus`, `detailsPath`) |
| Namespaces | `health` |

- A banner (red when any part is `bad`, amber for `warn`, green otherwise) names each problem part as a link; one tile per `summary` entry with a tone chip, the state sentence from `health.json` `overview.states.<area>.<state>` (built from data, so read through a `LooseT` cast), the affected items, and "See details" → `/health/<page>#<anchor>`.
- Areas (`AreaKey`): `filtering`, `dns_pinning`, `arp_stalls`, `report_log` (Interception page) and `nic`, `poller`, `device`, `ipv6`, `tuning` (Host page).

### Health → Interception and Host & network

| Item | Value |
|---|---|
| Routes | `/health/interception`, `/health/host` |
| Files | `HealthPages.tsx` (`HealthInterceptionPage`, `HealthHostPage`, `AreaSection`, `useScrollToHash`), `InterceptionCards.tsx` (`SubsystemCards`, `InterceptionNotRunningCard`), `DnsPinningCard.tsx`, `NicCard.tsx`, `HostCards.tsx` (`ArpStallsCard`, `PollerCard`, `DevicePerformanceCard`, `Ipv6Card`, `HostTuningCard`), `CardTitle.tsx`, `CommandLine.tsx`, `age.ts` (`formatAge`, `formatDuration`), `richText.tsx` (`RICH`) |
| Writes | `setDnsPinningMode` → `POST /health/dns-pinning` `{mode: 'off'\|'report'}`; `resetNicBaseline` → `POST /health/nic-baseline` `{}` |
| Namespaces | `health` |

- Every card sits in an `AreaSection` with an anchor (`interception`, `dns-pinning`, `arp-stalls`; `nic`, `poller`, `device`, `ipv6`, `tuning`); a part that is `bad` or `warn` gets an alert above its card. `useScrollToHash` scrolls to the anchor once the data has loaded.
- Interception: controller, nftables-manager and sni-router cards (mode chip or "stale", last healthy, fail-open / stale / never-healthy variants, applied generation, the host command that toggles it with a copy button, sni-router relay and login problems, live connection counts and a stats link), or a "not running" card when there is no interception row; DNS pinning (report-only on/off, findings with device links, earlier findings folded away while off); ARP stalls (tracking chip, link to `/settings/network`, incidents with duration and outcome).
- Host & network: NIC (RPS state, lifetime and since-baseline drop counters, loss rate, reset baseline), diagnostic poller (running/stale/not installed with install commands), device performance (warnings, critical ones bold; rows labelled through `looseT(t, 'device.rows.<what>')`), IPv6 watch (clear/notice/exposed/stale/not installed, announcer table), host tuning (checks table; re-apply commands on drift).
- Messages written by other processes go through `translateDiagnostic()` / `translateOffers()`; host commands are shown verbatim, never translated.

### Events

| Item | Value |
|---|---|
| Route | `/health/events` (`/events` redirects here) |
| Files | `pages/events/EventsPage.tsx` |
| Reads | `useEventsQuery` → `GET /events` (polls every 60 s; `items`, `limit`) |
| Namespaces | `events`, `health` (message translation), `common` (search tips) |

The newest system events (when with seconds, source, severity chip, message translated by `translateDiagnostic`), a client-side filter across all four columns using the table search syntax, an empty-state hint linking to Health, and a note when the list is cut at `limit`.

## Settings

Every Settings sub-page renders through `SettingsFrame` in `pages/settings/SettingsPages.tsx`: a one-line intro (`settings.json` `pages.<page>`), then `useSettingsQuery` → `GET /settings` and the page's cards, re-mounted (keyed on the JSON of their section) after each save so they show what the server stored. Long explanations sit behind `MoreDetails`. All writes invalidate `settingsKeys.all`. Namespaces: `settings`, `common`.

| Sub-page | Cards (file) | Requests |
|---|---|---|
| General `/settings/general` | `InterfaceCard` (`InterfaceCard.tsx`), `TimeZoneCard` (`HouseholdCards.tsx`) | `saveHousehold` → `PUT /settings/household` `{household_time_zone, optigate_hostname_prefix}`; `useTimeZones` |
| Security `/settings/security` | `AdminLoginCard`, `CaCertCard` (`SecurityCards.tsx`) | `saveAdmin` → `PUT /settings/admin` `{admin_username, admin_password}` (long timeout); `regenerateCa` → `POST /settings/ca-cert/regenerate` `{ca_org, ca_common_name}`; `uploadCa` → `POST /settings/ca-cert/upload` (multipart `ca_cert_file`, `ca_key_file`); download link `/ca-cert` |
| Filtering `/settings/filtering` | `FilteringOptionsCard`, `FilterListsCard`, `CatalogCard` (`FilteringCards.tsx`) | `saveFiltering` → `PUT /settings/filtering` `{adguard_url, safesearch_enabled, block_page_mode}`; `refreshAdguard` → `POST /settings/adguard/refresh`; `refreshCatalog` → `POST /settings/category-catalog/refresh` (long); `saveCatalog` → `PUT /settings/category-catalog` `{show_region_specific_categories}` |
| Network `/settings/network` | `NetworkCard`, `SweepCard` (`NetworkCard.tsx`) | `saveNetwork` → `PUT /settings/network` `{local_network, network_sweep_enabled, network_sweep_interval_minutes, arp_stall_detector_enabled, snat_enabled}`; `runSweep` → `POST /settings/network-sweep/run` |
| Troubleshooting address `/settings/troubleshooting` | `TroubleshootingAddressCard` (`HouseholdCards.tsx`) | `useRewriteStatusQuery` → `GET /settings/optigate-rewrite-status`; `saveHousehold` |
| Devices `/settings/devices` | `ImportDevicesCard`, `StaleDevicesCard` (`DataCards.tsx`) | `importDevices` → `POST /devices/import` (multipart `csv_file`, long); `saveStaleDays` → `PUT /settings/device-stale-days` `{device_stale_days}`; `cleanupStale` → `POST /devices/cleanup-stale` |
| Backup & restore `/settings/backup` | `BackupRestoreCards` (`DataCards.tsx`) | `downloadBackup` → `POST /settings/backup` (`kind`, `admin_password`, `passphrase`; answers a ZIP, long); restore in two steps: `previewRestore` → `POST /settings/backup/restore/preview` (multipart `backup_file`, `passphrase`), a popup listing the integration switches it will flip (`useRestorePoints()`), then on Agree `restore` → `POST /settings/backup/restore` (the same fields plus `preview_token`, long) |

- **General.** Appearance (System / Light / Dark through MUI's `useColorScheme`, per browser, not saved on the server). The time zone is saved together with the unchanged troubleshooting prefix (one atomic `PUT`). When the zone was never saved (`household_time_zone_unset`), the browser's zone is saved once in the background if the server's list has it, and a status line says so.
- **Security.** Admin username (no colon or control characters, the server's internal #118 rule, checked client-side too) and password (blank keeps the current one); a successful save updates the username in the auth store. CA certificate: current subject, expiry and fingerprint, download, regenerate (organization and common name, confirmed) and upload a cert + key pair (`FileField`s, confirmed) inside remembered accordions.
- **Filtering.** AdGuard address, SafeSearch and the blocked-site experience (`terminate` / `redirect`) share one Save. "Check for filter updates now" asks AdGuard to refresh its filter lists (disabled while AdGuard isn't configured); a link opens AdGuard's own UI; the AdGuard login hint sits in an accordion. Category catalog: refresh, and the region-specific toggle.
- **Network.** Local network ranges, discovery sweep on/off and interval, ARP-stall detector, SNAT; field errors land on `local_network` and `network_sweep_interval_minutes`. The sweep card's Run now is disabled without a local network; it also shows whether the interception controller is up.
- **Troubleshooting address.** The editable prefix before the fixed `.home` suffix, and the live status of the AdGuard rewrite for that name (its own request so the page doesn't wait on AdGuard).
- **Devices.** CSV import; the stale-device age in days (blank turns it off and sends `null`), the matching devices and a confirmed cleanup.
- **Backup & restore.** `BackupDownloadCard` offers a full backup (a passphrase of 12 or more characters, typed twice, encrypts its secrets) or a configuration-only one, and asks for the admin password again either way (internal #176); the ZIP arrives as a Blob from a `POST` and is saved through a temporary link, then both secret fields are cleared. Field errors from the server (`passphrase`, `admin_password`) show under the fields. The restore form has an optional passphrase field; a missing or wrong passphrase is reported there and nothing is restored. A confirmed restore of a ZIP follows. A restore invalidates settings, devices, users, domains, categories and schedules; if it changed the admin login the session is gone and the next request lands on the login page with the notice still showing.

## Sign-in and framework pages

| Page | File | Behavior | Tests |
|---|---|---|---|
| `LoginPage` | `spa/src/auth/LoginPage.tsx` | Username + password (both required before any request), translated server error (`auth.invalid_credentials`), then `navigate(safeNext(?next))`; title "Sign in to OptiGate" | `auth/LoginPage.test.tsx`, `e2e/shell.spec.ts` › "signing in and out" |
| `NotFoundPage` | `spa/src/pages/NotFoundPage.tsx` | Inside the shell (nav stays); link to `/report`; document title is just the app name | `e2e/shell.spec.ts` › "the shell passes accessibility checks in light and dark mode" |
| `RouteErrorPage` | `spa/src/pages/RouteErrorPage.tsx` | `errorElement` of the signed-in layout: a page that throws or a chunk that fails to load (typically a tab open across a deploy); logs the error to the console and offers Reload | — |

## Gotchas

- **The Health state sentences are keyed by data the server sends.** `health.json` `overview.states.<area>.<state>` must have every state `health_summary()` in `dashboard/services/health.py` can return; the unit test keeps its own copy of that list, so a new server state needs both the wording and the test list. Guard: `spa/src/pages/health/HealthOverview.test.tsx` › "every state the server can send has wording".
- **Report reasons are translated client-side.** A reason added to `ACCESS_LOG_REASON_LABELS` in `dashboard/services/report.py` needs a label in `report.json` `reasons` (and `unapprovable` when it can't be approved), or the raw code shows. Guard: `tests/test_i18n_server_codes.py::test_every_report_reason_has_an_english_label`.
- **An "unapprovable" refusal is re-keyed into another namespace.** `useApprove` turns `report.approve.unapprovable` into the code `report:unapprovable.<reason>`, which `useServerText` resolves through i18next's `ns:key` syntax. Guard: `spa/src/pages/report/ReportPage.test.tsx` › "an unapprovable refusal shows the specific reason".
- **A category over `max_scoped` can only block Everyone, and the client strips scoped ids before saving.** The server enforces the same rule; keep both. Guard: `spa/src/pages/categories/CategoryDetailPage.test.tsx` › "over the size limit: only "Block for Everyone", and nothing scoped is sent".
- **A Full-lockout schedule sends `category_ids: null`, not `[]`.** An empty list would erase the saved categories. Guard: `spa/src/pages/schedules/SchedulesPages.test.tsx` › "ticking Full lockout hides the categories and sends null; unticking brings them back (D16-1)".
- **Domains still accepts the classic `?user_id=` / `?group_id=` / `?device_id=` links.** Old links and the classic "N assigned" counts use them; the page writes only `?target=`. Guard: `spa/src/pages/domains/DomainsPage.test.tsx` › "a classic ?user_id= link loads the same filtered list".
- **The time zone and the troubleshooting prefix are one atomic `PUT /settings/household`.** Each card resends the other field unchanged: `update_household()` refuses a missing zone (`settings.household.bad_zone`) and resets a missing prefix to the default. Guard: `spa/src/pages/settings/SettingsPages.test.tsx` › "each form sends exactly its own section".
- **The time-zone auto-detect runs only while `household_time_zone_unset` is true and only for a zone the server lists.** Otherwise a browser in another zone would overwrite the household zone. Guard: `SettingsPages.test.tsx` › "does not auto-detect once a zone is saved, or for a zone the server lacks".
- **Paged site cards on detail pages keep their page in component state, not the URL.** A detail page has one URL for several cards, so a reload starts each card at page 1. Guard: `spa/src/pages/users/UserDetailPage.test.tsx` › "assigned sites paginate with their own state".
- **The category "region-specific" hint links to `/settings`, which redirects to General.** The toggle lives on `/settings/filtering`; point new links at the sub-page, not the group.
- **Invalidating `youtubeKeys.view` also refetches usage.** The usage key extends the view key and TanStack Query matches by prefix, so a write that lists only `view` refreshes both; listing `usage` as well (as the setup, key and settings cards do) is redundant but harmless.
- **`YouTubeKeyHelpPage` and `docs/features/youtube-api-key.md` describe the same steps.** The page's comment asks to keep them in step; the external URLs live in the `GOOGLE` constant so a translator can't change them. Guard: `YouTubeKeyHelpPage.test.tsx` › "opens Google in a new tab without handing over the opener".
