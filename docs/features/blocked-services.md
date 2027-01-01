# Blocked services

Popular apps and sites (a video service, a game platform, a messenger), each blocked with one switch on Services in Rules → Categories. A turned-on service is a category, so who it blocks and when are set on its own category page, with every control an ordinary category has: people, groups, devices, Everyone, schedules and exceptions. AdGuard Home had this as "Blocked services"; OptiGate reads the same public list.

**Source:** `common/service_catalog.py`, `common/service_categories.py`, `controller/service_catalog_sync.py`, `controller/filter_lists_sync.py` (`run_loop`), `controller/dns_rules.py` (`CategoryRule.answer`, `CategoryRules`), `common/matching.py` (`find_categories_for_hostname`), `dashboard/services/blocked_services.py`, `dashboard/services/service_overlap.py`, `dashboard/webapi/blocked_services.py`, `dashboard/services/categories.py` (`_refuse_service_entries`, `service_json`), `dns-plugin/src/OptiGate.Dns.Core/Policy/CategoryRule.cs` (`Answer`), `Engine/QueryMatches.cs`, `Engine/Decision.cs` (`CategoryAnswer`), `spa/src/pages/categories/ServicesCard.tsx`, `CategoriesTab.tsx`, `CategoryDetailPage.tsx`

## At a glance

- **The list.** HostlistsRegistry's `services.json` (`service_catalog.SOURCE_URL`, GPL-3.0): about 140 services in 12 groups, each a list of adblock-style rules. The controller downloads it with the filter lists (at start, every 24 hours, and within a minute of Update now on either card), checks it whole and keeps the last good copy in `service_catalog`. Never bundled or committed; tests use made-up lists.
- **On.** The switch makes a category named after the service (`"<name> (service)"` when an ordinary category has the name), blocked for **Everyone**, holding the service's rules as `category_domains` rows. Its page then narrows it.
- **Off.** The category stays with `service_enabled = 0` and no domains; who it blocked and its schedule links are kept. On again brings the domains back for those same targets. Deleting the category instead deletes its targets; the service shows as off and starts from Everyone next time.
- **Domains.** They follow the list: the controller rewrites a turned-on service's rows whenever the list changes, and hand edits are refused (409 `categories.service_managed`). A service the list drops keeps its last domains ("No longer listed") until it's turned off.
- **Blocking.** As any category: every service category is small (the biggest has about 440 domains, under `matching.MAX_SCOPED_CATEGORY_DOMAINS`), so it blocks with the block page and isn't lifted by an unrelated Always Allow entry. Activity rows are `dns_category_deny`, named after the category.
- **Also blocked by.** The card and the service's page name the other categories that block someone and list one of its domains or a parent of one (`dashboard/services/service_overlap.py`), with how many: turning the service off leaves those blocked. The starter Facebook, TikTok, Twitter/X and WhatsApp categories overlap the list's apps.
- **Category answers.** A service whose domains all ask for NXDOMAIN or an empty answer is answered that way instead of blocked, with no block page ([Category answers](#category-answers)). On the list of 2026-10-08 only iCloud Private Relay was.

## The Watch page integrations

A service is a category, so the integrations watched on the Watch page (YouTube, and any integration folder's) treat it as any category that carries their domains. Blocking such a service blocks that integration's Watch page for the people it is switched on for (its player's hosts are among the service's domains). Each integration lists such a category under "Categories that block <service> on the Watch page" on its page: unticking it there lets switched-on people's Watch page play while the service still blocks the app, the site and everyone else (`common/integration_categories.py`; [YouTube](youtube.md#blocked-right-now)). The Services card says so on those rows while the integration is on (`BlockedServices._watched_on_the_watch_page`, matched by the service's id). The YouTube service also lists `youtubekids.com`, which unticking never lifts.

## Where to change things

| Change | Where | Also |
|---|---|---|
| The list's address, bounds or checks | `common/service_catalog.py` (`SOURCE_URL`, `MAX_*`, `ServiceCatalog.parse`) | `tests/test_service_catalog.py`; `docs/security/overview.md` |
| How a rule becomes a domain, or a skip reason | `ServiceRule` in `common/service_catalog.py` | the table below; `tests/test_service_catalog.py`; a new reason needs its label (`services.skip_reasons` in `spa/src/i18n/locales/en/categories.json`) and its place in `SERVICE_SKIP_REASONS` in `spa/src/api/endpoints/blockedServices.ts` |
| Which answers a category can give | `CATEGORY_ANSWERS` and `CatalogService.answer()`; `CategoryRule.Answers` and `QueryMatches` in the plugin; `reference_decide` in `tests/dns_contract/build_fixture.py` | regenerate the contract fixture; `CategoryIndexTests`, `PolicySnapshotTests` |
| What turning on and off does | `ServiceCategories` in `common/service_categories.py`, `BlockedServices.set_enabled` | `tests/test_service_categories.py`, `tests/test_api_blocked_services.py` |
| When the list downloads | `controller/filter_lists_sync.run_loop` (the lists' schedule) | `docs/backend/controller.md` |
| The Services card or the Blocked service card | `ServicesCard.tsx`, `BlockedServiceCard` in `CategoryDetailPage.tsx` | `ServicesCard.test.tsx`, `CategoryDetailPage.test.tsx`; a new group needs its label (`services.groups`) and its place in `SERVICE_GROUPS` |

## How a rule becomes a domain

`ServiceRule.of()` reads the `$` options first (they never reach the parser), then the text before `$` with its start anchor made `||`, through `FilterListParser`, as filter lists are read. A category domain always covers the subdomains, so `|`, `||` and no anchor mean the same here.

| Rule shape | Becomes |
|---|---|
| `\|\|name^`, `\|\|name`, `\|name^`, `name^` | the name, `re.escape`d as a subscription's names are stored (so the policy's set file holds it) |
| `\|\|a*b^`, `\|a*b^`, `*name^` | a wildcard domain (the regex body inside the parser's `(?i)(?:^\|\.)(?:…)$`) |
| `\|\|name^$important` | the name |
| `\|\|name^$dnsrewrite=NXDOMAIN` | the name, asking for NXDOMAIN |
| `\|\|name^$dnsrewrite=NOERROR;;`, `$dnsrewrite`, `$empty` | the name, asking for an empty answer |
| `$dnsrewrite=REFUSED`, `SERVFAIL`, `0.0.0.0`, `::` | the name, blocked (REFUSED makes a device try another server; SERVFAIL reads as a failure) |

A rule that can't be a domain is listed on the card ("N rules not used") with its reason:

| Reason | Rule |
|---|---|
| `exception` | `@@…`: a category only blocks |
| `regex` | `/…/`: not a name |
| `address` | an IP address |
| `dnstype` | `$dnstype`: only some record types |
| `denyallow` | `$denyallow`: spares some names |
| `custom_answer` | a `$dnsrewrite` with an answer of its own |
| `client` | `$client` or `$ctag` |
| `modifier` | any other option |
| `unsupported` | not a name a category can hold (a URL path, a prefix) |

On 2026-10-08, 2,403 of 2,406 rules became domains (2,387 names, 16 wildcards). The three that didn't: Amazon's `amazonaws.com` (`$dnstype=~CNAME`; as a domain it would block every site behind AWS), QQ's `qq.com` itself (`$denyallow` spares WeChat) and Spotify's mDNS regex.

## Category answers

`policy.json`'s `categories[]` entries carry `answer`: `block` for every ordinary category and most services, `nxdomain` or `nodata` for a service whose domains all ask for that (`CatalogService.answer()`, read from the stored list at every compile; a mix, or REFUSED, SERVFAIL, `0.0.0.0` or `::`, is `block`). Apple asks a network that blocks iCloud Private Relay to answer its names with NXDOMAIN or an empty answer, so a device falls back quietly instead of showing a network error.

In the plugin, a category's answer replaces the block when every hard match (decision order step 6) is a category with that same answer, and for the first soft match (step 7). A name also in a blocking category or a deny rule gets the block, with the page if that one asks for it. The answer is `Decision.CategoryAnswer`: kind NxDomain or NoData, reason `dns_category_deny`, the category. It counts under `status.json`'s `nxdomain` / `nodata`, not `blocked`; its Activity row is the category block it was. Check a name shows it with kind `nxdomain` or `nodata` (Explain walks the same `QueryMatches`).

The plugin refuses a policy whose category lacks `answer`, has another value, or asks for the block page with an answer other than `block`; the controller's `CategoryRule` refuses the same.

## From the switch to the plugin

1. The Services card sends `PATCH /api/v1/blocked-services/<id> {"enabled": true}`. In one transaction `BlockedServices` creates or reuses the category (`ServiceCategories.turn_on`), writes its domains (`_replace_entries`, which bumps `domains_version`) and, for a new one, blocks it for Everyone.
2. The next policy cycle (about 10 s) exports the category's set file and names it in `policy.json` with its answer; the plugin loads it.
3. Each list cycle `ServiceCatalogSync` downloads the list, then `ServiceCategories.refresh()` rewrites every turned-on service's rows whose digest changed. The refresh runs even after a failed download, so after a backup restore the stored list puts the domains back.

## Gotchas

- **Turning a service on blocks every filtered device at first.** The notice says "for everyone" and points at the category page, where it is narrowed.
- **Approximations of the list's meaning.** `|name^` and `|a*b^` also block subdomains; `||name` without `^` doesn't match longer names.
- **A dropped service keeps its domains.** Dropping them would silently unblock it; it shows "No longer listed" and can be turned off, not on.
- **Domains come back about a minute after a restore.** A backup carries the category and its targets, not its domains (subscription rows never are); the restore asks for the list cycle, which refills them.
- **No list without the controller.** The list downloads only while the interception profile runs, as filter lists do; until then the card says it hasn't been downloaded.
- **Icons aren't shown.** The list's `icon_svg` is third-party markup that can carry script, so it is neither stored nor shown.
