# Admin pages

Every route of the admin SPA (`/app/…`): the page module and its child components, the API calls it makes, its key behaviors, its i18n namespace and its tests. Read this to find the file behind a screen, or to see what else a change to one page touches.

**Source:** `spa/src/router.tsx`, `spa/src/navigation.ts`, `spa/src/pages/`, `spa/src/auth/LoginPage.tsx`, `spa/src/api/endpoints/`, `spa/e2e/*.spec.ts`
**Related:** [overview.md](overview.md), [components.md](components.md), [../dashboard/api.md](../dashboard/api.md), [../features/youtube.md](../features/youtube.md), [../features/crunchyroll.md](../features/crunchyroll.md), [../features/devices-and-identity.md](../features/devices-and-identity.md)

## At a glance

- 22 page routes, the login page, a catch-all Not found page and 20 redirects from old addresses, all declared in `spa/src/router.tsx` (System's in `spa/src/pages/system/oldAddresses.tsx`) under `basename: '/app'`. Paths below are router-relative (`/users/3` is `/app/users/3` in the browser).
- Every page is a named export loaded lazily through `page()`; one chunk per module. `AllowlistPages.tsx` holds several pages.
- Pages read through `use…Query` hooks from `spa/src/api/endpoints/` and write through `useActionMutation` with an area invalidation list; HTTP paths below are relative to `/api/v1`. Endpoint semantics: [../dashboard/api.md](../dashboard/api.md).
- Server-paged lists keep their state in the URL (`?q`, `?page`, `?per_page`, plus `?target` on Sites and `?domain` on the category lookup, all kept beside `?tab`); client-filtered lists keep it in component state.
- Detail pages start with `BackLink` (honours `?from=<kind>:<id>`) and show `NotFoundNotice` or an equivalent alert on a 404 instead of the classic flash-redirect.
- Each area has one or two Vitest files next to its pages and at least one Playwright spec in `spa/e2e/` that runs on desktop and phone with an axe check.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add a page or route | the recipe in [components.md](components.md#adding-a-new-page) | the route map below |
| Rename a page's title | `nav.json` (`<key>`) | e2e title assertions (`spa/e2e/events.spec.ts`) |
| Move a page between nav groups | `NAV_ITEMS` in `spa/src/navigation.ts`, path in `spa/src/router.tsx` | a redirect route for the old path |
| Change which Activity rows offer Why? | `whyStart()` in `spa/src/pages/report/whyStart.ts` | [Check a name](../features/check-a-name.md) |
| Change what an Activity row can approve | `AllowButton` in `spa/src/pages/report/SiteAnswer.tsx`, `useApprove()` | `report.json` `reasons` / `unapprovable`; `tests/test_i18n_server_codes.py::test_every_report_reason_has_an_english_label` |
| Add a column to a list | the page's `columns: Column<T>[]` | the endpoint type in `spa/src/api/endpoints/<area>.ts`; the page test |
| Add a setting to System | its key in `SETTINGS` (`spa/src/pages/system/sections.ts`), its row in `spa/src/pages/settings/useSettingRows.tsx`, what it opens in `spa/src/pages/settings/<Topic>Setting.tsx` | `nav.json` `setting_<key>` (Home's search finds it by that name), `settings.json`, `settingsApi` in `spa/src/api/endpoints/settings.ts`, `SettingsTab.test.tsx` |
| Add a Health area | `spa/src/pages/health/PartCards.tsx` | `AreaKey` in `spa/src/api/endpoints/health.ts`, `health.json` `overview.areas` / `overview.states`, the hand-kept list in `HealthTab.test.tsx` |
| Change the YouTube key instructions | `spa/src/pages/integrations/youtube/YouTubeKeyHelpPage.tsx` | [../features/youtube-api-key.md](../features/youtube-api-key.md) (same steps, keep in step), `integrations.json` `youtube.key_help` |
| Change a page's back-link target kinds | `ORIGIN_PATH` in `spa/src/components/BackLink.tsx` | `dashboard/services/backlinks.py` and `GET /api/v1/lookups/origin` ([../dashboard/services.md](../dashboard/services.md)) |

## Route map

Nav groups follow `NAV_ITEMS` in `spa/src/navigation.ts`. An integration folder adds its own pages under `/integrations/<key>` ([integration folders](../architecture/integration-folders.md)); they are documented in the folder. Unit tests are in the page's folder under `spa/src/pages/` unless noted; e2e specs are in `spa/e2e/`.

| Path | Page export (module) | Title key | Nav group | Unit test | e2e spec |
|---|---|---|---|---|---|
| `/login` | `LoginPage` (`auth/LoginPage.tsx`) | — | — | `auth/LoginPage.test.tsx` | `shell.spec.ts`, `global.setup.ts` |
| `/` (index) | redirect → `/home` | — | — | — | — |
| `/home` | `HomePage` (`home/HomePage.tsx`) | `home` | top level | `HomePage.test.tsx` | `home.spec.ts` |
| `/report` | `ActivityPage` (`report/ActivityPage.tsx`) | `report` | Activity | `ActivityPage.test.tsx` | `report.spec.ts` |
| `/alerts` | `AlertsPage` (`alerts/AlertsPage.tsx`) | `alerts` | Activity | `AlertsPage.test.tsx` | `alerts.spec.ts`, `safety-photo.spec.ts`, `safety-words.spec.ts` |
| `/users` | `UsersPage` (`users/UsersPage.tsx`) | `users` | top level | `UsersPage.test.tsx` | `users.spec.ts` |
| `/users/:userId` | `UserDetailPage` (`users/UserDetailPage.tsx`) | `users` | (Users) | `UserDetailPage.test.tsx`, `ChildCard.test.tsx`, `TodayTab.test.tsx`, `DevicesTab.test.tsx`, `KidsAlertsRow.test.tsx`, `SchedulesTab.test.tsx`, `AppsTab.test.tsx`, `SitesTab.test.tsx` | `child.spec.ts`, `users.spec.ts` |
| `/rules` | `RulesPage` (`rules/RulesPage.tsx`): tabs `?tab=schedules`, `categories`, `sites`, `filters` | `rules` | top level | `RulesPage.test.tsx`, each tab's own | `schedules.spec.ts`, `categories.spec.ts`, `domains.spec.ts`, `settings.spec.ts` |
| `/schedules`, `/categories`, `/domains`, `/settings/filtering` | `RulesRedirect` (`rules/RulesRedirect.tsx`) → its tab of `/rules`, with the address's query and #hash | — | — | `RulesPage.test.tsx` | `domains.spec.ts`, `settings.spec.ts` |
| `/domains/advanced` | `AdvancedPage` (`domains/AdvancedPage.tsx`) | `rules` | (Rules) | `AdvancedPage.test.tsx` | |
| `/domains/:domainId` | `DomainDetailPage` (`domains/DomainDetailPage.tsx`) | `rules` | (Rules) | `DomainDetailPages.test.tsx` | `domains.spec.ts` |
| `/allowlist/:allowlistId` | `AllowlistEntryPage` (`domains/AllowlistPages.tsx`) | `rules` | (Rules) | `DomainDetailPages.test.tsx` | `domains.spec.ts` |
| `/allowlist-groups/:groupId` | `AllowlistGroupPage` (`domains/AllowlistPages.tsx`) | `rules` | (Rules) | `DomainDetailPages.test.tsx` | `domains.spec.ts` |
| `/categories/:categoryId` | `CategoryDetailPage` (`categories/CategoryDetailPage.tsx`) | `rules` | (Rules) | `CategoryDetailPage.test.tsx` | `categories.spec.ts` |
| `/schedules/holidays/:holidayId` | `HolidayDetailPage` (`schedules/HolidayDetailPage.tsx`; the Schedules tab's `HolidaysCard.tsx`) | `rules` | (Rules) | `HolidayPages.test.tsx` | `holidays.spec.ts` |
| `/schedules/:scheduleId` | `ScheduleDetailPage` (`schedules/ScheduleDetailPage.tsx`) | `rules` | (Rules) | `SchedulesPages.test.tsx` | `schedules.spec.ts` |
| `/devices` | `DevicesPage` (`devices/DevicesPage.tsx`) | `devices` | Devices | `DevicesPage.test.tsx`, `away/*.test.tsx` | `devices.spec.ts`, `admin-phones.spec.ts` |
| `/devices/:deviceId` | `DeviceDetailPage` (`devices/DeviceDetailPage.tsx`) | `devices` | (Devices) | `DevicesPages.test.tsx` | `devices.spec.ts` |
| `/groups/:groupId` | `GroupDetailPage` (`devices/GroupDetailPage.tsx`) | `devices` | (Devices) | `DevicesPages.test.tsx` | `devices.spec.ts` |
| `/integrations` | `IntegrationsPage` (`integrations/IntegrationsPage.tsx`) | `integrations` | Integrations: "All integrations" | `IntegrationsPage.test.tsx` | `youtube.spec.ts` |
| `/integrations/crunchyroll` | `CrunchyrollPage` (`integrations/crunchyroll/CrunchyrollPage.tsx`) | `crunchyroll` | Integrations | `CrunchyrollPage.test.tsx` | `integrations.spec.ts` |
| `/integrations/youtube` | `YouTubePage` (`integrations/youtube/YouTubePage.tsx`) | `youtube` | Integrations | `YouTubePage.test.tsx` | `youtube.spec.ts` |
| `/integrations/youtube/api-key` | `YouTubeKeyHelpPage` (`integrations/youtube/YouTubeKeyHelpPage.tsx`) | `youtube` | (YouTube, not in the nav) | `YouTubeKeyHelpPage.test.tsx` | `youtube.spec.ts` |
| `/integrations/away-from-home` | `AwayFromHomePage` (`integrations/away/AwayFromHomePage.tsx`) | `away_from_home` | Integrations, first after "All integrations" | `away/AwayFromHomePage.test.tsx` | `admin-phones.spec.ts` |
| `/integrations/away-from-home/phone-setup` | `PhoneSetupGuidePage` (`devices/away/PhoneSetupGuidePage.tsx`) | `away_from_home` | (Away from home, not in the nav) | `away/PhoneSetupGuidePage.test.tsx` | — |
| `/system` | `SystemPage` (`system/SystemPage.tsx`), its tabs `?tab=health`, `settings`, `events` | `system` | System | `SystemPage.test.tsx`, `HealthTab.test.tsx`, `PartCards.test.tsx`, `SettingsTab.test.tsx`, `EventsTab.test.tsx` | `health.spec.ts`, `settings.spec.ts`, `events.spec.ts` |
| `/health`, `/health/<page>`, `/health/events`, `/events`, `/settings`, `/settings/<page>` | `SystemRedirect` (`system/oldAddresses.tsx`) → its tab of `/system`, with the address's #hash; a Settings page's address opens at the heading its settings moved to | — | — | `SystemPage.test.tsx` | `health.spec.ts`, `events.spec.ts`, `settings.spec.ts`, `shell.spec.ts` |
| `*` | `NotFoundPage` (`pages/NotFoundPage.tsx`) | — (app name only) | — | — | `shell.spec.ts` |

The shell (`AppShell`, `TopBar`, `SideNav`, `BottomBar`) polls `GET /meta` every 30 s for the nav badges and household zone; `RequireAuth` reads `GET /auth/session` once per load ([overview.md](overview.md#authentication-flow)).

## Shared page conventions

- **Load states.** A page wraps each query in `QueryState` (spinner, then an error alert with Retry, then the content). Cards use `SectionCard` (an `h2` card) and `Hint` text.
- **Invalidation lists.** Each area defines what a write refreshes: `DOMAIN_INVALIDATE` (domains, allowlist, users, devices, "Can they open it?"), `CATEGORY_INVALIDATE` (categories, blocked services, users, devices, schedules, "Can they open it?"), `SCHEDULE_INVALIDATE` (schedules, users), `DEVICE_INVALIDATE` (devices, users, schedules, entity lookups), `SETTINGS_INVALIDATE` (settings), `REPORT_INVALIDATE` (report, `DOMAIN_INVALIDATE`'s, Crunchyroll), `CRUNCHYROLL_INVALIDATE` (Crunchyroll, users: any show approval, from the Crunchyroll page or a person's page). `useActionMutation` always adds the `meta` query.
- **Bulk actions.** A selectable `DataTable` feeds a `BulkToolbar` whose buttons stay disabled until a row is checked; "Manage access" opens an `AccessSelector` panel that closes by itself when nothing is checked. List cards are keyed on filter/search/page, so a change clears the selection.
- **Confirmations.** Destructive actions call `useConfirm()` first; the confirm body names what is affected.
- **Rich text.** Each area has a `RICH` map (`<code>`, `<strong>`, sometimes `<em>`) for `<Trans components>`; links inside translations are `AppLink` elements.
- **CSV downloads.** `DownloadButton` links to `/api/v1/<area>/export.csv` (users, domains, categories, schedules, devices); the page fetches the file with the session cookie and saves it (`api/download.ts`), the same way as the phone setup kit.
- **Back links.** Links from one detail page to another carry `?from=<kind>:<id>` (`user`, `group`, `device`, `schedule`, `category`, `domain`, `allowlist_group`, `allowlist`); `BackLink` resolves it through `GET /lookups/origin`.

## Home

internal #771. What a parent opens the app for: each child right now, and everything that waits for an answer.

| Item | Value |
|---|---|
| Route | `/home` (badge = `/meta`'s `needs_parent`) |
| Files | in `pages/home/`: `HomePage.tsx`, `HomeSearch.tsx`, `ChildCards.tsx` (`RightNow.tsx`, `PhoneTime.tsx`, `PauseButton.tsx` over `PauseResumeButton.tsx`, `MoreTimeButton.tsx`), `AlertsCard.tsx`, `RequestsCard.tsx` (`RequestRows.tsx`), `AppsCard.tsx`, `SystemCard.tsx`, and the banners only Home shows (`SafetyAlertsBanner`, `CheckinsStoppedBanner`, `AwayNotSeenBanner`, `UpdateAvailableBanner`) |
| Reads | `useHomeQuery` → `GET /home` (polls every 30 s; under `metaKeys.all`, so every action refreshes it); `useMetaQuery`; `useSearchQuery` → `GET /search?q=` |
| Writes | the endpoints of the thing answered: `usersApi.pause` / `resume`, `awayApi.addTime` / `decideApps` / `answerTimeRequest`, `reportApi.approve` (through `useApprove`) / `dismiss`, `youtubeApi.decide`, `devicesApi.dismissPending` / `pauseAll` / `resumeAll` |
| Namespaces | `home`, `integrations`, `report`, `devices` |

- **Order.** Desktop: the children, then two columns of what waits. A phone: what waits first, then the children. The DOM order follows (`useMediaQuery`), so the keyboard and screen readers get the same one. A card with nothing in it isn't there.
- **When `GET /home` can't be loaded** at all, the alerts and what `/meta` says about the system (`SystemCard` without `home`) show without it, since no banner of the shell says them here. Once it is loaded, a failed refresh leaves the page as it was.
- **Alerts** are counted per phone and never quoted: opening one is recorded, on the Alerts page, which the card links to at the child's own.
- **What is on** (`RightNow`): the child's own schedules in one line, then a line for each device that has one alone ("On Ava's tablet: Bedtime"). `BedtimeOff` adds each phone where a parent turned bedtime off on the phone itself; the child's own page says it in a notice (`PhonesScreenTimeOff`).
- **Phone time** (`PhoneTime`) is what they used of today's limit. While one of their phones has no usage access (`not_counting`), the Apps tab's warning (`UsageOff`) stands there instead: that phone counts nothing and acts as if any limit is used up.
- **More time** shows only for a child with a managed phone and a daily limit today; extra time changes nothing otherwise.
- **Requests** get the plain answer here. A site request has Allow for the child or the device, **Allow for everyone** (the only yes when neither is known; one page of a site is reviewed instead) and No, with the server's question when a whole site would be allowed. A finer answer to a video is on its page, under **More…**. An integration folder's requests are answered here only if they are in the activity log (`report_approve.py`); the others are a count with a link.
- **Apps** are ticked across children, and sent as one decision per phone.
- **Search** matches the menu's pages in the browser (`NAV_PAGES`) and the household's things on the server.

## Alerts

internal #771. The safety alerts of every child, those that wait for a parent first ([Safety scanning](../features/safety-scanning.md)).

| Item | Value |
|---|---|
| Route | `/alerts` (menu: Activity > Alerts); `?child=<user id>` and `?show=handled` are its filters (`alertsPath.ts`) |
| Files | in `pages/alerts/`: `AlertsPage.tsx`, `AlertGroup.ts` (which alerts are one), `AlertGroupList.tsx`, `AlertTitle.tsx`, `AlertTimes.tsx`, `useAlertTimes.ts`, `useAlertCache.ts`, `AlertMarks.tsx`, `marks.ts`, `OpenedAlert.tsx`, `AlertNextSteps.tsx`, `AlertConversation.tsx`, `AlertSearches.tsx`, `AlertWords.tsx`, `AlertPhoto.tsx`, `AlertVideo.tsx`, `AlertTranscript.tsx`, `usePhotoDeletion.ts`, `useAlertDeletion.ts` |
| Reads | `useSafetyFindingsQuery` → `GET /safety-alerts` (polls every 30 s; the device page takes its phone's out of the same answer); `useEntityLookups` |
| Writes | `awayApi.openSafetyFinding` (opening is recorded), `markSafetyFindings` → `PUT /safety-alerts/marks`, `deleteSafetyFinding`, `clearSafetyFindings`, and the photo, video and transcript calls |
| Namespaces | `away` (`safety.alerts`) |

- **A row never says what was found**, only what kind of alert it is, whose, who with and when.
- **Waiting** is a new alert, or one whose picture is still on the box (`waitingAlert.ts`). The rest is Handled.
- **Related alerts are one row** (`AlertGroup`): the same child, type and contact, found within 3 days of the newest. Self-harm is never grouped, and comes first.
- **Times** are said as a parent would: today, yesterday, a weekday, then the date (`formatRecent`, `useAlertTimes`). What an opened alert shows has the full date and time.
- **Nothing waits for the reload after an action**: the answer goes into the cached list at once (`useAlertCache`).
- **Opening a row opens its newest alert**, where the row is. Each other alert of a group has a button of its own, so Events names exactly those a parent opened.
- **A mark covers the whole group**, all of it or none. While some were never opened it asks first, and offers to open the next one. If pictures are still on the box it then asks, once, whether to delete them.
- **What you could do** (`AlertNextSteps`) follows the type. The wording was reviewed with the [legal reference](../features/safety-scanning-us-law.md): don't change it without asking the maintainer.

## Activity

| Item | Value |
|---|---|
| Route | `/report` (menu: Activity > Activity), `?tab=visited` and `?tab=lookups` for its other two parts |
| Files (`pages/report/`) | `ActivityPage.tsx`, `ActivityFilters.tsx`, `ActivitySummary.tsx`, `ActivityChart.tsx`, `WhatHappened.tsx`, `MostVisited.tsx`, `BehindTheScenes.tsx`, `TrafficCharts.tsx`, `HouseholdNames.tsx`, `SiteAnswer.tsx` (`AllowButton`), `activityAddress.ts` (the filters in the address), `who.ts`, `whyStart.ts`, `ownScope.ts`, `useApprove.ts` (`useApprove`, `REPORT_INVALIDATE`), `WidenDialog.tsx` |
| Reads | `useReportQuery` → `GET /report` with only the set params among `target`, `user`, `status`, `range`, `from`, `to`, `days`, `show_routine`, `show_native_blocks` (polls every 30 s, never while the last answer is still on its way, and keeps the previous data while refetching); `useReportTimesQuery` → `GET /report/times` (**Each time**); `useReportDnsActivityQuery` → `GET /report/dns-activity`, only while Behind the scenes is open (every 30 s while the period ends now); `useEntityLookups` → `GET /lookups/entities`; `useDnsExplanation` → `GET /dns/explain` (the Why? dialog) |
| Writes | `reportApi.approve` → `POST /report/approve` `{log_id, scope, widen_to?}`; `reportApi.clearDnsCache` → `POST /report/dns-cache/clear` `{}` |
| Namespaces | `report`, `common` (`time_range`) |

- **Filters in the address.** Who (`target` = `user:<id>` / `group:<id>` / `device:<id>`), When (`TimeRangePicker`: today, the server's other presets, or dates of one's own in the household zone), Show, and under **More filters** "Show ordinary allowed lookups" (`show_routine`) and "Show blocks from filter lists" (`show_native_blocks`). Each choice counts at once; dates count with **Show these dates**. The default period is left out of the address. The old `?user=` and `?days=` params are still read, and dropped with the next choice. The open tab and `#hash` stay.
- **The sentence** (`ActivitySummary`) says what the counts are: rows of the log, in which the same site counts once in 5 minutes. It names how many ordinary allowed lookups and filter-list blocks are left out (`hidden`), and drops the share of blocks while a switch shows rows the period has partly lost (`retention`). Under it: a refused custom range, from when rows are missing, and the chart of `bars`.
- **What happened**: one row per site and person (or device), grouped by the server over the whole period, the newest first: who and on which device, how often and when last, and why in one sentence (`blocked_by` names the category or filter list, else `reasons.<reason>`, plus `unapprovable.<reason>` for a block nothing here can lift). A show or video opens on its service (`ItemLink`). **Allow for** gives it to the row's person, or to its device when it has none; a page of a site is reviewed instead. **Why?** opens Check a name for a row the DNS server blocked by name. **Each time** lists the row's own log rows. The server sends the 200 newest rows and the count of all; the page adds 25 at a time.
- **Most visited**: the 20 sites with the most rows, how many were blocked and whose they were. A blocked site that opened for the same child at another time, or may have, says so and is not marked **Blocked**, even when the filters hide those times. A site that only one child tried and that never opened has **Allow for**.
- **Behind the scenes** (`#dns-activity`, which Health's DNS server card links to): every DNS lookup, counted by the hour. It follows who and when, not the other filters. Folds hold the filter lists' blocks, your own rules, the busiest devices and hours, and the whole house's names from the DNS server's statistics with **Clear saved answers**. When the DNS server can't be read or keeps no names for the period, the fold says why.
- **Approve outcomes** (`useApprove`): `approved` (toast), `review_path` (navigate to `/domains/<id>?prefill_path=<path>`), `confirm_widen` (opens `WidenDialog`, titled "Allow <host>?", offering all of the parent domain for that person, group or everyone; confirming re-posts with `widen_to`), `in_allowlist_group` (toast and navigate to `/allowlist-groups/<id>`). A `report.approve.unapprovable` error is toasted with the specific `report:unapprovable.<reason>` text.
- The requests themselves are answered on [Home](#home).
- `resolver_error` (the Crunchyroll title resolver failing) shows a red banner at the top.

## Users

### Children list

| Item | Value |
|---|---|
| Route | `/users` |
| Files | `pages/users/UsersPage.tsx`; `ChildRows.tsx`, `PauseEveryone.tsx`, `AddChildForm.tsx`, `MoreAboutChildren.tsx`. From Home: `RightNow`, `PauseButton` |
| Reads | `useChildrenQuery` → `GET /users`, again every minute; `useHomeQuery` → `GET /home` and `useSafetyFindingsQuery` → `GET /safety-alerts`, through `useWaitingFor` |
| Writes | `usersApi.create` → `POST /users` `{username, display_name, password}`; `pause` / `resume` → `POST /users/<id>/pause` / `resume`; `bulkPause` / `bulkResume` → `POST /users/bulk-pause` / `bulk-resume` `{ids}`; download `/users/export.csv` |
| Namespaces | `users`, `home`, `nav`, `common` |

- One row per child, by name: what is on for them now (`RightNow`), how many devices they have and how many are online, a Paused chip, and how many things wait for a parent, counted as on their own page (`useWaitingFor`). When no device is online the row says only how many there are: a quiet device may just be asleep. Pause asks first; Open is the child's page, where everything else about them is.
- **Pause everyone** asks first and becomes Resume everyone once every child is paused; it isn't there while the whole house is paused. It pauses the children, so a device they sign in on later is paused too, and leaves devices that belong to no child alone; the whole house is paused from Home or the Devices page.
- **Add a child** opens the form under the buttons: name, sign-in name (`^[A-Za-z0-9_.-]+$`) and password, all required. The server's field errors land on their fields. It is open by itself while there are no children. Writes invalidate `userKeys.all` and the entity lookups.
- **More**, folded (`RememberedAccordion`): OptiGate's certificate (`/ca-cert`) and the list of children for a spreadsheet.
- A child is deleted on their own page: from the menu beside the name, or at the bottom of the Account tab.

### User detail

| Item | Value |
|---|---|
| Route | `/users/:userId` |
| Files | `pages/users/UserDetailPage.tsx` (the tabs); `ChildCard.tsx` with `SeenLately.tsx`, `DialogButton.tsx`, `UseSchedule.tsx`; `PhonesScreenTimeOff.tsx`; `TodayTab.tsx` with `AppRequestRows.tsx` and `useWaitingFor.ts`; `SchedulesTab.tsx`; `AppsTab.tsx` with `PhoneAppsCard.tsx`, `PhoneAppRow.tsx`, `phoneApps.ts`, `WholePhoneCard.tsx`, `useDayLimitsText.ts`; `SitesTab.tsx` with `TargetSitesCard.tsx`, `ShowsCard.tsx`, `YouTubeLiveCard.tsx`, `SafeSearchForm.tsx`; `DevicesTab.tsx` with `AddDevice.tsx` and `useLastSeen.ts`; `AccountTab.tsx` with `ChangePassword.tsx`, `KidsAlertsRow.tsx`, `DeleteChildRow.tsx`. From Home: `RightNow`, `PhoneTime`, `PauseButton`, `MoreTimeButton`, `RequestRows`. From Alerts: `AlertGroupList`. From Rules: `RuleListCard`, `AddScheduleForm`, `ReachingSchedules`, `AddSiteForm`, `useSiteRow`. From a device's page: `DayFields`, `BedtimeAppsSection`, `ApprovalsSwitch`, `useConfirmTurnDown` |
| Reads | `useUserDetailQuery` → `GET /users/<id>`, again every minute; `useTargetSitesQuery` → `GET /users/<id>/domains?who&page&per_page`; `useDeviceQuery` → `GET /devices/<id>`, for the Apps tab's phone; `useHomeQuery` → `GET /home`; `useSafetyFindingsQuery` → `GET /safety-alerts`; `useKidsAlertsQuery` → `GET /settings/kids-alerts`; `useMessageLogQuery` → `GET /users/<id>/messages` |
| Writes | `usersApi.pause` / `resume` → `POST /users/<id>/pause` / `resume`; `approveShow` → `POST /users/<id>/shows` (long timeout); `removeShow` → `DELETE /users/<id>/shows/<seriesId>`; `removeSite` → `DELETE /users/<id>/domains/<siteId>`; `schedulesApi.create` → `POST /schedules` with `access`; `setPassword` → `PUT /users/<id>/password`; `overridesApi.create` → `POST /schedule-overrides`; `overridesApi.cancel` → `DELETE /schedule-overrides/<id>`; `awayApi.decideApps` → `POST /devices/<id>/managed/apps/decisions`; `changeLimits` → `PATCH /devices/<id>/managed/limits` (one app, or the days); `setBedtimeApps`, `setApprovals` → `PUT /devices/<id>/managed/bedtime-apps`, `apps/approvals`; `devicesApi.update` → `PATCH /devices/<id>` |
| Namespaces | `users`, `home`, `alerts`, `schedules`, `domains`, `away`, `common` |

- A 404 shows the back link and a warning with a link to the list (no flash-redirect).
- **Top card** (`ChildCard`): the name; what is on, until when and what follows (`now.then`), or since when they are paused; "Online" while one of their devices is, else "Last seen ..." for the one seen last, and nothing when none ever was. Online is the server's word (`ChildDevices.ONLINE_WITHIN`), and the page never says "offline": a quiet phone may only be asleep. Then the actions: Pause (asks first), More time (only while a limit applies today), Use another schedule and Send a message, each in a dialog. While they are on a different schedule for now, a note with Stop stands here instead of the button. Send a message is hidden until they have a phone with the OptiGate app.
- **Tabs** (`PageTabs`, so `?tab=today|schedules|apps|sites|devices|account`). A tab is drawn when it is first opened and then kept, hidden (`PageTabs`).
- **Today.** What waits for a parent about this child, counted on the tab: new alerts, related ones as one (the Alerts page's rows, which quote nothing), each app to approve on its own row, and the requests for time, sites and videos with Home's own rows. An integration folder's requests are counted for the household, so they stay on Home. Allow approves an app at once; Block asks the same question as the device page, because a turned-down app is uninstalled. Of a new phone's many apps the first few show, then Show all. Below, today's phone time and the apps used most.
- **Schedules**, "When Ava has internet". Each schedule that reaches them is a row (`pages/schedules/ReachingSchedules.tsx`, which says nothing only a child has): what it does in words, with the categories it blocks named (`useScheduleWords`, "(empty)" from the server's `note`), everyone it is for, on which of their devices when it is only for those, and "On now" with until when, and on which devices when it is on for those alone (`on_devices`). Change opens the schedule's own page with `?from=user:<id>`, since a change there is for everyone it names. "Add a schedule" is the Rules page's form, saved for this child. It waits for the household's time zone (`GET /meta`), which a new schedule starts with. Under the rows: the categories blocked at all times (`AlwaysBlocked`), and the hours no schedule covers. A holiday they are on today stands on top.
- **Apps**, for the child's phone with the OptiGate app; with several phones, a choice of which. Approvals and limits are the child's, so they hold on all their phones.
  - *Apps on their phone* (`PhoneAppsCard.tsx`): those waiting for a parent first, then the most used today, then by name; the first few, then Show all. Each has one choice: Allowed, a number of minutes a day, or Not allowed. `phoneApps.ts` works it out from the phone's app list and the limits. "Not allowed" asks the device page's question, and isn't offered while install approvals are off, which the card says. "Always allowed" is text, for an app Android won't pause. Minutes for an app that still waits are saved before it is approved, so a failure can't leave it open without them. The time is all the child's phones' together. A phone never counts its dialer, texting app and clock and doesn't tell which they are, so an app without time says "No time counted", not that it wasn't used.
  - *The whole phone* (`WholePhoneCard.tsx`): the minutes for each day, the bedtime apps, and the install approvals switch (at home only), with the device page's own forms. Saving the days leaves the apps' limits as they are.
- **Sites and shows**, three cards. A row of the last two says how it is now, and Change opens it.
  - *Sites they can open* (`TargetSitesCard.tsx`): the sites that open for them or for one of their devices and not for everyone, in the Rules page's words and with everyone each is for, paged in the card. A hint says what the list leaves out: a site without any rule opens too, and either kind can still be blocked another way. Remove, after a question, takes only them off the site. It is there only where that takes the site away from them: a site that also names one of their devices, or that only a device of theirs can open, says so and has Open instead, and so does an always-allowed one. "N sites everyone can open" lists those behind Show, each with Open. "Add a site" is the Rules page's form, for this child.
  - *Shows and channels*: Crunchyroll with how many shows, and, while YouTube is on for them, how many channels, how many searches a day and for how many channels live streams are on.
  - *Safe search*: on or off for them, like everyone or always (`SafeSearchForm.tsx`), with what the household has.
- **Devices.** Each with Online or when it was last seen, whether it has the OptiGate app, and that phone's battery while the reading is recent; the same chips and Pause or Resume as on the Devices page (`DevicePauseButton`, none where it would do nothing, such as under the child's own pause); Open carries `?from=user:<id>`. "Add a device" gives them a device OptiGate already knows, says whose it is now, and warns when it was ignored, since it is filtered from then on. A device it has never seen is added on the Devices page.
- **Account.** The sign-in name with Change password, alerts on their devices, and blocking apps that skip OptiGate's checks (`PinBlockingCard`). A row says how the setting is now; Change opens it. The last row, like the menu at the top (`MoreMenu`), deletes the child (`usersApi.remove` → `DELETE /users/<id>`), after a question that names them and says what is lost and what happens to a pause, and goes back to the list.
- **Alerts on their devices** (`KidsAlertsRow.tsx`): the person's row of `GET /settings/kids-alerts`. While the household is off it links to System > Settings instead of a switch. The switch sends `kidsAlertsApi.setPerson` → `PUT /users/<id>/kids-alerts` `{on}`; switching off a person whose devices have alerts asks first (their subscriptions are deleted). Under it, how many of their devices have alerts on.
- **YouTube live streams** (`YouTubeLiveCard.tsx`): shown while YouTube is on for the person (`youtube_live` not null). Each channel they have, with Off / On for them / On for everyone who has it / On through one of their devices; Turn on or Turn off for them by name (`youtubeApi.setPersonLive`), and "Change on the YouTube page" when it comes from everyone or a device.
- Shows: each name opens the show on Crunchyroll (`ItemLink`); picking a show already approved for someone else (`other_approved_shows`) wins over URL + name; Remove is confirmed; field errors land on `existing_series_id`, `url` or `name`.

## Rules

internal #771. Everything that blocks or allows, on one page: `/rules`, with `PageTabs`. Each tab is its area's own component, so its code, text and tests stay with the area's detail pages.

| Tab | Component | Folded under it (`#anchor`) |
|---|---|---|
| Schedules | `pages/schedules/SchedulesTab.tsx` | Holidays (`holidays`), Use a different schedule for now (`shift-mode`), Times no schedule covers (`schedule-gaps`) |
| Categories | `pages/categories/CategoriesTab.tsx` | Services (`services`), Find a site in the categories (`find-in-categories`, also opened by `?domain=`), Update the lists (`category-refresh`), Ready-made lists (`category-catalog`) |
| Sites | `pages/domains/SitesTab.tsx` | nothing |
| Filters | `pages/settings/FiltersTab.tsx` | all of it: Safe search (`safe-search`), Ads and trackers (`filter-lists`), Your own rules (`custom-rules`), When a site is blocked (`blocked-sites`), DNS resolver (`dns-resolver`), DNS protections (`dns-protections`), Check a name (`check-a-name`) |

- **Files** in `pages/rules/`: `RulesPage.tsx`; `sections.ts` (the tabs and anchors, `rulesPath(tab)`, `rulesSectionPath(section)`); `RuleListCard.tsx` (a tab's list, with the "Add a …" button, `components/AddToggle.tsx`, that opens its form, reads Cancel while it is open, and folds it away once something is added); `RuleFold.tsx` (a less-used part, on `RememberedAccordion`: its header says how it stands, and its #anchor opens it and scrolls to it); `RulesRedirect.tsx`; `testFolds.ts` (for the tests of what is inside a fold).
- **Can they open it?** (`checker/CanTheyOpenIt.tsx`, above the tabs): pick a child, type a site → `GET /site-check`. `CheckAnswers.tsx` shows one answer, or one per device where they differ, with what makes it uncertain first; `useAnswerWords.ts` has the words, `rulePath.ts` where "Open the rule" leads. `useAllowFor.ts` is "Allow for <child>": it adds the child to the rule as it is at that moment, so nobody else gains or loses the site, asks first when it makes the site always allowed or when the rule is for a wider site than the one checked, and checks again. Typing another site or picking another child takes the answer away. A save on Schedules, Categories or Sites asks again at once (`siteCheckKeys.all` in their refresh lists), and an answer on screen is renewed every 15 s, because a rule that is lifted reaches the DNS server up to 11 s after the save. A save on Filters takes the answer away instead (`siteCheckKeys.filtersSaved`): a changed filter list can take a minute or more to get there. Hidden until there is a person.
- **The rows** of Schedules, Categories and Sites are drawn the same way, by `RuleList.tsx`: the name with what the rule does under it in words, who it applies to by name (`useWho`), and Open. Delete is on a rule's own page (`DeleteRule.tsx`: asks, in a page's own `question` where deleting does more, then goes back to the tab). `RuleTable.tsx` is the table and its `RuleRow`; `FindBox.tsx` the find box of a list that is all on the page.
- **Change several** (`ChangeSeveral.tsx`, over `BulkToolbar`) adds the tick boxes, Delete, "Who it applies to" (`AccessSelector`) and the CSV download. A tab says what its rules can do in a `SeveralActions`.
- **A folded header** says how the part stands without a full stop.
- The page's `h1` is for screen readers only: the top bar already shows "Rules".
- **A new part** goes in `RULES_SECTIONS` under its tab, which is what makes its #anchor open the right one.
- **The old addresses** (`/schedules`, `/categories`, `/domains`, `/settings/filtering`) still work; the detail pages keep theirs (`/schedules/3`). Home's search finds each tab by its name (`NAV_PAGES`).
- An override in force now is a card above the schedules, never folded.

### Sites tab

| Item | Value |
|---|---|
| Route | `/rules?tab=sites` |
| Files | `pages/domains/SitesTab.tsx`, `useSiteRow.tsx` (a site's words), `AddSiteForm.tsx`, `AllowGroupField.tsx`, `ApprovePageCard.tsx`, `RegexCheckbox.tsx`, `useDomainFilter.ts`, `shared.tsx` (`MODES`, `DOMAIN_INVALIDATE`, `RICH`, `preselected`, `isPicked`) |
| Reads | `useDomainsQuery` → `GET /domains?target&q&page&per_page&only`; `useAllowlistGroupNamesQuery` → `GET /allowlist` (the add form's groups); `useEntityLookups` |
| Writes | `domainsApi.create` → `POST /domains` `{pattern, is_regex, mode, note, access}`; `bulkDelete` → `POST /domains/bulk-delete`; `bulkAccess` → `POST /domains/bulk-access` `{ids, access}`; `approvePage` → `POST /domains/approve-page` `{user_id, url, new_rule}`; `allowlistApi.create` → `POST /allowlist`; download `/domains/export.csv` |
| Namespaces | `domains`, `common` |

- **Filter.** One picker over everyone, each user, group and device sets `?target=<kind>:<id>` (and clears `q` and the legacy params). `useDomainFilter` also accepts the classic `?user_id=`, `?group_id=`, `?device_id=` links and writes only `target`. While filtered, a line names the subject with "Show all".
- **List.** One list from the server: sites with a rule of their own, always-allowed sites, and a group of those as one row (Open → `/domains/<id>`, `/allowlist/<id>`, `/allowlist-groups/<id>`). Words: "Allowed", "4 pages allowed, the rest blocked", "Open to everyone, never checked" (a `trusted` site, with Everyone beside it; the add form and the site's page say what picking people then does), "Always allowed, except when the internet is off"; the note under them. Server search through `SearchBox` (`?q`), which finds a site inside a group and names it on the group's row, and `PaginationBar`, only when the total exceeds the smallest page size.
- **Change several** asks for `only=rules`: always-allowed sites have no bulk endpoints and are changed one at a time, which a line says.
- **Add a site** opens the form over the list, with a choice first: allowed for the people picked (`POST /domains`, whole site or some pages), open to everyone and never checked (the same with mode `trusted`), or always allowed (`POST /allowlist`, with a free-text group: existing names offered, a new one creates the group). It is one form: changing the choice keeps what is typed, and each choice sends only its own fields. The people picked follow the list's picker (at once, before the new rows arrive) until someone is picked by hand; those then stay, and a line says so when the list is for someone else. Field errors land on `pattern`, `mode`, `group` or `note` (a pasted URL is refused with a field error).
- **Allow one page** appears only when filtering by a user. For a site with no rule yet the server refuses with `domains.approve_page.no_rule`; the card then asks, says that a new rule blocks the whole site for everyone else, and sends the page again with `new_rule`.

### Domains → Advanced

| Item | Value |
|---|---|
| Route | `/domains/advanced` (registered before `/domains/:domainId`, so `advanced` is never read as an id) |
| Files | `pages/domains/AdvancedPage.tsx` (`AdvancedPage`) |
| Reads | `usePinExpectedQuery` → `GET /dns-pinning/expected` (`entries`, `max_entries`, `checking`) |
| Writes | `pinExpectedApi.add` → `POST /dns-pinning/expected` `{cidr, note}`; `pinExpectedApi.remove` → `DELETE /dns-pinning/expected?cidr=` |
| Namespaces | `domains`, `common` |

- internal #134 phase 2: address ranges that use built-in addresses on purpose, which blocking DNS-pinned connections never refuses and Activity shows as expected.
- Reached from the link at the end of the Sites tab and from a device's DNS pinning card (`components/PinBlockingCard.tsx`).
- Removing an entry is confirmed; a refused range lands on the `cidr` field. A hint says when the box is not checking pinned connections, and a line gives the count against the limit.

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
- The paths card exists only in `bump` mode, and says that the front page opens only while no page is added, or with `/` added. `?prefill_path=` (set by Activity's "Review path") pre-fills the path field and adds a hint.
- Delete is beside the name, except on a protected or built-in site.
- A deleted domain shows the server's 404 message with a link to the list.

### Global Always Allow entry and group

| Item | Value |
|---|---|
| Routes | `/allowlist/:allowlistId`, `/allowlist-groups/:groupId` |
| Files | `pages/domains/AllowlistPages.tsx` (`AllowlistEntryPage`/`EntryCards`, `AllowlistGroupPage`/`GroupCards`, `AccessForm`) |
| Reads | `useAllowlistEntryQuery` → `GET /allowlist/<id>`; `useAllowlistGroupQuery` → `GET /allowlist-groups/<id>` |
| Writes | entry: `allowlistApi.update` → `PATCH /allowlist/<id>` `{pattern, is_regex, note}`, `setAccess` → `PUT /allowlist/<id>/access`, `putInGroup` → `PUT /allowlist/<id>/group` `{group_id}`, `takeOutOfGroup` → `DELETE /allowlist/<id>/group`; group: `renameGroup` → `PATCH /allowlist-groups/<id>` `{name}`, `setGroupAccess` → `PUT /allowlist-groups/<id>/access`, `removeGroup` → `DELETE /allowlist-groups/<id>` |
| Namespaces | `domains` |

- Entry: pattern/regex/note form (field errors on `pattern`, `note`); a grouped entry links to its group (`?from=allowlist:<id>`) with "take out", and its "applies to" card says the group sets it instead of showing a selector; an ungrouped entry can be put into an existing group. Delete is beside its name.
- Group: rename (max 80 characters; a name conflict lands on the `name` field), access for every member, members with Edit links (`?from=allowlist_group:<id>`), and Remove group (confirmed with the member count, then back to the Sites tab).

## Categories

### Categories tab

| Item | Value |
|---|---|
| Route | `/rules?tab=categories` |
| Files | `pages/categories/CategoriesTab.tsx` (`CategoryListCard`, `AddCategoryForm`, `LookupCard`, `LookupResults`, `RefreshCard`), `ServicesCard.tsx` (`ServicesCard`, `SkippedRules`), `CatalogCard.tsx`, `useBlockedWords.ts` (a category's words), `shared.tsx` (`CATEGORY_INVALIDATE`, `RICH`) |
| Reads | `useCategoriesQuery` → `GET /categories` (rows, `max_scoped`, `catalog`, `show_region_specific`); `useBlockedServicesQuery` → `GET /blocked-services`; `useCategoryLookupQuery` → `GET /categories/lookup?domain=` (only while `?domain` is set); `useSettingsQuery` (the catalog's settings) |
| Writes | `categoriesApi.create` → `POST /categories` `{name, subscription_url}` (long timeout); `bulkDelete` / `bulkAccess` / `bulkSync` → `POST /categories/bulk-delete` / `bulk-access` / `bulk-sync` (sync uses the long timeout); `syncAll` → `POST /categories/sync-all` (long); download `/categories/export.csv`; `blockedServicesApi.setEnabled` → `PATCH /blocked-services/<id>` `{enabled}`; `updateNow` → `POST /blocked-services/update`; `settingsApi.refreshCatalog` → `POST /settings/category-catalog/refresh` (long); `saveCatalog` → `PUT /settings/category-catalog` `{show_region_specific_categories}` |
| Namespaces | `categories`, `common` |

- Rows: "Always blocked", "Blocked during School" (each schedule that blocks it; a no-internet one doesn't count), "Not blocked for anyone yet", or "Off" for a service turned off. Blocked in more than one way for different people, each way names its own ("Always blocked for Ben. Blocked during School for Ava"). The number of sites and the last update are on the category's page. Change several also has "Update from their lists" (`bulkSync`). The find box looks at names only.
- Add: picking a catalog entry (`EntityPicker` over `catalog`) fills name and URL; while a subscription is being downloaded a status hint says so; field errors land on `name` or `subscription_url`. The hint about lists for one region links to Ready-made lists below.
- Lookup ("Find a site in the categories") writes `?domain=` (bookmarkable) and lists each match linking to its category, with a "not blocked by it" chip when an exception applies.
- "Update the lists" appears only when at least one category has a subscription URL.
- Ready-made lists (`CatalogCard`): what "Add from catalog" offers. Refresh, and the region-specific toggle; both refresh the add form's picker too.
- Services card (under the list; [Blocked services](../features/blocked-services.md)): "N of M services on" on its header; then when the list was last downloaded (or "hasn't been downloaded yet", or the last error), a Group select (the 12 known groups that have services, then any unknown one by its id; "All groups" is the empty value, so the select has `displayEmpty`) and a name filter, then a table (Service with "No longer listed" and "N rules not used" chips and an "Also blocked by:" line linking each other category that blocks some of its domains, the latter opening `SkippedRules` with each rule's reason; Group; Domains; Blocked for, which is Off, or Everyone / N people, groups, devices and N schedules linking to the category page; On, a switch per service, disabled for a dropped service that is off), and Update now. The hint links the list's GitHub page.

### Category detail

| Item | Value |
|---|---|
| Route | `/categories/:categoryId` |
| Files | `pages/categories/CategoryDetailPage.tsx` (`CategoryCards`, `BlockedServiceCard`, `SubscriptionCard`, `BlockedForCard`, `DomainsCard`, `AddCategoryDomainForm`, `BulkAddForm`); `CategorySchedulesCard.tsx` (`CategorySchedulesCard`, `AddToScheduleForm`); `shared.tsx` (`CATEGORY_INVALIDATE`); `RegexCheckbox` from `pages/domains/RegexCheckbox.tsx` |
| Reads | `useCategoryQuery` → `GET /categories/<id>`; `useCategoryDomainsQuery` → `GET /categories/<id>/domains?q&page&per_page` |
| Writes | `categoriesApi.sync` → `POST /categories/<id>/sync` (long); `setSubscription` → `PUT /categories/<id>/subscription`; `setAccess` → `PUT /categories/<id>/access`; `addDomain` → `POST /categories/<id>/domains` `{pattern, is_regex}`; `bulkAddDomains` → `POST /categories/<id>/domains/bulk` `{patterns}` (raw pasted text); `removeDomain` → `DELETE /category-domains/<id>`; `addToSchedule` → `POST /categories/<id>/schedules` `{schedule_id}`; `removeFromSchedule` → `DELETE /categories/<id>/schedules/<scheduleId>` |
| Namespaces | `categories`, `schedules`, `common` |

- Subscription card: the URL, last synced with the domain count, Sync now; the add/change-URL accordion starts open only for a manual-only category.
- A blocked service's category shows the Blocked service card instead (its service and group, domain count, on or off, "no longer listed", and its rules not used through `SkippedRules`), and its Domains card has no add or paste forms (the server refuses them with `categories.service_managed`).
- Blocked-for card: the full block-variant selector, whatever the size; over the limit (`over_threshold`) a hint says it works like a filter list. The card re-mounts when who it blocks changes on the server.
- Schedules card, after Blocked for and kept apart from it (blocked during a schedule, not at all times): the schedules it is in with the shared schedule columns (name with Full lockout / Fallback chips, links carrying `?from=category:<id>`; windows and zone; Applies to: "Everyone" or the people, groups and devices, linked; Active now with until when and a shifted note), and Remove per row. The "Add to a schedule" picker lists `other_schedules` with their flags; a full lockout gets a "no effect" note; over the size limit only a schedule for Everyone can be picked and a row for any other is flagged "not enforced". With no schedules at all it links to the Schedules tab. A change refreshes the category, schedule, user and device queries (`CATEGORY_INVALIDATE`): the schedule page's categories are the same table.
- Domains card: server search (`?q`, matching the text the Pattern column shows) and paging; a source chip (manual/subscription); Remove only on manual rows (a subscription row would come back on the next sync); add one pattern; paste many in the "bulk" accordion.
- The exceptions card points at the Sites tab (exceptions are domain rules).

## Schedules

### Schedules tab

| Item | Value |
|---|---|
| Route | `/rules?tab=schedules` |
| Files | `pages/schedules/SchedulesTab.tsx` (`OverridesCard`, `ScheduleListCard`, `ShiftCard`, and the exported `Gaps`), `AddScheduleForm.tsx` (`access`: who it is for, when the page around it knows), `ScheduleFlags.tsx`, `HolidaysCard.tsx`, `WindowEditor.tsx`, `TimeZoneSelect.tsx`, `shared.tsx` (`SCHEDULE_INVALIDATE`, `RICH`); shared `ShiftModeForm`, `CoverageGapsHint`, `schedules/useWindowWords.ts` |
| Reads | `useSchedulesQuery` → `GET /schedules` (items, `household_time_zone`, `coverage_gaps`, `active_overrides`); `useEntityLookups`; `useTimeZones` → `GET /lookups/time-zones` |
| Writes | `schedulesApi.create` → `POST /schedules` (answers `{notice, id}`); `bulkDelete` / `bulkAccess` → `POST /schedules/bulk-delete` / `bulk-access`; `overridesApi.create` / `cancel`; download `/schedules/export.csv` |
| Namespaces | `schedules`, `common` |

- Rows: "Every day, 9:00 PM to 6:30 AM. No internet.", "Mon to Fri, 8:00 AM to 3:00 PM. Blocks 6 categories."; the time zone only when it isn't the household's, and "Used only when no other schedule is on." for a fallback.
- Add form: one starting window (no days, 21:00–06:00), the household zone preselected, "No internet at all", "Use only when no other schedule is on"; `WindowEditor` keeps 1–20 windows; field errors land on `name`, `windows` or `time_zone`.
- "On a different schedule for now", with Stop, above the list and never folded. Folded under it: Holidays (the header names the one on now, else the next), "Use a different schedule for now" (who-picker over users, groups and devices; required) and the coverage gaps (when any).

### Schedule detail

| Item | Value |
|---|---|
| Route | `/schedules/:scheduleId` |
| Files | `pages/schedules/ScheduleDetailPage.tsx` (`ScheduleForm`) |
| Reads | `useScheduleQuery` → `GET /schedules/<id>` |
| Writes | `schedulesApi.update` → `PUT /schedules/<id>` (name, windows, time zone, flags, access and `category_ids` in one save); `schedulesApi.copy`; `remove` → `DELETE /schedules/<id>` |
| Namespaces | `schedules` |

- Copy (opens the new copy) and Delete are beside the name.
- One form, one atomic save. While "No internet at all" is ticked the categories card says so and `category_ids: null` is sent, so the saved categories survive; unticking shows them again.
- A category over the size limit (`over_threshold`) on a schedule not set for Everyone (the form's live `access`): unticked, its box is disabled and chipped "too large: Everyone only"; ticked, it is chipped "not enforced" and a warning asks to untick it or set the schedule for Everyone, since the save is refused. During a full lockout a warning links each saved one to its category page, where it can be taken off.
- No categories yet → a link to `/categories`. Name conflicts land on the name field.

## Devices and groups

### Devices list

internal #771. `/devices`, with `PageTabs`: All devices, Groups and Away from home (`tabs.ts`: `DEVICES_TABS`, `devicesPath(tab)`).

| Item | Value |
|---|---|
| Route | `/devices` (`?tab=devices\|groups\|away`; the list keeps `owner`, `q`, `page` and `per_page` beside it) |
| Files | `pages/devices/DevicesPage.tsx`; above the tabs `WholeHouse` (`pages/home/`), `AddDeviceForm.tsx` in a `DialogButton`, `SpoofCard.tsx`, `NewDevicesCard.tsx`; `AllDevicesTab.tsx` (`DeviceRows.tsx`, `BulkActions.tsx`), `GroupsTab.tsx`; `DevicePauseButton.tsx`, `GroupPauseButton.tsx`, `AssignmentPicker.tsx`, `useDeviceName.ts`, `status.ts` (`deviceException`), `shared.tsx` (`DEVICE_INVALIDATE`, `RICH`) |
| Reads | `useDevicesQuery` → `GET /devices?q&owner&page&per_page` (also `pending`, `spoof_quarantine`, `groups`, `household_paused_at`, `assignment_options`) |
| Writes | `devicesApi`: `create` → `POST /devices` `{mac_address, label, assignment}`; `update` → `PATCH /devices/<id>`; `bypassLogin` / `dismissPending` / `pause` / `resume` → `POST /devices/<id>/bypass-login` / `dismiss-pending` / `pause` / `resume`; `pauseAll` / `resumeAll` → `POST /devices/pause-all` / `resume-all`; `bulkAssignGroup` → `POST /devices/bulk-assign-group` `{ids, group_id}`; `bulkIgnore` → `POST /devices/bulk-ignore` `{ids, ignored}`; `bulkPause` / `bulkResume` / `bulkDelete` → `POST /devices/bulk-pause` / `bulk-resume` / `bulk-delete`; `clearSpoof` → `DELETE /spoof-quarantine/<ip>`; `groupsApi.create` → `POST /groups`; `pause` / `resume` → `POST /groups/<id>/pause` / `resume`; download `/devices/export.csv` |
| Namespaces | `devices`, `home`, `users`, `common` |

- **Whose pause it is**: a pause is the whole house's, a child's or a device's own (`api/endpoints/pause.ts`), and only the one named ends it. A child, group or device held by the whole house says so and links to its Resume, with no Resume of its own; a child's device says that the child is paused. A child or group with only some devices paused says how many and offers both.
- **Above the tabs:** Pause the whole house (confirmed; Resume everyone while it is paused), Add a device (by MAC address), then what needs a parent: addresses that copied a device's MAC (Clear per address), and **New on the network**.
- **New on the network** asks "Whose is it?" of each device with no internet yet. A child or group assigns it (`PATCH`); **The whole house** lets it online as no one's, so only the rules for everyone apply (`bypass-login`, explained when picked); **Don't filter it** is confirmed (`bulk-ignore`); **Not now** hides it until it is active again. It says when the device was first seen and how often someone's sign-in was refused, if ever. The device's name links to its page.
- **All devices:** one row per device in name order: whose it is, "Phone with the OptiGate app", Online or last seen (the server's `online`), Pause or Resume ("Pause the internet" on a phone with the app, which has a pause for its apps too; none for a device that isn't filtered or has no internet yet), Open. A chip only for what is out of the ordinary (`deviceException()`: Not filtered, Paused, No internet yet), and **No owner** as well on one that lost its child or group (`needs_owner`) until a parent says whose it is; its page then says what applies, and Whose it is starts with nothing picked. The **No owner** card above the tabs (`WithoutOwnerCard.tsx`) lists them all to give to someone or Resume, and Home names them (`home/WithoutOwnerBanner.tsx`) and counts them in the menu's number. A device that isn't filtered has no Pause. A device nobody named is called by its hostname or maker and shows its MAC address. Filter by person, groups or no one's; the search is the server's.
- **Select several** shows the ticks and Pause, Resume, Don't filter (confirmed), Filter again, Put in a group and Delete (confirmed). A search, filter or page change clears the ticks, the browser's Back included, and only ticked devices that are on the page count.
- **Groups:** how many devices and sites of their own, whether they go online without signing in, Pause (confirmed) or Resume (both while only some are paused), Open; Add a group. Deleting one is on its page.
- `AssignmentPicker` gives the composite `assignment` string: `""` (no one's), `"ignored"`, `"user:<id>"` or `"group:<id>"`, and null while nothing is picked.

### Away from home

An integration with a page of its own, `/integrations/away-from-home` (`pages/integrations/away/AwayFromHomePage.tsx`): its name, On or Off, then the same `AwayTab` as the third tab here. Links go to the integration's page (`AWAY_PATH`).

| Item | Value |
|---|---|
| Route | `/devices?tab=away` |
| Files | `pages/devices/away/`: `AwayTab.tsx`; `ProtectedPhonesCard.tsx` (`Acknowledgement.tsx`, `PeerStatus.tsx`, shared with the device card, `timeSince.ts`); `OwnPhonesCard.tsx`; `AwaySettingsCard.tsx` with `SetupForm.tsx`, `AddressForm.tsx`, `AlertsForm.tsx`, `AppUpload.tsx`; `QrDialog.tsx`, `SetupKit.tsx` |
| Reads | `useAwayQuery` → `GET /away-from-home`; `useAdminPhonesQuery` → `GET /admin-phones` |
| Writes | `awayApi.saveSetup` → `PUT /away-from-home/setup`; `saveAlerts` → `PUT /away-from-home/alerts`; `testAlert` → `POST /away-from-home/alerts/test`; `saveDdns` → `PUT /away-from-home/ddns`; `uploadApp` / `removeApp` → `POST` / `DELETE /away-from-home/app`; `acknowledge` → `POST /devices/<id>/away/acknowledge`; `adminPhonesApi` → `/admin-phones` |
| Namespaces | `away`, `devices` |

- **Phones protected away from home:** one row per device: Protected (connected, and its always-on and lockdown on as far as the app reported), Protection is off, or its status and what to do; where it is and when it last checked in; for one Not seen, for how long, when the parents were alerted, and Acknowledge. While Away from home is off, only "Protection is off" for each: the controller leaves every status as it last was. **Set up a phone** opens the phone setup guide. **Message every phone** shows once a phone has the app.
- **Your own phones:** each phone's row opens to its address, last connection and sign-in, New QR code and Remove, and says when it can't open the dashboard because its switch or Away from home is off. "Open this dashboard from your phones" holds the switch, what is still needed, the bookmark and Remove all.
- **Settings:** each row says how it stands and opens its form, at home only.
  - Protection away from home: the household switch, the public address and port, the tunnel range, the "not seen" minutes and the asleep-at-home minutes; field errors land on `endpoint`, `range`, `not_seen_minutes` or `asleep_minutes`.
  - Home address: whether the box really keeps the public address right (the server's `upkeep`: not while protection is off, nor for a number it hasn't seen to be the home's own); the address's name, where it points and since when, the last check and its failure, if any; a deSEC token field (blank is never sent) and Remove token. Without a name it asks for one first.
  - Alerts to your phone: the ntfy server, topic and token. The topic and token fields start empty and say whether one is saved; a blank field is left out of the request, so the stored value is kept. "Clear the topic" and "Clear the token" (each enabled only when one is saved) send `""`, which clears it. "Send a test alert" needs a saved topic.
  - The OptiGate app: the version uploaded, and which phones don't have it or couldn't install it.

### Device detail

| Item | Value |
|---|---|
| Route | `/devices/:deviceId` |
| Files | `pages/devices/DeviceDetailPage.tsx`, `DeviceCard.tsx` (on `TopCard.tsx`), `BlocksCard.tsx`, `AboutDeviceCard.tsx` and its rows (`NameRow`, `WhoseRow`, `FilteringRow`, `SinglePagesRow`, `SigningInRow`, and Delete from `useDeleteDevice.ts`; `DeviceAlertsCard`, `AwayCard`, `DevicePinBlocking` inside a `ChangeRow`), `DeviceInfoTable.tsx`; a managed phone: `ManagedPhoneCards.tsx`, `DeviceSettingsCard.tsx`, `PhoneGroups.tsx`, `PhoneGroup.tsx`, `sections.ts` |
| Reads | `useDeviceQuery` → `GET /devices/<id>`; `useKidsAlertsQuery` → `GET /settings/kids-alerts` |
| Writes | `devicesApi.update` → `PATCH /devices/<id>` with only what changed of `{label, assignment, bump_enabled, bypass_login}`; `pause` / `resume`; `kidsAlertsApi.remove` → `DELETE /devices/<id>/alerts/<subId>`; `awayApi.turnOn` / `newQr` / `turnOff` → `POST`, `POST .../new-qr`, `DELETE /devices/<id>/away`; `devicesApi.setPinEnforce` → `PUT /devices/<id>/dns-pinning`; `devicesApi.remove` → `DELETE /devices/<id>` |
| Namespaces | `devices`, `away`, `schedules`, `home` |

- **Every device starts with the same card** (`DeviceCard`): its name with a chip when something is out of the ordinary, whose it is and whether it is online (the server's word; the page never says "offline"), what is on right now (`on_now`, the same line as Home's), Pause or Resume, and the page of its child or group. One that isn't filtered or still waits says that instead, and has no Pause.
- **A phone the OptiGate app manages has its own layout** under it (`ManagedPhoneCards`). In order:
  - `PhoneNotices`: what must not be missed (protection off, an emergency bypass that is on, a removal asked for, bedtime turned off on the phone, a refused app update); nothing while all is well.
  - Four cards always in view, two beside each other from the `md` width: Status (`PhoneStatusCard`, with Check in now, `PhoneCheckIn`, while Away from home is on), Pause or lock (`PhoneHoldCard`), USB debugging (`PhoneDebuggingCard`) and Safety alerts (`WaitingSafetyAlerts`: this phone's still needing a parent, three until Show all, in the [Alerts page's](#alerts) own list).
  - Six folding groups (`PhoneGroups.tsx`, each a `PhoneGroup` on `RememberedAccordion`): Screen time, Apps, Safety scanning, Location and messages, Phone and connection, Device settings. Closed until opened, remembered per browser and the same for every phone (`uiStore.openSections`, `device-<section>`). The header says how the group stands and has a chip for what waits (requests for time, apps, scanning that needs attention, the internet paused).
  - `#<section>` or `#safety-alerts` in the address opens that part and scrolls to it (`useSectionFromHash`, `sections.ts`): the banners and the ntfy pushes link there, and signing in on the way keeps it.
  - Cards every device has (Schedules, Settings, pinning, Alerts) sit inside the groups: a `SectionCard` in a `PhoneGroup` draws no card of its own (`SectionNesting`).
- Every other device: Schedules and blocks (`BlocksCard`: every schedule that reaches it in plain words, then "Blocked at all times:"), About this device, and its addresses, maker and network name folded under Network details.
- **About this device** (`AboutDeviceCard`): one row per setting with how it is now, and the setting behind Change. A row sends its own change with the other settings as they are (`useDeviceUpdate`).
  - Whose it is: a child, a group or the whole house (no one's, so only the rules for everyone apply). For a device that still waits, the whole house also lets it online without signing in; one that is signed in keeps its own setting. Choosing someone for a device that isn't filtered filters it again. What is picked but not saved starts over when the device's owner changes, so the picker always agrees with the row.
  - Filtering: "Don't filter it" asks first. A device in a group that isn't filtered points to the group.
  - Single pages and shows (`bump_enabled`): asks about OptiGate's certificate first and stays off if cancelled (`useAskCertificate`, shared with a managed phone's settings).
  - Signing in (`bypass_login`), Protection away from home, Alerts on this device, connections that skip OptiGate's DNS, a link to its own sites on Rules, and Delete (asks, then back to the list; also in the menu beside the name).
  - For a device that isn't filtered only its name, whose it is, filtering, alerts and Delete are there, and its protection away from home if it has a tunnel.
- **Alerts** (`DeviceAlertsCard.tsx`): shown while alerts are on for the household or the device still has subscriptions (`alerts` in the device answer). One row per browser or installed app: Installed app / Browser, since when, last alert (or "No alerts yet"), and Remove (confirmed). Table id `deviceAlertsTable`.
- **Protect away from home** (`AwayCard.tsx`): hidden for an ignored device that has no tunnel. While the household switch is off, a line says so and links to Integrations > Away from home; a device with a tunnel then shows "Protection is off", never its last status, here and in Status. Off: Turn on (`EnrolmentDialog`, which the page holds so it can still say the phone is set up once the layout changes). On: the status chip, then last check-in, At home / Away (from where its tunnel connects; "Not known yet" before the first connection), tunnel address and whether a "not seen" alert is open; New QR code and Turn off, each confirmed. Turn on and New QR code open `QrDialog` (`pages/devices/away/QrDialog.tsx`): the QR code, the three steps on the phone, a warning that it works like a password, and "Show as text"; closing drops the response, so the private key leaves the page.

### Group detail

| Item | Value |
|---|---|
| Route | `/groups/:groupId` |
| Files | `pages/devices/GroupDetailPage.tsx`, `GroupCard.tsx` (on `TopCard.tsx`), `GroupDevicesCard.tsx`, `BlocksCard.tsx`, `AboutGroupCard.tsx`, `useDeleteGroup.ts`; from the child's page: `TargetSitesCard`, `UseSchedule`; shared `ActiveOverrideCard` |
| Reads | `useGroupQuery` → `GET /groups/<id>`; `useTargetSitesQuery` → `GET /groups/<id>/domains?who&page&per_page` |
| Writes | `groupsApi`: `setBypassLogin` → `PUT /groups/<id>/bypass-login` `{enabled}`; `setIgnored` → `PUT /groups/<id>/ignored` `{enabled}`; `pause` / `resume` → `POST /groups/<id>/pause` / `resume`; `addDevices` → `POST /groups/<id>/devices` `{device_ids}`; `removeDevice` → `DELETE /groups/<id>/devices/<device_id>`; `remove` → `DELETE /groups/<id>`; `usersApi.removeSite` → `DELETE /groups/<id>/domains/<domain_id>`; `overridesApi.create` / `cancel` |
| Namespaces | `devices`, `users`, `schedules`, `common` |

- The top card: how many devices it has, how many are online, how many are paused, what is on right now, Pause (asked first) and Resume (both while only some are paused), and "Use another schedule" (target `group:<id>`), or the one that is on for now. A group that isn't filtered says so and has neither.
- Devices: online or last seen, Open (`?from=group:<id>`) and Remove, which warns about signing in only when the group is what lets that device online; "Add devices" picks from `addable_devices`.
- Sites they can open: the child page's card, for the group and its devices.
- Schedules and blocks: as on a device's page.
- About this group: Signing in (`bypass_login`), Filtering (asks before it stops) and Delete this group (asks, then back to the Groups tab; also in the menu beside the name).

## Integrations

### Crunchyroll

| Item | Value |
|---|---|
| Route | `/integrations/crunchyroll` |
| Files | in `pages/integrations/crunchyroll/`: `CrunchyrollPage.tsx`; `AddForm.tsx`, `UnwatchedShows.tsx` (over the shared `UnwatchedCard.tsx`), `Shows.tsx` (`ShowRow.tsx`), `Children.tsx`, `Setup.tsx`; `useConfirmCrunchyroll.ts` and `useConfirmPerson.ts` (the questions before a switch); `text.ts`. They fill in the shared layout below |
| Reads | `useCrunchyrollQuery` → `GET /integrations/crunchyroll` (`series`, `unwatched`, `known_series`, `users`, `required_domains`) |
| Writes | `crunchyrollApi.approve` → `POST /integrations/crunchyroll/approvals` `{user_ids, existing_series_id? \| url?, name?}` (long timeout: a pasted URL triggers a title lookup); `removeOne` → `DELETE /integrations/crunchyroll/shows/<seriesId>/users/<userId>`; `removeAll` → `DELETE /integrations/crunchyroll/shows/<seriesId>`; `keepUnwatched` → `POST /integrations/crunchyroll/unwatched/keep` `{target_id}` |
| Namespaces | `integrations`, `common` |

- Every show name (approved, nobody watching) opens the show on Crunchyroll through the shared `ItemLink`.
- Waiting: only "Nobody is watching these". A child's request for a show is on Home, and the card says so with a link.
- Shows: a row a show with who it is for. Its Change lists the children, each with Remove; "Remove from everyone" is confirmed with the show and how many children lose it. Series ids are URL-encoded.
- Add a show: a known show picked from `known_series` wins over link + name; a tick box a child; field errors land on `existing_series_id`, `url`, `name` or `user_ids` (the "no users picked" error shows under the tick boxes). With no children yet, a hint links to `/users` instead of the form.
- Children: how many shows each has (with a link to them on the child's page) and whether their devices are ready, from `users[].devices`.
- Setup: the sites it needs (`required_domains`), each with its note, whether it is allowed or checked by page, and a Manage link to `/domains/<id>`. Writes also invalidate the Users queries (show counts). Feature context: [../features/crunchyroll.md](../features/crunchyroll.md).

### All integrations and the shared page layout

`/integrations` lists every integration from `useIntegrationsQuery` → `GET /integrations`, Away from home first: its line from the integration's own text (`page.summary`, through `useIntegrationSummary.ts`), who it is on for, how many requests wait, On or Off, and Open. It reads again each time it opens.

An integration's page is built from `pages/integrations/layout/`, which never names one. Each piece reads the integration's own words through a `PageText` function (`layout/text.ts` lists the keys; for a built-in integration a missing one fails to compile).

| Piece | What it is |
|---|---|
| `IntegrationPage.tsx` | The back link, `IntegrationCard.tsx` (name, On or Off, one Add button with its form under it) and the tabs Waiting, what is approved, Children and Setup (`?tab=waiting`, `approved`, `children`, `setup`). Without `?tab` it opens Setup while off, else Waiting when something waits, else what is approved, and puts that in the address, so answering the last request doesn't change the tab; the rest of the address stays |
| `RequestsCard.tsx`, `DeclineButton.tsx` | `RequestsCard` and `RequestItem`: what for, who asked and when, the answers; under More the note for the child and what the integration adds. `RequestRow.tsx` is the row alone, for an integration whose requests are the Report's own |
| `ApprovedCard.tsx` | The approved list: Find, 50 rows at a time with Show more, and, when the integration can act on several at once, Select several. Select all ticks only the rows on the page |
| `ApprovedRow.tsx`, `WhoRow.tsx`, `PeopleRow.tsx` | One approved thing: how it is, and behind Change its settings, then the buttons that take it away. `WhoRow` is the setting for who it is for; `PeopleRow` is the same for an integration that approves for children only |
| `BlockedFold.tsx` | "Blocked for everyone", folded, with Unblock |
| `ChildrenCard.tsx`, `ChildRow.tsx` | One row a child, in words; "See why" names the devices that aren't ready. While the integration is off the rows have no buttons, since the server refuses the switch, and say who is on again later. `sayReady` also says it when every device is ready |
| `MoreSearchesForm.tsx` | Extra searches for one child, for today only |
| `SetupCard.tsx`, `CategoryScopeRow.tsx` | One row a setting; the last turns the integration on or off |
| `AccessForm.tsx`, `useWhoNames.ts`, `useForWhom.ts`, `useNameList.ts` | Who a thing is for: changing it, and saying it by name |

Every integration that approves things uses this layout; [Away from home](#away-from-home) shares only its heading (`IntegrationTitle.tsx`). An integration with a folder of its own describes its page there: [Twitch](../../integrations/twitch/docs/features.md#the-admin-page-integrations--twitch), [Discord](../../integrations/discord/docs/features.md#the-admin-page-integrations--discord), [Amazon Kindle](../../integrations/kindle/docs/features.md#approving).

### YouTube

| Item | Value |
|---|---|
| Route | `/integrations/youtube` (nav badge "!" while a kid's request waits) |
| Files | in `pages/integrations/youtube/`: `YouTubePage.tsx`; `AddForm.tsx` (the Add button's form); `Requests.tsx` (`LiveAnswer.tsx`), `UnwatchedCard.tsx`; `Approved.tsx` (`ApprovedRow.tsx` under `ChannelRow.tsx` and `VideoRow.tsx`), `BlockedList.tsx`; `Children.tsx`; `Setup.tsx` (`KeyForm.tsx`, `UsageCard.tsx`, `LimitsForm.tsx`); `ContentSelect.tsx` (videos / both / Shorts only); `text.ts` (`useYouTubeText`). They fill in the shared layout above. The questions before a switch or a block, `PreviousDeclines`, `CategoryScopeCard` and `UsageFrame` are in `pages/integrations/curated/`, which reads its text through a `CuratedText` function (`curated/text.ts`) and shares API shapes from `api/endpoints/curated.ts` |
| Reads | `useYouTubeQuery` → `GET /integrations/youtube`; `useYouTubeUsageQuery` → `GET /integrations/youtube/usage` |
| Writes | see the table below; all invalidate `youtubeKeys.view` (whose prefix also covers `usage`) |
| Namespaces | `integrations` |

Every channel and video title (approved tables, requests and their channel, blocked, nobody watching) opens it on YouTube through the shared `ItemLink`.

| Function | Request | Used by |
|---|---|---|
| `setEnabled` | `PUT /integrations/youtube/enabled` `{enabled}` | `Setup` (confirmed both ways) |
| `setKey` / `clearKey` | `PUT` / `DELETE /integrations/youtube/api-key` (`{api_key}`, long timeout) | `KeyForm` |
| `saveSettings` | `PUT /integrations/youtube/settings` (`quota_daily_limit`, `search_quota_daily`, `sync_interval_hours`, `search_retention_days`, `channel_video_limit`) | `LimitsForm` |
| `syncNow` | `POST /integrations/youtube/sync` `{}` | `LimitsForm` |
| `savePerson` | `PUT /integrations/youtube/people/<userId>` `{enabled, include_shorts, search_enabled, search_daily_limit}` | `Children` |
| `addSearchBonus` | `POST /integrations/youtube/people/<userId>/search-bonus` `{extra}` | `MoreSearchesForm` |
| `decide` | `POST /integrations/youtube/requests/<id>/decision` `{action, note, content?, access?}` (long; `content` for `approve_channel`; `access` for `approve_live` to everyone who has the channel) | `Requests` |
| `setChannelLive` | `PUT /integrations/youtube/channels/<id>/live` `{access}` (nobody = off) | `ChannelRow` |
| `setPersonLive` | `PUT /integrations/youtube/people/<userId>/live/<channelId>` `{on}` | `pages/users/YouTubeLiveCard.tsx` |
| `block` / `unblock` | `POST /integrations/youtube/blocked` `{kind, target}` (long) / `DELETE /integrations/youtube/blocked/<kind>/<target_id>` | `block`: `AddForm`, `Requests`, `ApprovedRow`; `unblock`: `BlockedList` |
| `keepUnwatched` | `POST /integrations/youtube/unwatched/keep` `{kind, target_id}` | `UnwatchedCard` |
| `removeApprovals` | `POST /integrations/youtube/approvals/remove` `{channel_ids?, video_ids?, all?}` | `Approved`, `UnwatchedCard` |
| `addChannel` / `addVideo` | `POST /integrations/youtube/channels` `{channel, access, content?}` / `videos` `{video, access}` (long) | `AddForm` |
| `setAccess` / `remove` | `PUT /integrations/youtube/<channels\|videos>/<id>/access` / `DELETE …/<channels\|videos>/<id>` | `ApprovedRow` |
| `setChannelContent` | `PUT /integrations/youtube/channels/<id>/content` `{content: 'videos'\|'both'\|'shorts'}` | `ChannelRow` |

- **Waiting:** pending requests (Approve video, Approve channel and Decline in the row; under More the note, what the channel would show, Block and Block channel; titles link to youtube.com in a new tab; the row says that approving is for the child who asked only), then approvals nobody is watching, only when there are any. The number on the tab counts requests only; the page opens here for either.
- **Channels and videos:** channels, then single videos, each saying who it is for by name, what it shows and whose live streams are on. Change holds who it is for, videos or Shorts, live streams, how many videos are loaded with the last update or its error, Remove and Block. Select several has Remove selected and Remove all approvals. The block list is folded below.
- **Children:** Shorts, searches a day (saved on blur; a cleared field keeps what is saved) and "Turn off" behind Change; "More today" gives 1–100 extra searches.
- **Setup:** what it does (with the Watch page's address and the site checked by page), the Google key, its use today, limits and updates with Look now, the categories that block the Watch page, and the switch. While it is off only the key and the switch are there, and turning it on needs a key. "Saved, and working" is said only when the last request with the key in use worked (`key_check`) and no update has failed since; what an earlier key did never counts.
- **Live streams:** a live request (a stream on air or coming up, or "All live streams from the channel") shows a Live now / Upcoming / Live streams chip and one Allow. It allows this stream for the asker; More offers all live streams from the channel instead (`LiveAnswer.tsx`), for the asker or everyone who has the channel, and the row says who is affected. The server puts waiting live requests first. A channel's own live row holds the same who picker, where choosing nobody turns them off.
- Feature context: [../features/youtube.md](../features/youtube.md); the kid side is [watch-app.md](watch-app.md).

### YouTube API key help

| Item | Value |
|---|---|
| Route | `/integrations/youtube/api-key` (linked from `KeyForm`; not in the nav) |
| Files | `pages/integrations/youtube/YouTubeKeyHelpPage.tsx` |
| Reads / writes | none |
| Namespaces | `integrations` (`youtube.key_help.*`) |

Static instructions in cards: what the key is used for, five steps (project, enable the API, create the key, restrict it, paste it), why a key is rejected, keeping it safe, and usage. The Google URLs live in the `GOOGLE` constant in code, not in the translation file, so a translation can't redirect a link; external links open in a new tab with `rel="noopener noreferrer"`. The same steps are in [../features/youtube-api-key.md](../features/youtube-api-key.md); keep both in step.

## System

`/system`: one page with three tabs. **Health** carries how many parts need a look (`/meta`: `health_problems` + `health_warnings`, computed by the same server rules as the tab). `system/sections.ts` has the tabs, the settings under their headings, and the addresses of both (`systemPath()`, `settingPath()`, `healthPath()`). A #hash names a part of the box, a setting or a heading; it opens the row and scrolls to it (`PartsRow`).

`PartsRow` (`components/rows/PartsRow.tsx`) is the line both Health and Settings use: a name, how it stands, and buttons that open its parts under it, one at a time. What a row opens is loaded and drawn only then.

### Health

| Item | Value |
|---|---|
| Files | `pages/health/HealthTab.tsx`, `PartDetails.tsx` (what a row opens), `PartCards.tsx` (which cards explain a part), `InterceptionCards.tsx` (`SubsystemCards`, `InterceptionNotRunningCard`), `InterceptionSwitchCard.tsx`, `DnsServerCard.tsx`, `DnsPinningCard.tsx` (rows' *recorded* / *refused* / *expected* status and the counts), `NicCard.tsx`, `NicLiveSection.tsx` (live loss monitoring: start/stop, two one-axis charts of the newest half hour, the table of seconds with losses, the earlier run folded away while off), `HostCards.tsx` (`ArpStallsCard`, `PollerCard`, `DevicePerformanceCard`, `Ipv6Card`, `HostTuningCard`), `ReportLogCard.tsx`, `CategoryListsCard.tsx`, `CardTitle.tsx`, `CommandLine.tsx`, `age.ts` (`formatAge`, `formatDuration`), `richText.tsx` (`RICH`) |
| Reads | `useHealthQuery('overview')` → `GET /health?page=overview`; `useHealthQuery('interception')` or `('host')` once a part of it is opened. Every 15 s |
| Writes | `setDnsPinningMode` → `POST /health/dns-pinning` `{mode: 'off'\|'report'}`; `resetNicBaseline` → `POST /health/nic-baseline` `{}`; `setNicLive` → `POST /health/nic-live` `{on}`; `turnInterceptionOff` → `POST /health/interception/off` `{duration, admin_password}`; `turnInterceptionOn` → `POST /health/interception/on` `{}` |
| Namespaces | `health` |

- **What needs a look comes first**, problems (`bad`) before warnings (`warn`): the state sentence from `health.json` `overview.states.<area>.<state>` (built from data, so read through `looseT`), the affected items, and **What to do**, which opens what the state means for the family and what to do about it (`overview.advice.<area>.<state>`, one text for each state that can be `warn` or `bad`, pinned by `HealthTab.test.tsx`), then the part's cards under **Technical details** (`PartDetails.tsx`), loaded once it is unfolded. For a part that is fine, **See details** opens them at once. With nothing wrong, one line says so.
- **The parts that work** are folded, with how many are off or not set up. A link to one of them unfolds them.
- Areas (`AreaKey`): `filtering`, `dns`, `dns_pinning`, `arp_stalls`, `report_log`, `category_lists` (`CategoryListsCard` names the empty lists and links to Categories), `nic`, `nic_live` (shown on the network card), `poller`, `device`, `ipv6`, `tuning`, `safety_checker` (`SafetyCheckerCard`). Their anchors: `interception`, `dns`, `dns-pinning`, `arp-stalls`, `report-log`, `category-lists`, `nic`, `poller`, `device`, `ipv6`, `tuning`, `safety-checker`.
- **Filtering for the whole house** (anchor `interception-switch`), shown while the filtering layer runs or is turned off: while on, a **Turn off for a while** button opening a dialog that asks how long (15 minutes, 1 hour, until turned back on) and for the admin password again (a wrong one shows on the field; the form is reset when the dialog closes, so the password never stays in the page); while off, a highlighted card with who turned it off, when and until when, and **Turn filtering back on** behind a plain confirm. While off, the controller and nftables-manager cards say so instead of showing their compose command.
- The filtering part: controller, nftables-manager and sni-router cards (mode chip or "stale", last healthy, fail-open / stale / never-healthy variants, applied generation, the host command that toggles it with a copy button, sni-router relay and login problems, live connection counts and a stats link), or a "not running" card when there is no interception row; the DNS server (Technitium answering, the Technitium release that runs and the last switch, the plugin's last report and version, the policy in force, counters, skipped patterns, lost Report entries, the no-interception and unreadable-token explanations, and a link to Activity's DNS activity section); DNS pinning (report-only on/off, findings with device links, earlier findings folded away while off); ARP stalls (tracking chip, link to the setting that turns it on or off, incidents with duration and outcome).
- The host's parts: NIC (RPS state, lifetime and since-baseline drop counters, loss rate, reset baseline), diagnostic poller (running/stale/not installed with install commands), device performance (warnings, critical ones bold; rows labelled through `looseT(t, 'device.rows.<what>')`), IPv6 watch (clear/notice/exposed/stale/not installed, announcer table), host tuning (checks table; re-apply commands on drift).
- Messages written by other processes go through `translateDiagnostic()` / `translateOffers()`; host commands are shown verbatim, never translated.

### Events

| Item | Value |
|---|---|
| Files | `pages/events/EventsTab.tsx` |
| Reads | `useEventsQuery` → `GET /events` (polls every 60 s; `items`, `limit`) |
| Namespaces | `events`, `health` (message translation), `common` (search tips) |

The newest system events, one row each: what happened (translated by `translateDiagnostic`; a message without a translation is shown as it was recorded), when with seconds, the plain name of its source (`events.json` `sources`, the code's own name when it has none; `tests/test_event_sources.py` keeps the list whole), and Problem, Fixed or Change (`error`, `recovery`, `info`). **Show** keeps the problems with how they ended, or the changes; the search uses the tables' search syntax over the message, both names of the source and the kind. An empty state links to Health, and a note says when the list is cut at `limit`.

## Settings

System's Settings tab (`pages/settings/SettingsTab.tsx`): a row for each setting under five headings, with how it is now (`useSettingRows()`) and buttons that open what changes it. **Find a setting** keeps the rows whose name, heading or state has the text. Reads `useSettingsQuery` → `GET /settings`, plus the child alerts, upgrade, DNS version and local name queries. A setting that has a form is re-mounted (keyed on what it edits) after each save, so it shows what the server stored. Long explanations sit behind `MoreDetails`. All writes invalidate `settingsKeys.all`. Namespaces: `settings`, `nav` (the names), `common`.

The Rules page's Filters tab shares the query and `settings.json`.

| Heading and settings | Components (file) | Requests |
|---|---|---|
| You and this dashboard: Look, Your sign-in, Time zone, Alerts on children's devices | `LookSetting`, `SignInSetting` (`SecuritySettings.tsx`), `TimeZoneSetting` with `useDetectedTimeZone`, `ChildAlertsSetting` | `saveAdmin` → `PUT /settings/admin` `{admin_username, admin_password, current_password}` (long timeout; every change asks for the current password); `saveHousehold` → `PUT /settings/household` `{household_time_zone, optigate_hostname_prefix}`; `useTimeZones`; `useKidsAlertsQuery` → `GET /settings/kids-alerts`; `kidsAlertsApi.save` → `PUT /settings/kids-alerts` `{enabled, text, people}` |
| Backup and updates: Backup, OptiGate version, DNS server version | `BackupDownload`, `BackupRestore` (`DataSettings.tsx`), `UpdatesSetting`, `DnsVersionSetting` | `downloadBackup` → `POST /settings/backup` (`kind`, `admin_password`, `passphrase`; answers a ZIP, long); restore in two steps: `previewRestore` → `POST /settings/backup/restore/preview` (multipart `backup_file`, `passphrase`), a popup listing the integration switches it will flip (`useRestorePoints()`), then on Agree `restore` → `POST /settings/backup/restore` (the same fields plus `preview_token` and `admin_password` from the "Your admin password" field, which Restore needs before it is enabled; a wrong one shows on that field; long); `/updates` ([api.md](../dashboard/api.md)); `useDnsVersionsQuery` → `GET /dns/versions` (every 3 s while a switch runs, else every minute); `dnsVersionsApi.switchTo` → `POST /dns/versions/switch` `{version, from_source}` (confirmed in its own dialog); `dnsVersionsApi.check` → `POST /dns/versions/check` |
| Your home network: Home addresses, Look for new devices, Names for things at home, Help page for a device without internet, Certificate | `HomeAddressesSetting`, `DiscoverySetting` (`NetworkSettings.tsx`), `HomeNamesSetting`, `HelpPageSetting`, `CertificateSetting` (`SecuritySettings.tsx`) | `saveNetwork` → `PUT /settings/network` `{local_network, network_sweep_enabled, network_sweep_interval_minutes, arp_stall_detector_enabled, snat_enabled}`; `runSweep` → `POST /settings/network-sweep/run`; `/local-names`; `useRewriteStatusQuery` → `GET /settings/optigate-rewrite-status`; `regenerateCa` → `POST /settings/ca-cert/regenerate` `{ca_org, ca_common_name, admin_password}`; `uploadCa` → `POST /settings/ca-cert/upload` (multipart `ca_cert_file`, `ca_key_file`, `admin_password`); both forms ask for the admin password; download link `/ca-cert` |
| Many devices at once: Add devices from a file, Remove devices not seen for long | `ImportDevicesSetting`, `OldDevices`, `OldDevicesDays` (`DataSettings.tsx`) | `importDevices` → `POST /devices/import` (multipart `csv_file`, long); `saveStaleDays` → `PUT /settings/device-stale-days` `{device_stale_days}`; `cleanupStale` → `POST /devices/cleanup-stale` |
| For experts | `OwnAddressSetting`, `InterruptionsSetting` (`NetworkSettings.tsx`) | `saveNetwork` |
| Rules → Filters `/rules?tab=filters` (`FiltersTab.tsx`) | `SafeSearchCard` (`SafeSearchCard.tsx`; its header names who has their own choice and the engines left out), `FilterListsCard` (`FilterListsCard.tsx`, its own query; its header counts the lists that are on and says how many have a problem or no first download yet, or else the oldest update; a list's Skipped count opens its skipped lines by reason and its lines left out by `!#if`, `SkipDetails`; Custom answers from, `RewriteScopeChoice`), `CustomRulesCard` (`CustomRulesCard.tsx`, its own query: the lists without an address, with the count its header shows and how many of those are in a list turned off, a List choice when there are two or more, Check lists the lines the DNS server won't apply with their reasons, Save), `BlockedSiteCard` (`BlockedSiteCard.tsx`), `ResolverCard` (`ResolverCard.tsx`), `ProtectionsCard` (`ProtectionsCard.tsx`), `CheckName` (`components/CheckName.tsx`, last) | `saveFiltering` → `PUT /settings/filtering` `{safesearch_enabled, safesearch_engines, block_page_mode}` (Safe search and When a site is blocked each send only their own; a checkbox per SafeSearch engine under the switch; with no engines listed, the card says the list couldn't be read and leaves `safesearch_engines` out); `filterListsApi.add/setEnabled/remove/updateNow` → `/filter-lists`; `filterListsApi.setRewriteScope` → `PUT /filter-lists/rewrite-scope` `{scope}`; `saveResolver` → `PUT /settings/resolver` `{mode, forwarders, protocol, dnssec_validation}`; `saveProtections` → `PUT /settings/protections` `{aaaa_filter, rebinding, rebinding_allowed}`; `useDnsExplanation` → `GET /dns/explain` `{name, qtype, device \| client}` |

**Alerts on children's devices** (`ChildAlertsSetting.tsx`) has its own query, not `GET /settings`, and its writes invalidate `KIDS_ALERTS_INVALIDATE` (`api/endpoints/kidsAlerts.ts`: the alerts view, devices, users). Off: an info line and **Turn on alerts…**, which opens `TurnOnDialog`: what switching on means (Google's push service, the device must allow notifications, the lock screen, quiet during a lockout or pause) and a tick per person, with **I agree, turn on** disabled until someone is ticked. On: an On chip, the lock-screen text (`title` or `generic`, saved as soon as it changes, with the people who are on), who it is on for and how many devices, and **Turn off** (confirmed: every device's alerts are removed).

- **Look and time zone.** The look (System / Light / Dark through MUI's `useColorScheme`, per browser, not saved on the server). The time zone is saved alone. When the zone was never saved (`household_time_zone_unset`), the browser's zone is saved once in the background if the server's list has it, and the row says so until another zone is saved.
- **OptiGate version** (`UpdatesSetting.tsx`, anchor `#updates`) has its own query, `useUpdatesQuery` → `GET /updates`, every 3 s while an upgrade runs so it picks the step up again after the dashboard restarts. It shows the installed version (or that a development checkout is upgraded by hand, or that `setup.sh` hasn't installed the upgrade service), the newer release with its notes as plain text, its GitHub page and, when the release carries an APK, the reminder to sign and upload it; **Upgrade now** and **Go back** each open a dialog that asks for the admin password (at home only); **Check now** on the row, which says when the last check failed; the "Check for new versions" switch; the last job's step, detail and log tail.
- **Sign-in and certificate.** Admin username (no colon or control characters, the server's internal #118 rule, checked client-side too) and password (blank keeps the current one); a successful save updates the username in the auth store. CA certificate: current subject, expiry and fingerprint, download, regenerate (organization and common name, confirmed) and upload a cert + key pair (`FileField`s, confirmed).
- **Filters** (the Rules page's tab; every card is a `RuleFold`). SafeSearch and the blocked-site experience (`terminate` / `redirect`) share one Save. The Filter lists card lists the household's ad and tracker lists with their rule and skipped counts, last update and any error, turns each on or off, removes added ones, adds a list by address (optionally as an exception list), asks for an update now, and chooses whose custom answers apply (Custom answers from: your own lists or every list). DNS protections: the AAAA-filtering and rebinding switches and the exceptions box (one name per line; the server lower-cases, removes duplicates and sorts), one Save. Check a name (last): a name, a type (A, AAAA, HTTPS, MX, TXT) and who asks (a device, an IPv4 address, or a device OptiGate doesn't know); the answer shows the decision, the step, what decided it with its feature or its list lines, and what else matched.
- **Network.** Local network ranges, discovery sweep on/off and interval, ARP-stall detector, SNAT: each saves on its own. The sweep and SNAT need the home addresses, so while there are none, a row that is on says it does nothing yet; field errors land on `local_network` and `network_sweep_interval_minutes`. The discovery setting's Run now is disabled without a local network; it also shows whether the interception controller is up. DNS server version: what runs, the releases from 15.6.0 on with Bundled, Running, Built on this box and trust labels, Switch (or Use bundled) behind a confirmation that says DNS stops for a few seconds and, for any release but the bundled one, offers Build from source (off by default: builds it from Technitium's GitHub release tags instead of downloading it, several minutes), the switch's phase and the builder's last log lines, and Check for versions.
- **Help page.** The editable prefix before the fixed `.home` suffix, and whether that name answers now (its own request, `GET /settings/optigate-rewrite-status`): live, the DNS server down or the controller not running, or no `DASHBOARD_URL` address.
- **Devices.** CSV import; the stale-device age in days (blank turns it off and sends `null`), the matching devices and a confirmed cleanup.
- **Backup.** Its download offers a full backup (a passphrase of 12 or more characters, typed twice, encrypts its secrets) or a configuration-only one, and asks for the admin password again either way; the ZIP arrives as a Blob from a `POST` and is saved through a temporary link, then both secret fields are cleared. Field errors from the server (`passphrase`, `admin_password`) show under the fields. The restore form has an optional passphrase field; a missing or wrong passphrase is reported there and nothing is restored. A confirmed restore of a ZIP follows. A restore invalidates every query (an empty key), since a backup can change anything; the device CSV import and stale-device cleanup refresh settings, devices, people and Activity. If a restore changed the admin login the session is gone and the next request lands on the login page with the notice still showing.

## Sign-in and framework pages

| Page | File | Behavior | Tests |
|---|---|---|---|
| `LoginPage` | `spa/src/auth/LoginPage.tsx` | Username + password (both required before any request), translated server error (`auth.invalid_credentials`), then `navigate(safeNext(?next))`; title "Sign in to OptiGate" | `auth/LoginPage.test.tsx`, `e2e/shell.spec.ts` › "signing in and out" |
| `NotFoundPage` | `spa/src/pages/NotFoundPage.tsx` | Inside the shell (nav stays); link to `/home`; document title is just the app name | `e2e/shell.spec.ts` › "the shell passes accessibility checks in light and dark mode" |
| `RouteErrorPage` | `spa/src/pages/RouteErrorPage.tsx` | `errorElement` of the signed-in layout: a page that throws or a chunk that fails to load (typically a tab open across a deploy); logs the error to the console, reloads the tab by itself once for missing files (`pageFiles.ts`), and offers Reload | `pageFiles.test.ts` |

## Gotchas

- **The Health state sentences are keyed by data the server sends.** `health.json` `overview.states.<area>.<state>` must have every state `health_summary()` in `dashboard/services/health.py` can return; the unit test keeps its own copy of that list, so a new server state needs both the wording and the test list. Guard: `spa/src/pages/health/HealthTab.test.tsx` › "every state the server can send has wording".
- **Report reasons are translated client-side.** A reason added to `ACCESS_LOG_REASON_LABELS` in `dashboard/services/report.py` needs a label in `report.json` `reasons` (and `unapprovable` when it can't be approved), or the raw code shows. Guard: `tests/test_i18n_server_codes.py::test_every_report_reason_has_an_english_label`.
- **An "unapprovable" refusal is re-keyed into another namespace.** `useApprove` turns `report.approve.unapprovable` into the code `report:unapprovable.<reason>`, which `useServerText` resolves through i18next's `ns:key` syntax. Guard: `spa/src/pages/report/ActivityPage.test.tsx` › "a refusal shows its own reason".
- **A category over `max_scoped` can only block Everyone, and the client strips scoped ids before saving.** The server enforces the same rule; keep both. Guard: `spa/src/pages/categories/CategoryDetailPage.test.tsx` › "over the size limit: only "Block for Everyone", and nothing scoped is sent".
- **A Full-lockout schedule sends `category_ids: null`, not `[]`.** An empty list would erase the saved categories. Guard: `spa/src/pages/schedules/SchedulesPages.test.tsx` › "ticking Full lockout hides the categories and sends null; unticking brings them back (D16-1)".
- **The Sites tab still accepts the classic `?user_id=` / `?group_id=` / `?device_id=` links.** Old links and the classic "N assigned" counts use them; the page writes only `?target=`. Guard: `spa/src/pages/domains/SitesTab.test.tsx` › "a classic ?user_id= link loads the same filtered list".
- **A form saves only the fields it shows**. `PUT /settings/network`, `/filtering` and `/household` keep what is absent, so a page loaded earlier can't put another setting back. Guards: `spa/src/pages/settings/SettingsTab.test.tsx`, `tests/test_api_settings.py`.
- **The time-zone auto-detect runs only while `household_time_zone_unset` is true and only for a zone the server lists.** Otherwise a browser in another zone would overwrite the household zone. Guard: `SettingsTab.test.tsx`.
- **Paged site cards on detail pages keep their page in component state, not the URL.** A detail page has one URL for several cards, so a reload starts each card at page 1. Guard: `spa/src/pages/users/UserDetailPage.test.tsx` › "assigned sites paginate with their own state".
- **Invalidating `youtubeKeys.view` also refetches usage.** The usage key extends the view key and TanStack Query matches by prefix, so a write that lists only `view` refreshes both; listing `usage` as well (as the setup, key and settings cards do) is redundant but harmless.
- **`YouTubeKeyHelpPage` and `docs/features/youtube-api-key.md` describe the same steps.** The page's comment asks to keep them in step; the external URLs live in the `GOOGLE` constant so a translator can't change them. Guard: `YouTubeKeyHelpPage.test.tsx` › "opens Google in a new tab without handing over the opener".
