# Integration folders

An integration can live in its own folder. The server side goes in `integrations/<name>/` and its screens in `spa/src/integrations/<name>/`. Shared code finds the folders that are present and never names one. A copy of OptiGate without a folder behaves exactly as if that integration never existed: no registry entry, no tables, no proxy check, no routes, no jobs.

YouTube and Crunchyroll predate this and stay built in. A new integration starts as a folder.

**Related:** [Architecture overview](overview.md) · [Frontend overview](../frontend/overview.md) · [Proxy helpers](../backend/proxy-helpers.md) · [Controller](../backend/controller.md) · [Dashboard API](../dashboard/api.md) · [Watch backend](../dashboard/watch-backend.md)

## How folders are found

`common/integration_folders.py` (`IntegrationFolders`, the module-level `FOLDERS`) reads one directory:

- `OG_INTEGRATIONS_DIR` when set (the tests point it at a temporary folder);
- otherwise `integrations/` next to the module, which is where every image copies it (`/app/integrations/`, `/opt/optigate/integrations/` in the proxy);
- otherwise `integrations/` at the repository root, for a checkout.

A subfolder is an integration when its name is a lower-case Python name (`[a-z][a-z0-9_]*`) and it has a `registry.py`. Folders are taken in name order. Each one is imported as the package `og_integrations.<name>`, so its modules can import each other (`from . import registry`) and never clash with a shared module. They import shared modules flat, like all other code (`import db`, `import integration_registry`).

The folders are read once, at import, by each process. A folder that fails to import stops the process: an integration must not start half-loaded.

## What a folder can hold

| File | Holds | Picked up by |
|---|---|---|
| `registry.py` (required) | `INTEGRATION`: its `integration_registry.Integration`, with network facts: `Embed` if it is watched through an embedded player, or `Site` if it is used on the service's own site and OptiGate decrypts that site's host for its check (never both). The key must equal the folder's name and must not repeat a built-in key | `common/integration_registry.py` at import; entries follow the built-in ones |
| `schema.sql` | its own tables, `CREATE TABLE IF NOT EXISTS` only | `db.init_db()`, right after the shared `SCHEMA` |
| `migrate.py` | `MIGRATIONS`: numbered `schema_migrations.Migration`s for changes to its tables after they were first released (a column added later); its number is in `integration_schema_versions` | `db._apply_migrations()`, after the core migrations, each in its own `BEGIN IMMEDIATE` |
| `proxy.py` | `decide(conn, device, user, hostname, path, referer, client_ip, local_ip, method="-") -> Decision`, the check for its decrypted host, its player's or its site's (`local_ip`: the address the device connected to; `method`: the request's, passed by keyword, `-` when unknown; `path` is a `squid_helper.Field`, whose `.raw` is the address as Squid wrote it: a check that goes by its exact form must use that) | `proxy/authz_helper.py`'s `_HOST_DECISIONS` |
| `controller.py` | `TASKS`: a tuple of `integration_folders.FolderTask(source, failure, run_loop)` | `controller/background_tasks.py`'s `BackgroundTasks.start_integration_folders()`, unless `--no-integration-tasks` |
| `webapi.py` | `register(bp)`: its admin API routes under `/api/v1`; `REMOTE_OK` and `AT_HOME_ONLY`, which of its write endpoints an admin phone away from home may call (every write must be in one, `tests/test_api_remote_admin.py`); optionally `pending_requests(conn) -> int`, the kids' requests waiting for a parent | `dashboard/webapi/__init__.py`'s `ROUTE_MODULES`; `dashboard/webapi/remote_policy.py`; `/meta`'s `integration_requests` (the sidebar's mark); the wording of the message codes it returns is the folder's `text.json` `server` section (below) |
| `watch.py` | `register(bp)`: its routes under the Watch API prefix | `dashboard/watch_page.py`'s `create_blueprint()` |
| `kids_api.py` | `register(bp)`: its Kids Dashboard routes, every one under `/kids/api/v1/<key>/` (the kids' front passes only that prefix on). They use `kids_page.request_conn()`, `request_device()` (the device at the caller's address, 403 for an unknown one) and `harden()` on every response | `dashboard/kids_page.py`'s `KidsPage.blueprint()`, with its guards: unauthenticated, the caller identified by source IP, a write needs JSON and the `X-OptiGate-Kids` header |
| `report.py` | constants only: `REASON_LABELS` and `UNAPPROVABLE_REASONS` for the access_log reasons its code writes; optionally `BLOCK_PAGE_TEXTS`, `{reason: (heading, text)}` for a denial the block page should word itself (a refused player, which the child reaches from the Watch page) | `dashboard/services/report.py` merges them into its own maps (`BLOCK_PAGE_TEXTS` is read by `/blocked`); the SPA's wording is the folder's `text.json` `report` section (below) |
| `report_approve.py` | `REASONS`, the refusals of its own Activity may approve, and `approve(conn, row, scope) -> Notice`, which grants it (`row`: the access_log row; `scope`: `user`, `device`, `group` or `global`, raising a `ServiceError` for one it can't grant), and `kid_block(conn, row, user_id) -> dict | None`, what still refuses such a row on the Kids Dashboard's "Blocked lately" (`{"kind": "integration", "integration": <key>, "name": ..., "detail": ...}`, `detail` optional, a key into the folder's `text.json` `kids.recent` section), or None once nothing does; optionally `block_page_text(conn, row) -> (heading, text)`, what `/blocked` says about such a row. Those reasons must not be in `UNAPPROVABLE_REASONS` | `dashboard/services/report.py`'s `approve()`, before any shared grant, and `dashboard/services/kid_home.py`'s `KidRequests`; a folder's `series_id` is never read as a show, nor looked up as one (`FOLDER_REASONS`). A kid's request for a folder's row carries `integration`, the folder's key |
| `kid_tile.py` | `count(conn, user_id) -> int`, a number its Kids Dashboard tile shows (how many things a parent approved for the child, say) | `dashboard/services/kid_home.py`'s `ServiceTiles`, as the tile's `count`; the SPA words it, and an optional note under the tile, from the folder's `text.json` `kids.tile` section |
| `approved_list.py` | `SOURCE`, a subclass of `services/approved_source.py`'s `ApprovedSource` (or `AudienceSource`, which keeps the child's own removals in `integration_removed`), listing the kinds its entry names in `approved_kinds` | `dashboard/services/approved_lists.py`'s `ApprovedLists.SOURCES`, for the Kids Dashboard's "My Content" |
| `backup.py` | constants only: which of its tables and settings a backup carries and how its secrets are protected (below) | `common/backup.py`'s `FOLDER_BACKUPS`, and `common/stored_secrets.py`'s `SECRET_SETTINGS` |
| `tests/`, `docs/` | its own tests and docs | not copied into images (`.dockerignore`); `pytest` runs `tests/` (below) |

Admin routes get the shared guards (session, CSRF, method allowlist) like every other route. Watch routes get the Watch page's write guard. They use `watch_page.request_conn()`, `request_viewer()` and `json_response()`, and register the section with `watch_viewer.register()`.

## What the registry entry brings for free

Everything that already reads the registry treats a folder's entry like a built-in one:

- **DNS.** The denies come from `Embed` (`dns_rules.EmbeddedPlayerRules`, as policy.json rules; `tests/test_embedded_player_dns.py` runs every case against the compiled policy). A `Site` is denied on a switched-on person's devices the proxy can't decrypt (`dns_rules.SiteRules`; `tests/test_site_dns.py`); its `denied_hosts`, exact names of other hosts serving the same thing, are denied on every device of that person. Never list a host the site itself needs.
- **The embed row.** The player's `domains` row follows `integration_switch.sync_embed_domain()`.
- **Kids Dashboard.** Its tiles and image hosts come from the registry.
- **Watch page policy.** `WATCH_CSP`'s `img-src` and `frame-src` list every embedded integration's image hosts and player host.

## Backups

A folder's `backup.py` decides its part of a backup the way `common/backup.py` decides the rest. Every name is optional:

| Name | Holds |
|---|---|
| `TABLES` | its tables a backup carries, parents first |
| `SETTINGS` | its settings a backup carries: an allowlist |
| `HASHED_SETTINGS` | of those, one-way hashes |
| `ENCRYPTED_SETTINGS` | of those, the ones only the passphrase-encrypted envelope carries |
| `SECRET_SETTINGS` | the ones stored encrypted on the box (`stored_secrets`): each is also in `ENCRYPTED_SETTINGS`, or in `EXCLUDED_SETTINGS` when a backup leaves it out; read and write them with `stored_secrets.get_secret()` / `set_secret()` |
| `EXCLUDED_TABLES`, `EXCLUDED_SETTINGS` | `{name: why it isn't configuration}` |

`stored_secrets` reads the file at import, so it imports nothing. A name that `common/backup.py` or another folder already decides is refused at import, and so is a list that doesn't nest (a secret in neither `ENCRYPTED_SETTINGS` nor `EXCLUDED_SETTINGS`, say).

The backup keeps the folder's data in a section of its own, `integrations.<name>`: `{"name", "settings", "tables"}`. No folder, no section: a backup from a copy without folders is the same as before. On restore:

- a section replaces the folder's tables and settings whole; a setting it doesn't hold is removed, so a switch it doesn't hold is off. A table it doesn't have (made before the folder added it) is left as it is;
- a folder the backup has no section for is left as it is, except rows that hang from users, devices or groups, which the restore replaces;
- a section for a folder this install doesn't have is skipped, and the rest restores. `backup.skipped_integrations()` names it: the restore preview lists it before the admin agrees, and the restore notice says so afterwards (`settings.restore.skipped`). So does someone switched on for an integration this install has no entry for.

The restore preview counts a folder integration's switch like any other: whatever its section holds, and the people in `integration_people`.

`tests/test_backup.py`'s coverage tests also read each folder in the repository: its `schema.sql` tables and the settings its code uses must be backed up or excluded, and a credential-looking setting must be hashed or encrypted.

## The screens: `spa/src/integrations/<name>/`

The SPA finds its folders with Vite's `import.meta.glob`. A copy without a folder has no such pages and nothing to build. Each page bundle globs only its own file, so the admin bundle never carries a Watch section.

The folder's name must be the registry key: `collect()` in `spa/src/integrations/folders.ts` throws on an export with another key. Folders are taken in name order.

| File | Exports | Picked up by |
|---|---|---|
| `admin.ts` | `ADMIN: AdminIntegration`: its key and `pages`. Each page has a `path` under `/integrations/<key>` (`''` is the main page), a lazy `load` and the export `name` | `spa/src/integrations/admin.ts` (`ADMIN_FOLDERS`): a sidebar entry under Integrations after the built-in ones, with On/Off from `/meta` (`navigation.ts`) and a "!" while its `webapi.py`'s `pending_requests` is above 0, and its routes (`router.tsx`) |
| `watch.ts` | `WATCH: WatchSection` (`key`, `Label`, `Section`) | `spa/src/integrations/watch.ts` (`WATCH_FOLDERS`), added after the Watch page's built-in `SECTIONS` |
| `kids.ts` | `KIDS: KidsCard` (`key`, `Card`): a card the Kids Dashboard shows under the tiles while the folder's tile is there | `spa/src/integrations/kids.ts` (`KIDS_FOLDERS`), rendered by `spa/src/kids/KidsApp.tsx`'s tiles section; its data comes from the folder's `kids_api.py` |
| `text.json` | its English text | `spa/src/integrations/text.ts` (`INTEGRATION_TEXT`): an i18n namespace named after the folder. Its `nav` key names the sidebar entry and titles its pages (`FolderNavKey`, `integration:<key>`), `page.summary` is its line on the integrations' first page, and `requests_alert` (plural, with `count`) is the line under Integrations while kids' requests wait. Its `report` section (`reasons`, `unapprovable`) is merged into Activity's own wording by `spa/src/i18n/index.ts`, and its `server` section (message codes, nested as in `server.json`) into the `server` namespace; `tests/test_i18n_server_codes.py` checks every reason and every message code the server knows has English text, folders included |

The folder's namespace is not part of the compiled-in i18n types, so its components read text with `useIntegrationText(key)`. A missing key shows as itself instead of failing to compile, so the folder's own tests must check its text.

The Kids Dashboard needs nothing from a folder: its tiles come from the registry, with an icon per content type.

Tests:
- `spa/src/integrations/folders.test.ts` covers the name rules, the ordering and the key check. It also checks that folders only add to the built-in sidebar entries and Watch sections.
- `withFolder.test.tsx` mocks a made-up `example` folder and checks its sidebar entry, routes, page title, Watch section and text.

## Switching it on and off

An integration with an embedded player or a site of its own, whose people are rows of `integration_people`, is switched by `integration_switch.set_enabled()` and `set_person()`, like Crunchyroll (`switches_people()`; YouTube keeps its people in `users.youtube_stage` and has its own page). Each change runs `sync_embed_domain()`: the player's or site's host is decrypted exactly while the household switch is on and someone is switched on. A player's host is then decrypted on every intercepted device; a site's only on the devices of the people switched on for it, and passed untouched for everyone else (`proxy/sni_helper.py`, `tests/test_sni_site_decryption.py`). Off, or on for nobody, the domain list, sni-router's list and the DNS rules are what they would be without the folder, and nothing is stashed. `tests/test_integration_switch.py` checks that on a made-up integration and on every such folder the repository has.

The dashboard's generic switch routes (`/api/v1/integrations/<key>/enabled`) still switch row-managed integrations only; a folder's admin page brings its own.

## Safety rules

- **Fail closed.** A registered player or site with no check in `_HOST_DECISIONS` is denied. Its host is decrypted, so nothing of it may pass unchecked (`tests/test_authz_youtube.py::test_a_registered_player_without_a_check_is_denied`, `::test_a_registered_site_without_a_check_is_denied`).
- **No names in shared code.** No shared file, Dockerfile or doc names a folder. Each image copies `integrations/` whole with one `COPY` line. `integrations/README.md` keeps the directory present, because Docker refuses to copy a missing one.
- **Code is part of the image.** Only the image's own folders are loaded; `OG_INTEGRATIONS_DIR` is for tests.
- **Secrets stay protected.** A folder's secrets are stored encrypted and travel only in a backup's encrypted envelope, like the built-in ones.

## Tests

`tests/test_integration_folders.py` writes a made-up `example` integration with every part to a temporary folder. In a fresh process, it checks that each loader above picks it up. It also exports a backup with the integration on and previews restoring it with the integration off. It then checks that with an empty folder the registry, routes, tables, jobs, Watch page policy and backups are exactly as before. `tests/test_backup_folders.py` covers a folder's backup section: the round trip, secrets only in the envelope, replace-whole, a missing section or table, malformed sections, and a folder this install lacks. `tests/golden/youtube/` proves YouTube itself is unchanged.

**A folder's own tests** live in `integrations/<name>/tests/` and are named `test_<name>_*.py` (pytest needs every test file's name to be unique). `pytest.ini` collects `tests` and `integrations`. `integrations/conftest.py` loads `tests/conftest.py` under a name of its own, so a folder's tests get the same fixtures (`conn`, `signed_in` ...) and setup, and puts `tests/` on the path for its helpers. They import the folder's modules as `og_integrations.<name>.<part>`, as the running code does.

**Shared tests describe the built-in integrations**, whatever folders the repository has: a test that lists integrations leaves out `integration_folders.FOLDERS.names()`, and the made-up player of `tests/test_integration_registry.py` is added to the built-in entries only. The YouTube snapshot's admin overview and the Watch page's `me` drop folder entries the same way. A folder's entries are its own tests' business.
