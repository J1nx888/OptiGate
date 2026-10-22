# DNS filtering

How the household's filtering choices (curated domains and who may use them, content categories, schedules, "Shift mode now", Global Always Allow, SafeSearch and pauses) become rules: almost all of them end up as one managed block of AdGuard Home custom rules written by the controller, with Squid and nftables enforcing the parts DNS can't. Read it before changing any of those pages or `controller/adguard_sync.py`.

**Source:** `controller/adguard_sync.py`, `common/adguard_client.py`, `common/matching.py`, `common/schedule_eval.py`, `common/category_fetch.py`, `common/category_catalog_sync.py`, `common/blocklist_parser.py`, `common/allowlist_groups.py`, `controller/policy_state.py`, `dashboard/services/domains.py`, `dashboard/services/patterns.py`, `dashboard/services/categories.py`, `dashboard/services/schedules.py`, `dashboard/services/overrides.py`, `dashboard/services/allowlist.py`, `dashboard/services/pausing.py`, `dashboard/services/adguard_apply.py`, `dashboard/services/settings.py` (filtering), `dashboard/schedule_coverage.py`, `dashboard/webapi/{domains,categories,schedules,overrides,allowlist,settings}.py`, `defaults/seed_defaults.py` (starter categories), `spa/src/pages/{domains,categories,schedules,settings}/`, `spa/src/components/ShiftModeForm.tsx`

**Related:** [Controller](../backend/controller.md) · [AdGuard container](../server/adguard.md) · [Devices and identity](devices-and-identity.md) · [Database schema](../database/schema.md) · [JSON API](../dashboard/api.md) · [Frontend pages](../frontend/pages.md)

## At a glance

- **Two opposite polarities.** Domain access and Global Always Allow are allow-lists (a configured domain is denied to anyone not granted it); categories and schedules are block-lists (assigning one to someone blocks it for them). Same user/group/device/everyone shape, opposite meaning.
- **A domain with no `domains` row is allowed by default** at the DNS tier and in Squid; only categories, AdGuard's own lists, the anti-DoH baseline and (for people it is switched on for) the YouTube integration block it.
- **One writer.** Only `controller/adguard_sync.py` writes AdGuard's custom rules, every 30 s (`--adguard-interval`), and only while the `interception` compose profile runs and an AdGuard password is stored. Always Allow, Report-approval and YouTube notices say which applies (`services/adguard_apply.py` `apply_note()`).
- **Rules are per device IP.** Each rule is scoped with `$client=<ip>|<ip>…`, taken from active `device_bindings`, or left unscoped when it applies to every eligible device. Ignored (BYPASS) devices are in no rule.
- **Whole managed block, rewritten only on change**, between two marker comments in AdGuard's custom rules; anything an admin added by hand outside the markers is kept.
- **Size split for categories:** up to `matching.MAX_SCOPED_CATEGORY_DOMAINS` (5,000) domains, a category can be blocked for anyone and is expanded into rules; above it, only for Everyone, pushed to AdGuard as one of its own filter-list subscriptions.
- **Schedules** are evaluated in each schedule's own IANA time zone; a lockout schedule cuts the internet off at nftables instead of blocking categories.
- **SafeSearch / YouTube Restricted Mode** is one network-wide switch (`safesearch_enabled`) mirrored onto AdGuard's own SafeSearch.
- **Patterns** are suffix-anchored regex bodies (`matching.domain_suffix_regex_body()`: `(?:^|\.)(?:PATTERN)$`), shared by Squid, AdGuard and HAProxy; admins type domains with `*` wildcards (`matching.wildcard_to_pattern()`).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change who a domain applies to, or how grants are checked | `matching.device_domain_reason()` | Squid helpers and `adguard_sync._build_domain_deny_rules()` both call it; `tests/test_helpers_protocol.py`, `tests/test_controller_adguard_sync.py::test_build_splice_deny_rules_excludes_a_group_assigned_device` |
| Change the domain form or its pattern rules | `dashboard/services/domains.py` `add_domain()`; `services/patterns.py` `parse_domain_pattern()`; `matching.wildcard_to_pattern()` | `AddDomainCards.tsx`; `tests/test_api_domains.py`, `tests/test_wildcard_patterns.py` |
| Change a domain mode's DNS treatment | `adguard_sync.build_rules()` (bump), `build_splice_deny_rules()` (splice) | `build_ech_strip_rules()`; [security overview](../security/overview.md); `tests/test_controller_adguard_sync.py` (`test_build_rules_*`, `test_build_splice_deny_rules_*`) |
| Change how a category's list is fetched or parsed | `common/category_fetch.py` `fetch_and_sync_category()`, `_resolve_includes()`; `common/blocklist_parser.py` `parse_hostlist()` | `tests/test_category_fetch.py`, `tests/test_blocklist_parser.py` |
| Change who a category blocks, or the size limit | `dashboard/services/categories.py` `update_access()`, `bulk_access()`, `add_to_schedule()`; `dashboard/services/schedules.py` `too_large_categories()`; `matching.MAX_SCOPED_CATEGORY_DOMAINS` | `adguard_sync.build_category_deny_rules()`, `sync_category_subscriptions()`; `CategoryDetailPage.tsx`, `ScheduleDetailPage.tsx`; `tests/test_api_categories.py::test_an_oversized_category_can_only_be_blocked_for_everyone`, `tests/test_api_schedules.py` |
| Change category DNS rules | `adguard_sync.build_category_deny_rules()`, `_native_block_allow_rules()` | `yt_block.py` (reads category state the same way); `tests/test_controller_adguard_sync.py` (`test_build_category_deny_rules_*`, `test_native_*`) |
| Add or change a starter category | `DEFAULT_CATEGORIES` in `defaults/seed_defaults.py` | [seed data](../backend/seed-data.md); `tests/test_seed_idempotent.py` |
| Change the "Add from catalog" picker | `common/category_catalog_sync.py` `build_catalog()`; `services/categories.py` `catalog_combo()` | `common/data/v2fly_category_catalog.tsv` (first-run seed); `tests/test_category_catalog_sync.py` |
| Change when a schedule is active | `common/schedule_eval.py` (`window_is_active()`, `schedule_is_active_for_target()`) | Every caller: `adguard_sync`, `policy_state`, `yt_block`, `schedule_coverage`; `tests/test_schedule_eval.py`, `tests/test_schedule_fallback.py` |
| Change schedule editing rules | `dashboard/services/schedules.py` (`validate_windows()`, `update_schedule()`, `copy_schedule()`) | `WindowEditor.tsx`, `ScheduleDetailPage.tsx`; `tests/test_api_schedules.py` |
| Change "Shift mode now" | `dashboard/services/overrides.py` `add_override()` | `ShiftModeForm.tsx`, `ActiveOverrideCard.tsx`; `tests/test_api_overrides.py`, `tests/test_schedule_eval.py::test_override_suppresses_a_lockout_all_schedule_too` |
| Change coverage-gap detection | `dashboard/schedule_coverage.py` | `GapsCard` in `SchedulesPage.tsx`, `CoverageGapsHint.tsx`; `tests/test_schedule_fallback.py` |
| Change Global Always Allow or its groups | `dashboard/services/allowlist.py`; `common/allowlist_groups.py` | `adguard_sync.build_adguard_allow_rules()`, `_excepted_ips_for_pattern()`; `AlwaysAllowCard.tsx`, `AllowlistPages.tsx`; `tests/test_api_allowlist.py`, `tests/test_allowlist_groups.py` |
| Change Approve-from-Report for a DNS block | `dashboard/services/report.py` `approve()`, `_approve_always_allow()`, `_approve_domain()` | `tests/test_api_report.py` |
| Change SafeSearch | `adguard_sync.sync_safesearch()`; `services/settings.py` `update_filtering()` | `FilteringOptionsCard` in `FilteringCards.tsx`; `tests/test_controller_adguard_sync.py` (`test_sync_safesearch_*`) |
| Add a new kind of AdGuard rule | A `build_*_rules()` in `controller/adguard_sync.py`, added to `_sync_custom_rules()` | It must survive `_merge_duplicate_domain_rules()` (use the `_domain_rule()` shapes); `tests/test_controller_adguard_sync.py` |
| Change the anti-DoH baseline | `_DOH_CANARY_DOMAINS`, `_DOH_PROVIDER_DOMAINS` in `controller/adguard_sync.py` | `_NEVER_AUTO_ALLOW` must keep excluding them; `tests/test_controller_adguard_sync.py::test_build_anti_doh_rules_covers_known_public_doh_providers` |
| Add a setting | `common/db.py` setting key, the service that writes it | `common/backup.py` `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS`; `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded` |

## Where each rule is enforced

| Mechanism | Enforced by | Applies to | Effect |
|---|---|---|---|
| Domain grants, `splice` mode | AdGuard (`build_splice_deny_rules()`); Squid SNI check for bump devices (`sni_helper.py splice`) | Devices not granted the domain | DNS answer denied; on a bump device also refused by Squid |
| Domain grants, `bump` mode | AdGuard (`build_rules()`); Squid path, show and video checks (`authz_helper.py`) | Devices not bump-eligible, or not granted | DNS denied; bump devices get decrypted checks |
| `trusted` domains | No domain rule | Everyone | Never decrypted, checked or logged; a category listing the host can still deny it to devices the row doesn't grant |
| Categories up to 5,000 domains | AdGuard custom rules (`build_category_deny_rules()`) | Assigned devices, or devices an active schedule gates | DNS denied |
| Categories over 5,000 domains | AdGuard filter subscription (`sync_category_subscriptions()`) | Everyone, always or during a global schedule | DNS denied by AdGuard's own engine |
| Lockout schedules, pauses | nftables `quarantine_v4` (`controller/policy_state.py`); one AdGuard rule (`QuarantineAnswers`) | Their targets | Everything dropped except the box's own ports 80 and 443 (the kids' pages) and DNS, where every name is answered with the box's address |
| Global Always Allow | AdGuard `@@` rules (`build_adguard_allow_rules()`) and exceptions inside category denies | Granted devices | Lifts AdGuard-list and category blocks |
| SafeSearch | AdGuard's own SafeSearch (`sync_safesearch()`) | Every device using AdGuard | Search engines and YouTube answered with their safe versions |
| Anti-DoH baseline | AdGuard (`build_anti_doh_rules()`) | Everyone, always | Browsers' one-click DNS-over-HTTPS fails closed |

DNS rules only bind devices whose DNS reaches AdGuard: with interception running, nftables redirects `authenticated_v4` devices' udp/tcp 53 and tcp 853, and `unauthenticated_v4` devices' udp 53 and tcp 853, to AdGuard's port (`ADGUARD_DNS_PORT`, default 5354). Ignored devices bypass all of it. See [interception](../server/interception.md).

## End-to-end flow

1. **Admin action.** For example, the admin blocks the TikTok category for Alex on its category page: `PUT /api/v1/categories/<id>/access` -> `services/categories.py` `update_access()` replaces `categories.is_global` and the `category_users` / `category_groups` / `category_devices` rows in one transaction.
2. **List.** The category's `category_domains` rows came from its `subscription_url` (`category_fetch.fetch_and_sync_category()`, run on add, on "Sync now" and daily by the controller) plus any manual rows.
3. **Controller cycle** (`adguard_sync.run_loop()`, every 30 s): `_fetch_eligible_devices()` reads every active binding (BYPASS excluded) with its device, group and person.
4. **Build.** `build_category_deny_rules()` sees TikTok applies to Alex's devices (`matching.category_applies_to_device()`) and emits, per domain pattern, `/(?i)(?:^|\.)(?:tiktok\.com)$/$client=<Alex's IPs>,dnsrewrite=NOERROR;A;<block page IP>`.
5. **Assemble.** `_sync_custom_rules()` concatenates every builder's rules, merges duplicates (`_merge_duplicate_domain_rules()`), wraps them in the managed-block markers, and writes AdGuard's custom rules (`adguard_client.set_custom_rules()`) only if the result differs from what AdGuard holds.
6. **Other AdGuard settings** in the same cycle: over-threshold category subscriptions, the SafeSearch switch, and the `optigate.home` DNS rewrite. Each step runs even if another fails; failures reach the Events page as `adguard_sync` errors.
7. **Query.** Alex's tablet looks up `www.tiktok.com`; nftables sends the query to AdGuard, which matches the `$client=` rule and answers with the block-page IP (or a plain block when no block-page IP is configured).
8. **What Alex sees.** Plain HTTP reaches `dashboard/block_page_server.py` on port 80, which shows a page and logs `dns_tier_denied`. HTTPS finds nothing listening and fails.
9. **Report.** `dashboard/adguard_report_sync.py` polls AdGuard's query log every 15 s and back-fills `access_log`: `dns_hard_deny` for answers pointing at the block-page IP on a managed pattern, `dns_category_deny` / `dns_native_filter_deny` for AdGuard's own lists, and sampled `dns_tier_allowed` lookups. The parent can Approve from there.

## Domain access

A `domains` row is a curated site: a suffix-anchored pattern, a mode and who may use it. Grants are `is_global` (everyone), `user_domains`, `group_domains` and `device_domains`; `matching.device_domain_reason()` checks them in that order and returns `global_domain`, `user_domain`, `group_domain` or `device_domain` (the access-log reason), or None.

| Mode | Squid (bump devices) | DNS for a device without a grant | DNS for a granted device |
|---|---|---|---|
| `splice` (default) | SNI-only check, never decrypted (`sni_helper.py splice`) | Denied (`build_splice_deny_rules()`) | Resolves |
| `bump` | Decrypted; path rules (`domain_paths`), Crunchyroll shows, the YouTube embed check | Denied | Resolves only if the device is also bump-eligible (`build_rules()`); its HTTPS record is withheld (`build_ech_strip_rules()`) |
| `trusted` | Spliced, never checked or logged | Resolves (no rule) | Resolves |

A `bump` domain with no `domain_paths` rows allows only `/` (`authz_helper._path_allowed_or_bare_root()`); path rules are per domain, not per person. "Approve a page" on a person's filtered Domains view (`services/domains.py` `approve_page()`) creates or reuses a `bump` domain, adds a path rule from the URL (query kept, tracking parameters dropped) and grants it to that person. The Domains list hides `protected` rows (Crunchyroll's infrastructure and the YouTube embed host), and they can't be deleted ([Crunchyroll](crunchyroll.md)).

Patterns: the forms take a domain with optional `*` wildcards; `matching.wildcard_to_pattern()` turns `*mqtt*.facebook.com` into `[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com` and refuses a wildcard in the registrable name or its ending. "Regular expression (advanced)" stores a raw regex body instead. `patterns.find_duplicate_pattern()` refuses a second spelling of the same domain, and `matching.normalize_domain_pattern()` (strip every backslash) is the comparison key everywhere two spellings must agree.

## Categories

A category is a named block list: `categories` (name, `subscription_url`, `is_global`, `last_synced_at`, `last_subscription_hash`) with its domains in `category_domains` (`source` = `subscription` or `manual`).

| Part | Behaviour | Code |
|---|---|---|
| Starter categories | Adult, Gambling, Drugs, Fraud & Scams, Facebook, TikTok, Twitter/X, WhatsApp (BlockListProject AdGuard lists), AI (v2fly list plus seeded manual domains), Weapons (manual only); none blocked for anyone until assigned; a deleted one stays deleted (`deleted_category_names`) | `defaults/seed_defaults.py` `DEFAULT_CATEGORIES` |
| Fetch | `subscription_url` fetched (20 s timeout, 64 MiB cap), v2fly `include:` lines followed (at most 300 files, 256 MiB in all), parsed, each domain stored `re.escape()`d; only `subscription` rows are replaced; skipped when the parsed list's hash is unchanged and its rows exist | `category_fetch.fetch_and_sync_category()` |
| Formats | AdGuard `\|\|domain^`, hosts files, one URL per line, bare domains, v2fly `domain:` / `full:` lines with `@attribute` tags | `blocklist_parser.parse_hostlist()` |
| When it runs | On add (first sync inline), "Sync now" (one, selected, or all), and daily in the controller (`--category-fetch-interval`, interception profile only) | `services/categories.py`, `category_fetch.run_loop()` |
| URL safety | Private, loopback, link-local, reserved and multicast IP literals and `localhost` refused when saved; redirects to them refused when fetched | `services/categories.validate_subscription_url()`, `category_fetch._PublicOnlyRedirects` |
| Manual domains | Added one at a time (same pattern rules as domains) or pasted in bulk (one domain or URL per line, stored as escaped literals); only manual rows can be removed | `add_domain()`, `bulk_add_domains()`, `delete_domain()` |
| Catalog picker | "Add from catalog" lists v2fly `category-*` files, refreshed daily by the dashboard (and from Settings), seeded from `common/data/v2fly_category_catalog.tsv` on an empty table; region-specific entries hidden unless `show_region_specific_categories` is on | `common/category_catalog_sync.py`, `services/categories.catalog_combo()` |
| Who it blocks | Everyone, or people, groups and devices; above 5,000 domains Everyone only, at all times or on a schedule for Everyone, enforced by the server | `services/categories.update_access()`, `bulk_access()`, `add_to_schedule()`; `services/schedules.update_schedule()`, `bulk_access()` |
| Lookup | "Which categories list this domain?" | `GET /api/v1/categories/lookup`, `matching.find_categories_for_hostname()` |

**Category rules** (`build_category_deny_rules()`), for every category with 1–5,000 domains:

1. A device is denied when the category applies to it (`category_applies_to_device()`) or a non-lockout schedule listing the category is active for it now (`schedule_is_active_for_device()`) and targets it (`schedule_applies_to_device()`).
2. Deny sets are unioned per normalized pattern across categories, so a domain in two categories is denied if either applies.
3. A pattern that also has a `domains` row is excepted for devices that row grants; otherwise a matching Global Always Allow entry excepts the devices it applies to (`_excepted_ips_for_pattern()`).
4. One rule per pattern, unscoped when it denies every eligible device.
5. Allow side (`_native_block_allow_rules()`, internal #38): for hosts AdGuard's own lists blocked in the last 30 days (`dns_native_filter_deny` rows, at most 2,000 hosts) under a pattern of a category assigned to anyone, an exact-host `@@` rule frees each device no active category denies. Search-engine, YouTube and DoH hosts are never freed (`_NEVER_AUTO_ALLOW`), so this can't switch off SafeSearch.

**Over-threshold categories** (`sync_category_subscriptions()`): the category's `subscription_url` is added to AdGuard's own filter lists (`adguard_client.add_filter_url()`) and enabled only while `is_global` is set or a global, non-lockout schedule listing it is active (bare clock check, no overrides). Subscriptions are only ever enabled or disabled, never removed.

## Schedules

| Part | Behaviour | Code |
|---|---|---|
| Windows | Each schedule has 1–20 `schedule_windows` (days, `HH:MM` start and end); end before start = overnight, crossing into the next day; equal = all day; active while any window is open | `schedule_eval.window_is_active()`, `services/schedules.validate_windows()` |
| Time zone | Every schedule stores its own IANA zone (validated against `zoneinfo`); the household zone (`household_time_zone`) is the default for new ones and for display | `schedules.time_zone` |
| What it does | `lockout_all = 0`: blocks its `schedule_categories` for its targets while active. `lockout_all = 1`: cuts its targets off entirely at nftables (`controller/policy_state.py`) | `build_category_deny_rules()`, `schedule_eval.is_full_lockout_active()` |
| Targets | Everyone (`is_global`), or `schedule_users` / `schedule_groups` / `schedule_devices` | `matching.schedule_applies_to_target()` |
| Fallback | `is_fallback = 1`: active only while its own windows are open and none of the target's regular schedules is | `schedule_eval.schedule_is_active_for_target()` |
| Coverage gaps | Spans in the current week where a person, group or device with schedules has none active (so only always-on categories apply); shown on the Schedules page, the schedule's page and the person's page; logged as `schedule_coverage` events when they appear or close (checked every 10 minutes) | `dashboard/schedule_coverage.py` |
| Copy | New schedule with the same windows, zone, flags, categories and targets, named "Copy of …" | `services/schedules.copy_schedule()` |

`schedules.is_mode` is not read by anything. Saving a schedule is one transaction (`update_schedule()`); a target or category deleted meanwhile rolls the whole save back (`common.stale_selection`).

**From the other side (internal #256).** A category's page has a Schedules card: the schedules it is in, with who each is set for and whether it is on now, and it adds or removes one `schedule_categories` row at a time (`POST` / `DELETE /api/v1/categories/<id>/schedules`, `services/categories.add_to_schedule()` / `remove_from_schedule()`) without re-saving the schedule; each change is an Events row (source `schedules`). A category over the size limit only joins a schedule for Everyone (an over-threshold category on any other schedule would not be enforced, see above). The person, group and device pages share one Schedules card: a "Blocked at all times" line, then every schedule that reaches them with the categories it blocks named, through what, and whether it is on now. Both come from `dashboard/services/schedule_reach.py`, built on the same calls as `build_category_deny_rules()` (`tests/test_schedule_reach.py` checks the device view against it); the Kids Dashboard's "until" uses its `ends()`.

**Shift mode now** (`dashboard/services/overrides.py`, `POST /api/v1/schedule-overrides`) forces one schedule active for one person, group or device "instead of" its others: while an override exists for a target, the overridden schedule is the only active one for it, lockouts included (`schedule_eval.schedule_is_active_for_target()`). It ends after 1–1,440 minutes, at a wall-clock time in the household zone, or when the schedule next starts on its own (within 24 hours). The schedule must already target that person, group or device (`overrides.not_assigned`), and a new override replaces the target's previous one. A device-level override wins over a person's, which wins over a group's. Over-threshold category subscriptions ignore overrides: they are household-wide.

## Global Always Allow

`adguard_allowlist` holds hosts that must not be blocked by an AdGuard-side list for their audience (`is_global` or `user_` / `group_` / `device_adguard_allowlist`). It is a narrower claim than a `domains` row, so the two stay separate.

| Effect | Code |
|---|---|
| One `@@` rule per entry, scoped to the devices it applies to (unscoped when all), beating AdGuard's own lists, over-threshold category subscriptions and the uBlockOrigin extras | `build_adguard_allow_rules()` |
| Excepts the same devices from OptiGate's own category deny rules for the same normalized pattern, by leaving their IPs out of the deny rule | `_excepted_ips_for_pattern()` |
| Ignored for a host that has its own `domains` row; adding such an entry is refused (`allowlist.add.has_domain_row`) | internal #45 |

**Groups** (`allowlist_groups`, internal #27) bundle entries for one app, e.g. a messaging app's dozen hosts. A group owns who its members apply to, written through to every member's own scope rows (`common/allowlist_groups.py` `set_group_scope()`), so enforcement reads only per-entry rows. A grouped entry's own scope can't be edited (`allowlist.access.in_group`); taking it out of the group keeps its scope; deleting a group deletes its entries; removing the last member deletes the group.

**From the Report** (`services/report.py` `approve()`): a DNS block on a site with no `domains` row becomes an Always Allow entry for the person, group, device or everyone (`_approve_always_allow()`). When a category blocks a parent domain, the admin is asked to allow the parent instead (internal #44); when the entry belongs to a group, the admin is sent to the group. A DNS block on a curated `splice` site becomes a domain grant instead, and one on a `bump` site is refused (`report.approve.bump_site`): allowing it at DNS would skip its decrypted checks.

## SafeSearch and Restricted Mode

| Item | Value |
|---|---|
| Setting | `safesearch_enabled` (`"1"` on, default off), Settings > Filtering, saved with the AdGuard address and the blocked-site experience (`PUT /api/v1/settings/filtering`, `services/settings.update_filtering()`) |
| Enforcement | `adguard_sync.sync_safesearch()` flips only AdGuard's master SafeSearch `enabled` field, leaving the per-engine choices made in AdGuard's own UI untouched |
| Scope | Every device using AdGuard; there is no per-person version |
| Exceptions | The YouTube integration exempts the embedded player's host for devices whose Watch page can play ([YouTube](youtube.md)); `_NEVER_AUTO_ALLOW` keeps category allow rules from exempting any search or YouTube host |
| Report | AdGuard's `FilteredSafeSearch` answers are logged as allowed lookups, never as approvable blocks (internal #54) |

## Pauses and lockouts

Pausing and full-lockout schedules work at nftables, not DNS: `controller/policy_state.py` `compute_desired_policy()` puts a device's IPs in the `quarantine` set, whose traffic is dropped. A device is quarantined when `devices.quarantined_at` is set (device, group or person pause), its person has `users.paused_at` (covers devices the person logs in later), the whole house is paused (setting `household_paused_at`, except the device that clicked it), or a lockout schedule is active for it. Ignored devices are never paused. Pause controls and their rules: [Devices and identity](devices-and-identity.md#pausing).

## The managed AdGuard block

`controller/adguard_sync.py` `_sync_custom_rules()` builds the block in this order:

| Builder | Rule shape | For |
|---|---|---|
| `build_rules()` | `/(?i)(?:^\|\.)(?:P)$/$client=…[,dnsrewrite=NOERROR;A;<ip>]` | `bump` domains: every device not bump-eligible or not granted (the YouTube embed pattern skipped) |
| `build_splice_deny_rules()` | Same | `splice` domains: every device not granted |
| `build_category_deny_rules()` | Same, unscoped when it covers everyone; plus exact-host `@@` rules | Categories up to 5,000 domains |
| `build_youtube_stage_rules()` | Exact-host deny; typed `@@` for the embed host | [YouTube](youtube.md) |
| `build_anti_doh_rules()` | Unscoped deny | `use-application-dns.net` and the common public DoH hosts |
| `build_ech_strip_rules()` | `…$client=…,dnstype=HTTPS` | `bump` domains, for bump-eligible granted devices: no ECH, so Squid sees the real SNI |
| `build_adguard_allow_rules()` | `@@/(?i)(?:^\|\.)(?:P)$/[$client=…]` | Global Always Allow entries without a `domains` row |

| Rule | Code |
|---|---|
| Eligible devices: every active binding, joined to its device, group and person; BYPASS excluded; an orphaned binding (deleted device) still gets denies | `_fetch_eligible_devices()` |
| Rules sharing a body and action are merged into one (union of clients, unscoped wins); a deny, an allow and an ECH strip for one body stay separate | `_merge_duplicate_domain_rules()` |
| The block sits between `_MARKER_BEGIN` and `_MARKER_END`; everything outside is kept; a dangling begin marker drops the rest | `_strip_managed_block()` |
| AdGuard is written only when the full rule list changed | `_sync_custom_rules()` |
| Block-page answers need `--dashboard-url` (from `DASHBOARD_URL`) with a plain IPv4 host | `optigate_rewrite.parse_block_page_ip()` |
| The address and credentials come from the dashboard's `adguard_url`, `adguard_username` and `adguard_password` settings; no password means no AdGuard loop at all, with an Events entry | `controller/main.py` `_resolve_adguard_url()`, `_resolve_adguard_credentials()` |

AdGuard's REST client (`common/adguard_client.py`) and the container's own setup are described in [the AdGuard doc](../server/adguard.md).

## Access-log reasons

Canonical list: "Access-log reason values" in [the schema doc](../database/schema.md).

| Reason | Written by | Meaning |
|---|---|---|
| `global_domain`, `user_domain`, `group_domain`, `device_domain` | Squid helpers | Allowed by that grant |
| `domain_not_assigned` | Squid helpers | Configured domain, not granted to this device |
| `unconfigured_domain` | Squid helpers | No `domains` row: allowed by default |
| `path_not_allowed` | `authz_helper.py` | `bump` domain, path not in its rules |
| `dns_tier_denied` | `block_page_server.py` | Plain-HTTP visit to an OptiGate DNS deny |
| `dns_hard_deny` | `adguard_report_sync.py` | Query answered with the block-page IP for a managed pattern |
| `dns_category_deny` | `adguard_report_sync.py` | Blocked by an over-threshold category's subscription (`block_source` = category name) |
| `dns_native_filter_deny` | `adguard_report_sync.py` | Blocked by AdGuard's own default list or the uBlockOrigin extras; hidden on the Report by default |
| `dns_tier_allowed` | `adguard_report_sync.py` | Sampled ordinary lookup; hidden by default, kept 30 days |

## File map

| Scope | File | Role |
|---|---|---|
| backend | `controller/adguard_sync.py` | Every rule builder, the managed block, subscriptions, SafeSearch |
| backend | `common/adguard_client.py` | AdGuard REST client |
| backend | `common/matching.py` | Pattern anchoring and wildcards, grants, category and schedule targeting, category lookup, `MAX_SCOPED_CATEGORY_DOMAINS` |
| backend | `common/schedule_eval.py` | Windows, overrides, fallbacks, lockouts, coverage spans |
| backend | `common/category_fetch.py`, `common/blocklist_parser.py` | Category list fetch and parse |
| backend | `common/category_catalog_sync.py` | Catalog of v2fly lists for the picker |
| backend | `common/allowlist_groups.py` | Always Allow group scope write-through |
| backend | `controller/policy_state.py` | Pause and lockout quarantine overlay |
| backend | `controller/main.py` | Starts `adguard_sync.run_loop()` and `category_fetch.run_loop()` |
| backend | `defaults/seed_defaults.py` | Starter categories |
| server | `proxy/sni_helper.py`, `proxy/authz_helper.py` | Squid-side domain, path and mode checks for bump devices |
| server | `phase3/nftables-manager/internal/nft/knftables_adapter.go` | DNS redirect to AdGuard; quarantine drop |
| dashboard | `dashboard/services/domains.py`, `dashboard/services/patterns.py` | Domains, grants, page approvals, pattern parsing |
| dashboard | `dashboard/services/categories.py` | Categories, their domains, sync, access |
| dashboard | `dashboard/services/schedules.py`, `dashboard/services/overrides.py`, `dashboard/schedule_coverage.py` | Schedules, Shift mode now, gaps |
| dashboard | `dashboard/services/allowlist.py` | Global Always Allow and groups |
| dashboard | `dashboard/services/pausing.py` | Pause writes |
| dashboard | `dashboard/services/adguard_apply.py` | "Takes effect within about a minute" vs "won't take effect until interception is started" |
| dashboard | `dashboard/services/settings.py` | SafeSearch, blocked-site experience, catalog refresh |
| dashboard | `dashboard/services/report.py`, `dashboard/adguard_report_sync.py`, `dashboard/block_page_server.py` | Approve from the Report; DNS rows on the Report; the port-80 block page |
| dashboard | `dashboard/webapi/domains.py`, `categories.py`, `schedules.py`, `overrides.py`, `allowlist.py`, `settings.py` | API routes |
| frontend | `spa/src/pages/domains/` (`DomainsPage.tsx`, `DomainDetailPage.tsx`, `AddDomainCards.tsx`, `AlwaysAllowCard.tsx`, `AllowlistPages.tsx`) | Domains and Global Always Allow |
| frontend | `spa/src/pages/categories/` (`CategoriesPage.tsx`, `CategoryDetailPage.tsx`) | Categories |
| frontend | `spa/src/pages/schedules/` (`SchedulesPage.tsx`, `ScheduleDetailPage.tsx`, `WindowEditor.tsx`, `TimeZoneSelect.tsx`) | Schedules |
| frontend | `spa/src/components/ShiftModeForm.tsx`, `ActiveOverrideCard.tsx`, `CoverageGapsHint.tsx`, `AccessSelector.tsx` | Shift mode now, gaps, who-it-applies-to picker |
| frontend | `spa/src/pages/settings/FilteringCards.tsx` | Catalog, AdGuard filter lists, SafeSearch, blocked-site experience |
| frontend | `spa/src/pages/users/ScheduleCards.tsx` | A person's active schedules |
| database | `common/db.py` | `domains`, `*_domains`, `domain_paths`, `categories`, `category_*`, `schedules`, `schedule_*`, `adguard_allowlist`, `allowlist_groups`, `*_adguard_allowlist`, `*_allowlist_groups`, `category_catalog` |
| database | `common/backup.py` | All of the above except subscription-sourced `category_domains` and `category_catalog` |
| tests | `tests/test_controller_adguard_sync.py`, `tests/test_controller_yt_dns_rules.py` | Every rule builder and the sync |
| tests | `tests/test_matching.py`, `tests/test_wildcard_patterns.py` | Patterns and targeting |
| tests | `tests/test_schedule_eval.py`, `tests/test_schedule_fallback.py`, `tests/test_controller_policy_state.py` | Schedules, fallbacks, gaps, lockouts |
| tests | `tests/test_category_fetch.py`, `tests/test_blocklist_parser.py`, `tests/test_category_catalog_sync.py`, `tests/test_seed_idempotent.py` | Category lists |
| tests | `tests/test_api_domains.py`, `tests/test_api_categories.py`, `tests/test_api_schedules.py`, `tests/test_api_overrides.py`, `tests/test_api_allowlist.py`, `tests/test_allowlist_groups.py`, `tests/test_api_report.py` | Dashboard API |
| tests | `spa/src/pages/{domains,categories,schedules,settings}/*.test.tsx`, `spa/e2e/{domains,categories,schedules,settings}.spec.ts` | Frontend |

## Gotchas

- **Nothing reaches AdGuard without the controller.** Only the controller writes AdGuard's rules, SafeSearch and category subscriptions, and only with an AdGuard password stored; with interception off every DNS-tier choice is saved but not applied. Only the Always Allow, Report-approval and YouTube notices say so (`apply_note()`); domain, category and schedule saves don't. Guarded by `tests/test_controller_adguard_sync.py::test_sync_once_runs_every_step_even_when_an_earlier_one_fails` (each step runs independently).
- **Two rules with the same body cancel each other in AdGuard.** Every builder's output must go through `_merge_duplicate_domain_rules()`, and a new rule shape must parse in `_split_rule()`. Guarded by `tests/test_controller_adguard_sync.py::test_sync_once_merges_a_bump_domain_that_is_also_a_scoped_category_domain` and `::test_merge_never_combines_an_allow_rule_with_a_deny_rule_for_the_same_body`.
- **Write AdGuard only when the rules changed.** Every write makes AdGuard rebuild its whole engine, and a lookup during the rebuild can get a real answer the device then caches. Guarded by `tests/test_controller_adguard_sync.py::test_sync_once_skips_the_write_when_nothing_changed`.
- **Patterns are anchored, never substrings.** Use `matching.domain_suffix_regex_body()` everywhere so `evil-jsdelivr.net` can't match `jsdelivr\.net`. Guarded by `tests/test_matching.py::test_find_domain_rejects_substring_prefix_bypass` and `tests/test_controller_adguard_sync.py::test_domain_rule_shape_mirrors_matching_pys_own_anchoring`.
- **Two spellings of one domain must compare equal.** Subscription rows are `re.escape()`d (`app\-measurement\.com`), typed ones may not be; compare with `normalize_domain_pattern()`, never raw strings. Guarded by `tests/test_controller_adguard_sync.py::test_build_category_deny_rules_differently_escaped_spellings_are_one_pattern`.
- **A bump domain is denied at DNS to every device that isn't bump-eligible, even when it is granted to everyone.** Its page, show and video checks only exist in Squid; `bump_enabled` alone isn't enough (the device must also be authenticated). Guarded by `tests/test_controller_adguard_sync.py::test_build_rules_still_denies_a_non_bump_eligible_device_even_on_a_global_domain` and `::test_build_rules_still_denies_a_bump_enabled_device_that_is_not_yet_authenticated`.
- **A curated site's own grants decide on both tiers; Always Allow doesn't apply to it.** An `@@` rule would let DNS allow what Squid still refuses (internal #45). Guarded by `tests/test_controller_adguard_sync.py::test_build_splice_deny_rules_ignores_always_allow_for_a_curated_site` and `::test_build_rules_allowlist_never_lifts_the_bump_deny_for_a_non_bump_device`.
- **Category allow rules only free exact hosts AdGuard's own lists blocked, never SafeSearch or DoH hosts, and nothing for a category assigned to no one.** A suffix-wide `@@` beat SafeSearch, the anti-DoH baseline and large subscriptions for whole domain trees (internal #38). Guarded by `tests/test_controller_adguard_sync.py::test_safesearch_and_doh_hosts_are_never_freed` and `::test_build_category_deny_rules_unassigned_category_frees_nothing`.
- **A category over 5,000 domains can only be blocked for Everyone, and per-person schedules don't block it.** `build_category_deny_rules()` skips it and `sync_category_subscriptions()` follows only global schedules, so the dashboard keeps it off any schedule that isn't for Everyone: adding it from the category page, saving a schedule that lists or keeps it, and moving such a schedule off Everyone (one at a time, or in bulk, where it is skipped and named) are all refused. A category that grows past the limit on a sync is flagged "not enforced" where it already is, and that schedule's next save is refused until it comes off. Guarded by `tests/test_api_categories.py::test_an_oversized_category_can_only_be_blocked_for_everyone`, `::test_a_category_too_large_to_scope_only_joins_a_schedule_for_everyone`, `tests/test_api_schedules.py::test_saving_a_too_large_category_on_a_schedule_not_for_everyone_is_refused` and `::test_bulk_access_skips_and_names_schedules_with_a_too_large_category`.
- **The category hash alone doesn't prove the rows exist.** A restore or a URL change deletes subscription rows but keeps `last_subscription_hash`, so the fetch also checks the rows are there (internal #52). Guarded by `tests/test_category_fetch.py::test_fetch_and_sync_category_repopulates_when_rows_are_gone_but_the_hash_matches`.
- **Subscription URLs are fetched unattended, so private targets are refused twice:** when saved, and on every redirect while fetching (internal #102). Guarded by `tests/test_api_categories.py::test_private_subscription_urls_are_refused` and `tests/test_category_fetch.py::test_a_redirect_to_a_private_address_is_refused`.
- **An override is "instead of", not "in addition to".** It suppresses every other schedule for its target, including a bedtime lockout. Guarded by `tests/test_schedule_eval.py::test_override_suppresses_a_lockout_all_schedule_too`.
- **A fallback fills gaps only.** It is inactive whenever a regular schedule reaching the same target is, and a schedule for someone else doesn't count. Guarded by `tests/test_schedule_fallback.py::test_a_fallback_applies_only_while_no_other_schedule_does` and `::test_a_schedule_for_someone_else_doesnt_suppress_a_fallback`.
- **A malformed schedule must never reach the database.** A bad time zone or time makes `schedule_eval` raise and stops every AdGuard cycle (internal #51), so forms and backup restores validate both. Guarded by `tests/test_backup.py::test_restore_rejects_a_schedule_with_an_invalid_time_zone_or_time` and `tests/test_api_schedules.py::test_add_needs_a_name_a_real_zone_and_a_unique_name`.
- **SafeSearch writes only AdGuard's master switch.** Overwriting the per-engine booleans would undo choices made in AdGuard's own UI. Guarded by `tests/test_controller_adguard_sync.py::test_sync_safesearch_never_touches_per_service_booleans`.
- **An Always Allow entry for a search or YouTube host switches SafeSearch off for it.** An `@@` match makes AdGuard skip its SafeSearch / Restricted Mode rewrite for that host, and `build_adguard_allow_rules()`, unlike the category allow side, doesn't filter those hosts out. No guarding test.
- **The anti-DoH baseline means the managed block is never empty.** Its minimum healthy size is `len(build_anti_doh_rules())`. Guarded by `tests/test_controller_adguard_sync.py::test_sync_once_always_includes_the_anti_doh_baseline_even_with_nothing_else_configured`.
- **Without a block-page IP, OptiGate's own DNS denies don't reach the Report.** They become plain blocks from AdGuard's custom-rules list, which `adguard_report_sync.correlate_once()` skips; only native-list blocks and allowed samples are back-filled. No guarding test.
- **A device that changes IP is unfiltered at DNS until discovery records the new address and the next sync runs.** Rules name IPs, and a failing sync leaves the previous rules in place (internal #51). See [Devices and identity](devices-and-identity.md).
