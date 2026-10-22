# OptiGate documentation

The hub of the technical reference: what OptiGate is, how these docs are split by scope, and which doc to open for any task. Start here, then go to [architecture/overview.md](architecture/overview.md) for the system map.

**Source:** the whole repository; the code is authoritative wherever a doc disagrees with it.

**Related:** the internal contributor notes (orientation and traps) · [README.md](../README.md) (the product, in user terms) · [Architecture overview](architecture/overview.md) · [Design decisions](architecture/design-decisions.md)

## At a glance

- OptiGate is a self-hosted parental-control appliance for one household LAN: a Linux box running eight Docker Compose services and a few host systemd units, configured entirely from a web dashboard, with per-person rules, a full decision log and one-click Approve.
- Two enforcement tiers. AdGuard Home filters DNS for every intercepted device (domain assignment, content categories, schedules, SafeSearch). A curated subset of devices and domains also goes through HAProxy (`sni-router`) and an SSL-Bump Squid (`proxy`), whose Python helpers decide per person, per path and per show.
- The interception layer (`controller` plus the Go daemons `arp-worker` and `nftables-manager`, compose profile `interception`) ARP-spoofs the gateway and redirects traffic with nftables, so no device needs proxy settings; SSL-Bump devices only need the OptiGate CA certificate.
- One datastore: SQLite at `/config/optigate.db` (WAL), opened directly by `proxy`, `dashboard`, `controller` and `nftables-manager`. No cache sits in front of it, so a dashboard edit takes effect on the next connection.
- The dashboard (Flask) serves the admin interface (the React SPA at `/app/`, over the JSON API at `/api/v1`), the kid-facing Watch page at `/watch`, and side servers (block page, captive portal).
- Policy fails closed (bad input, unknown identity or a failed lookup denies); the interception layer fails open (a stopped controller or daemon restores normal routing), so a fault costs filtering, not the household's internet.
- Optional integrations: Crunchyroll show-level filtering, and YouTube Curated with the Watch page (off until an admin enables it with an API key).

## Where to start

| You need to | Read |
|---|---|
| Understand the whole system, or find which component owns a behavior | [architecture/overview.md](architecture/overview.md) |
| Avoid the traps before changing Squid, matching, identity or the interception layer | [architecture/design-decisions.md](architecture/design-decisions.md) |
| Change one feature end to end (YouTube, Crunchyroll, DNS filtering, devices) | the matching doc in [features/](#features-end-to-end-walkthroughs) |
| Change shared Python logic or a Squid helper decision | [backend/common-library.md](backend/common-library.md), [backend/proxy-helpers.md](backend/proxy-helpers.md) |
| Change the controller's loops, discovery or AdGuard/sni-router sync | [backend/controller.md](backend/controller.md) |
| Add or change a table, column, setting key or `access_log` reason | [database/schema.md](database/schema.md) |
| Add or change an admin API endpoint | [dashboard/api.md](dashboard/api.md), [dashboard/services.md](dashboard/services.md) |
| Add or change an admin page in the new interface | [frontend/pages.md](frontend/pages.md), [frontend/components.md](frontend/components.md) |
| Change the kid-facing Watch page | [dashboard/watch-backend.md](dashboard/watch-backend.md), [frontend/watch-app.md](frontend/watch-app.md) |
| Change the Kids Dashboard or the Troubleshooting Page | [frontend/kids-app.md](frontend/kids-app.md), [dashboard/side-services.md](dashboard/side-services.md) |
| Change a compose service, image, port or `.env` variable | [server/overview.md](server/overview.md), [server/deployment.md](server/deployment.md) |
| Change Squid, HAProxy or AdGuard configuration | [server/proxy.md](server/proxy.md), [server/sni-router.md](server/sni-router.md), [server/adguard.md](server/adguard.md) |
| Change the Go interception daemons or the nftables ruleset | [server/interception.md](server/interception.md) |
| Turn interception on for a real LAN, or roll it back | [server/g1-runbook.md](server/g1-runbook.md) |
| Touch authentication, sessions, headers, the CA or privileges | [security/overview.md](security/overview.md) |
| Write or fix a test, or understand CI | [testing/overview.md](testing/overview.md) |

## Documentation by scope

Every scope doc has the same layout: a purpose line, the source paths it covers, **At a glance**, **Where to change things** (task, file to start in, what else must change), topic sections, and **Gotchas** (traps, each with the test that guards it).

### Architecture: cross-cutting

| Doc | Covers |
|---|---|
| [architecture/overview.md](architecture/overview.md) | Components, volumes and host units; traffic and control flow; the data model; domain modes and device policy classes; eight end-to-end flows traced hop by hop; the tech stack |
| [architecture/design-decisions.md](architecture/design-decisions.md) | Every non-obvious design decision and trap across the system: why it exists, where it is enforced, what test guards it |

### Backend: the Python policy engine

`common/` (the shared library, flat-copied into the `proxy`, `dashboard` and `controller` images), the Squid helpers in `proxy/`, the `controller/` control plane and the seed data in `defaults/`.

| Doc | Covers |
|---|---|
| [backend/overview.md](backend/overview.md) | Where each piece runs, the flat-import model, the fail-closed and reason-string conventions, how to add a module or a decision path |
| [backend/common-library.md](backend/common-library.md) | Every `common/*.py` module: purpose, public functions, consumers, tests |
| [backend/proxy-helpers.md](backend/proxy-helpers.md) | The `external_acl_type` protocol and the `sni_helper.py` / `authz_helper.py` decision logic |
| [backend/controller.md](backend/controller.md) | The controller's startup, main loop, background tasks, discovery, AdGuard, sni-router and YouTube sync, health and events |
| [backend/seed-data.md](backend/seed-data.md) | `defaults/seed_defaults.py`, `defaults/ai_sites_seed.py`, `common/data/` |

### Server: the host, containers and deployment

| Doc | Covers |
|---|---|
| [server/overview.md](server/overview.md) | The host model, every compose service, the port map, volumes, capabilities, host units |
| [server/deployment.md](server/deployment.md) | `setup.sh`, every `.env` variable, compose operations, upgrades, backup and restore, image builds |
| [server/proxy.md](server/proxy.md) | The Squid container: entrypoint, CA generation, `squid.conf.template` walked through |
| [server/sni-router.md](server/sni-router.md) | The HAProxy SNI router in front of Squid's HTTPS port |
| [server/adguard.md](server/adguard.md) | The AdGuard Home container, its first-run bootstrap and how OptiGate drives it |
| [server/dashboard-tls.md](server/dashboard-tls.md) | The HAProxy HTTPS front for the dashboard and its certificate |
| [server/interception.md](server/interception.md) | The Go `arp-worker` and `nftables-manager`: IPC protocol, safety rules, the `inet optigate` ruleset |
| [server/g1-runbook.md](server/g1-runbook.md) | Turning interception on for a real LAN: checks, verification, kill switch, failure signatures |
| [server/host-services.md](server/host-services.md) | NIC tuning, conntrack sysctls and the diagnostics units |

### Dashboard: the Flask application

| Doc | Covers |
|---|---|
| [dashboard/overview.md](dashboard/overview.md) | What the container runs, module map, request lifecycle, admin authentication, the admin app and the retired classic interface's addresses |
| [dashboard/routes.md](dashboard/routes.md) | Every URL outside the API: public routes, old classic-address redirects, the SPA host, Kids and Watch |
| [dashboard/api.md](dashboard/api.md) | The JSON API at `/api/v1`: conventions, every endpoint, how to add one |
| [dashboard/services.md](dashboard/services.md) | The `dashboard/services/` layer shared by both admin interfaces |
| [dashboard/watch-backend.md](dashboard/watch-backend.md) | `/watch` and `/watch/api/v1`: identity by source address, what a kid sees, every endpoint |
| [dashboard/side-services.md](dashboard/side-services.md) | Block page, captive portal, TLS certificate maintenance and every background sync or monitor thread |

### Frontend: the SPA

| Doc | Covers |
|---|---|
| [frontend/overview.md](frontend/overview.md) | Toolchain, layout, the two Vite entries, serving, routing, data layer, auth, state, i18n, dates, theming |
| [frontend/pages.md](frontend/pages.md) | Every admin page: files, endpoint calls, behaviors, tests |
| [frontend/components.md](frontend/components.md) | Shared components, hooks, stores and utilities; a recipe for adding a page |
| [frontend/watch-app.md](frontend/watch-app.md) | The kid-facing Watch app |
| [frontend/kids-app.md](frontend/kids-app.md) | The Kids Dashboard, its backend, and what the Troubleshooting Page shares with it |

### Features: end-to-end walkthroughs

Each feature doc follows one feature from the admin's click to enforcement on the wire, with a file map across every scope.

| Doc | Covers |
|---|---|
| [features/youtube.md](features/youtube.md) | YouTube Curated: the household switch, per-person on/off, approvals, the embed check, DNS rules, catalogue sync, the Watch page |
| [features/youtube-api-key.md](features/youtube-api-key.md) | Admin how-to: getting, restricting and saving a YouTube Data API key; quota |
| [features/crunchyroll.md](features/crunchyroll.md) | Crunchyroll show-level filtering |
| [features/dns-filtering.md](features/dns-filtering.md) | Domain access, categories, schedules, SafeSearch, pausing, Always Allow and overrides, and how they become AdGuard rules |
| [features/devices-and-identity.md](features/devices-and-identity.md) | People, devices, groups, bindings, enrollment, policy classes, spoof quarantine |

### Database, security and testing

| Doc | Covers |
|---|---|
| [database/schema.md](database/schema.md) | Storage and migrations; every table, column, index and setting key; enumerations; the canonical `access_log` reason table; backup format |
| [security/overview.md](security/overview.md) | Threat model, admin auth and sessions, request protections, the CA and TLS, device-identity trust, AdGuard managed rules, secrets, privileges, accepted gaps |
| [security/backup-encryption.md](security/backup-encryption.md) | How a backup protects its secrets: full and configuration-only backups, the encrypted `secrets.enc` format, restore behaviour, opening a backup without OptiGate |
| [security/stored-secrets.md](security/stored-secrets.md) | The AdGuard password and YouTube key encrypted in the database (key file, volume, upgrade and rollback), and the removal of the first-run passwords from `.env` |
| [testing/overview.md](testing/overview.md) | Every test layer and command, CI, fixtures, a map of every test file, conventions |




## Repository layout

| Path | What it is | Scope doc |
|---|---|---|
| `common/` | Shared Python library, flat-copied into three images | [backend/common-library.md](backend/common-library.md) |
| `proxy/` | Squid container: `squid.conf.template`, `entrypoint.sh`, the helpers `sni_helper.py` and `authz_helper.py` | [server/proxy.md](server/proxy.md), [backend/proxy-helpers.md](backend/proxy-helpers.md) |
| `sni-router/` | HAProxy SNI router | [server/sni-router.md](server/sni-router.md) |
| `adguard/` | AdGuard Home image plus its first-run bootstrap | [server/adguard.md](server/adguard.md) |
| `dashboard/` | Flask app: `dashboard.py`, `webapi/`, `services/`, side modules, `static/` | [dashboard/overview.md](dashboard/overview.md) |
| `dashboard-tls/` | HAProxy HTTPS front for the dashboard, and (as the `kids-tls` service, `kids.cfg`) the kids' origin on port 443 | [server/dashboard-tls.md](server/dashboard-tls.md) |
| `spa/` | React + TypeScript SPA: the admin app and the Watch app | [frontend/overview.md](frontend/overview.md) |
| `controller/` | Python control plane of the interception layer | [backend/controller.md](backend/controller.md) |
| `phase3/arp-worker/`, `phase3/nftables-manager/` | Go interception daemons (two modules) | [server/interception.md](server/interception.md) |
| `defaults/` | Idempotent seed data | [backend/seed-data.md](backend/seed-data.md) |
| `nic-tuning/`, `conntrack-tuning/`, `diagnostic-poller/` | Host systemd units and sysctl drop-ins | [server/host-services.md](server/host-services.md) |
| `tests/` | Python test suite (no Docker, no network) | [testing/overview.md](testing/overview.md) |
| `docker-compose.yml`, `setup.sh`, `.env.example` | Deployment | [server/deployment.md](server/deployment.md) |
| `.github/workflows/tests.yml` | CI | [testing/overview.md](testing/overview.md) |

## Quick start

Python tests, from the repository root (Python 3.12; nothing needs Docker or the network):

```bash
pip install -r requirements-dev.txt -r dashboard/requirements.txt
pytest
```

Go tests, inside `phase3/arp-worker/` and `phase3/nftables-manager/`:

```bash
go vet ./... && go test ./...
```

The SPA, inside `spa/` (Node 24, Yarn 4 via Corepack):

```bash
yarn verify
yarn e2e
```

Local dashboard with the new interface: run `python dashboard/dev_server.py` from the repository root (throwaway database), then `yarn dev` in `spa/`, and open `http://127.0.0.1:5173/app/`.

On the Linux host (Docker Engine with the compose plugin, not Docker Desktop):

```bash
./setup.sh
docker compose up -d --build
docker compose logs dashboard
```

`setup.sh` writes `.env`, installs the host units and starts the five default services; the last command shows the generated admin password when none was set. The interception profile is a separate, deliberate step: follow [server/g1-runbook.md](server/g1-runbook.md) before running `docker compose --profile interception up -d`.

## Key technical decisions

- **One shared database, live reads, no separate sync.** Every component reads the SQLite file directly; the Squid helpers are declared `ttl=0 negative_ttl=0`, and nftables-manager polls the policy the controller writes into `interception_runtime`, instead of a new IPC protocol between processes. This is what makes every dashboard edit take effect without a reload ([architecture/overview.md](architecture/overview.md), [database/schema.md](database/schema.md)).
- **Decisions live in Python helpers, not in Squid's ACL language.** `external_acl_type` helpers query the database per connection, so per-person, per-path and per-show rules are data, not configuration ([backend/proxy-helpers.md](backend/proxy-helpers.md)).
- **Three domain modes trade privacy against control.** `splice` (the default: SNI only, never decrypted), `bump` (decrypted, path and show rules) and `trusted` (never checked or logged). Only domains that need path-level rules pay the cost of decryption ([architecture/overview.md](architecture/overview.md)).
- **Identity comes from the device, not a login.** The client's source address resolves through `device_bindings` to a device and its person or group; there is no per-request credential, which is why no device needs proxy settings ([features/devices-and-identity.md](features/devices-and-identity.md), [security/overview.md](security/overview.md)).
- **DNS for every device, SSL-Bump for a curated few.** AdGuard gives every intercepted device baseline filtering with no setup; decryption is limited to opted-in devices and configured domains ([features/dns-filtering.md](features/dns-filtering.md)).
- **One authorization check serves both tiers.** `common/matching.py` `device_domain_reason()` is used by the Squid helpers and by the AdGuard rule builder alike, so the tiers cannot disagree on who may reach a domain ([backend/common-library.md](backend/common-library.md)).
- **Fail closed in policy, fail open in interception.** A malformed helper line, an unrecognised URL shape or an unresolvable show denies; a dead controller or daemon restores normal routing ([architecture/design-decisions.md](architecture/design-decisions.md)).
- **Allow-lists and block-lists share a shape but not a meaning.** Assigning a domain allows it; assigning a category or a schedule blocks. The junction tables look alike; read [features/dns-filtering.md](features/dns-filtering.md) before assuming "assigned" means "allowed".
- **Optional integrations change nothing while off.** YouTube Curated is gated by one household setting and a per-person switch, and never touches YouTube Kids ([features/youtube.md](features/youtube.md)).

## Keeping the docs current

A behavior change is incomplete until the doc that owns it is updated in the same change. Owners by path:

| Changed | Update |
|---|---|
| `common/*.py` | [backend/common-library.md](backend/common-library.md); the feature doc if behavior visible to admins changes |
| `proxy/sni_helper.py`, `proxy/authz_helper.py` | [backend/proxy-helpers.md](backend/proxy-helpers.md) |
| `proxy/squid.conf.template`, `proxy/entrypoint.sh`, `proxy/Dockerfile` | [server/proxy.md](server/proxy.md) |
| `controller/` | [backend/controller.md](backend/controller.md) |
| `defaults/`, `common/data/` | [backend/seed-data.md](backend/seed-data.md) |
| `common/db.py` (schema, migrations, settings), `common/backup.py` | [database/schema.md](database/schema.md) |
| `docker-compose.yml`, any `Dockerfile`, `setup.sh`, `.env.example` | [server/overview.md](server/overview.md), [server/deployment.md](server/deployment.md) |
| `sni-router/` | [server/sni-router.md](server/sni-router.md) |
| `adguard/` | [server/adguard.md](server/adguard.md) |
| `dashboard-tls/`, `dashboard/dashboard_tls.py`, `dashboard/kids_front.py` | [server/dashboard-tls.md](server/dashboard-tls.md) |
| `phase3/` | [server/interception.md](server/interception.md); [server/g1-runbook.md](server/g1-runbook.md) for anything an operator does |
| `nic-tuning/`, `conntrack-tuning/`, `diagnostic-poller/` | [server/host-services.md](server/host-services.md) |
| Routes in `dashboard/dashboard.py` | [dashboard/routes.md](dashboard/routes.md) |
| Other top-level `dashboard/*.py` modules | [dashboard/side-services.md](dashboard/side-services.md), [dashboard/overview.md](dashboard/overview.md) |
| `dashboard/webapi/` | [dashboard/api.md](dashboard/api.md) |
| `dashboard/services/` | [dashboard/services.md](dashboard/services.md) |
| `dashboard/watch_page.py`, `dashboard/services/youtube_watch.py` | [dashboard/watch-backend.md](dashboard/watch-backend.md) |
| `dashboard/kids_page.py`, `dashboard/services/kid_home.py`, `dashboard/services/filter_lists.py` | [frontend/kids-app.md](frontend/kids-app.md) |
| `spa/src/pages/` | [frontend/pages.md](frontend/pages.md) |
| `spa/src/components/`, `spa/src/hooks/`, `spa/src/stores/` | [frontend/components.md](frontend/components.md) |
| `spa/src/watch/` | [frontend/watch-app.md](frontend/watch-app.md) |
| `spa/src/kids/` | [frontend/kids-app.md](frontend/kids-app.md) |
| SPA toolchain, build or serving | [frontend/overview.md](frontend/overview.md) |
| `tests/`, `.github/workflows/` | [testing/overview.md](testing/overview.md) |
| Authentication, headers, the CA, secrets, capabilities | [security/overview.md](security/overview.md) |
| A behavior that spans scopes | the doc in `features/` that owns it |
| A new trap or non-obvious decision | the scope doc's Gotchas and [architecture/design-decisions.md](architecture/design-decisions.md) |

Writing rules for every doc:

- Describe the code as it is, in the present tense. History belongs in the internal development log; a doc keeps history only where it explains a constraint that would otherwise look wrong.
- Use exact repo-relative paths and real identifiers, never line numbers.
- Keep the shared layout above, so an agent can always find "At a glance", "Where to change things" and "Gotchas".
- Use the generic names Alex, Sam and Jordan, documentation addresses (192.0.2.x, 198.51.100.x, 203.0.113.x) and placeholder MACs such as `aa:bb:cc:dd:ee:ff`, never a real household's details.

## Gotchas

- **`docs/security/overview.md` must keep its path.** `controller/adguard_sync.py` writes it into the marker lines of AdGuard's managed rules block, and several code comments cite it.
- **A test reads the runbook.** `tests/test_diagnostic_poller.py::test_runbook_kill_switch_names_only_the_interception_services` opens `docs/server/g1-runbook.md` and checks the kill-switch command.
