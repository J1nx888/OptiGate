# DNS filtering

How the household's filtering choices (curated domains and who may use them, content categories, schedules, "Use another schedule", Global Always Allow, SafeSearch and pauses) become rules: almost all of them end up in one policy file, `policy.json`, written by the controller and enforced per query by the OptiGate DNS App in Technitium, with Squid and nftables enforcing the parts DNS can't. Read it before changing any of those pages or `controller/dns_rules.py`.

**Source:** `controller/dns_rules.py`, `controller/dns_policy.py`, `common/atomic_file.py`, `common/dns_local_names.py`, `dashboard/services/local_names.py`, `tests/dns_contract/`, `common/matching.py`, `common/schedule_eval.py`, `common/category_fetch.py`, `common/category_catalog_sync.py`, `common/blocklist_parser.py`, `common/allowlist_groups.py`, `controller/policy_state.py`, `dashboard/services/domains.py`, `dashboard/services/patterns.py`, `dashboard/services/categories.py`, `dashboard/services/schedules.py`, `dashboard/services/overrides.py`, `dashboard/services/allowlist.py`, `dashboard/services/pausing.py`, `dashboard/services/dns_apply.py`, `dashboard/dns_report_sync.py`, `dashboard/services/settings_filtering.py` (filtering), `dashboard/schedule_coverage.py`, `dashboard/webapi/{domains,categories,schedules,overrides,allowlist,settings,local_names}.py`, `defaults/seed_defaults.py` (starter categories), `spa/src/pages/{domains,categories,schedules,settings}/`, `spa/src/components/ShiftModeForm.tsx`

**Related:** [Controller](../backend/controller.md) · [DNS App](../backend/dns-plugin.md) · [Technitium](../server/technitium.md) · [Devices and identity](devices-and-identity.md) · [Database schema](../database/schema.md) · [JSON API](../dashboard/api.md) · [Frontend pages](../frontend/pages.md) · [Check a name](check-a-name.md)

## At a glance

- **Two opposite polarities.** Domain access and Global Always Allow are allow-lists (a configured domain is denied to anyone not granted it); categories and schedules are block-lists (assigning one to someone blocks it for them). Same user/group/device/everyone shape, opposite meaning.
- **A domain with no `domains` row is allowed by default** at the DNS tier and in Squid; only categories, the household's filter lists, the anti-DoH baseline and (for people it is switched on for) the YouTube integration block it.
- **One writer.** Only `controller/dns_policy.py` writes `policy.json`, every 10 s (`--dns-policy-interval`), and only while the `interception` compose profile runs; the DNS App reloads it within a second. Always Allow, Report-approval and YouTube notices say which applies (`services/dns_apply.py` `apply_note()`).
- **Rules are per device IP.** Each rule lists its `clients`, taken from the eligible devices' active `device_bindings` (`dns_rules.EligibleDevices`: every bound device except Ignored (BYPASS) ones), so an Ignored device is never in a list. A rule that applies to every eligible device is written with `clients: null` instead, and the DNS App applies a `null` rule to every client but the box (`PolicyRule.AppliesTo`): Ignored devices and addresses OptiGate has never seen included. The anti-DoH baseline is always written that way, so it reaches Ignored devices too; a category or Always Allow entry for everyone reaches them only while it covers every eligible device.
- **One file, rewritten only on change.** The rule sources (`controller/dns_rules.py`), categories, filter lists, SafeSearch, local names and protections go into `policy.json`, replaced only when its version changes; see [The policy file](#the-policy-file).
- **Size split for categories:** any category can be blocked for anyone. Over `matching.MAX_SCOPED_CATEGORY_DOMAINS` (5,000) domains it works like a filter list: any matching Always Allow entry lifts it and its blocks show no block page (`CategoryRules`, `yields_to_bypass`).
- **A damaged category row** (a blank name or pattern, possible from a restore) never stops the compile: a blank pattern is skipped (`dns_sets.CategoryEntries`) and a blank name is labelled `Category <id>` (`CategoryRules.UNNAMED`), so the category keeps blocking.
- **Schedules** are evaluated in each schedule's own IANA time zone; a lockout schedule cuts the internet off at nftables instead of blocking categories.
- **SafeSearch / YouTube Restricted Mode**: a household switch (`safesearch_enabled`), the engines it covers (`safesearch_engines`) and a per-person override (`users.safesearch`: Inherit, Always on, Always off), enforced by the OptiGate DNS App from `policy.json`.
- **Patterns** are suffix-anchored regex bodies (`matching.domain_suffix_regex_body()`: `(?:^|\.)(?:PATTERN)$`), shared by Squid, the DNS policy and HAProxy; admins type domains with `*` wildcards (`matching.wildcard_to_pattern()`).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change who a domain applies to, or how grants are checked | `matching.device_domain_reason()` | Squid helpers and `dns_rules.DomainDenyRules` both call it; `tests/test_helpers_protocol.py`, `tests/test_controller_dns_rule_sources.py::test_a_group_assigned_device_is_not_denied_a_splice_domain` |
| Change the domain form or its pattern rules | `dashboard/services/domains.py` `add_domain()`; `services/patterns.py` `parse_domain_pattern()`; `matching.wildcard_to_pattern()` | `AddSiteForm.tsx`; `tests/test_api_domains.py`, `tests/test_wildcard_patterns.py` |
| Change a domain mode's DNS treatment | `dns_rules.DomainDenyRules` | `dns_rules.EchStripRules`; [security overview](../security/overview.md); `tests/test_controller_dns_rule_sources.py` |
| Change how a category's list is fetched or parsed | `common/category_fetch.py` `fetch_and_sync_category()`, `_resolve_includes()`; `common/blocklist_parser.py` `parse_hostlist()` | `tests/test_category_fetch.py`, `tests/test_blocklist_parser.py` |
| Change who a category blocks, or the size limit | `dashboard/services/categories.py` `update_access()`, `bulk_access()`, `add_to_schedule()`; `matching.MAX_SCOPED_CATEGORY_DOMAINS` | `controller/dns_rules.py` `CategoryRules`, `CategoryScopeBypassRules`; `CategoryDetailPage.tsx`; `tests/test_api_categories.py::test_a_category_over_5000_domains_can_be_blocked_for_one_person`, `tests/test_api_schedules.py` |
| Change category DNS rules | `dns_rules.CategoryRules`, `dns_rules.NativeFreeRules`, `controller/dns_sets.py` | `yt_block.py` (reads category state the same way); `tests/test_controller_dns_rules.py`, `tests/test_controller_dns_rule_sources.py` |
| Add or change a starter category | `DEFAULT_CATEGORIES` in `defaults/seed_defaults.py` | [seed data](../backend/seed-data.md); `tests/test_seed_idempotent.py` |
| Change the "Add from catalog" picker | `common/category_catalog_sync.py` `build_catalog()`; `services/categories.py` `catalog_combo()` | `common/data/v2fly_category_catalog.tsv` (first-run seed); `tests/test_category_catalog_sync.py` |
| Change when a schedule is active | `common/schedule_eval.py` (`window_is_active()`, `schedule_is_active_for_target()`) | Every caller: `dns_rules`, `policy_state`, `yt_block`, `schedule_coverage`; `tests/test_schedule_eval.py`, `tests/test_schedule_fallback.py` |
| Change schedule editing rules | `dashboard/services/schedules.py` (`validate_windows()`, `update_schedule()`, `copy_schedule()`) | `WindowEditor.tsx`, `ScheduleDetailPage.tsx`; `tests/test_api_schedules.py` |
| Change "Use another schedule" | `dashboard/services/overrides.py` `add_override()` | `ShiftModeForm.tsx`, `ActiveOverrideCard.tsx`; `tests/test_api_overrides.py`, `tests/test_schedule_eval.py::test_override_suppresses_a_lockout_all_schedule_too` |
| Change coverage-gap detection | `dashboard/schedule_coverage.py` | `Gaps` in `SchedulesTab.tsx`, `CoverageGapsHint.tsx`; `tests/test_schedule_fallback.py` |
| Change Global Always Allow or its groups | `dashboard/services/allowlist.py`; `common/allowlist_groups.py` | `dns_rules.AlwaysAllowRules`, `dns_rules.CategoryExceptions`; `AddSiteForm.tsx`, `AllowlistPages.tsx`; `tests/test_api_allowlist.py`, `tests/test_allowlist_groups.py` |
| Change how the DNS plugin gets categories | `controller/dns_rules.py` `CategoryRules`, `CategoryExceptions`; `controller/dns_sets.py` | `tests/test_controller_dns_rules.py`, `tests/test_controller_dns_sets.py`; regenerate `tests/dns_contract/`; [DNS plugin](../backend/dns-plugin.md#category-sets) |
| Write `category_domains` or `category_overrides` anywhere | call `db.bump_category_domains_version(conn, category_id)` in the same transaction; add the function to `KNOWN_WRITERS` | `tests/test_category_domains_version.py` |
| Change Approve-from-Activity for a DNS block | `dashboard/services/report.py` `approve()`, `_approve_always_allow()`, `_approve_domain()` | `tests/test_api_report.py` |
| Change SafeSearch | `common/data/safesearch.json` (engines; Google's hosts in `google_supported_domains.txt`), `common/safesearch_table.py`, `controller/dns_policy.py` `_safesearch()`; `services/settings_filtering.FilteringSettings.update()`, `services/users.set_safesearch()` | `settings/SafeSearchCard`, `users/SafeSearchCard`; `tests/test_safesearch_table.py`, `tests/test_controller_dns_policy.py`; regenerate `tests/dns_contract/` |
| Change what a local name may be | `common/dns_local_names.py` `LocalName` | `dashboard/services/local_names.py` (message codes); `tests/test_dns_local_names.py`, `tests/test_api_local_names.py` |
| Change how local names are answered | `dns-plugin` `LocalNameIndex` (step 9) and `ResponseFactory.ForAsync` (the answer) | `reference_decide()` in `tests/dns_contract/build_fixture.py`, then `--write`; `LocalNameTests`, `LocalAnswerTests`; [dns-plugin.md](../backend/dns-plugin.md) |
| Change the resolver presets | `common/dns_resolver.py` `PRESETS` | `settings.json` `resolver.presets`; `tests/test_dns_resolver.py` |
| Change AAAA filtering or rebinding protection | `dns-plugin/src/OptiGate.Dns.App/Answers/AaaaFilterStep.cs`, `RebindingStep.cs`; `common/dns_protections.py` | `AaaaFilterStepTests`, `RebindingStepTests`, `tests/test_dns_protections.py`; this doc's [Protections](#protections) |
| Add a DNS rule source | a class in `controller/dns_rules.py`, added to `dns_policy.PolicyCompiler._rules()` | regenerate `tests/dns_contract/`; `tests/test_controller_dns_rules.py`, `tests/test_controller_dns_rule_sources.py` |
| Change what goes into policy.json | `controller/dns_policy.py` `PolicyCompiler` | `python tests/dns_contract/build_fixture.py --write`; `tests/test_controller_dns_policy.py` |
| Change the anti-DoH baseline | `DOH_CANARY_DOMAINS`, `DOH_PROVIDER_DOMAINS` in `controller/dns_rules.py` | `dns_rules._NEVER_AUTO_ALLOW` must keep excluding them; `tests/test_controller_dns_rules.py::test_the_anti_doh_canary_is_nxdomain_and_providers_are_plain_suffix_denies_off_the_report` |
| Add a setting | `common/db.py` setting key, the service that writes it | `common/backup.py` `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS`; `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded` |

## Where each rule is enforced

| Mechanism | Enforced by | Applies to | Effect |
|---|---|---|---|
| Domain grants, `splice` mode | The DNS App (`DomainDenyRules`); Squid SNI check for bump devices (`sni_helper.py splice`) | Devices not granted the domain | DNS answer denied; on a bump device also refused by Squid |
| Domain grants, `bump` mode | The DNS App (`DomainDenyRules`); Squid path, show and video checks (`authz_helper.py`) | Devices not bump-eligible, or not granted | DNS denied; bump devices get decrypted checks |
| `trusted` domains | No domain rule | Everyone | Never decrypted, checked or logged; a category listing the host can still deny it to devices the row doesn't grant |
| Categories up to 5,000 domains | The DNS App's categories (`CategoryRules`, the set files of `controller/dns_sets.py`) | Assigned devices, or devices an active schedule gates | DNS denied |
| Categories over 5,000 domains | The OptiGate DNS App's category that yields to a bypass (`CategoryRules`, `yields_to_bypass`) | Assigned devices, or devices an active schedule gates | DNS denied, without the block page; any matching Always Allow entry lifts it |
| Lockout schedules, pauses | nftables `quarantine_v4` (`controller/policy_state.py`); one DNS rule (`HeldDeviceRules`) | Their targets | Everything dropped except the box's own ports 80 and 443 (the kids' pages) and DNS, where every name is answered with the box's address |
| Global Always Allow | The DNS App's bypass rules (`AlwaysAllowRules`) and exceptions inside categories (`CategoryExceptions`) | Granted devices | Lifts filter-list and category blocks |
| SafeSearch | The OptiGate DNS App, decision order step 12 | Devices whose person is set to Always on, or who inherit a household switch that is on | The enabled engines' exact hosts answered as a CNAME to the engine's safe name |
| Anti-DoH baseline | The DNS App (`AntiDohRules`) | Everyone, always | Browsers' one-click DNS-over-HTTPS fails closed |
| Ad and tracker filter lists | The OptiGate DNS App, decision order step 11, and its answer step for addresses | Every client but the box, on the normal path | [filter-lists.md](filter-lists.md) |

DNS rules only bind devices whose DNS reaches Technitium: with interception running, nftables redirects `authenticated_v4` devices' udp/tcp 53 and tcp 853, and `unauthenticated_v4` devices' udp 53 and tcp 853, to Technitium's port (`DNS_PORT`, default 5356). Ignored devices bypass all of it. See [interception](../server/interception.md).

## End-to-end flow

1. **Admin action.** For example, the admin blocks the TikTok category for Alex on its category page: `PUT /api/v1/categories/<id>/access` -> `services/categories.py` `update_access()` replaces `categories.is_global` and the `category_users` / `category_groups` / `category_devices` rows in one transaction.
2. **List.** The category's `category_domains` rows came from its `subscription_url` (`category_fetch.fetch_and_sync_category()`, run on add, on "Sync now" and daily by the controller) plus any manual rows.
3. **Controller cycle** (`dns_policy.run_loop()`, every 10 s): `dns_rules.EligibleDevices.load()` reads every active binding (BYPASS excluded) with its device, group and person.
4. **Build.** `dns_rules.CategoryRules` sees TikTok applies to Alex's devices (`CategoryApplicability`, `matching.category_applies_to_device()`) and emits one `categories` entry naming the category's set file and Alex's IPs as its `clients`, asking for the block page (`dns_sets.CategorySetExporter` writes the set file first).
5. **Write.** `PolicyCompiler` assembles every rule source, the categories, filter lists, SafeSearch, local names and protections into `policy.json`, and `PolicyFileWriter` replaces the file only when its version changed. The DNS App reloads it within a second; a cycle that fails leaves the last file in force and logs a `dns_policy` error on the Events page.
6. **Query.** Alex's tablet looks up `www.tiktok.com`; nftables sends the query to Technitium, where the DNS App finds the name in TikTok's set for Alex's IP and answers with the block-page IP (or `0.0.0.0` when no block-page IP is configured).
7. **What Alex sees.** Plain HTTP reaches `dashboard/block_page_server.py` on port 80, which shows a page and logs `dns_tier_denied`. HTTPS has its handshake refused on port 443 and fails.
8. **Report.** The DNS App writes the block to `/config/dns/events/`, and `dashboard/dns_report_sync.py` turns it into a `dns_category_deny` row named after TikTok within about 5 s; see [Activity rows from the DNS App](#activity-rows-from-the-dns-app). The parent can Approve from there.

## Domain access

A `domains` row is a curated site: a suffix-anchored pattern, a mode and who may use it. Grants are `is_global` (everyone), `user_domains`, `group_domains` and `device_domains`; `matching.device_domain_reason()` checks them in that order and returns `global_domain`, `user_domain`, `group_domain` or `device_domain` (the access-log reason), or None.

| Mode | Squid (bump devices) | DNS for a device without a grant | DNS for a granted device |
|---|---|---|---|
| `splice` (default) | SNI-only check, never decrypted (`sni_helper.py splice`) | Denied (`DomainDenyRules`) | Resolves |
| `bump` | Decrypted; path rules (`domain_paths`), Crunchyroll shows, the YouTube embed check | Denied | Resolves only if the device is also bump-eligible (`DomainDenyRules`) |
| `trusted` | Spliced, never checked or logged | Resolves (no rule) | Resolves |

A `bump` domain with no `domain_paths` rows allows only `/` (`authz_helper._path_allowed_or_bare_root()`); path rules are per domain, not per person. "Approve a page" on a person's filtered Domains view (`services/domains.py` `approve_page()`) reuses a `bump` domain, or creates one once the parent agrees that it blocks the site for everyone else (`new_rule`), adds a path rule from the URL (query kept, tracking parameters dropped) and grants it to that person. The Domains list hides `protected` rows (Crunchyroll's infrastructure and the YouTube embed host), and they can't be deleted ([Crunchyroll](crunchyroll.md)).

Patterns: the forms take a domain with optional `*` wildcards; `matching.wildcard_to_pattern()` turns `*mqtt*.facebook.com` into `[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com` and refuses a wildcard in the registrable name or its ending. "Regular expression (advanced)" stores a raw regex body instead. `patterns.find_duplicate_pattern()` refuses a second spelling of the same domain, and `matching.normalize_domain_pattern()` (strip every backslash) is the comparison key everywhere two spellings must agree.

## Categories

A category is a named block list: `categories` (name, `subscription_url`, `is_global`, `last_synced_at`, `last_subscription_hash`) with its domains in `category_domains` (`source` = `subscription` or `manual`).

| Part | Behaviour | Code |
|---|---|---|
| Starter categories | Adult, Gambling, Drugs, Fraud & Scams, Facebook, TikTok, Twitter/X, WhatsApp (BlockListProject's AdGuard-format lists), AI (v2fly list plus seeded manual domains), Weapons (manual only); none blocked for anyone until assigned; a deleted one stays deleted (`deleted_category_names`) | `defaults/seed_defaults.py` `DEFAULT_CATEGORIES` |
| Fetch | `subscription_url` fetched (20 s timeout, 64 MiB cap), v2fly `include:` lines followed (at most 300 files, 256 MiB in all), parsed, each domain stored `re.escape()`d; only `subscription` rows are replaced; skipped when the parsed list's hash is unchanged and its rows exist; refused, keeping the last download, when a category with rows gets an answer with no domains or a failed `include:` | `category_fetch.fetch_and_sync_category()` |
| Formats | AdGuard-style `\|\|domain^`, hosts files, one URL per line, bare domains, v2fly `domain:` / `full:` lines with `@attribute` tags | `blocklist_parser.parse_hostlist()` |
| When it runs | On add (first sync inline), "Sync now" (one, selected, or all), and in the controller (`--category-fetch-interval`, interception profile only): daily, within a minute of a backup restore (which empties every downloaded list), and failed lists again after 15 minutes, doubling up to a day | `services/categories.py`, `category_fetch.run_loop()` |
| Failures | A list that can't be downloaded keeps its rows; the controller's pass names every failed list in one `category_fetch` error on the Events page, and Sync all names them in its notice. System > Health's Category lists part names every list that holds no downloaded domain | `category_fetch.sync_categories()`, `services/health._category_lists_json()` |
| URL safety | Private, loopback, link-local, reserved and multicast IP literals and `localhost` refused when saved; redirects to them refused when fetched | `services/categories.validate_subscription_url()`, `category_fetch._PublicOnlyRedirects` |
| Manual domains | Added one at a time (same pattern rules as domains) or pasted in bulk (one domain or URL per line, stored as escaped literals); only manual rows can be removed | `add_domain()`, `bulk_add_domains()`, `delete_domain()` |
| Catalog picker | "Add from catalog" lists v2fly `category-*` files, refreshed daily by the dashboard (and from Settings), seeded from `common/data/v2fly_category_catalog.tsv` on an empty table; region-specific entries hidden unless `show_region_specific_categories` is on | `common/category_catalog_sync.py`, `services/categories.catalog_combo()` |
| Who it blocks | Everyone, or people, groups and devices, at all times or on any schedule, whatever the category's size | `services/categories.update_access()`, `bulk_access()`, `add_to_schedule()`; `services/schedules.update_schedule()`, `bulk_access()` |
| Lookup | "Which categories list this domain?"; scans the hand-typed patterns and a blocked service's wildcard entries | `GET /api/v1/categories/lookup`, `matching.find_categories_for_hostname()` |
| Blocked services | A category with `service_id` is a blocked service: its `subscription` rows follow the service list (`common/service_categories.py` is their only writer), hand edits and subscription changes are refused (409 `categories.service_managed`), and it is turned on and off from the Services card ([Blocked services](blocked-services.md)) | `services/categories._refuse_service_entries()`, `services/blocked_services.py` |

**Category rules** (`dns_rules.CategoryRules`; how they look in the file: [Categories in the policy file](#categories-in-the-policy-file)):

1. A device is blocked when the category applies to it (`category_applies_to_device()`) or a non-lockout schedule listing the category is active for it now (`schedule_is_active_for_device()`) and targets it (`schedule_applies_to_device()`).
2. A domain in two categories is blocked if either applies.
3. A pattern that also has a `domains` row is excepted for devices that row grants; otherwise a matching Global Always Allow entry excepts the devices it applies to (`dns_rules.CategoryExceptions`).
4. `clients` is null when the category blocks every eligible device.
5. Over 5,000 domains a category yields to any matching bypass and never shows the block page (`yields_to_bypass`).
6. Allow side (`dns_rules.NativeFreeRules`): for hosts the household's filter lists blocked in the last 30 days (`dns_native_filter_deny` rows, at most 2,000 hosts) under a pattern of a category assigned to anyone, an exact-name bypass frees each device no active category blocks. Search-engine, YouTube and DoH hosts are never freed (`dns_rules._NEVER_AUTO_ALLOW`), so this can't switch off SafeSearch.

## Schedules

| Part | Behaviour | Code |
|---|---|---|
| Windows | Each schedule has 1–20 `schedule_windows` (days, `HH:MM` start and end); end before start = overnight, crossing into the next day; equal = all day; active while any window is open | `schedule_eval.window_is_active()`, `services/schedules.validate_windows()` |
| Time zone | Every schedule stores its own IANA zone (validated against `zoneinfo`); the household zone (`household_time_zone`) is the default for new ones and for display | `schedules.time_zone` |
| What it does | `lockout_all = 0`: blocks its `schedule_categories` for its targets while active. `lockout_all = 1`: cuts its targets off entirely at nftables (`controller/policy_state.py`) | `dns_rules.CategoryRules`, `schedule_eval.is_full_lockout_active()` |
| Targets | Everyone (`is_global`), or `schedule_users` / `schedule_groups` / `schedule_devices` | `matching.schedule_applies_to_target()` |
| Fallback | `is_fallback = 1`: active only while its own windows are open and none of the target's regular schedules is | `schedule_eval.schedule_is_active_for_target()` |
| Coverage gaps | Spans in the current week where a person, group or device with schedules has none active (so only always-on categories apply); shown on the Schedules page, the schedule's page and the person's page; logged as `schedule_coverage` events when they appear or close (checked every 10 minutes) | `dashboard/schedule_coverage.py` |
| Copy | New schedule with the same windows, zone, flags, categories and targets, named "Copy of …" | `services/schedules.copy_schedule()` |

Saving a schedule is one transaction (`update_schedule()`); a target or category deleted meanwhile rolls the whole save back (`common.stale_selection`).

**From the other side.** A category's page has a Schedules card: the schedules it is in, with who each is set for and whether it is on now, and it adds or removes one `schedule_categories` row at a time (`POST` / `DELETE /api/v1/categories/<id>/schedules`, `services/categories.add_to_schedule()` / `remove_from_schedule()`) without re-saving the schedule; each change is an Events row (source `schedules`). The person, group and device pages share one Schedules card: a "Blocked at all times" line, then every schedule that reaches them with the categories it blocks named, through what, and whether it is on now. Both come from `dashboard/services/schedule_reach.py`, built on the same calls as `dns_rules.CategoryRules` (`tests/test_schedule_reach.py` checks the device view against it); the Kids Dashboard's "until" uses its `ends()`.

**Use another schedule** (`dashboard/services/overrides.py`, `POST /api/v1/schedule-overrides`) forces one schedule active for one person, group or device "instead of" its others: while an override exists for a target, the overridden schedule is the only active one for it, lockouts included (`schedule_eval.schedule_is_active_for_target()`). It ends after 1–1,440 minutes, at a wall-clock time in the household zone, or when the schedule next starts on its own (within 24 hours). The schedule must already target that person, group or device (`overrides.not_assigned`), and a new override replaces the target's previous one. A device-level override wins over a person's, which wins over a group's.

## Global Always Allow

`adguard_allowlist` (the name is kept from AdGuard) holds hosts that must not be blocked by a filter list or category for their audience (`is_global` or `user_` / `group_` / `device_adguard_allowlist`). It is a narrower claim than a `domains` row, so the two stay separate.

| Effect | Code |
|---|---|
| One bypass rule per entry, for the devices it applies to (every client when all), beating the household's filter lists and categories over 5,000 domains | `dns_rules.AlwaysAllowRules` |
| Excepts the same devices from OptiGate's own categories for the same normalized pattern (a category entry's `except`) | `dns_rules.CategoryExceptions` |
| Ignored for a host that has its own `domains` row; adding such an entry is refused (`allowlist.add.has_domain_row`) | internal #45 |

**Groups** (`allowlist_groups`) bundle entries for one app, e.g. a messaging app's dozen hosts. A group owns who its members apply to, written through to every member's own scope rows (`common/allowlist_groups.py` `set_group_scope()`), so enforcement reads only per-entry rows. A grouped entry's own scope can't be edited (`allowlist.access.in_group`); taking it out of the group keeps its scope; deleting a group deletes its entries; removing the last member deletes the group.

**From Activity, or a request on Home** (`services/report.py` `approve()`): a DNS block on a site with no `domains` row becomes an Always Allow entry for the person, group, device or everyone (`_approve_always_allow()`). When a category blocks a parent domain, the admin is asked to allow the parent instead; when the entry belongs to a group, the admin is sent to the group. A DNS block on a curated `splice` site becomes a domain grant instead, and one on a `bump` site is refused (`report.approve.bump_site`): allowing it at DNS would skip its decrypted checks.

## SafeSearch and Restricted Mode

| Item | Value |
|---|---|
| Settings | `safesearch_enabled` (`"1"` on, default off) and `safesearch_engines` (comma-separated engine ids; unset = every engine), Rules > Filters (`PUT /api/v1/settings/filtering`, `services/settings_filtering.FilteringSettings.update()`) |
| Per person | `users.safesearch`: NULL inherits the switch, `on` / `off` override it on the person's devices; the person page (`PUT /api/v1/users/<id>/safesearch`, `services/users.set_safesearch()`). Devices with no person follow the switch |
| Engines | Google (`forcesafesearch.google.com`, `www.` + every domain of a dated snapshot of Google's supported domains), YouTube Restricted Mode moderate (`restrictmoderate.youtube.com`), Bing (`strict.bing.com`), DuckDuckGo (`safe.duckduckgo.com`); hosts and sources in `common/data/safesearch.json`. Ecosia, Pixabay and Yandex aren't offered |
| Policy | `policy.json` `safesearch {default, on, off, rewrites}` from `PolicyCompiler._safesearch()`; `rewrites` lists the enabled engines even while the switch is off |
| Enforcement | Step 12: exact hosts only, normal path only. A and AAAA get `<host> CNAME <safe name>` plus the safe name's records (CNAME TTL at most 300 s); other types get an empty answer; a failed lookup gets SERVFAIL |
| Exceptions | Bypass rules come first (step 10): Always Allow entries, and the YouTube integration's player host on devices whose Watch page can play ([YouTube](youtube.md)). `_NEVER_AUTO_ALLOW` keeps category allow rules from exempting any search or YouTube host |
| Report | SafeSearch answers are ordinary lookups (Tag Recursive, `resolved` events), never approvable blocks |

## Pauses and lockouts

Pausing and full-lockout schedules work at nftables, not DNS: `controller/policy_state.py` `compute_desired_policy()` puts a device's IPs in the `quarantine` set, whose traffic is dropped. A device is quarantined when `devices.quarantined_at` is set (device, group or person pause), its person has `users.paused_at` (covers devices the person logs in later), the whole house is paused (setting `household_paused_at`, except the device that clicked it), or a lockout schedule is active for it. Ignored devices are never paused. Pause controls and their rules: [Devices and identity](devices-and-identity.md#pausing).

## The policy file

`controller/dns_policy.py` compiles the same rule sources into `policy.json` on the `optigate_dns` volume (`/config/dns`), the file the OptiGate DNS App (a Technitium plugin) enforces for every intercepted device.

| Rule source (`controller/dns_rules.py`) | Rules in policy.json |
|---|---|
| `HeldDeviceRules` | one `deny` of every name (`(?i)^.*$`), `block_page: true`, `report: null`, for the firewall's quarantine set (only with a box address), and one for the devices that haven't signed in, with `address: "192.0.2.1"` (`SIGN_IN_ADDRESS`) |
| `DomainDenyRules(…, "bump")` | `deny` for devices not bump-eligible or not granted; `block_page: true`, `report: "dns_hard_deny"` |
| `DomainDenyRules(…, "splice")` | `deny` for devices not granted; same flags |
| `NativeFreeRules` | `bypass` of one exact name, for devices no category covering it denies |
| `EmbeddedPlayerRules` | per integration in `integration_registry.embedded()` (YouTube, then any integration folder's): `deny` of exact names (`block_page: true`, `report: null`) for the devices of the people it is switched on for; `bypass` of the player host with `qtypes: ["A", "AAAA"]` where the Watch page may play and `Embed.safe_search_exempt` |
| `SiteRules` | per integration in `integration_registry.with_site()`: `deny` of the site's row pattern (`Site.domain_pattern`, the host and its subdomains; `block_page: true`, `report: null`) for the devices of the people it is switched on for that are not bump-eligible, since only the integration's check in the proxy can decide requests there; then, when the site has any, one `deny` of the exact `Site.denied_hosts` (same flags) for every device of those people, bump-eligible or not |
| `CategoryScopeBypassRules` | `bypass` of each `Embed.playback_hosts` name and the names under it, `qtypes: ["A", "AAAA"]`, for the lifted devices of an integration whose unticked category is over the size limit and applies to them now (`CategoryApplicability`, common/integration_categories.py), where no rule of OptiGate's own blocks those hosts |
| `AntiDohRules` | `nxdomain` for `use-application-dns.net`; a `deny` per provider (suffix, every client, `block_page: false`, `report: null`) |
| `EchStripRules` | one `strip_https` rule over every name, for the bump-eligible devices (the ones whose HTTPS goes through the proxy) |
| `AlwaysAllowRules` | `bypass`, for every client when everyone qualifies |

| Key | Value |
|---|---|
| `schema` | `1` |
| `version` | SHA-256 (hex) of every other key except `generated_at`, serialized with sorted keys and no spaces |
| `generated_at` | When this content was first written (UTC) |
| `block_page_ip` | The box's IPv4 address for block-page answers (`--dashboard-url`), or `null` |
| `devices` | Every eligible device's address, sorted |
| `rules` | In the table's order: quarantine, bump denies, splice denies, native frees, YouTube, anti-DoH, ECH strip, Always Allow |
| `categories` | One entry per category with entries that applies to someone now: id, name, version (its set file's header), regex, clients, block_page, yields_to_bypass, except, answer ([Categories in the policy file](#categories-in-the-policy-file)) |
| `filter_lists` | Enabled lists whose two compiled files carry one version: id, name, version, own (no address: the household's own) ([Filter lists](filter-lists.md)) |
| `rewrite_scope` | Whose custom answers apply: `own` or `all` ([Filter lists](filter-lists.md#custom-answers)) |
| `client_refs` | The IPv4 addresses each device, person and group holds now, for filter-list rules' `$client` ([Filter lists](filter-lists.md#rules-for-some-devices)) |
| `local_names` | OptiGate's hostname first (`{"name": "<prefix>.home", "a": block_page_ip}`, only when `block_page_ip` is set), then the admin's names by name: `{"name", "a"}` for an IPv4 answer, `{"name", "cname"}` otherwise; see [Local names](#local-names) |
| `safesearch` | `default` (the household switch), `on` / `off` (device addresses whose person overrides it), `rewrites` (`[{engine, hosts, cname}]` for the enabled engines); see [SafeSearch and Restricted Mode](#safesearch-and-restricted-mode) |
| `protections` | `{aaaa_filter, rebinding, rebinding_allowed}` from the three settings below, both switches on by default; see [Protections](#protections) |
| `backup_resolver` | The DNS-over-HTTPS servers the DNS App asks only when Technitium's own lookup failed (setting `dns_backup_resolver`: the chosen presets' servers, Cloudflare and Google by default, asked all at once), or `[]` when there is none; optional, so a policy without it loads with no backup ([Technitium](../server/technitium.md#the-backup-resolver)) |

A rule has `action`, `match` (exactly one of `suffix`: the name and its subdomains; `exact`: a sorted list of names; `regex`: a body carrying `(?i)`) and `clients` (sorted IPv4 addresses, or `null` for every client but the box). A `deny` adds `block_page` and `report` (an access-log reason or `null`), and one with the block page may add `address`, answered in place of `block_page_ip`; a `bypass` adds `qtypes` (`null` = every type). A stored pattern made only of letters, digits, `_`, hyphens and escaped dots becomes a `suffix`; anything else keeps its anchored regex (`dns_rules.Match.for_pattern()`).

The decision order the DNS App applies, and the contract fixture's `reference_decide()` mirrors: the name is lower-cased with one trailing dot removed and an IPv4-mapped client unmapped; the box itself (`0.0.0.0`, `::`, `127.0.0.0/8`, `::1`) is never filtered; with no policy loaded the answer is SERVFAIL; a matching `nxdomain` rule answers NXDOMAIN; a matching `deny` blocks (with the block page when one of them has `block_page` and the first has an `address` or `block_page_ip` is set; Activity reason is the first one's `report`); a category entry covering the name blocks the clients the category applies to unless that entry's exception spares them: a small category like a deny (reason `dns_category_deny`, Activity names the category), a big one only when no bypass matches; an HTTPS query matching `strip_https` gets an empty answer; a local name (an exact entry, else the nearest `*.` entry above the name) answers with its address or alias; a matching `bypass` resolves without the household lists and SafeSearch; then the household's filter lists apply, on the normal path only, with AdGuard-style precedence (an important exception, then an important block, then an exception, then a block; reason `dns_native_filter_deny`, no block page); for a client SafeSearch applies to, a name that is exactly one of a rewrite's hosts gets that engine's safe name (as a CNAME for A and AAAA, an empty answer for other types); anything else resolves normally. A deny always wins over a bypass. Rules → Filters → Check a name shows which step decided a name for a device, and why.

**Quarantine.** A quarantined device (a pause, a lockout schedule, a caught MAC copy) can reach only the box's ports 80 and 443 and the DNS server. Its every lookup is answered with the box's address, so the DNS door leads nowhere: nothing is looked up upstream, and a plain-http visit to any site lands on the Troubleshooting Page. The rule comes first, so no Always Allow or bypass can open a name for it, and its `report` is `null`.

| Rule | Code |
|---|---|
| Compiled every 10 s (`--dns-policy-interval`), only with the interception profile; replaced (temp file, `os.replace`, mode 0644) only when `version` changed, then recorded in the `dns_policy_version` setting | `dns_policy.run_loop()`, `PolicyFileWriter`, `DnsPolicySync` |
| One household's policy and expected decisions are checked in | `tests/dns_contract/` ([testing](../testing/overview.md#the-dns-contract-fixture)) |

Differences from AdGuard Home, which OptiGate ran before: Firefox's canary gets NXDOMAIN instead of a blocked answer (for a quarantined device too); DoH providers match as names with their subdomains; a deny always beats a bypass, so an Always Allow entry for a DoH provider doesn't reopen it.

### Categories in the policy file

| Rule | Code |
|---|---|
| Plain entries go to `/config/dns/sets/category-<id>.hset` (the first 7 bytes of each name's SHA-256 plus a flag byte, sorted, 8 bytes per entry); the other entries (wildcards, regexes, and a plain domain stored with capitals, which keeps its own key) to `regex` | `dns_sets.CategoryEntries`, `CategorySetExporter` |
| A file is rewritten only when `categories.domains_version` differs from its header, before the policy naming it is written; the policy names the header's version; files of categories no longer named are deleted after the write | `CategorySetExporter.export()`, `DnsPolicySync.run_once()` |
| Who: assigned, or listed by a non-lockout schedule active for the device now (`schedule_eval`, as everywhere else); `clients` is null when that is every eligible device | `dns_rules.CategoryApplicability`, `CategoryRules` |
| Exceptions per entry: a Domains row's grants, otherwise an Always Allow entry with the same normalized pattern; looked up in the three spellings the project's writers store | `dns_rules.CategoryExceptions` |
| Exceptions for an unticked category (common/integration_categories.py): at most 5,000 entries, each entry that is the integration's own spares its lifted devices; a bigger one yields to `CategoryScopeBypassRules` instead | `CategoryRules._exceptions()` |
| More than 5,000 entries: `yields_to_bypass` (any matching bypass lifts it, as it lifts a filter list) and never the block page | `CategoryRules` |
| `category_overrides` rows are left out of the list | `dns_sets.CategoryEntries` |
| `answer`: `block` for every category except a blocked service whose entries all ask for NXDOMAIN or an empty answer (`nxdomain` / `nodata`, read from the stored service list at each compile); such a category never asks for the block page ([Blocked services](blocked-services.md#category-answers)) | `CategoryRules`, `service_catalog.CatalogService.answer()` |

Since AdGuard was removed, the dashboard lets any category be blocked for anyone, whatever its size.

## Activity rows from the DNS App

The DNS App records each block whose rule carries a Report reason, and a sample of resolved lookups, in `/config/dns/events/` (at most once per client, name and kind per minute). `dashboard/dns_report_sync.py` reads those files every 5 s and writes `access_log` rows: `dns_hard_deny` for a bump or splice deny, `dns_category_deny` named after the category, `dns_tier_allowed` sampled per site for known devices, `dns_filter_rewrite` for a filter list's custom answer (named after the list, known devices only). It needs no block-page IP. Rows are attributed to whichever device holds the address when the file is read, a few seconds after the lookup. Details: [Dashboard side services](../dashboard/side-services.md#dns-app-events--the-report-dns_report_syncpy).

## Local names

System > Settings > Names for things at home (`HomeNamesSetting`; `GET`/`POST /api/v1/local-names`, `DELETE /api/v1/local-names/<id>`) keeps the admin's own records in `dns_local_names`. The controller writes them into `policy.json`'s `local_names` every 10 s, and the OptiGate DNS App answers them for every device. OptiGate's own hostname (`<prefix>.home`, System > Settings > Help page for a device without internet) always comes first, answered with the block-page address, when `DASHBOARD_URL` gives one: that is where the landing page is served over http and https (`dashboard/block_page_server.py`, `dashboard/landing_page.py`), whose port-443 server accepts only this name.

| Rule | Where |
|---|---|
| A name is a host of two or more labels, or `*.` + host for every name below it (not the host itself). The answer is an IPv4 address (an A record) or a host (a CNAME). | `common/dns_local_names.py` `LocalName`; codes `local_names.bad_name`, `.bad_answer`, `.ipv6` |
| OptiGate's hostname can't be added. A name can't point at itself, and a wildcard can't point at a name it covers. A name is listed once (409). | `dashboard/services/local_names.py` `add()`: `local_names.reserved`, `.self`, `.duplicate` |
| Exact entries before wildcards, the nearest wildcard first; the first entry for a name wins | `LocalNameIndex` in the plugin; `reference_decide()` in the contract fixture |
| Step 9 of the decision order: after denies and the HTTPS strip, before the bypass path, filter lists and SafeSearch. Never for the box: Technitium's own lookups, Squid, or `dig @127.0.0.1` on the host | `PolicyEngine.Decide` |
| An address answers A queries (TTL 60) and leaves other types empty. An alias passes through up to 3 more local names (more, or a loop, is SERVFAIL), then Technitium resolves the target. | `ResponseFactory.ForAsync` |
| A row that isn't a valid local name (only a hand-edited backup brings one back) is left out of the policy | `PolicyCompiler._local_names()` |

## Resolver choice

Rules → Filters → DNS resolver (`ResolverCard`, `PUT /api/v1/settings/resolver`) chooses where Technitium sends the lookups it can't answer from its cache, and whether answers are DNSSEC-validated. The options are a preset (Quad9, Cloudflare or Google, each over DNS-over-HTTPS; `common/dns_resolver.py` `PRESETS`), up to 10 custom forwarders over one protocol, or recursion from the root servers. `controller/technitium_sync.py` applies the choice within 60 s, and only with the interception profile ([Technitium](../server/technitium.md#the-upstream-resolver)). The anti-DoH rules block the providers' names for devices only: Technitium connects to the address in brackets, and its own lookups are never filtered.

## Protections

- Rules → Filters → DNS protections (`ProtectionsCard`, `PUT /api/v1/settings/protections`) holds two switches and an exception list, all on by default with no exceptions (`dns_aaaa_filter`, `dns_rebinding_protection`, `dns_rebinding_allowed`; backed up). `services/settings_dns.ProtectionsCard.update()` saves them; `common/dns_protections.py` validates them: lower-case DNS names, one label allowed, no wildcards, at most 50, each covering itself and every name under it. `controller/dns_policy.py` copies them into `policy.json`'s `protections`, so a change reaches the plugin within about 11 s while the interception profile runs.
- **AAAA filtering:** a device in the policy (an active binding that isn't Ignore) gets NOERROR with no answer for an AAAA query while the name has an A record (the plugin asks Technitium for it, as the box). Names with only IPv6 addresses keep them; unknown and Ignore devices and the box get both. It keeps dual-stack devices on IPv4, which OptiGate filters; it doesn't make IPv6 safe.
- **Rebinding protection:** for every client except the box, A and AAAA records in 0.0.0.0/8, 10/8, 100.64/10, 127/8, 169.254/16, 172.16/12, 192.168/16, 224/4 (multicast), 255.255.255.255, `::`, `::1`, fc00::/7 and fe80::/10 (IPv4-mapped forms included, and NAT64 `64:ff9b::/96` and 6to4 `2002::/16` addresses carrying a listed IPv4 address) are removed from the resolved answer of any name that isn't a local name or under an exception; with no address left the answer is NOERROR with no answer. Always Allow doesn't lift it. Each removal is an Activity row `dns_rebinding_deny` ("Blocked: a public name pointing into your network"), which can't be approved: the fix is an exception (for example `plex.direct`, or a name you own that points at a home server).
- **Not covered:** the box's own lookups (Squid, the dashboard's downloads), and the address hints inside HTTPS records.

## Access-log reasons

Canonical list: "Access-log reason values" in [the schema doc](../database/schema.md).

| Reason | Written by | Meaning |
|---|---|---|
| `global_domain`, `user_domain`, `group_domain`, `device_domain` | Squid helpers | Allowed by that grant |
| `domain_not_assigned` | Squid helpers | Configured domain, not granted to this device |
| `unconfigured_domain` | Squid helpers | No `domains` row: allowed by default |
| `path_not_allowed` | `authz_helper.py` | `bump` domain, path not in its rules |
| `dns_tier_denied` | `block_page_server.py` | Plain-HTTP visit to an OptiGate DNS deny |
| `dns_hard_deny` | `dns_report_sync.py` | Query answered with the block-page IP for a managed pattern |
| `dns_category_deny` | `dns_report_sync.py` | Blocked by a category in the DNS App (`block_source` = category name) |
| `dns_native_filter_deny` | `dns_report_sync.py` from the DNS App's events (`block_source` = the list's name) | Blocked by one of the household's filter lists; hidden on Activity by default |
| `dns_rebinding_deny` | `dns_report_sync.py` (from the plugin's rebinding events) | A public name answered with a home-network address; not approvable |
| `dns_tier_allowed` | `dns_report_sync.py` | Sampled ordinary lookup; hidden by default, kept 30 days |
| `dns_filter_rewrite` | `dns_report_sync.py` (from the plugin's `rewrite` events) | A filter list's custom answer; allowed, routine (hidden with `dns_tier_allowed`), kept 30 days |

## Moving from AdGuard

A 1.0.x box, which ran AdGuard Home, upgrades straight to the current version: devices move to the new DNS server when the interception layer is rebuilt, and what was set in AdGuard's own screens is set again by hand ([deployment.md → Moving from AdGuard](../server/deployment.md#moving-from-adguard)). A box that moved through the development releases that ran both servers kept what their one-time import created as ordinary configuration: the "Imported AdGuard custom rules" filter list, local names with that note, the per-engine SafeSearch choice and the built-in lists' on/off state.

## Names that outlive AdGuard

AdGuard Home was removed when DNS moved to Technitium, but some names stay, on purpose. `tests/test_no_adguard_runtime.py` keeps every other mention out:

- **The Always Allow tables** (`adguard_allowlist` and its scope tables) and their legacy `/adguard-allowlist/<id>` address: renaming them would mean a migration and a backup format change for no behaviour.
- **The `adguard` binding source** (`device_bindings.source`): it now means "seen in DNS lookups" (`dashboard/dns_report_sync.py`), and the column's CHECK constraint lists it.
- **AdGuard's filter-list syntax** ("AdGuard-style", `common/filterlist_parser.py`, `common/blocklist_parser.py`) and the built-in lists named after it (the AdGuard DNS filter, BlockListProject's AdGuard-format lists).
- **Retired settings rows.** The rows the move from AdGuard left (AdGuard's address and login, the rewrite pair, Activity back-fill position, the import's report, the switch's `dns_server` rows) are deleted once at startup by `db._delete_retired_dns_settings()`. Only that function and its test may name them (`tests/test_no_adguard_runtime.py`).
- **`ADGUARD_DNS_PORT`** in an older `.env`: `setup.sh` reads it to fill a missing `DNS_PORT`, and blanks a leftover `ADGUARD_PASSWORD`.

## File map

| Scope | File | Role |
|---|---|---|
| backend | `controller/dns_rules.py` | Every rule source as structured rules |
| backend | `controller/dns_policy.py` | policy.json: compile, write, version setting |
| backend | `common/safesearch_table.py`, `common/data/safesearch.json`, `common/data/google_supported_domains.txt` | SafeSearch engines, hosts and safe names |
| backend | `controller/dns_sets.py` | Category set files for the DNS plugin |
| backend | `controller/filter_lists_sync.py` | Fetches and compiles the household's filter lists |
| common | `common/filterlist_parser.py` | Adblock-syntax parser with its AdGuard-style meaning |
| common | `common/filter_lists.py` | Filter-list names and limits, the compiled-file format |
| common | `common/hashed_set.py` | The hashed set (.hset) format |
| backend | `common/atomic_file.py` | Atomic file replacement |
| backend | `common/matching.py` | Pattern anchoring and wildcards, grants, category and schedule targeting, category lookup, `MAX_SCOPED_CATEGORY_DOMAINS` |
| backend | `common/schedule_eval.py` | Windows, overrides, fallbacks, lockouts, coverage spans |
| backend | `common/category_fetch.py`, `common/blocklist_parser.py` | Category list fetch and parse |
| backend | `common/category_catalog_sync.py` | Catalog of v2fly lists for the picker |
| backend | `common/allowlist_groups.py` | Always Allow group scope write-through |
| backend | `controller/policy_state.py` | Pause and lockout quarantine overlay |
| backend | `controller/background_tasks.py` | Starts `dns_policy.run_loop()` and `category_fetch.run_loop()` |
| backend | `defaults/seed_defaults.py` | Starter categories |
| tests | `tests/test_controller_dns_rules.py`, `tests/test_controller_dns_policy.py`, `tests/test_dns_contract.py`, `tests/dns_contract/` | Rule sources, the policy file, the contract fixture |
| tests | `tests/test_controller_dns_sets.py`, `tests/test_category_domains_version.py`, `tests/test_hashed_set.py` | Set export, the version rule, the format |
| server | `proxy/sni_helper.py`, `proxy/authz_helper.py` | Squid-side domain, path and mode checks for bump devices |
| server | `phase3/nftables-manager/internal/nft/knftables_adapter.go` | DNS redirect to Technitium; quarantine drop |
| dashboard | `dashboard/services/domains.py`, `dashboard/services/patterns.py` | Domains, grants, page approvals, pattern parsing |
| dashboard | `dashboard/services/categories.py` | Categories, their domains, sync, access |
| dashboard | `dashboard/services/schedules.py`, `dashboard/services/overrides.py`, `dashboard/schedule_coverage.py` | Schedules, Use another schedule, gaps |
| dashboard | `dashboard/services/allowlist.py` | Global Always Allow and groups |
| dashboard | `dashboard/services/pausing.py` | Pause writes |
| dashboard | `dashboard/services/dns_apply.py` | "Takes effect within about a minute" vs "won't take effect until interception is started" |
| dashboard | `dashboard/services/settings_filtering.py`, `settings_cards.py` | SafeSearch, blocked-site experience, catalog refresh |
| dashboard | `dashboard/services/report.py`, `dashboard/dns_report_sync.py`, `dashboard/block_page_server.py` | Approve from Activity; DNS rows on Activity; the port-80 block page |
| dashboard | `dashboard/webapi/domains.py`, `categories.py`, `schedules.py`, `overrides.py`, `allowlist.py`, `settings.py` | API routes |
| frontend | `spa/src/pages/domains/` (`SitesTab.tsx`, `DomainDetailPage.tsx`, `AddSiteForm.tsx`, `AllowlistPages.tsx`) | Domains and Global Always Allow |
| frontend | `spa/src/pages/categories/` (`CategoriesTab.tsx`, `CategoryDetailPage.tsx`) | Categories |
| frontend | `spa/src/pages/schedules/` (`SchedulesTab.tsx`, `ScheduleDetailPage.tsx`, `WindowEditor.tsx`, `TimeZoneSelect.tsx`) | Schedules |
| frontend | `spa/src/pages/users/SafeSearchForm.tsx` | The person page's SafeSearch override |
| frontend | `spa/src/components/ShiftModeForm.tsx`, `ActiveOverrideCard.tsx`, `CoverageGapsHint.tsx`, `AccessSelector.tsx` | Use another schedule, gaps, who-it-applies-to picker |
| frontend | `spa/src/pages/settings/SafeSearchCard.tsx`, `BlockedSiteCard.tsx` | Safe search; what a blocked site shows |
| frontend | `spa/src/pages/users/SchedulesTab.tsx` | A person's schedules |
| database | `common/db.py` | `domains`, `*_domains`, `domain_paths`, `categories`, `category_*`, `schedules`, `schedule_*`, `adguard_allowlist`, `allowlist_groups`, `*_adguard_allowlist`, `*_allowlist_groups`, `category_catalog` |
| database | `common/backup.py` | All of the above except subscription-sourced `category_domains` and `category_catalog` |
| tests | `tests/test_controller_dns_rule_sources.py`, `tests/test_controller_dns_rules.py`, `tests/test_controller_dns_policy.py`, `tests/test_controller_yt_dns_rules.py` | Every rule source and the policy file |
| tests | `tests/test_matching.py`, `tests/test_wildcard_patterns.py` | Patterns and targeting |
| tests | `tests/test_schedule_eval.py`, `tests/test_schedule_fallback.py`, `tests/test_controller_policy_state.py` | Schedules, fallbacks, gaps, lockouts |
| tests | `tests/test_category_fetch.py`, `tests/test_blocklist_parser.py`, `tests/test_category_catalog_sync.py`, `tests/test_seed_idempotent.py` | Category lists |
| tests | `tests/test_api_domains.py`, `tests/test_api_categories.py`, `tests/test_api_schedules.py`, `tests/test_api_overrides.py`, `tests/test_api_allowlist.py`, `tests/test_allowlist_groups.py`, `tests/test_api_report.py` | Dashboard API |
| tests | `spa/src/pages/{domains,categories,schedules,settings}/*.test.tsx`, `spa/e2e/{domains,categories,schedules,settings}.spec.ts` | Frontend |

## Gotchas

- **Nothing reaches the DNS App without the controller.** Only the controller writes `policy.json`; with interception off every DNS-tier choice is saved but not applied, and the DNS App keeps the last policy. Only the Always Allow, Report-approval and YouTube notices say so (`apply_note()`); domain, category and schedule saves don't. Guarded by `tests/test_controller_dns_policy.py::test_main_with_no_dns_policy_sync_skips_the_writer`.
- **Write `policy.json` only when it changed.** Every write makes the DNS App reload and rebuild its indexes. Guarded by `tests/test_controller_dns_policy.py::test_an_unchanged_version_leaves_the_file_bytes_and_mtime_alone`.
- **Patterns are anchored, never substrings.** Use `matching.domain_suffix_regex_body()` everywhere so `evil-jsdelivr.net` can't match `jsdelivr\.net`. Guarded by `tests/test_matching.py::test_find_domain_rejects_substring_prefix_bypass` and `tests/test_controller_dns_rules.py::test_a_suffix_match_means_exactly_what_the_regex_body_it_came_from_means`.
- **Two spellings of one domain must compare equal.** Subscription rows are `re.escape()`d (`app\-measurement\.com`), typed ones may not be; compare with `normalize_domain_pattern()`, never raw strings. Guarded by `tests/test_controller_dns_rules.py::test_an_entry_in_any_stored_spelling_is_excepted_by_a_domains_rows_grants_or_else_by_always_allow`.
- **A bump domain is denied at DNS to every device that isn't bump-eligible, even when it is granted to everyone.** Its page, show and video checks only exist in Squid; `bump_enabled` alone isn't enough (the device must also be authenticated). Guarded by `tests/test_controller_dns_rule_sources.py::test_a_device_without_ssl_bump_is_denied_even_a_global_bump_domain` and `::test_a_bump_device_not_yet_signed_in_is_still_denied`.
- **A curated site's own grants decide on both tiers; Always Allow doesn't apply to it.** A bypass would let DNS allow what Squid still refuses. Guarded by `tests/test_controller_dns_rule_sources.py::test_always_allow_never_lifts_a_curated_splice_site` and `::test_always_allow_never_lifts_the_bump_deny_for_a_device_without_ssl_bump`.
- **Category allow rules only free exact hosts the filter lists blocked, never SafeSearch or DoH hosts, and nothing for a category assigned to no one.** A suffix-wide bypass beat SafeSearch, the anti-DoH baseline and large lists for whole domain trees. Guarded by `tests/test_controller_dns_rule_sources.py::test_safesearch_and_doh_hosts_are_never_freed` and `::test_an_unassigned_category_frees_nothing`.
- **A category over 5,000 domains works like a filter list.** It can be blocked for anyone, at all times or on any schedule; it yields to any matching Always Allow entry and shows no block page, and an embedded player's hosts reach the lifted devices it applies to through `CategoryScopeBypassRules`. Guarded by `tests/test_api_categories.py::test_a_category_over_5000_domains_can_be_blocked_for_one_person`, `tests/test_api_schedules.py::test_a_schedule_for_some_people_keeps_a_category_of_any_size` and `integrations/twitch/tests/test_twitch_categories.py::test_a_large_list_blocked_only_for_the_kid_gives_the_kid_the_bypass`.
- **Every writer of `category_domains` or `category_overrides` calls `db.bump_category_domains_version()` in its transaction** (a chunked writer in `common/category_list_store.py`: once its last chunk is in). The controller re-exports a list for the DNS plugin only when that version changes, so a writer that doesn't leaves the plugin enforcing the old list. Guarded by `tests/test_category_domains_version.py::test_every_function_that_writes_category_entries_gives_the_category_a_new_version`.
- **The category hash alone doesn't prove the rows exist.** A restore or a URL change deletes subscription rows but keeps `last_subscription_hash`, so the fetch also checks the rows are there. Guarded by `tests/test_category_fetch.py::test_fetch_and_sync_category_repopulates_when_rows_are_gone_but_the_hash_matches`.
- **An empty or partial download never replaces a list.** An error page served with 200 parses to no domains, and a failed `include:` drops part of a list; either one used to wipe the rows, so Adult or AI stopped blocking until the next good sync. A category that has rows now keeps them and the sync reports a failure. Guarded by `tests/test_category_fetch.py::test_an_answer_with_no_domains_keeps_the_last_download` and `::test_a_list_missing_an_include_keeps_the_last_download_but_a_new_category_takes_it`.
- **Subscription URLs are fetched unattended, so private targets are refused twice:** when saved, and on every redirect while fetching. Guarded by `tests/test_api_categories.py::test_private_subscription_urls_are_refused` and `tests/test_category_fetch.py::test_a_redirect_to_a_private_address_is_refused`.
- **An override is "instead of", not "in addition to".** It suppresses every other schedule for its target, including a bedtime lockout. Guarded by `tests/test_schedule_eval.py::test_override_suppresses_a_lockout_all_schedule_too`.
- **A fallback fills gaps only.** It is inactive whenever a regular schedule reaching the same target is, and a schedule for someone else doesn't count. Guarded by `tests/test_schedule_fallback.py::test_a_fallback_applies_only_while_no_other_schedule_does` and `::test_a_schedule_for_someone_else_doesnt_suppress_a_fallback`.
- **A malformed schedule must never reach the database.** A bad time zone or time makes `schedule_eval` raise and stops every DNS policy cycle, so forms and backup restores validate both. Guarded by `tests/test_backup.py::test_restore_rejects_a_schedule_with_an_invalid_time_zone_or_time` and `tests/test_api_schedules.py::test_add_needs_a_name_a_real_zone_and_a_unique_name`.
- **An Always Allow entry for a search or YouTube host switches SafeSearch off for it.** A bypass rule is step 10, before SafeSearch (step 12), and `dns_rules.AlwaysAllowRules`, unlike the category allow side, doesn't filter those hosts out. Guarded by `PolicyEngineTests.A_bypass_a_deny_and_the_https_strip_come_before_safesearch`.
- **The engine checkboxes apply even with the switch off.** People set to Always on use them, so unticking an engine removes it for them too.
- **A broken engine table fails loudly in the controller, quietly in Settings.** The policy cycle raises and the DNS App keeps the policy in force; Settings shows no engine checkboxes, says the list couldn't be read, and saves without `safesearch_engines`, so the stored choice stays.
- **A device that changes IP gets only the household-wide DNS rules until discovery records the new address and the next policy is written.** Rules name IPs, and a failing sync leaves the previous rules in place. See [Devices and identity](devices-and-identity.md).
- **Change rules in `controller/dns_rules.py` and regenerate the contract fixture.** The fixture's expected decisions are checked in. Guarded by `tests/test_dns_contract.py::test_the_checked_in_fixture_is_what_build_fixture_writes_today`.
