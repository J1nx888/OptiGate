# Seed data

What OptiGate puts into a database on its own: the starter rows written by `defaults/seed_defaults.py`, the AI-site list in `defaults/ai_sites_seed.py`, and the two bundled data files in `common/data/`. Read it before adding, changing or removing any built-in data.

**Source:** `defaults/seed_defaults.py`, `defaults/ai_sites_seed.py`, `common/data/v2fly_category_catalog.tsv`, `common/data/oui_prefixes.tsv`, `common/data/safesearch.json`, `common/data/google_supported_domains.txt`, `proxy/entrypoint.sh`, `common/db.py` (`_migrate_locked()`), `common/category_catalog_sync.py`, `common/oui_lookup.py`
**Related:** [Backend overview](overview.md), [Common library](common-library.md), [Database schema](../database/schema.md), [Squid proxy container](../server/proxy.md), [DNS filtering](../features/dns-filtering.md), [Crunchyroll](../features/crunchyroll.md)

## At a glance

- `seed_defaults.py` runs on every start of the proxy container (`proxy/entrypoint.sh`, as the `proxy` user, before Squid starts). Nothing else runs it except the tests.
- **Nothing of an integration's is seeded**. Crunchyroll's domain rows and path rules are created when it is switched on (`common/integration_switch.py`, lists in `common/crunchyroll_defaults.py`). `seed()` only calls `integration_switch.reconcile_all()`: a switched-on integration gets defaults new in this release, a switched-off one has no rows. A fresh install has no `domains` rows at all.
- It writes 22 infrastructure domains (19 `splice`, 2 `trusted`, plus `crunchyroll.com` as `bump`), 33 Crunchyroll path rules, 10 starter categories, 1,195 AI-site domains and the 6 built-in filter lists.
- Idempotent: every insert is `INSERT OR IGNORE` or an upsert that only re-asserts `protected = 1`, so a second run changes nothing.
- Admin deletions stick: deleted starter categories via the `deleted_category_names` setting, deleted Crunchyroll path rules and AI domains via the `seeded_crunchyroll_paths` and `seeded_ai_site_domains` settings.
- The seed never deletes or updates existing values; removing or changing seeded data needs a step in `db._migrate_locked()`.
- `common/data/v2fly_category_catalog.tsv` (116 entries) bootstraps the `category_catalog` table once; the dashboard replaces it from GitHub on start and daily after that.
- `common/data/oui_prefixes.tsv` (53,894 IEEE prefixes) feeds `oui_lookup.vendor_for_mac()`, a display aid.
- `common/data/safesearch.json` names the SafeSearch engines, their hosts, safe names and documentation; Google's hosts come from `common/data/google_supported_domains.txt`, a dated snapshot of Google's supported domains.
- `common/data/` is copied into the dashboard and controller images (`/app/data`); the proxy image doesn't have it.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add a Crunchyroll support domain | `GLOBAL_SPLICE_DOMAINS` or `TRUSTED_DOMAINS` in `common/crunchyroll_defaults.py` | `tests/test_integration_switch.py`, [Crunchyroll](../features/crunchyroll.md) |
| Add a Crunchyroll path rule | `CRUNCHYROLL_PATHS` in `common/crunchyroll_defaults.py` | `tests/test_integration_switch.py`, `tests/test_helpers_protocol.py` if it changes a decision |
| Remove or narrow a seeded value | an idempotent step in `common/db.py` `_migrate_locked()` (and the list) | a `tests/test_db_*_migration.py` (see `tests/test_db_crunchyroll_paths_migration.py`) |
| Add a starter category | `DEFAULT_CATEGORIES` | `tests/test_seed_idempotent.py::test_seed_is_idempotent_on_row_counts`, [DNS filtering](../features/dns-filtering.md) |
| Change a starter category's list URL | a `_migrate_locked()` step (the seed never overwrites `subscription_url`) | a migration test |
| Add, remove or rename a built-in filter list | `DEFAULT_FILTER_LISTS` | [Filter lists](../features/filter-lists.md), `tests/test_seed_idempotent.py`, `tests/test_api_filter_lists.py` |
| Update the AI starter list | `AI_SITE_DOMAINS` in `defaults/ai_sites_seed.py` | its docstring (provenance), this doc |
| Refresh Google's SafeSearch hosts | `common/data/google_supported_domains.txt` (command in [Bundled SafeSearch table](#bundled-safesearch-table)) | regenerate `tests/dns_contract/` |
| Refresh the bundled catalog | `common/data/v2fly_category_catalog.tsv` | the header's date and count |
| Refresh the OUI table | `common/data/oui_prefixes.tsv` | the header's snapshot date |
| Change first-run settings | the inline script in `proxy/entrypoint.sh`; `bootstrap_admin()` in `dashboard/dashboard.py` | `common/backup.py` key lists, [deployment](../server/deployment.md) |

## When seeding runs

`proxy/entrypoint.sh` runs, on every start of the proxy container and before Squid:

1. `chown -R proxy:proxy /config`, so the database and its WAL files belong to `proxy`.
2. `python3 /opt/optigate/defaults/seed_defaults.py` as `proxy` (through `runuser` when available). `main()` opens `db.get_conn()`, runs `db.init_db()` (schema and migrations first), then `seed(conn)`, commits, closes and prints `Seed complete (idempotent -- existing data untouched).`
3. An inline Python script that runs `db.init_db()` again and sets two first-run settings only if absent: `local_network` from `LOCAL_NETWORK` (default `192.168.1.0/24`) and `block_page_mode = terminate`.

The script runs under `set -eu`, so an exception stops the container start and Docker's restart policy retries. `seed()` runs in autocommit mode without one enclosing transaction, so a failed run can leave part of the data, which the next run completes.

Other first-run values come from elsewhere: the dashboard's `bootstrap_admin()` creates the admin login (`admin_username`, `admin_password_hash`) and also sets `local_network` if absent. `dashboard/dev_server.py` never seeds, so a local dev database starts without the starter rows; `dashboard/e2e_server.py` writes its own fixtures. Tests call `seed_defaults.seed(conn)` directly.

To run it by hand inside the proxy container:

```bash
docker compose exec -u proxy proxy python3 /opt/optigate/defaults/seed_defaults.py
```

## What the seed writes

| Rows | Source list | Written as | On a later run |
|---|---|---|---|
| 22 `domains`, 33 `domain_paths` | `common/crunchyroll_defaults.py` | **only while Crunchyroll is switched on**, by `integration_switch._ensure_defaults()`: 19 `splice` and 2 `trusted` support domains and `crunchyroll\.com` (`bump`, `kind='crunchyroll'`), all global and protected, with the path rules on the last | a missing row is created; `protected` is set back to 1; mode, note and scope edits stay; only path rules not yet recorded in `seeded_crunchyroll_paths` are added |
| 10 `categories` | `DEFAULT_CATEGORIES` | `is_global=0`, the list's `subscription_url` | inserted if the name is absent and not in `deleted_category_names`; never updated |
| 1,195 `category_domains` | `AI_SITE_DOMAINS` | on the `AI` category, `source='manual'`, each `re.escape()`d | only items not yet recorded in `seeded_ai_site_domains` |
| 6 `filter_lists`, plus Custom rules | `DEFAULT_FILTER_LISTS`; `filter_lists.CustomRulesList.ensure()` | `builtin=1`, enabled, `INSERT OR IGNORE` by name; Custom rules is the built-in row without an address, added when missing (named "Custom rules", or "(2)" … when the name is taken), found by what it is, so a rename keeps it | never updated: one turned off stays off; built-ins can't be deleted, so none comes back |
| 2 `settings` | none | `seeded_crunchyroll_paths`, `seeded_ai_site_domains`: JSON lists of every item seeded so far | rewritten every run |

A Crunchyroll path rule a later release takes back is listed in `crunchyroll_defaults.RETIRED_PATHS`. An install that was given one loses it once and it leaves the record, so an admin who adds it back keeps it.

notion.so, grammarly.com and grammarly.net stay in the AI starter list on purpose: their products use AI to write or check text. Don't move a site between categories, or add or remove one, without asking the maintainer.

`protected = 1` keeps these domains off the general Domains page and out of its delete actions; they are managed on the Crunchyroll integration page instead.

### Infrastructure domains

Stored as escaped regex bodies, matched as a domain suffix (the domain and every subdomain).

| Pattern | Mode | Note |
|---|---|---|
| `ctfassets\.net` | splice | Crunchyroll CMS assets |
| `vimeo\.com` | splice | Video embeds |
| `segment\.com` | splice | Analytics |
| `braze\.com` | splice | Notifications |
| `akamaized\.net` | splice | CDN |
| `auth0\.com` | splice | Single sign-on |
| `firebaseapp\.com` | splice | Single sign-on |
| `ipify\.org` | splice | Geolocation |
| `ipapi\.co` | splice | Geolocation |
| `iplocate\.io` | splice | Geolocation |
| `ipinfo\.io` | splice | Geolocation |
| `bitmovin\.com` | splice | Video player |
| `litix\.io` | splice | Video player telemetry |
| `cookielaw\.org` | splice | Cookie consent |
| `ketchcdn\.com` | splice | Cookie consent |
| `ketchjs\.com` | splice | Cookie consent |
| `jsdelivr\.net` | splice | Script CDN |
| `onetrust\.com` | splice | Cookie consent |
| `datadoghq\.com` | splice | Telemetry |
| `gccrunchyroll\.com` | trusted | Crunchyroll raw video CDN |
| `crunchyrollcdn\.com` | trusted | Crunchyroll raw video CDN |
| `crunchyroll\.com` | bump (`kind='crunchyroll'`) | Crunchyroll -- shows approved per-user |

Why these modes: the CDN hosts are `trusted` because the show decision already happened on the bumped manifest or playback request; a separate `crunchyrollsvc.com` playback host is deliberately not seeded (production playback is under `www.crunchyroll.com/playback`). Google's own domains are not seeded: an unconfigured domain is already allowed at both tiers, and a global row would only exempt them from every category and per-person rule.

### Crunchyroll path rules

`domain_paths` rows on `crunchyroll\.com`, consulted only for requests that `common/cr_urls.py` classifies as `OTHER` (see [Squid helpers](proxy-helpers.md#crunchyroll-check)). They are unanchored `re.search` patterns unless they start with `^`.

```text
^/$                      ^/\?                     ^/login                  ^/auth
^/api                    ^/simulcastcalendar      ^/news                   ^/assets
^/browser                ^/build/                 ^/config                 ^/cdn
^/assets/                ^/css/                   ^/js/                    ^/images/
\.(css|js|png|jpg|jpeg|gif|svg|webp|json|woff2?)$
^/discover               ^/config-delta/          ^/subs/v[0-9]+/          ^/callback
^/accounts/v[0-9]+/      ^/f/v[0-9]+/
^/content/v[0-9]+/discover/(?!up_next/)
^/content/v[0-9]+/[^/]+/watchlist
^/i18n/                  ^/skip-events/           ^/content/v[0-9]+/.*playheads
^/v1/track               ^/v1/p$                  /content-reviews/        ^/v1/
^/license/v[0-9]+/        ^/recommendations/v[0-9]+/
^/playlist/v[0-9]+/manifest/
^/personalization/v[0-9]+/
```

There is deliberately no blanket `^/playback/v[0-9]+/` or `^/content/v[0-9]+/` rule: either would allow an unrecognized request under that prefix whatever the show's approval. `db._migrate_locked()` deletes those two exact rules from older databases and adds the two narrow `content` rules above.

### Starter categories

None is global and none blocks anything until an admin assigns it on the Categories page. Subscription categories have no `category_domains` rows until the first fetch (the controller's daily `category_fetch` loop, or "Sync now" in the dashboard).

| Name | `subscription_url` |
|---|---|
| Adult | `https://blocklistproject.github.io/Lists/adguard/porn-ags.txt` |
| Gambling | `.../adguard/gambling-ags.txt` |
| Drugs | `.../adguard/drugs-ags.txt` |
| Fraud & Scams | `.../adguard/fraud-ags.txt` |
| Facebook | `.../adguard/facebook-ags.txt` |
| TikTok | `.../adguard/tiktok-ags.txt` |
| Twitter/X | `.../adguard/twitter-ags.txt` |
| WhatsApp | `.../adguard/whatsapp-ags.txt` |
| AI | `category_catalog_sync.resolve_subscription_url("category-ai-!cn")`: v2fly's AI Services list on raw.githubusercontent.com |
| Weapons | none (manual only; no public list exists) |

Per the seed's own comment, the Adult, Gambling, Drugs, Fraud & Scams and Facebook lists exceed `matching.MAX_SCOPED_CATEGORY_DOMAINS` (5000), so the dashboard only allows them as global categories; the counts shift as the upstream lists change. Only AI was moved to a v2fly source: v2fly's adult list is far smaller, it has no gambling, drugs, fraud or weapons lists, and it offers one combined social-media category instead of one per platform.

### Built-in filter lists

`DEFAULT_FILTER_LISTS` holds the household's built-in ad and tracker lists, the ones AdGuard Home had before it was removed: AdGuard DNS filter (`https://adguardteam.github.io/HostlistsRegistry/assets/filter_1.txt`) and five uBlock Origin lists from `https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/`: uBO - filters (`filters.txt`), uBO - Badware (`badware.txt`), uBO - Privacy (`privacy.txt`), uBO - Resource abuse (`resource-abuse.txt`) and uBO - Unbreak (exceptions) (`unbreak.txt`). Each is inserted with `builtin = 1` by `INSERT OR IGNORE`, so an admin's choices stay: a list turned off stays off, and built-ins can be turned off but never deleted. The controller fetches them at run time ([Filter lists](../features/filter-lists.md)); nothing of theirs is stored in this repository.

### How re-runs treat admin edits

| Admin action | Next seed run |
|---|---|
| Changes a seeded domain's mode, note or scope | left alone (only `protected` is re-asserted) |
| Deletes a Crunchyroll path rule | stays deleted (it is recorded in `seeded_crunchyroll_paths`) |
| Deletes an AI starter domain | stays deleted (`seeded_ai_site_domains`) |
| Deletes a starter category | stays deleted (`deleted_category_names`, written by `db.add_deleted_category_name()`) |
| Changes a starter category's URL or who it applies to | left alone |
| Creates a category with a starter's name first | the admin's row is kept |
| Adds own domains, paths or category domains | left alone |

### How new items reach existing installs

`_seed_new_items(conn, setting_key, items, upgrading)` returns the items to insert and records the whole list as seeded:

| State of `setting_key` | Items returned |
|---|---|
| present | the items not in the recorded list |
| absent, and the `AI` category existed before this run (`_has_seeded_before()`) | none: the install is treated as having seeded the whole current list already |
| absent, fresh database | all of them |

So an item appended to `CRUNCHYROLL_PATHS` or `AI_SITE_DOMAINS` is inserted once on every existing install, and never again after an admin deletes it. Guard: `tests/test_seed_idempotent.py::test_seed_still_adds_an_item_new_to_the_seed_list`. For `CRUNCHYROLL_PATHS` the same record is kept by `integration_switch._ensure_defaults()`, and it also holds through a switch off and on.

## AI starter list

`defaults/ai_sites_seed.py` holds `AI_SITE_DOMAINS`: 1,195 plain, lower-case hostnames from Microsoft Purview's published list of generative-AI sites, taken once as a snapshot (the source is a documentation page, not a fetchable list).

- Not regex-escaped; `seed()` escapes each one. Each entry also covers its subdomains, like the source's `*.` prefix.
- 15 entries of the source were left out because they name one AI feature at a path on a general-purpose domain (for example `github.com`, `bing.com`, `aws.amazon.com`); blocking the whole domain would over-block. One apparent typo was dropped as well. The module docstring lists them.
- The `AI` category also has a v2fly subscription; its manual and subscription rows coexist, and a re-sync replaces only the subscription rows.
- At 1,195 domains the manual part stays under `MAX_SCOPED_CATEGORY_DOMAINS`.
- There is no generator script: updating means editing the list by hand. New entries reach existing installs once; entries removed from the list stay in existing databases.

## Bundled category catalog

`common/data/v2fly_category_catalog.tsv` is the day-one content of the `category_catalog` table, the search list behind "Add category from catalog".

| Aspect | Detail |
|---|---|
| Format | lines starting with `#` are comments (provenance and format); each entry is `slug<TAB>display_name<TAB>file_path<TAB>region`; a missing or empty `region` means global (shown by default); a line with fewer than three fields is skipped |
| Content | 116 entries from v2fly/domain-list-community's `data/category-*` files: 51 global, 65 tagged with a region code (`cn`, `ir`, `ru`, `jp`, `hk`, `uk`, `mm`) |
| Example | slug `ai-!cn`, display name `AI Services`, file `category-ai-!cn`, region empty |
| Loaded by | `db._migrate_locked()`, only while `category_catalog` is empty, from `data/` next to `db.py`: the dashboard image and test runs; the proxy and controller find no file and load nothing |
| Replaced by | `category_catalog_sync.start()` in the dashboard process (immediately, then every 86,400 s) and the refresh button (`POST /api/v1/settings/category-catalog/refresh`), each a full replace from GitHub |
| Visibility | region entries stay hidden unless the `show_region_specific_categories` setting is `1` |

The bundled file is a fallback, so it may lag the code: three whole-name region entries (`ir`, `ru`, `media-ru-blocked`) carry older display names than `build_catalog()` now produces, and the first live sync corrects them. To regenerate it (needs network access), print the live catalog and paste it under the existing header, then update the header's date and count:

```bash
cd common
python3 - <<'EOF'
import category_catalog_sync as c
for row in c.build_catalog(c._fetch_category_filenames(timeout=20)):
    print("\t".join([row["slug"], row["display_name"], row["file_path"], row["region"] or ""]))
EOF
```

Guard: `tests/test_api_categories.py::test_list_counts_flags_and_catalog`.

## Bundled OUI table

`common/data/oui_prefixes.tsv` maps MAC prefixes to the vendor names shown next to devices awaiting login. Display only: a vendor name never associates, labels or classifies a device.

| Aspect | Detail |
|---|---|
| Format | `#` header lines (sources, snapshot date, refresh steps); each entry is an upper-case hex prefix, a tab, and the organization name verbatim |
| Content | 53,894 entries: 40,127 MA-L (6 hex digits), 6,584 MA-M (7) and 7,183 MA-S (9) |
| Loaded by | `oui_lookup._load_table()`, once per process; the longest matching prefix wins |
| Available in | the dashboard image (`/app/data`) and tests; a missing file just means no vendor names |

To refresh, as the header says: download the IEEE registry CSVs for MA-L (`oui.csv`), MA-M (`mam.csv`) and MA-S (`oui36.csv`) from standards-oui.ieee.org, keep the assignment and organization-name columns as `PREFIX<TAB>NAME`, concatenate them in any order under the header, and update the header's date.

Tests: `tests/test_oui_lookup.py` (`test_real_data_file_resolves_amazon` and its siblings read the real file).

## Bundled SafeSearch table

`common/data/safesearch.json` lists the engines SafeSearch covers: each one's label, its safe name (`target.cname`), its exact hosts (or, for Google, `hosts_file`) and its `sources`. Each source must be the engine maker's own documentation, never AdGuard Home's rule files. `common/data/google_supported_domains.txt` is a dated snapshot of `https://www.google.com/supported_domains`: a header line, then one `.google.xx` entry per line, each answered as `www.google.xx`. `common/safesearch_table.py` reads and checks both.

To refresh Google's list, from the repository root (Git Bash or Linux):

```bash
{
  printf '# fetched %s from https://www.google.com/supported_domains\n' "$(date -u +%F)"
  curl -fsS https://www.google.com/supported_domains | tr -s ' \t\r' '\n' | sed '/^$/d'
} > common/data/google_supported_domains.txt
```

Afterwards run `python tests/dns_contract/build_fixture.py --write` and commit both.

## Adding seed data safely

1. **Insert, never overwrite.** Use `INSERT OR IGNORE`, or `ON CONFLICT ... DO UPDATE` only for a column the admin can't edit (as with `protected`). The seed runs on every proxy start against a database the admin has been editing.
2. **Make deletions stick.** Anything an admin can delete must be tracked, or it reappears on the next start: put list items through `_seed_new_items()` with their own settings key, or check a tombstone like `deleted_category_names`.
3. **Append to an existing list when you can.** New items in `CRUNCHYROLL_PATHS` or `AI_SITE_DOMAINS` reach existing installs once.
4. **A brand-new tracked list needs `upgrading=False`.** With a new settings key and `seed()`'s `upgrading` flag, every existing install (any database that already has the `AI` category) counts the whole new list as already seeded and inserts nothing. `INSERT OR IGNORE` already prevents duplicates, so passing `False` for a new list is safe.
5. **Removing or correcting seeded data is a migration.** The seed never deletes or updates; add an idempotent step to `db._migrate_locked()` that touches only the exact old values, and a migration test (precedent: the Crunchyroll blanket path rules, `tests/test_db_crunchyroll_paths_migration.py`).
6. **Store patterns in their final form.** Domain patterns are escaped regex bodies (`example\.com`); a plain-hostname list goes through `re.escape()` before insert.
7. **Classify new settings keys.** Every key in the code needs a place in `common/backup.py` (`SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS`); the `seeded_*` keys are excluded because they describe this install.
8. **Stay importable by the proxy.** `seed_defaults.py` runs on the proxy's Python 3.11 with the standard library only, and can't read `common/data/`.
9. **Test it twice.** Extend `tests/test_seed_idempotent.py`: row counts after two runs, a deleted item not coming back, a new item arriving once.

## Gotchas

- **Seeding twice must change nothing.** Guard: `tests/test_seed_idempotent.py::test_seed_is_idempotent_on_row_counts`.
- **A deleted starter category must stay deleted.** The seed can't tell "never created" from "deleted on purpose" without the tombstone. Guard: `tests/test_seed_idempotent.py::test_seed_does_not_resurrect_an_explicitly_deleted_default_category`.
- **Deleted AI domains and Crunchyroll path rules must stay deleted.** Guard: `tests/test_seed_idempotent.py::test_seed_does_not_resurrect_a_deleted_ai_domain_or_crunchyroll_path`.
- **The seed never fixes a value it seeded earlier.** Changing a list entry adds the new value and leaves the old one in every existing database; the old value needs a migration. Guard for the one existing repair: `tests/test_db_crunchyroll_paths_migration.py::test_migrate_removes_the_stale_blanket_rules_and_seeds_the_narrow_replacements`.
- **A starter category's URL is never updated by the seed.** Guard: `tests/test_seed_idempotent.py::test_seed_never_overwrites_an_already_existing_categorys_subscription_url`.
- **Changing `LOCAL_NETWORK` in `.env` after the first start does nothing.** Both the proxy entrypoint and the dashboard write `local_network` only if absent; later changes go through the dashboard's Settings page.
- **`upgrading` is inferred from the `AI` category.** If an admin deleted the `AI` category, `_has_seeded_before()` reports a fresh database; this only matters for a tracked list whose settings key doesn't exist yet.
- **Migrations run before the seed.** `main()` calls `db.init_db()` first, so on a fresh database a data repair that looks for seeded rows (the Crunchyroll path repair) finds nothing and does nothing; the seed then writes the current list.
- **The catalog bootstrap happens only where `common/data/` exists.** In practice that is the dashboard's `init_db()`; until it runs, `category_catalog` stays empty.
- **Starter categories block nothing on their own.** They are not global and have no assignments; the subscription ones are empty until the first fetch. Guards: `tests/test_seed_idempotent.py::test_default_categories_seeded_not_global`, `test_subscription_categories_have_no_domains_until_first_sync`.
