# Shared components, hooks and utilities

Reference for the admin SPA's building blocks: shared components, the table toolkit, forms, hooks, stores, date and i18n utilities, and test helpers, followed by a step-by-step recipe for adding a page. Read it before writing page code, so a new page reuses what exists instead of re-implementing it.

**Source:** `spa/src/components/`, `spa/src/components/shell/`, `spa/src/components/form/`, `spa/src/hooks/`, `spa/src/stores/`, `spa/src/auth/authStore.ts`, `spa/src/datetime/`, `spa/src/i18n/`, `spa/src/schedules/windowLabel.ts`, `spa/src/test/`, `spa/e2e/helpers.ts`
**Related:** [overview.md](overview.md), [pages.md](pages.md), [watch-app.md](watch-app.md), [../dashboard/api.md](../dashboard/api.md), [../testing/overview.md](../testing/overview.md)

## At a glance

- Components are plain MUI 9 (`sx`, `slotProps`, Grid `size`); every visible string comes from i18next, every icon is an explicitly imported Font Awesome SVG.
- Data flow in a page: `use…Query` → `QueryState` → `SectionCard` + `DataTable`; writes through `useActionMutation` (toast, field errors, invalidation) and `useConfirm` for anything destructive.
- `DataTable` sorts and filters client-side over the rows it is given, remembers the sort per `tableId` in `localStorage`, and supports row selection for a `BulkToolbar`.
- Server-paged lists keep `page`, `per_page`, `q` and filters in the URL through `useListParams`, with `SearchBox` and `PaginationBar`.
- Forms use React Hook Form with native `rules`; `RhfTextField` wires MUI's `inputRef`, `RhfCheckbox` binds a plain boolean field; `useServerFieldErrors` puts an API field error under its field instead of a toast.
- Zustand holds client state only: auth/CSRF (memory), UI preferences (`localStorage` key `og_ui`), the toast queue, the confirm dialog.
- Timestamps arrive in UTC and are shown in the household time zone (`useHouseholdZone`, `Timestamp`, `formatTimestamp`) in the browser's locale variant.
- Tests render through `renderWithRouter` / `renderPage` with MSW; an unmocked request fails the test.
- A component file may only export components (`react-refresh/only-export-components`); constants and helpers live in sibling `.ts` files (`accessSelection.ts`, `notFound.ts`, `repeatedNames.ts`, `scope.ts`, `tableSearch.ts`, `tableSort.ts`).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change table sorting rules | `compareSortValues()` in `spa/src/components/tableSort.ts` | `spa/src/components/tableSort.test.ts`, `DataTable.test.tsx` |
| Change the filter-box search syntax | `parseSearch()` / `matchesSearch()` in `spa/src/components/tableSearch.ts` | `tableSearch.test.ts`; `common.json` `status.search_tips` |
| Change what every action does after a write | `useActionMutation()` in `spa/src/hooks/useActionMutation.ts` | `spa/src/hooks/hooks.test.tsx` |
| Change toast timing or stacking | `Notifier` in `spa/src/components/Notifier.tsx`, `useNoticeStore` | `Notifier.test.tsx`; `expectNotice()` helpers in `spa/e2e/*.spec.ts` |
| Change the confirm dialog | `ConfirmDialog.tsx`, `confirmStore.ts`, `useConfirm.ts` | `ConfirmDialog.test.tsx` |
| Add a remembered UI preference | `useUiStore` in `spa/src/stores/uiStore.ts` | bump `version` if the shape changes; `spa/src/test/setup.ts` resets it |
| Add a sidebar badge | `NavPage.badge` in `spa/src/navigation.ts`, `badgeFor()` in `SideNav.tsx`, `Meta` in `spa/src/api/endpoints/meta.ts` | the `/meta` endpoint ([../dashboard/api.md](../dashboard/api.md)), `SideNav.test.tsx`, the `meta` default in `spa/src/test/msw/handlers.ts` |
| Change the Everyone/users/groups/devices selector | `AccessSelector.tsx` | `AccessSelector.test.tsx` |
| Change "Use a different schedule for now" | `ShiftModeForm.tsx` | `ShiftModeForm.test.tsx`, `schedules.json` `shift.*` |
| Change how dates or times are formatted | `spa/src/datetime/format.ts` (`formatTimestamp` …), `locale.ts` | `format.test.ts`, `locale.test.ts`; page tests asserting formatted times |
| Change schedule window or gap wording | `spa/src/schedules/windowLabel.ts` | `windowLabel.test.ts` |
| Change server-message translation | `serverMessageText()` in `spa/src/i18n/serverMessage.ts` (both hooks); the household zone in `useServerText()` (`spa/src/i18n/useServerText.ts`) | `useServerText.test.tsx`; the Watch app's `useWatchServerText` ([watch-app.md](watch-app.md)) |
| Change test providers or default mocks | `spa/src/test/renderWithProviders.tsx`, `spa/src/test/msw/handlers.ts`, `spa/src/test/setup.ts` | every test relying on the defaults |

## Shared components

All in `spa/src/components/` unless the path says otherwise.

| Component / export | Purpose | Key props |
|---|---|---|
| `AccessSelector` | The "Everyone + users + groups + devices" selection used by Domains, Always Allow, Categories, Schedules and YouTube approvals; loads options from `useEntityLookups()` (`GET /lookups/entities`) | `value: AccessSelection`, `onChange`, `variant: 'allow' \| 'block'` ("Everyone" vs "Block for Everyone" wording), `everyoneOnly?` (hides the pickers) |
| `EMPTY_ACCESS` (`accessSelection.ts`) | Nothing selected; the starting value for an `AccessSelector` | — |
| `repeatedNames(names)` (`repeatedNames.ts`) | The names that occur more than once, ignoring case: `PhoneAppPicker` and a child's Apps tab add the package to those | — |
| `ActiveOverrideCard` | "On a different schedule for now" on user and group pages, with Stop (`DELETE /schedule-overrides/<id>`) | `override: {id, schedule_name, expires_at}`, `name`, `invalidate: QueryKey[]` |
| `AppLink` | Every in-app link in page code, including links inside translations: the router's `Link` styled as an MUI link | `to` (router-relative, may carry `?query`/`#hash`), plus MUI `LinkProps` |
| `ItemLink` | An approved integration thing (channel, video, show) linked to its page on the service, in a new tab with `rel="noopener noreferrer"`. The template comes from `/meta` `admin_links` (the integration registry), the id is percent-encoded; plain text when there is no template or no id. Used by every YouTube and Crunchyroll card that names an approved thing, the person page's shows and Activity | `integration` (registry key), `kind`, `id`, children (the title, always drawn as text) |
| `BackLink` | "← Back to user Alex · ← All users": reads `?from=<kind>:<id>`, resolves it with `useOrigin()` (`GET /lookups/origin`), builds the target from `ORIGIN_PATH` (never from the query), hides a link to the current page | `listPath`, `listLabel` |
| `ModeChip`, `StatusChip`, types `DomainMode`, `StatusTone` (`badges.tsx`) | Domain mode chip (`splice` green, `bump` red, `trusted` grey) and status chip | `ModeChip`: `mode`; `StatusChip`: `tone: 'allowed' \| 'blocked' \| 'pending' \| 'neutral'`, `label`, `title?` |
| `AlwaysBlocked`, `HolidayNote`, `CategoryNames` | Parts of a page's "Schedules and blocks": the "Blocked at all times:" line, the holiday they are on today, and linked category names with a note on an empty one | `target`, `name`, `from`, `blocked`; `holiday`, `from`; `rows`, `from`, `suffix?` |
| `BrandMark` | The OptiGate shield image (`src/assets/optigate-mark.webp`), decorative (`alt=""`) | `size` (px) |
| `BulkToolbar` | `role="toolbar"` row above a selectable table; the count text is `aria-live` | `leading?` (always-enabled actions, e.g. Download), `children` (selection actions, disabled by the caller at 0), `countText` |
| `BusyButton` | Button for a slow action: spinner, `busyLabel`, disabled and `aria-busy` while running | `busy`, `busyLabel`, plus `ButtonProps` |
| `CheckName`, `CheckNameDialog`, `CheckNameStart` (`CheckName.tsx`) | Check a name: the DNS server's decision for a name and who asks, what decided it and the filter-list lines behind it (`GET /dns/explain`); `CheckName` under Rules → Filters, the dialog behind Activity's Why? | `CheckNameDialog`: `start: CheckNameStart \| null` (`name`, `who: {device} \| {client}`, `deviceName`), `onClose` |
| `ConfirmDialog` | The one MUI dialog behind `useConfirm()`; shows `points` as a list; no button takes the focus, so Enter never confirms; mounted once in `App.tsx` (and in `renderWithRouter`) | — |
| `CoverageGapsHint` | One `Hint` per person/group/device with uncovered schedule time, spans formatted with `gapLabel()` in the household zone plus the zone abbreviation | `gaps: CoverageGap[]`, `children: (spans, gap) => ReactNode` (the page supplies the sentence) |
| `DataTable`, `Column<T>` | Typed table with client-side sort, filter and selection ([Table toolkit](#table-toolkit)) | see below |
| `HalfTickCheckbox` | Ticks a whole list, half ticked while only some of it is; used by `DataTable` and `WaitingGroup` | `all`, `some`, `label`, `onChange` |
| `DownloadButton` | A link to an API file (CSV, ZIP) that the page fetches itself (`api/download.ts`: up to 3 tries when no answer comes, a percentage while it runs, a message if it fails) and saves; the browser's download manager is refused on a computer that doesn't trust the dashboard's certificate | `href` (path under `/api/v1`), `label` |
| `EntityPicker`, `PickerOption<Id>` | MUI Autocomplete for single or multiple choice: type-to-filter, keyboard navigation, chips; fine for household-sized lists (no virtualisation) | `options: {id, label}[]`, `label`, `placeholder?`, `emptyText?`, `loading?`, `disabled?`; `multiple: true` with `value: Id[]` / `onChange(Id[])`, or single with `value: Id \| null` / `onChange(Id \| null)` |
| `FileField` | File picker button with the chosen file's name; the hidden `<input type="file">` sits outside the button (axe `nested-interactive`) and keeps the label for tests | `label`, `accept`, `file`, `onChange(File \| null)`, `disabled?` |
| `FullPageSpinner` | Centered progress indicator labelled "Loading…" | — |
| `Hint`, `SectionCard` (`SectionCard.tsx`) | `Hint`: small secondary text (`Typography` props). `SectionCard`: outlined card with an `h2` title row; inside a `PhoneGroup` (`SectionNesting`) a plain part with an `h3` | `SectionCard`: `title`, `id?` (anchor), `actions?` (right of the title), `highlight?` (amber border), `children` |
| `MoreDetails` | "More details" / "Fewer details" toggle around long explanations (`aria-expanded`, `aria-controls`) | `children` |
| `NotFoundNotice`; `isNotFound()` (`notFound.ts`) | Detail page whose query 404'd: the server's message and a link back to the list; renders nothing otherwise. `isNotFound(query)` is the check | `query`, `listPath`, `listLabel` |
| `Notifier` | Shows queued notices one at a time as a filled `Alert` in a `Snackbar`; errors stay until closed, others close after 6 s, a success also at the next tap; text through `useServerText()` | — |
| `PaginationBar` | MUI `TablePagination`: asks for another page or page size (`PageChange`, page 1 again after a size change) | `info: PageInfo`, `onChange` (a list page passes `params.update`; `TargetSitesCard` its own state) |
| `PatternText` | A stored domain pattern as the admin typed it (`pattern_display`) plus a "regex" chip; the server does the wildcard/regex conversion | `display`, `isRegex` |
| `QueryState<T>` | Spinner while pending, then `children(data)`; an error `Alert` with Retry, above the loaded data when a refresh fails, so typed text stays | `query`, `children: (data: T) => ReactNode` |
| `AddToggle` | The button that opens an add form, Cancel while it is open | `label`, `adding`, `onChange` |
| `useUnsavedText(unsaved)` (`unsavedText.ts`) | Content of a `DialogButton` dialog says it holds unsent text; the dialog asks before it closes | `unsaved: boolean` |
| `PageTabs` | A long page's parts, one shown at a time. The address names the open one (`?tab=<id>`, other parameters kept, history replaced); without a name it is the tab whose `anchors` has the URL's `#hash` (then named in the address), else the first. An opened tab stays mounted in a hidden React `Activity`: typed text is kept and its effects and refreshes stop. A tab's `count` is also read out ("Today (5 waiting for you)"). On phones the tabs are swiped, without arrows. Use it with `useScrollToHash` | `label` (the tab list's name), `tabs: PageTab[]` (`id`, `label`, `count?`, `anchors?`, `content`) |
| `RememberedAccordion` | Collapsible section whose open state survives reloads (`uiStore.openSections[id]`) | `id` (stable storage key), `title`, `summary?` (one muted line beside the title), `badges?` (chips at the header's end), `anchor?` (the element id a `#hash` names), `heading?` (`h2` or `h3`, the default), `defaultOpen?`, `children` |
| `scopeText()` (`scope.ts`) | "Everyone", the names, or "Not granted to anyone yet" for an Always Allow scope | `(scope, everyone, nobody)` |
| `SearchBox` | Server-side search form (`role="search"`): submits on Enter or Search, Clear when a query is active; follows `initial` when the address changes (Back) | `initial`, `placeholder` (also the `aria-label`), `onSearch(q)` (usually `params.update({ q })`) |
| `ShiftModeForm` | Puts someone on a different schedule for now (`POST /schedule-overrides`). The minutes and the end time are one choice (`ShiftEnd`, `shiftEnd.ts`): picking a quick button (30 min to rest of day) or typing minutes fills the clock with when that is, in the household zone, and typing a time empties the minutes. Minutes are sent as minutes; "rest of day" sends `until_time: "00:00"`, midnight, not 24 hours. "Until it next starts by itself" sends neither | `target?` (`user:<id>` / `group:<id>` / `device:<id>`), `targetOptions?` (shows a required who-picker), `schedules: {id, name}[]`, `invalidate` |
| `Timestamp` | `<time dateTime={utc}>` showing `formatTimestamp()` in the household zone | `value`, `seconds?`, `empty?` (default "—") |
| `TimeRangePicker` | A period select with the server's presets and "Choose dates", whose From and To are `datetime-local` fields in the household zone, labelled with its abbreviation; says what is wrong with a custom range under To. The page owns the state and the Apply button | `period: TimePeriod` (the server's `period`), `value: PeriodChoice`, `onChange` |
| `periodChoiceOf`, `periodSearch`, `periodProblem`, `usePeriodLabel`, `useBarAxis` (`timeRange.ts`) | A server period as the picker's `{range, from, to}`; the URL params for a choice (none for the default preset); the server's checks on a custom range, run before Apply; "Last 24 hours" or a custom range's start and end; a chart's x axis over a period's bars (short labels on the axis, start and end in the tooltip) | — |
| `RhfTextField` (`form/RhfTextField.tsx`) | MUI `TextField` bound to React Hook Form ([Forms](#forms)) | `name`, `control`, `rules?`, plus `TextFieldProps` |
| `RhfCheckbox` (`form/RhfCheckbox.tsx`) | A labelled checkbox bound to a boolean form field; use it for every plain one (a checkbox that asks first keeps its own `Controller`) | `name`, `control`, `label`, `title?` |
| `ShowFields`; `NO_SHOW`, `SHOW_FIELD_NAMES`, `showInput()` (`showForm.ts`) | Which Crunchyroll show to approve: a picker of shows on record (only when there are some), "or", the URL and the name. The person's Shows card and the Crunchyroll page's approve card share it, and both invalidate `CRUNCHYROLL_INVALIDATE` | `control`, `known: Show[]`, `pickerLabel`, `pickerEmpty` |
| `useTargetOptions(allLabel)` | "Everyone" then every person, group and device as `kind:id` picker options, for the Domains and Report filters; `loading` until `useEntityLookups()` answers | — |

### Shell components

In `spa/src/components/shell/`.

| Component / export | Purpose | Key props |
|---|---|---|
| `AppShell` | Layout route: `TopBar`, `SideNav`, `BottomBar` on phones, and `<main>` with `InterceptionOffBanner` and `SafetyFindingsBanner` (except on Home, which has its own Alerts card, and on the Alerts page) above the routed page; permanent drawer at `md` and up, temporary drawer on phones. Sets `--og-bottom-bar`, the height sticky elements keep clear (`STICKY_BOTTOM` in `components/scrollClearance.ts`) | — |
| `InterceptionOffBanner` | A warning bar on every page while interception is turned off from the dashboard (`/meta`'s `interception_off`): until when, or until it's turned back on, with **Open Health** linking to the switch. Renders nothing while on | — |
| `SafetyFindingsBanner` | A bar per phone with safety alerts nobody opened (`/meta`'s `safety_findings`), on every page but Home and Alerts; each links to the child's alerts on the Alerts page | — |
| `TopBar` | Fixed app bar: brand mark, page title from the deepest route `handle.titleKey`, Sign out; sets `document.title` | — |
| `SideNav` | Renders `NAV_ITEMS`: pages and groups (open state in `uiStore.openNavGroups`, open by default when the current page is inside, or when the group has `startsOpen`, as Integrations does), badges (Home's count of what waits, "!" for Health, YouTube and integration folders) with a secondary line explaining the "!", collapse toggle | `variant: 'permanent' \| 'temporary'`, `open`, `onClose` |
| `BottomBar` | Phones: `BOTTOM_BAR`'s daily pages (Home with its count, and Activity, marked on every page of its group) and **More**, which opens the drawer and carries Health's "!" | `onMore` |
| `NavLinkTarget` | The element `ListItemButton` renders: a router `Link` to the item's `to`, `aria-current="page"` on the pages under its address and `"true"` on a detail page with another one (`/schedules/3` is one of Rules') | `item: NavPage`, `to` (only so MUI treats it as a link) |
| `useHealthAlert()`, `useFolderRequestText()`, `useRequestAlerts()` (`navAlerts.ts`) | From `/meta`: Health's red "N things need fixing" when `interception_down` or `health_problems`, amber "N things worth a look" for `health_warnings`, else `null`; an integration folder's "N requests waiting"; and the lines the Integrations group shows | — |
| `useNavLabel()`, `useRouteTitleKey()` (`useNavLabel.ts`) | A page's label, an integration folder's own included; the current page's title key | — |
| `DRAWER_WIDTH` (240), `DRAWER_COLLAPSED_WIDTH` (72) (`constants.ts`) | Drawer widths, in their own module so `AppShell` and `SideNav` don't import each other | — |

### Page-level helpers

Not in `components/`: helpers that live in a page folder. The first rows are imported by more than one page; check here before writing a new one.

| Export | File | Used by |
|---|---|---|
| `RegexCheckbox` | `spa/src/pages/domains/RegexCheckbox.tsx` | Domains add form, Always Allow, allowlist entry page, category detail |
| `NotFoundNotice` (Domains wrapper with the Domains list link) | `spa/src/pages/domains/DomainDetailPage.tsx` | Domain detail, allowlist entry and group pages |
| `TimeZoneSelect` | `spa/src/pages/schedules/TimeZoneSelect.tsx` | Schedules add/detail, System > Settings time zone (native select over `GET /lookups/time-zones`) |
| `WindowEditor` | `spa/src/pages/schedules/WindowEditor.tsx` | Schedules add and detail (`useFieldArray` over `windows`, 1 to 20 rows) |
| `ScheduleFlags`, `Gaps` (the module also exports `WindowLines`, used only by the list) | `spa/src/pages/schedules/SchedulesTab.tsx` | Schedules list and schedule detail |
| `AssignmentPicker` | `spa/src/pages/devices/AssignmentPicker.tsx` | New on the network, Add a device, device detail |
| `deviceStatus()` | `spa/src/pages/devices/status.ts` | Devices roster |
| `CardTitle`, `CommandLine`, `RICH`, `formatAge()`, `formatDuration()` | `spa/src/pages/health/` | System's Health tab |
| `ListRow`, `ListRows` | `spa/src/components/rows/ListRow.tsx` | One line of a list on most pages: what it is, and its buttons beside it, or under it on a phone |
| `PartsRow` | `spa/src/components/rows/PartsRow.tsx` | On `ListRow`: how a thing stands, and buttons that open its parts under it, one at a time; a link's #hash opens the first (System's Health and Settings tabs) |
| `ChangeRow` | `spa/src/components/rows/ChangeRow.tsx` | On `PartsRow`: one setting, how it is now, and a Change button |
| `SwitchRow` | `spa/src/components/rows/SwitchRow.tsx` | On `ChangeRow`: a setting that is on or off |
| `DeleteRow` | `spa/src/components/rows/DeleteRow.tsx` | On `ListRow`: deletes a child, device or group, after asking (a `Deletion`, `hooks/useAskToDelete.ts`) |
| `MoreMenu` | `spa/src/components/MoreMenu.tsx` | The ⋮ menu beside the name on a child's, device's or group's page; has the same `Deletion` |
| `Subsection` | `spa/src/pages/settings/Subsection.tsx` | Rules' Filters tab |
| `useApprove()`, `REPORT_INVALIDATE` | `spa/src/pages/report/useApprove.ts` | Activity, Home |
| `useDomainFilter()` | `spa/src/pages/domains/useDomainFilter.ts` | Domains list |

## Table toolkit

### DataTable

`DataTable<T>` (`spa/src/components/DataTable.tsx`) is the one table component every list uses (it began as a port of the classic interface's table engine).

| Prop | Meaning |
|---|---|
| `tableId` | Stable id; the sort is saved under it in `uiStore.tableSorts` (persisted in `localStorage`) |
| `columns: Column<T>[]` | Column definitions (below) |
| `rows`, `getRowId(row)` | The rows to show and a unique id per row (React key and selection) |
| `emptyText` | Shown in one italic row when nothing is visible |
| `ariaLabel` | The table's accessible name |
| `selectable?`, `selected?`, `onSelectedChange?` | Checkbox column; select-all selects every visible (filtered) row and shows indeterminate when some are checked |
| `filterText?` | Client-side filter in the [search syntax](#table-search-syntax), matched against columns that define `filterValue` |
| `virtual?` | For a table that can be very long: draw only the rows near the screen (`@tanstack/react-virtual`'s `useWindowVirtualizer`, window scrolling, `usePageOffsetTop()` for the body's offset), with `aria-rowcount` / `aria-rowindex` so screen readers still know the size. Every row is still loaded, sorted, filtered and selectable. Used by the YouTube page's approved channels and videos tables |

| `Column<T>` field | Meaning |
|---|---|
| `id`, `header`, `cell(row)` | Identity, header text (`''` for the actions), cell renderer |
| `sortKind?: 'text' \| 'num' \| 'date' \| 'ip'` and `sortValue?(row)` | Both are needed for the column to be sortable |
| `filterValue?(row)` | Text the filter box searches |
| `align?`, `nowrap?` | Cell alignment; keep the cell on one line |

Clicking a sortable header sorts ascending, a second click descending. Sorting and filtering apply only to the rows passed in, so a server-paged list sorts within its current page. The table scrolls horizontally inside its container when it is too wide for the page.

On a phone (`usePhoneLayout()`, below the `md` breakpoint) each row is a card (`tableCards.ts`): the first column is the card's name, every other cell a "header  value" line, a cell that renders nothing is left out, and a column with an empty header (the actions) takes the full width. It is still one `<table>` with explicit roles, without a header row, so a spec counts rows in `tbody`. `TableCardControls` stands in for the header: Select all, and Sort by for five rows or more. So put the column that names the row first.

### Table search syntax

`parseSearch(input)` turns filter-box text into a `SearchQuery` (an OR of AND-groups); `matchesSearch(query, fields)` tests one row's searchable texts. Matching is case-insensitive substring matching in any column.

| Input | Meaning | Example |
|---|---|---|
| Several words | All must match, each in any column, in any order | `arp_stall 192.0.2.10` |
| `OR` (capitals) or `\|` between words | Either side may match | `.200 OR .201` |
| `"quoted phrase"` | The words together, in order (an unclosed quote still counts as a phrase) | `"send counter"` |
| `-word` or `-"phrase"` | Rows containing it are left out (a lone `-` is an ordinary word) | `192.0.2.10 -technitium_sync` |
| Empty input or a stray `OR` | Matches everything | — |

Lower-case `or` is just a word. The same tips are shown under the Users and Events filter boxes (`common.json` `status.search_tips`).

### Sorting rules

`compareSortValues(a, b, kind, direction)` in `spa/src/components/tableSort.ts`:

- Missing values (`null`, `undefined`, and the strings `''`, `—`, `-`, `never` in any case) sort last in both directions.
- `text`: case-insensitive `localeCompare`.
- `num`: a number value, or the first number in the text ("10 assigned").
- `date`: `Date.parse` of an ISO-8601 UTC string.
- `ip`: dotted quad compared numerically (`192.0.2.9` before `192.0.2.12`).
- A value that doesn't parse for its kind sorts after parsed ones.

### Lists, search and paging

- `useListParams()` ([Hooks](#hooks)) keeps list state in the URL so reload, back/forward and shared links keep it.
- `SearchBox` and `PaginationBar` write through `params.update()`. Pages show the paging bar only when `page.total` exceeds the smallest of `page.per_page_options`, and a second one below the table when there is more than one page.
- `BulkToolbar` + a selectable `DataTable` + `useConfirm()` make the bulk pattern; list cards are keyed on the filter, search and page, so the selection resets when they change.

## Forms

- React Hook Form with native `rules` (no schema library); the server stays authoritative and its field errors are mapped back.
- MUI's `TextField` puts `ref` on its root `<div>`, but React Hook Form's `ref` must reach the `<input>` (focus on error). `RhfTextField` passes it as `inputRef`; use it for every text field. Its props: `name: Path<T>`, `control`, `rules?`, and any `TextFieldProps` (`select` with `MenuItem` children works too); it shows `fieldState.error.message`, else `helperText`.
- Non-text controls (checkboxes, pickers, `AccessSelector`, `WindowEditor`, a select built by hand) go through `Controller`; pass `inputRef={ref}` when the rendered control is a `TextField`. `LoginPage` uses `register()` and passes `inputRef` itself.
- `useServerFieldErrors(form.setError, ['field', …])` returns an `(error) => boolean` handler for `useActionMutation`'s `onError`: when the `ApiError` names one of the listed fields it sets a `server` error with the translated message on that field (focused) and returns `true`, so no toast is shown; any other error returns `false` and is toasted.
- Forms set `noValidate` and repeat the server's simple rules client-side (a username pattern, required fields) so obvious mistakes never reach the API.
- After success, reset to the defaults in `onSuccess` (`form.reset(defaults)`). A form that must show what the server stored after saving is keyed on the server data so it re-mounts (Settings frames). On a detail page each form is keyed on what it edits, not only on the record id: a page opened again starts from the answer it had before, and a form keyed on the id alone keeps showing, and saves, that old answer. A form with one piece of state uses `useStateWhile(stored, …)` instead, which keeps the rest of the row. Where a remount could take text being typed (the device settings, the custom rules), `useForm` gets `values` with `resetOptions: { keepDirtyValues: true }`: untouched fields follow the server, changed ones stay. `test/NewerAnswer.tsx` gives a component a second answer in a test.

## Hooks

| Hook | File | Returns / does |
|---|---|---|
| `useActionMutation<TVars, TResult>({ mutationFn, invalidate?, onSuccess?, onError? })` | `spa/src/hooks/useActionMutation.ts` | A TanStack mutation typed with `ApiError`. On success: toasts `result.notice`, then calls `onSuccess(result, vars)`. On error: calls `onError(error, vars)`; when it doesn't return `true`, toasts the error. On settle (success or failure): invalidates every key in `invalidate` plus `metaKeys.all` (nav badges). `mutationDefaults` (`spa/src/api/queryClient.ts`) drops every finished mutation from the cache once nothing observes it, so a password sent or a private key returned doesn't stay; reset the mutation when its dialog closes |
| `useConfirm()` | `spa/src/hooks/useConfirm.ts` | `(options) => Promise<boolean>`; options `{ points? (lines listed under the body: an integration's on/off popup), title? (default "Are you sure?"), body, confirmLabel? (default "Continue"), destructive? (default true: red button) }`. A UX guard only; the server still checks |
| `useListParams()` | `spa/src/hooks/useListParams.ts` | `{ page, perPage, q, get(name), update(changes) }` from the URL. `page` falls back to 1; `perPage` is `undefined` when absent (server default). `update()` merges, deletes keys set to `null`/`undefined`/`''`, resets `page` unless it is part of the change, and pushes a history entry |
| `useServerFieldErrors(setError, fields)` | `spa/src/hooks/useServerFieldErrors.ts` | See [Forms](#forms) |
| `useStateWhile(subject, initial)` | `spa/src/hooks/useStateWhile.ts` | `useState` that starts again from `initial` when `subject` (a string) changes; a `key` would reset the whole component |
| `useScrollToHash(loaded)` | `spa/src/hooks/useScrollToHash.ts` | Scrolls to the element the URL's `#hash` names once `loaded` is true (a heading on System, Activity's `#dns-activity`, the phone setup guide's `#fix`) |
| `usePhoneLayout()` | `spa/src/components/usePhoneLayout.ts` | True below the `md` breakpoint, where the bottom bar shows and tables are cards |
| `usePageOffsetTop()` | `spa/src/hooks/usePageOffsetTop.ts` | `[ref, top]`: how far down the page an element starts, re-measured (with a `ResizeObserver`) when anything above it changes height. A list that scrolls with the window and draws only the rows near the screen needs it (`DataTable`'s `virtual` mode, the Watch app's `VirtualVideoGrid`) |
| `useHouseholdZone()` | `spa/src/datetime/useHouseholdZone.ts` | `household_time_zone` from `GET /meta`, `'UTC'` until it loads |
| `useServerText()` | `spa/src/i18n/useServerText.ts` | A translator for server messages ([i18n utilities](#i18n-utilities)) |
| `useHealthAlert()`, `useFolderRequestText()`, `useRequestAlerts()` | `spa/src/components/shell/navAlerts.ts` | See [Shell components](#shell-components) |
| `useMetaQuery()`, `useEntityLookups()`, `useTimeZones()`, `useOrigin(from)` | `spa/src/api/endpoints/meta.ts`, `lookups.ts` | Shared reads: nav badges and household zone (polled every 30 s, signed in only); users/groups/devices for pickers; time-zone list; back-link origin |

## Stores

| Store | File | State and actions | Notes |
|---|---|---|---|
| `useAuthStore` | `spa/src/auth/authStore.ts` | `status`, `username`, `csrfToken`; `setSession(session)`, `markSignedOut()` | Memory only. Importing the module calls `configureAuth()` so the Axios client can read the token and react to a 401 |
| `useUiStore` | `spa/src/stores/uiStore.ts` | `sidebarCollapsed`, `openNavGroups`, `tableSorts`, `openSections`; `toggleSidebar()`, `setNavGroupOpen(group, open)`, `setTableSort(tableId, sort)`, `setSectionOpen(id, open)` | Zustand `persist`, key `og_ui`, `version: 1`, storage `safeJSONStorage`. Display preferences only, never app data |
| `useNoticeStore`; `pushNotice(notice)` | `spa/src/stores/noticeStore.ts` | `queue: QueuedNotice[]` (a `Notice` plus an id); `push`, `dismiss(id)` | `pushNotice` is for code outside React (mutation callbacks) |
| `useConfirmStore` | `spa/src/stores/confirmStore.ts` | `request` (title, body, confirmLabel, destructive, resolve) or `null`; `open(request) → Promise<boolean>`, `close(ok)` | Opening a second prompt resolves the first with `false` |
| `safeJSONStorage` | `spa/src/stores/safeStorage.ts` | `createJSONStorage` over `localStorage` with every call in try/catch | Private windows and disabled storage lose the preference, never the page |

Server data never goes into a store; it lives in the TanStack Query cache.

## Date, time and number utilities

The API sends ISO-8601 UTC strings. Formatting uses Luxon with `Settings.defaultLocale` set from `formattingLocale()` (the browser's own variant of the UI language), so en-US shows `10/02/2026, 4:00 PM` and en-GB `02/10/2026, 16:00`. All helpers replace Intl's narrow no-break spaces with plain spaces.

| Function | File | Result |
|---|---|---|
| `formatTimestamp(iso, zone, { seconds? })` | `spa/src/datetime/format.ts` | "10/02/2026, 4:00 PM EDT" in `zone`; `''` for null/empty; the raw input when it doesn't parse (never hide data) |
| `formatBarStart(iso, unit, zone, withDate?)` | same | A chart bar's start: "10/09" for a day, "3 PM" for an hour, "3:05 PM" for 5 minutes; `withDate` adds the day to the last two |
| `formatSpan(startIso, endIso, zone)` | same | "10/09/2026, 9:00 AM – 3:00 PM EDT"; the end keeps its date when it is another day |
| `differentDays(firstIso, secondIso, zone)` | same | Whether two moments fall on different days in `zone` |
| `formatClock(hhmm)` | same | A wall-clock "HH:MM" in the locale ("6:00 PM"); the input if invalid |
| `formatTimeIn(dateTime)` | same | A Luxon `DateTime`'s time in the locale |
| `zoneAbbreviation(zone, at?)` | same | "EDT", for headers like "Time (EDT)" |
| `elapsedSeconds(startIso, endIso)` | same | Whole seconds between two timestamps; `null` while `endIso` is null |
| `formattingLocale(uiLanguage)` | `spa/src/datetime/locale.ts` | The first `navigator.languages` tag with the UI language's base, else the UI language |
| `useHouseholdZone()` | `spa/src/datetime/useHouseholdZone.ts` | The household zone from `/meta` |
| `Timestamp` | `spa/src/components/Timestamp.tsx` | Component form of `formatTimestamp` |
| `formatNumber(value)` | `spa/src/i18n/formatNumber.ts` | `Intl.NumberFormat` in the UI language (YouTube usage figures) |

### Schedule labels

`spa/src/schedules/windowLabel.ts` (ports of the server's day formatting and coverage wording):

| Function | Result |
|---|---|
| `formatDays(days, everyDay, through)` | "Every day" for all seven; runs of three or more days collapse to a range ("Mon–Thu"); others are listed ("Sat, Sun"); short weekday names in the UI locale |
| `windowLabel(window, everyDay, allDay)` | "Mon–Thu 3:00 PM–8:30 PM", or "Sat all day" when start equals end |
| `gapLabel(startIso, endIso, zone)` | One coverage gap in `zone`: "Tue 8:00 PM–8:30 PM"; a gap into another day names both days, except one ending at the next midnight |

Every page draws a schedule the same way, from these:

| Export | File | Purpose |
|---|---|---|
| `useScheduleColumns(from?)` | `schedules/scheduleColumns.tsx` | `{name, when, appliesTo, now}` `Column`s for a `ScheduleRow` table; a page adds its own (the category page's Remove) |
| `useViaLabel(target)` | `schedules/scheduleColumns.tsx` | the "Applies through" wording for a `ScheduleVia` ("Assigned to them" / "to the group" / "to this device", "Device X", "Their person, X", "Their group, X") |
| `ScheduleName`, `ScheduleFlags`, `ScheduleWhen`, `ScheduleTargets`, `NowMarker` | `schedules/ScheduleCells.tsx` | the cells: linked name with Full lockout / Fallback chips; windows plus zone; "Everyone" or the linked people, groups and devices; "Active now" (or a page's own label) with "until" (`Timestamp`) and a shifted note |
| `scheduleHref`, `categoryHref`, `ReachTarget` | `schedules/links.ts` | links that carry `?from=` |

## i18n utilities

| Export | File | Use |
|---|---|---|
| default `i18n`, `resources`, `defaultNS`, `supportedLanguages` | `spa/src/i18n/index.ts` | The admin app's initialisation with every namespace (`src/main.tsx`); `resources` also types `t()` |
| default `i18n` | `spa/src/i18n/kidsPages.ts` | The Kids Dashboard's and the Watch page's initialisation (`common`, `kids`, `watch`, `server`): the admin namespaces are about 170 KB they never read |
| `initI18n(namespaces)`, `withFolderSection(base, name)` | `spa/src/i18n/init.ts` | The shared i18next set-up both call: the given namespaces plus every integration folder's text, Luxon's locale |
| `CustomTypeOptions` augmentation | `spa/src/i18n/i18next.d.ts` | Makes `t()` keys and namespaces type-checked from `resources.en` |
| `useServerText()` → `translate(msg)` | `spa/src/i18n/useServerText.ts` | `msg` is a `ServerMessage` (`code`, `text?` or `message?`, `params?`, `followup?`) — a `Notice` or an `ApiError`. Looks up `code` in the `server` namespace with the trimmed English text as the default; a param named `*_at` holding a UTC timestamp is shown in the household zone; a `followup` is translated and appended |
| `looseT(t, key, fallback, options?)` | `spa/src/i18n/looseT.ts` | For a key built from data that might have a translation (a device-performance row label, a mode name): shows `fallback` instead of failing to compile |
| `translateDiagnostic(t, message)`, `translateOffers(t, offers)` | `spa/src/i18n/translateDiagnostic.ts` | Localise a diagnostic sentence written by another process through `diagnosticPatterns.json`; named groups become placeholders, a group named `message` is translated recursively; unknown text is returned unchanged. `t` must be the `health` namespace's. `translateOffers` handles the IPv6 "Offers" cell part by part |

Inline markup in translations is mapped with `<Trans t={t} i18nKey="…" components={{ strong: <strong />, a: <AppLink to="/domains" /> }} />`; each area keeps its allowed tags in a `RICH` object. Never render translation output as HTML.

## Test utilities

| Export | File | What it does |
|---|---|---|
| setup | `spa/src/test/setup.ts` | Loads jest-dom matchers, i18n and the auth store; starts the MSW server with `onUnhandledRequest: 'error'`; after each test runs Testing Library `cleanup()` (Vitest globals are off), resets MSW handlers, resets the auth, notice, confirm and UI stores to their initial state and clears `localStorage`; fails a test that sent a change the server would refuse (not JSON or multipart, other than a bodyless `DELETE`) |
| `server` | `spa/src/test/msw/server.ts` | `setupServer(...handlers)`; add per-test handlers with `server.use(http.get(…), …)` |
| `handlers`, `session`, `meta` | `spa/src/test/msw/handlers.ts` | Defaults every test gets: `GET /api/v1/auth/session` (a signed-in `admin` with CSRF token `test-csrf`), `GET /api/v1/meta` (all counts 0, a fixed non-UTC `household_time_zone` so tests see real conversions), empty `GET /api/v1/lookups/entities`, two zones from `GET /api/v1/lookups/time-zones`, `null` from `GET /api/v1/lookups/origin` |
| `makeTestQueryClient()` | `spa/src/test/renderWithProviders.tsx` | A fresh `QueryClient` with no retries and `staleTime: 0` |
| `renderWithRouter(routes, initialEntry = '/', { signedIn = true })` | same | Renders routes in a memory router with every app provider (query client, theme, `Notifier`, `ConfirmDialog`); signs the auth store in by default; returns Testing Library utils plus `router` and `queryClient` |
| `renderPage(element, { path = '/', pattern? })` | same | One page component at a URL; `pattern` supplies route params (`/users/:userId`) |
| `renderWatch(element)` | `spa/src/test/renderWatch.tsx` | The Watch app's providers only: query client and theme, no router, no admin session |
| `expectNoA11yViolations(page)` | `spa/e2e/helpers.ts` | axe (`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`) must report nothing; failures name the offending elements |
| `apiPost(page, path, body)` | same | Seeds data through the API as the signed-in admin, with the CSRF token from `/api/v1/auth/session` |
| `runTag(testInfo)` | same | A label for what one attempt creates: the project name plus six random digits, so a retry or a second run never collides |
| `seed(page, what, tag)` | same | Asks `dashboard/e2e_server.py` for rows the API can't create (`report`, `old-device`), under that label |
| `E2E_USER`, `E2E_PASSWORD` | same | The e2e-only credentials `dashboard/e2e_server.py` bootstraps |

Conventions in the unit tests:

- Assert on what a user sees and does (`getByRole`, `getByLabelText`, `userEvent`), and on the request actually sent: capture `await request.json()` inside the MSW handler and compare it.
- A test that would send an unexpected request fails instead of passing silently; tests rely on that to prove "nothing was sent" (cancelled confirms, client-side validation).
- jsdom has no `matchMedia`, so `AppShell` renders its phone layout in tests.
- Vitest runs with `restoreMocks: true` and a 15 s timeout (MUI forms driven by `userEvent` under coverage are slow).

## Adding a new page

The example is a hypothetical `widgets` area; substitute real names.

1. **API first.** The JSON endpoints exist in `dashboard/webapi/` with logic in `dashboard/services/` and pytest contract tests ([../dashboard/api.md](../dashboard/api.md), [../dashboard/services.md](../dashboard/services.md)). Every message `code` they can return has English text in `spa/src/i18n/locales/en/server.json` (`tests/test_i18n_server_codes.py`).
2. **Endpoint module** `spa/src/api/endpoints/widgets.ts`: snake_case types matching the JSON, a key factory rooted at one prefix, query hooks, and a mutation object returning `NoticeResponse`. Writes send a JSON body (`{}` when empty); slow calls pass `{ timeout: LONG_TIMEOUT_MS }`.

   ```ts
   export const widgetKeys = {
     all: ['widgets'] as const,
     list: () => [...widgetKeys.all, 'list'] as const,
     detail: (id: number) => [...widgetKeys.all, 'detail', id] as const,
   };

   export function useWidgetsQuery() {
     return useQuery({
       queryKey: widgetKeys.list(),
       queryFn: async () => (await api.get<WidgetsResponse>('/widgets')).data,
     });
   }

   export const widgetsApi = {
     create: async (input: NewWidget) => (await api.post<NoticeResponse>('/widgets', input)).data,
     remove: async (id: number) =>
       (await api.delete<NoticeResponse>(`/widgets/${String(id)}`)).data,
   };
   ```

3. **Invalidation list** in `spa/src/pages/widgets/shared.tsx` (`WIDGET_INVALIDATE = [widgetKeys.all, …]`), including any other area whose screens show widget data, and a `RICH` map if translations carry markup.
4. **Page component** `spa/src/pages/widgets/WidgetsPage.tsx`, a named export: `useTranslation('widgets')`; `QueryState` around the query; `SectionCard` cards; `DataTable` with a unique `tableId`; forms with `useForm` + `RhfTextField` + `useServerFieldErrors`; writes with `useActionMutation({ mutationFn, invalidate: WIDGET_INVALIDATE, onError })`; `useConfirm()` before anything destructive; `AppLink` for links to other areas. A detail page adds `BackLink` and `NotFoundNotice` and keys its cards on the record id.
5. **Route** in `spa/src/router.tsx`, inside the `AppShell` children and before `*`:

   ```tsx
   page('widgets', 'widgets', () => import('./pages/widgets/WidgetsPage'), 'WidgetsPage'),
   ```

6. **Navigation.** Add `'widgets'` to `NavKey` and a page to its group in `NAV_ITEMS` in `spa/src/navigation.ts` (`to`, an optional `badge`; a top-level page also needs an `icon` from `@fortawesome/free-solid-svg-icons`). Home's search finds it by its title. Add the label to `nav.json` (`"widgets": "Widgets"`).
7. **i18n namespace.** Create `spa/src/i18n/locales/en/widgets.json`, import it in `spa/src/i18n/index.ts` and add it to `resources.en` (and to `kidsPages.ts` only if a kids' page uses it); `i18next.d.ts` types the keys from there, so `t('widgets:…')` is checked at compile time. Plurals use `_one` / `_other`; keys built from data go through `looseT()`.
8. **Unit tests** `spa/src/pages/widgets/WidgetsPage.test.tsx`: mock each endpoint with `server.use(http.get('/api/v1/widgets', () => HttpResponse.json(…)))`, render with `renderPage(<WidgetsPage />)` (or `renderPage(<WidgetDetailPage />, { path: '/widgets/3', pattern: '/widgets/:widgetId' })`), drive it with `userEvent`, and assert both the screen and the captured request bodies. Cover every behavior: confirms (and that cancelling sends nothing), field errors landing on their fields, empty states, 404s.
9. **e2e spec** `spa/e2e/widgets.spec.ts`: reach the page through the sidebar (`page.goto('no-such-page')`, `openMenu(page, isMobile)`, open the page's group, click its link); create data through the UI or `apiPost()`, or add a `seed_widgets(tag)` to `dashboard/e2e_server.py` and `_ON_REQUEST_SEEDS` and call it with `seed()` for rows the API can't create; call `expectNoA11yViolations(page)` on each screen; close toasts before axe runs; name test data with `runTag(testInfo)` because desktop, phone and a retry all share one database; then repeat the spec (`--repeat-each=10`) before pushing. See [Keeping the e2e suite reliable](../testing/overview.md#keeping-the-e2e-suite-reliable).
10. **Docs**: the route in [pages.md](pages.md); endpoints in [../dashboard/api.md](../dashboard/api.md).
11. **Verify**:

    ```bash
    cd spa
    yarn verify
    yarn e2e
    cd ..
    pytest
    ```

## Gotchas

- **`DataTable` sorts and filters only the rows it is given.** On a server-paged list that is one page; global ordering or search must come from the server (`?q`). Guard: `spa/src/components/DataTable.test.tsx` › "sorts by a column, toggles direction, and keeps missing values last".
- **`tableId` is a persistent storage key.** Reusing one for two different tables makes them share a saved sort, and renaming it drops every browser's saved sort. Guard: `DataTable.test.tsx` › "remembers the sort per table id across re-renders".
- **The strings `-`, `—` and `never` count as missing values in any sort.** A real value spelled that way always sorts last. Guard: `spa/src/components/tableSort.test.ts` › "keeps missing values last in both directions".
- **`OR` must be in capitals.** Lower-case `or` is searched as a word. Guard: `spa/src/components/tableSearch.test.ts` › "OR (or |) gives either".
- **A `TextField` bound with `register()` or `Controller` needs `inputRef`, not `ref`.** MUI puts `ref` on the wrapper `<div>`, so focus-on-error and server field errors silently miss the input; use `RhfTextField`. Guard: `spa/src/hooks/hooks.test.tsx` › "puts an error that names a known field on that field, and reports the rest".
- **`useActionMutation` invalidates after failures too.** A failure can mean the page is out of date; don't add "refetch on error" logic of your own. Guard: `hooks.test.tsx` › "toasts the notice, sends the CSRF header and refreshes the listed queries and meta".
- **`onError` must return `true` only when the page showed the error itself.** Otherwise the error is toasted twice or not at all. Guard: `hooks.test.tsx` › "skips the toast when the page handled the error itself".
- **`useConfirm()` defaults to a destructive (red) button, and only an explicit confirm resolves `true`.** Pass `destructive: false` for a question that isn't a deletion (the SSL-Bump certificate prompt does); Cancel, Escape, a backdrop click and a second prompt all resolve `false`, so always `if (ok)` before acting. Guard: `spa/src/components/ConfirmDialog.test.tsx` › "resolves false on cancel and on Escape".
- **Toasts show one at a time and errors stay until closed.** e2e specs close each toast before the next action or axe run, because axe sampling a fading toast reports blended colours. Guard: `spa/src/components/Notifier.test.tsx` › "keeps an error until it is dismissed".
- **`useListParams().update()` resets `page` unless `page` is part of the change.** Changing a filter without that would leave the admin on an empty page 7. Guard: `hooks.test.tsx` › "a filter change resets the page and drops empty values".
- **Use `AppLink`, not a bare router `Link`, inside translations and tables.** It keeps the MUI link styling; `to` keeps its query and hash. Guard: `spa/src/components/AppLink.test.tsx` › "is a router link to the path, query kept".
- **`BackLink` never follows the query string.** `?from=` only selects a kind and id; the URL comes from `ORIGIN_PATH` and the name from the server's lookup, so a crafted `from` can't create an open redirect. Guard: `spa/src/components/BackLink.test.tsx` › "an invalid or unknown origin shows only the list link".
- **`useServerText()` is admin-only.** It reads the household zone from `GET /api/v1/meta`, which a kid's device can't call; the Watch app uses `useWatchServerText()`.
- **Every request in a unit test must be mocked.** `onUnhandledRequest: 'error'` turns a forgotten handler into a failure; this is also how tests prove nothing was sent. Guard: `spa/src/auth/LoginPage.test.tsx` › "requires both fields before calling the server".
- **A new Zustand store must be reset in `spa/src/test/setup.ts`.** Stores are module singletons, and leaked state makes tests order-dependent.
- **`EntityPicker` renders every option.** It is fine for household-sized lists; past roughly 500 entries add list virtualisation.
