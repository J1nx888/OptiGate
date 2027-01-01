# System architecture overview

The system map: every component and how it is deployed, how traffic and configuration flow between them, the shared data model, eight end-to-end flows traced hop by hop, and the tech stack. Read this first to find which component owns a behavior, then follow the scope links for detail.

**Source:** `docker-compose.yml`, every `*/Dockerfile`, `proxy/`, `sni-router/`, `technitium/`, `dns-plugin/`, `technitium/builder/`, `dashboard/`, `dashboard-tls/`, `controller/`, `phase3/arp-worker/`, `phase3/nftables-manager/`, `phase3/gocommon/`, `common/`, `defaults/`, `spa/`, `nic-tuning/`, `conntrack-tuning/`, `diagnostic-poller/`

**Related:** [design decisions and traps](design-decisions.md) · [server overview](../server/overview.md) · [backend overview](../backend/overview.md) · [dashboard overview](../dashboard/overview.md) · [frontend overview](../frontend/overview.md) · [database schema](../database/schema.md)

## At a glance

- OptiGate is a self-hosted parental-control appliance for one household LAN: a Linux box running eleven Docker Compose services (twelve with protection away from home) plus a few host systemd units. No device needs proxy settings; SSL-Bump devices only need the OptiGate CA certificate.
- Two enforcement tiers: Technitium DNS Server with the OptiGate DNS App filters DNS for every intercepted device; a curated subset of devices (`devices.bump_enabled`) and domains (`domains.mode`) goes through HAProxy (`sni-router`) and an SSL-Bump Squid (`proxy`) whose Python helpers decide per person, per path and per show.
- Six services start by default (`proxy`, `sni-router`, `technitium`, `dashboard`, `dashboard-tls`, `kids-tls`); `safety-worker` is optional, under the `safety` profile; four more (`arp-worker`, `nftables-manager`, `controller`, `technitium-builder`) run only under the `interception` compose profile, which is what actually pulls LAN traffic into the box. `tunnel-manager` is in its own file (`phase3/tunnel-manager/compose.yml`, `away` profile) for phones away from home.
- Every service but `technitium-builder` and `safety-worker` runs `network_mode: host` (the builder only downloads and builds, on the project's bridge network; the safety worker has no network). LAN exposure is controlled by each app's own bind address (`DASHBOARD_BIND`, `HAPROXY_STATS_BIND`; Technitium's API is loopback-only), not by Docker port publishing.
- One datastore: SQLite at `/config/optigate.db` (WAL) on the `optigate_config` volume, opened directly by `proxy`, `dashboard`, `controller` (Python), `nftables-manager` and `tunnel-manager` (Go). There is no cache in front of it; the Squid helpers re-query it on every connection and request.
- The dashboard (Flask, served by waitress on `127.0.0.1:8788` behind `dashboard-tls` on `:8787`) is the only place configuration is edited. It hosts the admin interface (the React SPA at `/app/`, over the JSON API at `/api/v1`), the kid-facing Watch page at `/watch`, and three side servers (block page `:80`, captive portal `:3131`, TLS certificate maintainer).
- Policy decisions fail closed (malformed input, unknown identity, failed lookups deny); the interception layer is built to fail open (if the controller stops heartbeating, arp-worker restores real ARP entries; nftables-manager removes its table when stopped), so a fault costs filtering rather than the household's internet.
- Optional integrations: Crunchyroll show-level filtering (seeded on, `kind='crunchyroll'`) and YouTube Curated with the Watch page (off until `yt_enabled` is set).
- IPv4 only. IPv6 is not filtered; the host IPv6 watch alarms on the Health page if the LAN starts offering it.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add or change a compose service, volume or capability | `docker-compose.yml`, the service's `Dockerfile` | `.env.example` and `setup.sh` for new variables (`tests/test_setup_script.py::test_every_compose_variable_is_documented_in_env_example`), the component table below, [server overview](../server/overview.md) |
| Change a port devices are sent to | `phase3/nftables-manager/internal/nft/knftables_adapter.go` `baselineRules()`, the listening service's config | `setup.sh` `lan_ports()` (`tests/test_setup_script.py::test_firewall_ports_cover_every_port_devices_are_sent_to`), [interception](../server/interception.md), the port tables here |
| Change who is authorized for a domain (both tiers) | `common/matching.py` `device_domain_reason()` | `tests/test_matching.py`, `tests/test_helpers_protocol.py`, `tests/test_controller_dns_rule_sources.py`, [proxy helpers](../backend/proxy-helpers.md), [DNS filtering](../features/dns-filtering.md) |
| Change the SSL-Bump decision chain or Squid config | `proxy/squid.conf.template`, `proxy/sni_helper.py`, `proxy/authz_helper.py` | `tests/test_squid_conf_regressions.py`, `tests/test_helpers_protocol.py`, [proxy](../server/proxy.md), [proxy helpers](../backend/proxy-helpers.md) |
| Add a DNS-tier rule source | `controller/dns_rules.py` (a rule-source class), listed in `controller/dns_policy.py` | `tests/test_controller_dns_rule_sources.py`, `tests/test_controller_dns_policy.py`, [DNS filtering](../features/dns-filtering.md), [controller](../backend/controller.md) |
| Add or change a device policy class | `common/policy_class.py`, `controller/policy_state.py` | `phase3/nftables-manager/internal/policy/`, `baselineRules()`, `tests/test_policy_class.py`, `tests/test_controller_policy_state.py`, [devices and identity](../features/devices-and-identity.md) |
| Add a controller background loop | `controller/background_tasks.py` `ControllerTasks`, `controller/controller_startup.py`, a `common/periodic.py` `PeriodicTask` | `tests/test_controller_*.py`, [controller](../backend/controller.md) |
| Add a shared Python module | `common/<name>.py` (bare imports, stdlib only; `cryptography` only inside a function, [backend overview](../backend/overview.md#interpreters-and-dependencies)) | rebuild every image that copies `common/` (`proxy`, `dashboard`, `controller`); [common library](../backend/common-library.md) |
| Add a top-level dashboard module | `dashboard/<name>.py` | the `COPY` line in `dashboard/Dockerfile` (`tests/test_dashboard_dockerfile.py::test_every_local_dashboard_module_that_is_imported_is_copied_into_the_image`), [dashboard overview](../dashboard/overview.md) |
| Add a JSON API endpoint | `dashboard/webapi/<area>.py` over `dashboard/services/<area>.py` | `tests/test_api_<area>.py`, `spa/src/i18n/locales/en/server.json` for new codes, [API](../dashboard/api.md), [services](../dashboard/services.md) |
| Add a new `access_log.reason` value | the writer, `dashboard/services/report.py` `ACCESS_LOG_REASON_LABELS` (and `UNAPPROVABLE_REASONS` if no grant can fix it) | `spa/src/i18n/locales/en/report.json` `reasons`/`unapprovable` (`tests/test_i18n_server_codes.py::test_every_report_reason_has_an_english_label`), the reason table in [schema](../database/schema.md) |
| Add a setting key | the reader/writer module | `common/backup.py` `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS` (`tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`), [schema](../database/schema.md) |
| Bump a pinned version | `technitium/Dockerfile` (see [technitium.md](../server/technitium.md)), the Node digest in `dashboard/Dockerfile`, `go.mod`, `spa/package.json` | the tech-stack table below, [deployment](../server/deployment.md) |

## The parts of the system

**DNS tier.** Technitium DNS Server (`technitium/`, the official image plus OptiGate's entrypoint) answers DNS for every intercepted device on `DNS_PORT` (default 5356), and the OptiGate DNS App (`dns-plugin/`, C#) decides each query. The controller builds the household's rules as data (`controller/dns_rules.py`: domain assignment for `splice` and `bump` domains, content categories, schedules, embedded players' host denies, anti-DoH, ECH stripping, Always Allow, quarantine) and `controller/dns_policy.py` writes them into `policy.json` on the `optigate_dns` volume, with SafeSearch, filter lists and local names; the App reloads it within a second. Its events become Activity rows (`dashboard/dns_report_sync.py`). Detail: [Technitium](../server/technitium.md), [DNS App](../backend/dns-plugin.md), [DNS filtering](../features/dns-filtering.md).

**SSL-Bump tier.** For devices in the nftables `bump_v4` set, TCP 443 goes to `sni-router` (HAProxy on `:3130`), which peeks the TLS SNI and forwards only configured `bump`/`splice` domains (and known ECH placeholder names) to Squid's loopback-only `https_port 127.0.0.1:3140`; everything else is relayed straight to its destination. TCP 80 goes directly to Squid's `http_port 3129 intercept`. Squid (`squid-openssl`) consults two `external_acl_type` helpers, `proxy/sni_helper.py` (the TLS-layer decision) and `proxy/authz_helper.py` (the decrypted or plain-HTTP request), which read the shared database. Detail: [sni-router](../server/sni-router.md), [proxy](../server/proxy.md), [proxy helpers](../backend/proxy-helpers.md).

**Interception layer** (compose profile `interception`). `controller/` (Python) is the control loop: device discovery, policy computation, the DNS policy, sni-router and Technitium settings sync, health reporting and the optional YouTube catalogue sync. `phase3/arp-worker/` (Go, `CAP_NET_RAW`) ARP-poisons the LAN so devices' traffic reaches the box; it takes orders only from the controller over a Unix socket. `phase3/nftables-manager/` (Go, `CAP_NET_ADMIN`) reconciles the kernel's `inet optigate` table against the policy the controller writes into the database. Detail: [controller](../backend/controller.md), [interception](../server/interception.md), [G1 runbook](../server/g1-runbook.md).

**Away from home** (compose profile `away`). `phase3/tunnel-manager/` (Go, `CAP_NET_ADMIN`) runs the tunnel interface phones connect to from anywhere and its own nft table, from the peers in the database and the key file the controller writes; a phone's traffic then meets the same DNS and proxy tiers as at home. The managed phones' OptiGate app (`android/`) talks to the dashboard's `/managed/api/v1` through it. Detail: [tunnel-manager](../server/tunnel-manager.md).

**Dashboard.** One Flask process (`dashboard/dashboard.py`) serves:

- the JSON API at `/api/v1` (`dashboard/webapi/`), session-cookie auth with a CSRF header ([API](../dashboard/api.md));
- the services layer (`dashboard/services/`), the business logic behind the API ([services](../dashboard/services.md));
- a few public routes (`/blocked`, `/ca-cert`, `/sw.js`) and redirects from the retired classic interface's page addresses ([routes](../dashboard/routes.md));
- the SPA host at `/app/` (`dashboard/spa_host.py`) and the Watch page at `/watch` with its own API at `/watch/api/v1` (`dashboard/watch_page.py`, [Watch backend](../dashboard/watch-backend.md));
- the Kids Dashboard at `/kids` with `/kids/api/v1` (`dashboard/kids_page.py`), the Troubleshooting Page (`dashboard/landing_page.py`), and the managed phones' API at `/managed/api/v1` (`dashboard/managed_api.py`), all reached only through `kids-tls` (`dashboard/kids_front.py`);
- side servers on background threads: block page, captive portal, the DNS App's Activity rows, category catalogue sync, host-diagnostics watchers, alerts, safety scanning's sweep and transcriber, TLS certificate maintainer ([side services](../dashboard/side-services.md)).

`dashboard-tls/` is a separate HAProxy container that owns the LAN-facing port 8787: HTTPS with a certificate the dashboard issues from the OptiGate CA, and a redirect for plain HTTP ([dashboard TLS](../server/dashboard-tls.md)). The same image runs as `kids-tls` with `kids.cfg`: port 443 for `https://optigate.home`, the kids' origin, which passes only the paths in `dashboard/kids_front.py` to the app.

**SPA** (`spa/`). React + TypeScript + MUI, built by Vite into three entry points: the admin app (`index.html`, served at `/app/`), the kid-facing Watch app (`watch.html`, served at `/watch`) and the Kids Dashboard (`kids.html`, served at `/kids`). The admin app is the only admin interface: it replaced the server-rendered classic pages, which were removed in 2.0, and `/` opens it. Detail: [frontend overview](../frontend/overview.md), [Watch app](../frontend/watch-app.md), [Kids Dashboard](../frontend/kids-app.md).

**Host services.** systemd units installed by `setup.sh`: NIC tuning at boot (RPS, coalescing, offloads, EEE, `route_localnet=1` for the sni-router relay), conntrack sysctls, and three diagnostic services whose files the dashboard reads through a read-only bind mount. Detail: [host services](../server/host-services.md).

**Optional integrations.** Crunchyroll show filtering resolves watch and playback URLs to their series through Crunchyroll's CMS API and checks per-person approvals ([Crunchyroll](../features/crunchyroll.md)). YouTube Curated decrypts only `www.youtube-nocookie.com`, gates each embedded video against parent approvals, and gives switched-on people a Watch page instead of youtube.com ([YouTube](../features/youtube.md)).

## Components

### Compose services

| Service | Runtime | Role | Listens on | Profile | SQLite | Privilege |
|---|---|---|---|---|---|---|
| `proxy` | Debian bookworm, `squid-openssl`, system `python3` (stdlib only) | Squid SSL-Bump proxy and its two helpers; entrypoint seeds the DB and generates the CA | `3129` (all interfaces, intercept), `127.0.0.1:3128` (internal URLs only), `127.0.0.1:3140` (intercept ssl-bump, reached via sni-router) | default | read/write: reads config; writes `access_log`, `series_cache`, YouTube cache rows; entrypoint runs `init_db()` and `defaults/seed_defaults.py` | `NET_ADMIN`, file capability on `/usr/sbin/squid`, runs as `proxy` (uid 13) |
| `sni-router` | Debian bookworm `haproxy` | SNI peek on HTTPS from bump devices; relays configured domains to Squid, the rest direct | `3130` (transparent), stats `${HAPROXY_STATS_BIND}:8404`, admin socket `/run/sni-router/haproxy-admin.sock` | default | none (pattern files on its own volume) | `NET_ADMIN`, root |
| `technitium` | `technitium/dns-server:15.6.0` (pinned by digest) | OptiGate's DNS server, with the OptiGate DNS App: DNS filtering for every intercepted device | DNS `DNS_PORT` (5356) udp/tcp and `127.0.0.153:53` (the box's own lookups), console/API `127.0.0.1:${TECHNITIUM_API_PORT}` (5380) | default | none | root with `cap_drop: ALL` plus `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `NET_BIND_SERVICE`; `no-new-privileges` |
| `dashboard` | `python:3.12-slim`, Flask + waitress; SPA built in a Node stage | Admin UI, JSON API, Watch page, Kids Dashboard, managed-phone API, side servers | `127.0.0.1:8788` (waitress), `:80` block page (only when `DASHBOARD_URL` is set), `:3131` captive portal (unless `CAPTIVE_PORTAL_DISABLED`) | default | read/write: everything | `NET_BIND_SERVICE` (file capability on `python3`), runs as `proxy` (uid 13) |
| `dashboard-tls` | Debian bookworm `haproxy` | HTTPS front for the dashboard | `${DASHBOARD_BIND}:8787` | default | none | `cap_drop: ALL`, read-only root FS, `no-new-privileges`, runs as uid 13 |
| `kids-tls` | the `dashboard-tls` image with `kids.cfg` | HTTPS for `optigate.home`: landing page, Watch, Kids Dashboard, managed-phone API | `0.0.0.0:443` | default | none | `cap_drop: ALL` plus `NET_BIND_SERVICE` (file capability on `haproxy-lowport`), read-only root FS, runs as uid 13 |
| `safety-worker` | its own image (`safety-worker/Dockerfile`) | Safety scanning: transcripts of flagged videos and the conversation judge | none (`network_mode: none`; the judge on the container's own loopback) | `safety` | none (job files from the dashboard) | `cap_drop: ALL`, read-only root FS, `no-new-privileges`, runs as uid 13; two cores, 8 GB |
| `arp-worker` | Go static binary on Debian bookworm | ARP poisoning and corrective restore; Unix-socket server for the controller | `/run/optigate/arp-worker.sock`; raw ARP on `ARP_WORKER_IFACE` | `interception` | none | `NET_RAW`, root |
| `nftables-manager` | Go static binary plus `nft` and `conntrack` CLIs | Reconciles the `inet optigate` table and its sets; DNS-pinning reporter | none (NFQUEUE 134 inside the kernel) | `interception` | reads `interception_runtime.desired_policy_json` and settings; writes `nft_*` health columns, `dns_unpinned`, the `dns_pinning_status` setting | `NET_ADMIN`, root |
| `controller` | `python:3.12-slim` (+ `pyroute2`, `cryptography`, `iproute2`) | Control loop: discovery, policy, the DNS policy, sni-router/Technitium/YouTube sync, health | none (client of the socket, admin socket and Technitium's API) | `interception` | read/write | uid 0 with `cap_drop: ALL` plus `CHOWN` and `DAC_OVERRIDE`; `no-new-privileges` |
| `technitium-builder` | built from `mcr.microsoft.com/dotnet/sdk:10.0` (pinned by digest) | builds the Technitium releases the admin picks and the OptiGate DNS App against each | none (the project's bridge network, outbound only) | interception | none | uid 1000 after start, no capabilities; `no-new-privileges` |
| `tunnel-manager` | Go static binary plus `nft` | The tunnel interface for phones away from home, its `optigate_tunnel` and `optigate_tunnel_guard` tables and `DOCKER-USER` rule; peers' heartbeats | UDP `TUNNEL_PORT` (51820) | `away` (`phase3/tunnel-manager/compose.yml`) | reads the switches and peers; writes peers' heartbeats | `NET_ADMIN`, root |

`arp-worker` refuses to start without `ARP_WORKER_IFACE`, and `controller` without `GATEWAY_IP`/`GATEWAY_MAC` (no defaults on purpose); `nftables-manager` starts regardless and creates its baseline table. Full per-service detail: [server overview](../server/overview.md).

### Volumes

| Volume | Mounted by | Holds |
|---|---|---|
| `optigate_config` → `/config` | proxy, dashboard, nftables-manager, controller, tunnel-manager | `optigate.db` (+ `-wal`/`-shm`), `ssl_cert/ca_cert.pem`, `ssl_cert/ca_key.pem` |
| `optigate_sni_router` → `/config/sni_router` | sni-router, controller | `bump_splice_domains.lst`, `ech_placeholders.lst` |
| `optigate_sni_router_run` → `/run/sni-router` | sni-router, controller | HAProxy runtime admin socket |
| `optigate_run` → `/run/optigate` | arp-worker, controller | arp-worker IPC socket |
| `optigate_technitium` → `/etc/dns` | technitium | Technitium's configuration, statistics, apps |
| `optigate_dns` → `/config/dns` | technitium, controller (writes `policy.json`), dashboard (reads and deletes `events/` and `counts/`) | OptiGate's DNS policy files (`common/dns_layout.py`) |
| `optigate_technitium_versions` → `/opt/technitium/versions` | technitium, technitium-builder, controller | Technitium releases built on the box, their sealed copies, the switch state |
| `optigate_technitium_auth` → `/auth` | technitium (writes), controller and dashboard (read-only) | Technitium's API token |
| `optigate_models` → `/models` | dashboard and safety-worker (read-only); written only by `safety-models/install_box.py` | Safety scanning's model files for managed phones, each named by its SHA-256 |
| `optigate_safety_media` → `/safety-media` | dashboard, safety-worker (read-only) | Photos safety scanning sent, encrypted (`services/safety_vault.py`) |
| `optigate_safety_keys` → `/safety-keys` | dashboard | Those photos' wrapped keys, apart from them and never in the database |
| `optigate_safety_jobs` → `/safety-jobs` | dashboard, safety-worker | One transcript or judging job at a time, handed from the dashboard to the worker |
| `optigate_secrets` → `/secrets` | proxy, dashboard, controller | `stored-secrets.key`, which opens the encrypted settings ([stored secrets](../security/stored-secrets.md)) |
| `optigate_tunnel` → `/tunnel` | controller (writes), tunnel-manager (read-only); `away` profile only | `box.key`, the box's tunnel key, while away from home is on |
| `optigate_dashboard_tls` → `/tls` | dashboard (rw), dashboard-tls and kids-tls (ro) | `dashboard.pem` |
| host `/var/lib/optigate/diagnostics` → `/diagnostics:ro` | dashboard | `heartbeat`, `tuning`, `device`, `ipv6` written by the host diagnostics units |
| host `/var/log/optigate` → `/diagnostics-log:ro` | dashboard | the diagnostics units' logs |

A box that ran AdGuard Home may still have `optigate_adguard_conf` and `optigate_adguard_work` until they are deleted by hand ([deployment](../server/deployment.md#adguards-leftovers)); nothing mounts them.

The split volumes are a security boundary: root HAProxy parsing LAN TLS never mounts the database, the CA key or the arp-worker socket, and `dashboard-tls` never sees the CA key. See [security overview](../security/overview.md).

### Host systemd units

| Unit / drop-in | Source | What it does | Read back by |
|---|---|---|---|
| `optigate-nic-tuning.service` (oneshot at boot) | `nic-tuning/` | RPS, interrupt coalescing, GRO/GSO/TSO off, EEE off, CPU governor `performance`, `net.ipv4.conf.all.route_localnet=1` | `dashboard/host_tuning_status.py`, `common/nic_health.py`, `controller/sni_router_sync.py` (route_localnet check) |
| `99-optigate-conntrack.conf`, `98-optigate-no-send-redirects.conf` (sysctl.d) | `conntrack-tuning/` | `nf_conntrack_tcp_be_liberal=1`, `nf_conntrack_checksum=0`, `send_redirects=0` | `dashboard/host_tuning_status.py` |
| `optigate-nf_conntrack.conf` (modules-load.d) | `conntrack-tuning/modules-load/` | loads `nf_conntrack` before sysctls apply | (indirect) |
| `optigate-diagnostic-poller.service` | `diagnostic-poller/` | heartbeat, tuning report, device performance every 10 s; counter log | `dashboard/diagnostic_poller_status.py`, `host_tuning_status.py`, `device_performance.py` |
| `optigate-path-probe.service` | `diagnostic-poller/` | the box's own gateway/internet reachability log | (log file only) |
| `optigate-ipv6-watch.service` | `diagnostic-poller/` | records router advertisements (OptiGate filters IPv4 only) | `dashboard/ipv6_watch.py` |
| `optigate-diag` account (sysusers.d) | `diagnostic-poller/optigate-diag.sysusers.conf` | unprivileged account the diagnostics units run as | — |

## Traffic flow

```text
 LAN device (no proxy settings; bump devices trust the OptiGate CA)
   |  arp-worker poisons the device's ARP entry for the gateway
   |  (and, with --full-duplex, the gateway's entry for the device)
   v
 host kernel, table inet optigate, chain prerouting   (nftables-manager)
   bypass_v4          ct mark 0x1, return ............. forwarded untouched
   unseen-sender rule (records LAN senders in no set; never changes a verdict)
   bump_v4 -> box IP  return (block page / optigate.home reach :80 directly)
   bump_v4            tcp 80  -> :3129 Squid          tcp 443 -> :3130 sni-router
                      udp 443 -> drop (no QUIC)
   authenticated_v4   udp/tcp 53, tcp 853 -> :DNS; everything else ct mark 0x1, forwarded
   unauthenticated_v4 udp 53, tcp 853 -> :DNS; tcp 80 -> :3131 captive portal
                      other forwarded traffic dropped (chain forward_contain)
   quarantine_v4      box tcp 80/443 + DNS only, else drop
   |
   +--> :DNS (5356) Technitium + OptiGate DNS App (policy.json) ----> upstream DoH resolver
   |
   +--> :3130 sni-router (HAProxy peeks SNI, no decryption)
   |      SNI in bump_splice_domains.lst / ech_placeholders.lst
   |        -> squid_backend: true destination, client IP spoofed
   |           -> nft table ip optigate_sni_relay DNAT -> 127.0.0.1:3140 Squid
   |      anything else -> direct_backend -> original destination (raw TLS)
   |
   +--> Squid  3140 ssl_bump: peek, then sni_helper.py trusted | bump | splice | block_page
   |           3129 / decrypted requests: http_access -> authz_helper.py
   |           -> upstream site
   v
 real gateway -> internet
```

## Control flow

```text
 admin browser
   |  https://<box>:8787            (dashboard-tls; plain http:// redirected, except /ca-cert)
   v
 dashboard  waitress 127.0.0.1:8788
   JSON API /api/v1 (webapi/) ----+--> services/ --> SQLite /config/optigate.db
   SPA /app/, Watch /watch -------+          |
   direct side effects: Technitium API (stats, Check a name),
     /tls/dashboard.pem; reads the DNS App's events and counts
                                             |
       +-------------------------------------+-------------------------------------+
       | read on every helper call            | polled                              | polled (5 s)
       v                                      v                                     v
 Squid helpers (ttl=0)               controller (interception profile)        nftables-manager
   sni_helper.py, authz_helper.py      dns_policy (10 s) -> policy.json         desired_policy_json
                                       sni_router_sync (30 s) -> admin socket     -> kernel sets
                                         + .lst files                            nft_* health columns
                                       reconcile (5 s) -> desired_policy_json
                                         -> arp-worker socket (replace_targets, heartbeat)
                                       discovery loops -> device_bindings
                                       category_fetch, yt_sync -> outside URLs/APIs
```

## Data and coordination model

**One SQLite file.** `common/db.py` `DB_PATH` (`OG_DB_PATH`, default `/config/optigate.db`). `get_conn()` opens with `timeout=5.0`, autocommit (`isolation_level=None`), `PRAGMA journal_mode=WAL`, `busy_timeout=5000`, `foreign_keys=ON`. `init_db()` runs the `SCHEMA` string (`CREATE TABLE IF NOT EXISTS` for every table) and `_migrate()`, a set of idempotent column checks under `BEGIN IMMEDIATE`; there is no versioned migration system. `proxy/entrypoint.sh` runs `init_db()` once before Squid starts; the Squid helpers never run it. The `proxy` and `dashboard` containers both run as uid 13 so the file and its WAL sidecars stay writable by both; `controller` writes as root with `DAC_OVERRIDE`. Multi-statement writes use `db.transaction()`. Table detail: [schema](../database/schema.md).

| Process | Reads | Writes |
|---|---|---|
| `proxy/sni_helper.py`, `proxy/authz_helper.py` | `domains`, grants, `devices`, `device_bindings`, `settings`, `user_shows`, YouTube approval tables | `access_log`, `series_cache`, `yt_videos`/`yt_api_calls` (play-time lookup), resolver-error setting |
| `dashboard` (routes, API, services, side servers) | everything | configuration tables, `access_log` (block page, the DNS App's events, request approval), `system_events`, `admin_sessions`, `devices.is_authenticated` (captive portal) |
| `controller` | everything | `device_bindings`, `devices` (auto-created PREAUTH rows), `network_events`, `system_events`, `interception_runtime` (desired policy, health), `category_domains`, YouTube catalogue tables, status settings |
| `nftables-manager` | `interception_runtime.desired_policy_json`, `settings` (`local_network`, `snat_enabled`, `dns_pinning_mode`) | `interception_runtime.nft_*`, `dns_unpinned`, `dns_pinning_status` |

**Other channels.** Everything that is not the database:

| Channel | Between | Carries |
|---|---|---|
| Unix socket `/run/optigate/arp-worker.sock` (`optigate_run`) | controller → arp-worker | versioned newline-delimited JSON: `replace_targets`, `heartbeat`, `shutdown`; replies `generation_applied`, `heartbeat_ack`, `fault`. Peer checked with `SO_PEERCRED` (`-controller-uid`). Wire format in `phase3/arp-worker/internal/ipc/protocol.go` and `controller/ipc_client.py` |
| HAProxy runtime admin socket `/run/sni-router/haproxy-admin.sock` (`optigate_sni_router_run`) | controller → sni-router | `show acl`, `prepare/add/commit acl`, `show stat` (`common/haproxy_admin_client.py`) |
| Pattern files `/config/sni_router/*.lst` | controller → sni-router | the same lists, so a restart starts with them (`sni-router/entrypoint.sh`) |
| `optigate_dns` files (`common/dns_layout.py`) | controller → DNS App → dashboard | `policy.json` and the set files; the App's `status.json`, `events/` and `counts/` |
| Technitium HTTP API `http://127.0.0.1:${TECHNITIUM_API_PORT}/api/*` | controller, dashboard → Technitium | enforced settings, health, statistics, the explain query (`common/technitium_client.py`; token on `optigate_technitium_auth`) |
| `/tls/dashboard.pem` | dashboard → dashboard-tls | the HTTPS leaf certificate and key |
| `/diagnostics/*` (host bind mount) | host units → dashboard | heartbeat, tuning, device performance, IPv6 findings |
| Settings rows as one-shot requests | dashboard → controller | `network_sweep_run_now_requested_at`, `yt_sync_run_now_requested_at` (`common/periodic.py` `RunNowRequest`) |
| `interception_runtime` row, `system_events` | controller, nftables-manager → dashboard | health of each subsystem; failure and recovery events |

**No cached verdicts.** Every `external_acl_type` line in `proxy/squid.conf.template` declares `ttl=0 negative_ttl=0`, so a dashboard edit reaches Squid on the next connection with no reconfigure or restart. The helpers read policy from a snapshot (`common/policy_snapshot.py`) that is rebuilt when `config_generation` changes, and triggers bump that on every edit to the tables it reads. The other enforcement points poll:

| Enforcement point | How an edit reaches it | Delay |
|---|---|---|
| Squid helpers | identity read on every call; policy from the snapshot, rebuilt after an edit | next connection / request |
| ARP targets | `controller/worker_link.py` `ReconcileCycle` → `reconcile()` → `replace_targets` when targets change | ≤ `--poll-interval` (5 s) |
| nftables sets | `ReconcileCycle` rewrites `desired_policy_json` every cycle; nftables-manager polls | ≤ ~10 s (`--poll-interval` + `NFTABLES_POLL_INTERVAL`) |
| sni-router ACLs | `controller/sni_router_sync.py` | ≤ 30 s (`--sni-router-interval`) |
| DNS rules, SafeSearch, filter lists, local names | `controller/dns_policy.py` writes `policy.json`; the DNS App reloads it | ≤ ~11 s (`--dns-policy-interval` 10 s, then about a second) |
| Category subscription contents | `common/category_fetch.py` from the controller daily, or "Sync now" in the dashboard | daily / on demand |
| Network sweep, YouTube sync "run now" | settings rows read by the controller loops | ~30 s / ≤ 5 min |
| Dashboard certificate | `dashboard/dashboard_tls.py` (300 s), dashboard-tls reload check (60 s) | ≤ ~6 min |

Everything controller-driven needs the `interception` profile: without it, the DNS App keeps the last policy it was given, sni-router keeps its last lists, and the YouTube catalogue is not synced.

## Domain modes

`domains.mode` (CHECK: `splice`, `bump`, `trusted`), plus the case of a domain with no row:

| Mode | sni-router | Squid TLS layer (`sni_helper.py`) | HTTP layer (`authz_helper.py`) | DNS tier (`dns_rules.py`) | Logged |
|---|---|---|---|---|---|
| `splice` (default for new rows) | relayed to Squid | `handle_splice()`: LAN check, device identity, `device_domain_reason()`; splice (never decrypted) or fall through | plain HTTP only: same grant check, no path rules | `dns_rules.DomainDenyRules`: `$client=` deny for devices without a grant | yes, domain only |
| `bump` | relayed to Squid | `handle_bump()`: decrypt (an integration's own site: only for its switched-on people, spliced for everyone else) | full check: grant, YouTube embed branch, Crunchyroll show resolution, path rules (a domain with no path rules allows only `/`) | `dns_rules.DomainDenyRules`: deny for devices not `bump_eligible()` or not granted (the ECH strip covers every name on bump devices, not only this domain) | yes, with path |
| `trusted` | not listed → direct passthrough | `handle_trusted()` splices if it ever reaches Squid | plain HTTP: allowed, unlogged | no rule | never |
| no `domains` row | direct passthrough | if it reaches Squid (ECH placeholder), `handle_splice()` allows it as `unconfigured_domain` | allowed as `unconfigured_domain` | default allow; categories may still block | only when it reaches Squid |

Every domain is also `is_global` (everyone) or granted per user, group or device (`user_domains`, `group_domains`, `device_domains`). On a `bump` domain `is_global` never bypasses the bump-eligibility gate. Categories and schedules use the same junction-table shape with the opposite meaning: assignment blocks. Detail: [DNS filtering](../features/dns-filtering.md), [proxy helpers](../backend/proxy-helpers.md).

`settings.block_page_mode` (seeded `terminate`) decides what Squid does with a denied `splice` connection: `terminate` tears it down with no decryption; `redirect` makes `handle_block_page()` bump that one connection so the HTTP-layer deny can redirect to the dashboard's `/blocked` page (needs the CA trusted on the device).

## Device policy classes

`common/policy_class.py` `classify_device(device_row, group_ignored)` maps a `devices` row to one of four mutually exclusive classes, in this precedence; `controller/policy_state.py` `compute_desired_policy()` then applies overlays and the independent bump axis, and `to_set_name()` names the nftables set:

| Class | nftables set | When | What the device gets |
|---|---|---|---|
| `BYPASS` | `bypass_v4` | `devices.ignored` or its group's `ignored` | outside the system: not an ARP target (`controller/desired_state.py`), no per-device DNS rules, `ct mark set 0x1 return` if its traffic arrives anyway |
| `QUARANTINE` | `quarantine_v4` | `quarantined_at` set; overlays: the user's `paused_at`, a whole-house pause (`household_paused_at`, except the exempt device), an active `lockout_all` schedule; IPs in `spoof_quarantine` | all traffic dropped; open connections flushed |
| `AUTHENTICATED` | `authenticated_v4` | `is_authenticated` or `bypass_login` (its own or its group's) | DNS forced to Technitium; everything else forwarded |
| `PREAUTH` | `unauthenticated_v4` | none of the above: a never-seen MAC, an orphaned binding | DNS forced to Technitium, which answers every name itself, HTTP to the captive portal, everything else dropped |
| (not a class) | `bump_v4` | `bump_enabled` and the post-overlay class is `AUTHENTICATED` (`bump_eligible()`) | also: TCP 80 → Squid, TCP 443 → sni-router, UDP 443 dropped |

If an IP lands in more than one set, nftables-manager keeps the most restrictive (`internal/policy` `ResolveConflicts`: quarantine > unauthenticated > authenticated > bypass) and drops a `bump_v4` member that is not also authenticated. Python set names, the controller's JSON keys and the Go `DesiredPolicy` tags must stay identical. Detail: [devices and identity](../features/devices-and-identity.md).

## End-to-end flows

### 1. A DNS query from an intercepted device

1. The device sends a DNS query to whatever resolver it was given. Because `arp-worker` (`internal/worker`) poisoned its ARP entry for the gateway, the frame reaches the box.
2. nftables prerouting (`knftables_adapter.go` `baselineRules()`) redirects UDP/TCP 53 and TCP 853 from `authenticated_v4` (UDP 53 and TCP 853 from `unauthenticated_v4`) to Technitium's port (`:5356`, `-dns-redirect-port`). DoT therefore fails its handshake against plain DNS, and the device falls back to plain DNS. Ignored devices `return` before any redirect; a quarantined device's DNS goes to Technitium too, which answers every name with the box.
3. Technitium sees the device's real LAN IP (host networking), and the OptiGate DNS App decides the query from `policy.json` (written by `controller/dns_policy.py`), in its fixed order: OptiGate's rules and categories, local names, Always Allow, the household's filter lists, then SafeSearch ([DNS App, the decision order](../backend/dns-plugin.md#the-decision-order)). Technitium's shared cache holds only upstream answers; the decision is made per device on every query.
4. A hard-denied name is answered with the box's address (`policy.json`'s `block_page_ip`) when `DASHBOARD_URL` names a plain IPv4 host (`common/optigate_rewrite.py` `parse_block_page_ip()`), otherwise with `0.0.0.0` (A) or `::` (AAAA). Allowed names are resolved upstream (Quad9 over DoH by default; the resolver is a Settings choice), with the DNS App's backup when that fails.
5. Afterwards, `dashboard/dns_report_sync.py` reads the DNS App's event files every 5 s and writes `access_log` (`dns_hard_deny`, `dns_category_deny`, `dns_native_filter_deny`, sampled `dns_tier_allowed`) and the hourly `traffic_counts`, and refreshes `device_bindings.last_seen_at` for known IPs (source `adguard`, kept as the name of "seen in DNS lookups").

### 2. HTTPS from a bump-eligible device

1. nftables: `ip saddr @bump_v4 tcp dport 443 redirect to :3130` (after the self-IP `return`); UDP 443 is dropped so browsers fall back from QUIC to TCP.
2. `sni-router` frontend `sni_router_in` (`sni-router/haproxy.cfg.template`) waits for the ClientHello (and closes a connection that doesn't complete one within 15 s), recovers the original destination (`set-dst`), and matches the lower-cased SNI against `bump_splice_domains.lst` and `ech_placeholders.lst` (anchored regexes from `controller/sni_router_sync.py`).
3. No match: `direct_backend` relays the raw TLS to the original destination. Squid never sees it.
4. Match: `squid_backend` connects to the true destination with `usesrc clientip`; the `optigate_sni_relay` nft table from `sni-router/entrypoint.sh` DNATs exactly those spoofed-source packets to `127.0.0.1:3140` and routes Squid's replies back.
5. Squid `https_port 127.0.0.1:3140 intercept ssl-bump` recovers the destination with `SO_ORIGINAL_DST`, peeks at step 1, then evaluates step 2 in order (first match wins): `sni_trusted` → splice; `sni_bump` → bump; `sni_splice_allowed` → splice; `sni_show_block_page` → bump only to deny; otherwise `ssl_bump terminate step2 all`. Each ACL runs `proxy/sni_helper.py <mode>` through `common/squid_helper.run()` with the fields `%>a %ssl::>sni %DATA`.
6. `handle_splice()` checks `matching.ip_in_configured_lan()` (deny `outside_lan`), resolves the device with `device_identity.resolve_device()` (deny `not_authenticated` if none), allows an unconfigured name as `unconfigured_domain`, and otherwise allows only when `matching.device_domain_reason()` returns a reason; every decision is written by `logging_util.log_access()`.
7. For a bumped connection Squid forges a leaf certificate from the OptiGate CA (`security_file_certgen`) and evaluates each decrypted request: `http_access allow CONNECT step2 marked_spliced` covers only a spliced connection's tunnel, so the request falls through to `http_access allow authz_allowed` → `proxy/authz_helper.py` `decide()` with `%>a %DST %PATH %>la %>lp %{Referer}>h %METHOD %DATA`.
8. `decide()`: LAN check → `resolve_device()` (unknown IP: unlogged deny) → `find_domain()` → mode branch → `device_domain_reason()` (deny `domain_not_assigned`) → the YouTube branch for `www.youtube-nocookie.com` (`_decide_youtube()`) → the Crunchyroll branch for `kind='crunchyroll'` (`_decide_crunchyroll()`) → path rules (`_path_allowed_or_bare_root()`). Each outcome is logged with its reason.
9. Allowed requests go upstream with `forwarded_for delete`, `via off`, `cache deny all` and the `Alt-Svc` response header stripped. A denied request is redirected by the `deny_info https://<optigate hostname>/blocked authz_refused` line `proxy/entrypoint.sh` appends when `DASHBOARD_URL` is set (flow 8).

### 3. Plain HTTP from a bump-eligible device

1. nftables redirects `bump_v4` TCP 80 to `:3129` (`http_port 3129 intercept`); traffic addressed to the box's own IP is excluded first, so the block page and `optigate.home` are reached directly.
2. No ssl_bump stage exists for plain HTTP; the request goes straight to `http_access allow authz_allowed` → `authz_helper.decide()` with `%>la`/`%>lp` set to the address and port the device really connected to.
3. Because Squid runs with `host_verify_strict off`, `decide()` calls `common/destination_check.py` `check(host, local_ip)` for any port other than 443: the destination must be one of the Host's addresses (asked of Technitium's box listener, the cache the device's own lookup filled; remembered 30 min; LAN and IPv6 destinations exempt). Otherwise it denies `address_mismatch`, or `address_unverified` when nothing answered.
4. Then the same mode logic applies as for HTTPS, mirrored for plain HTTP: no row → allowed `unconfigured_domain`; `trusted` → allowed, unlogged; `splice` → grant check only; `bump` → the full decision.
5. Anything `authz_allowed` does not approve hits the final `http_access deny all`.

### 4. A new device appears

1. Discovery sees the MAC/IP pair: `controller/rtnetlink_listener.py` (live `RTM_NEWNEIGH`), `controller/discovery.py` (`ip neigh show` every 30 s), `controller/network_sweep.py` (whole-LAN UDP nudges, hourly by default), `controller/active_scan.py` (stale bindings), `controller/newcomers.py` (devices arp-worker heard asking for the router), or nftables-manager's unseen-sender nudges. `dashboard/dns_report_sync.py` only refreshes existing bindings.
2. `common/identity.py` `record_binding()` rejects off-LAN IPs, and for a MAC never seen before calls `create_pending_device()`: a `devices` row with `is_authenticated=0` plus the binding, a `network_events` row and an Events-page entry.
3. The next reconcile cycle adds the device to the ARP target list (`controller/desired_state.py` `db_backed_desired_state()`), sends `replace_targets`, and writes `desired_policy_json` with the device's IP in `unauthenticated`.
4. nftables-manager moves the IP into `unauthenticated_v4`: DNS goes to Technitium, TCP 80 to `:3131`, and other forwarded traffic is dropped. The next DNS policy covers the IP too.
5. The device's OS probes for a captive portal over HTTP; the redirect lands on `dashboard/captive_portal_server.py`, which serves the same login page for every path and Host. The page shows the device's IP and MAC; the admin sees it on the "Devices awaiting login" card with an mDNS hostname (`controller/mdns_lookup.py`) and OUI vendor (`common/oui_lookup.py`) as hints.
6. A person signs in with their OptiGate username and password (PBKDF2, `common/auth.py`): the portal sets `is_authenticated=1`, assigns the user if the device has no user or group, and stores the submitted label. Alternatively the admin lets it go online without signing in, assigns it to a group, or sets it to "Not filtered". Within one cycle the IP moves to `authenticated_v4` and the OS's next probe succeeds.
7. Optionally the admin installs the CA on the device and turns on "Single pages and shows" (`bump_enabled`); `bump_eligible()` then puts it in `bump_v4` (flows 2 and 3).

### 5. An admin edit and how each enforcement point picks it up

1. The admin saves a change in the SPA (`/api/v1` → `dashboard/webapi/` → `dashboard/services/`). The service function validates and commits in its own transaction.
2. Squid helpers see it on the next connection or request (ttl=0).
3. `controller/sni_router_sync.py` compares the `bump`/`splice` pattern list with HAProxy's live ACL and replaces it in one versioned transaction when they differ (≤ 30 s).
4. `controller/dns_policy.py` rebuilds `policy.json` and writes it only if it changed; the DNS App reloads it within a second (≤ ~11 s).
5. The reconcile cycle recomputes `desired_policy_json`; nftables-manager applies the set diff in one atomic transaction and flushes the open connections of devices whose filtering got stricter (≤ ~10 s).
6. The services return a `Notice` that says when a change only takes effect after a sync (for example Always Allow changes, `dashboard/services/dns_apply.py`). The full table is in [Data and coordination model](#data-and-coordination-model).

### 6. A blocked request, Activity, and Approve

1. A denial is written to `access_log` with a `reason`: by the Squid helpers, by `dashboard/block_page_server.py` (`dns_tier_denied`), or from the DNS App's events by `dashboard/dns_report_sync.py`. `logging_util.log_access()` dedupes identical events within 5 minutes.
2. The kid can press "Request approval" on the `/blocked` page (flow 8), which sets `approval_requested_at`; the row then appears among Home's requests.
3. The admin answers it on Home, or allows the site from its row on Activity (`/app/report`, over `dashboard/services/activity.py`).
4. Approve (`services/report.py` `approve()`) refuses reasons no grant can fix (`UNAPPROVABLE_REASONS`), then: a reason an integration folder approves itself (its `report_approve.py`, `FOLDER_APPROVERS`) → that folder's grant, before any of the shared ones; a show row → `user_shows`; `path_not_allowed` → a path-rule review page; a DNS-tier deny of a `bump` domain → refused (would bypass Squid's show/path rules); a DNS-tier deny of a domain with no row → an Always Allow entry; otherwise a domain grant for the user, device, group or everyone, creating the `domains` row if it never existed.
5. The grant takes effect through flow 5.

### 7. A kid plays an approved video on the Watch page

1. Preconditions: the household switch `yt_enabled` is on, the person's `users.youtube_stage` is `curated`, the device is bump-eligible with the CA installed, and youtube.com is not blocked for them right now (`common/yt_block.py`). For that person, the DNS policy denies `youtube.com`, `www.youtube.com` and `m.youtube.com` (`dns_rules.EmbeddedPlayerRules`); the embed host is denied too when the device is not bump-eligible or YouTube is blocked right now.
2. The kid opens `https://optigate.home/watch` (the rewrite needs `DASHBOARD_URL`). `kids-tls` on port 443 passes the kids' paths to the dashboard app; the admin port is not involved. `dashboard/watch_page.py` serves `spa_dist/watch.html` with its own CSP and `Referrer-Policy: origin`.
3. The Watch app (`spa/src/watch/`) calls `/watch/api/v1/me` and `/catalog`. `dashboard/services/watch_viewer.py` `resolve_viewer()` (through `youtube_watch`) identifies the device from the source IP (`device_identity.resolve_device()`), and `require_curated()` refuses unknown, not-switched-on, non-bump or currently-blocked viewers.
4. The player script comes from `/watch/yt/iframe_api.js` (`dashboard/services/youtube_assets.py`, OptiGate's copy of YouTube's loader), so the device never needs `www.youtube.com`.
5. The iframe loads `https://www.youtube-nocookie.com/embed/<id>`. The DNS App resolves it normally for this device, with a bypass for A and AAAA lookups exempting it from SafeSearch (`dns_rules.EmbeddedPlayerRules`). The embed host's `domains` row (`bump`, global, protected) exists while the integration is on and used (`yt_policy.sync_embed_domain()`), so the connection follows flow 2 and is bumped.
6. `authz_helper.decide()` routes the host to `_decide_youtube()`: not switched on → allowed, unlogged; `/embed/<id>` → the Referer's origin must be in `watch_origin.watch_origins()` (else `yt_bad_referer`), then `yt_policy.decide_video()` checks the block list, direct approval, channel approval and Shorts options, looking up an uncached video once through `common/yt_api.resolve_video()` (one quota unit; failure → `yt_resolution_failed`). Player code and API calls are allowed unlogged; stats pings are allowed but an unapproved id is logged `yt_unapproved_play`; other shapes are denied `yt_blocked_shape`.
7. The video stream comes from YouTube's CDN, which normally has no `domains` row, so sni-router relays it directly. Playback spends no Data API quota.
8. The app posts progress to `/watch/api/v1/events` (JSON plus the `X-OptiGate-Watch: 1` header), stored in `yt_watch_events`/`yt_watch_progress`. The controller's `yt_sync` keeps approved channels' uploads current.

### 8. The block page

Two different pages, depending on which tier blocked:

1. **Squid denial (bump domain, or a splice domain in `redirect` mode).** `authz_helper.decide()` answers `ERR`; the `deny_info https://<optigate hostname>/blocked authz_refused` line sends the browser to the block page on the kids' origin, port 443 (`kids-tls`); the admin port is not involved and the device already trusts the CA. Without `DASHBOARD_URL`, Squid shows its own error page.
2. `dashboard.py` `blocked()` looks for the newest denied `access_log` row with a `user_id` from the same source IP in the last 30 s (`BLOCKED_REQUEST_LOOKBACK_SECONDS`), or an older one at the same host that can be asked for ([routes](../dashboard/routes.md#public-routes)), and offers "Request approval"; `request_approval()` only sets `approval_requested_at` on that row.
3. **DNS-tier denial.** The DNS App answered with the box's IP, so the browser connects to the box on port 80, where `dashboard/block_page_server.py` serves a minimal page and logs `dns_tier_denied`; a host of `optigate.home` instead gets the device self-check page. Bump devices reach it too because of the self-IP exception in `baselineRules()`.
4. HTTPS to a DNS-denied name has its handshake refused on port 443 (`kids-tls` answers OptiGate's own name only) and simply fails: OptiGate cannot present a certificate a non-bump device trusts. Those denials still reach Activity through the DNS App's events (`dns_report_sync.py`).
5. A `splice` denial in the default `terminate` mode shows no page at all; the connection is torn down without decryption.

## Tech stack

| Layer | Technology | Version (where it is set) |
|---|---|---|
| Host | Linux with Docker Engine and the compose plugin (host networking; not Docker Desktop) | — |
| Debian base | `debian:bookworm-slim`, pinned by index digest | proxy, sni-router, dashboard-tls, Go runtime stages |
| Python images | `python:3.12-slim`, pinned by index digest; pip packages by version and SHA-256 | `dashboard/Dockerfile`, `controller/Dockerfile` |
| Proxy Python | Debian bookworm system `python3`, stdlib plus Debian's `python3-cryptography` (stored secrets) | `proxy/Dockerfile` |
| Squid | Debian `squid-openssl` (5.7, per the comments in `proxy/squid.conf.template`) | unpinned apt package |
| HAProxy | Debian bookworm `haproxy` (2.6 series) | unpinned apt package, `sni-router/Dockerfile`, `dashboard-tls/Dockerfile` |
| Dashboard Python deps | Flask 3.1.3, waitress 3.0.2, tzdata 2026.6, cryptography 51.0.1, http-ece 1.2.1, py-vapid 1.9.6, segno 1.6.6, and their dependencies, each pinned by hash | `dashboard/requirements.txt` |
| Controller Python deps | pyroute2 0.9.7, tzdata 2026.6, cryptography 51.0.1, and their dependencies, each pinned by hash | `controller/requirements.txt` |
| Database | SQLite (Python `sqlite3`; Go `modernc.org/sqlite` v1.57.0, pure Go) | stdlib; `phase3/gocommon/go.mod` |
| Go | 1.25 (`go 1.25.0`; `golang:1.25-bookworm` build image; `CGO_ENABLED=0`) | `phase3/*/go.mod`, `phase3/*/Dockerfile` |
| Go libraries | `sigs.k8s.io/knftables` v0.0.22 (drives the `nft` CLI), `github.com/florianl/go-nfqueue/v2` v2.1.0, `github.com/coreos/go-systemd/v22` v22.7.0, `github.com/mdlayher/arp`, `github.com/mdlayher/packet` v1.1.2, `wgctrl` (tunnel-manager) | `go.mod` files |
| Node toolchain | Node 24 (`.nvmrc`; `node:24-bookworm-slim` pinned by digest in the build stage), Yarn 4.18.0 via Corepack | `spa/package.json`, `dashboard/Dockerfile` |
| SPA framework | React ^19.3.0, TypeScript ~6.0.0, Vite ^8.3.0 | `spa/package.json` |
| SPA libraries | MUI ^9.4.0 (+ `@mui/x-charts` ^9.14.0, Emotion), TanStack Query ^5.103.2, TanStack Virtual ^3.14.13, React Router ^8.4.0, zustand ^5.0.15, axios ^1.20.0, i18next ^26.4.2 / react-i18next ^17.0.15, react-hook-form ^7.88.0, luxon ^3.7.2, Font Awesome 7 | `spa/package.json` |
| Tests | pytest ≥8.0, pytest-xdist, PyYAML, cryptography, segno; Vitest ^5.0.1, Testing Library, MSW 2; Playwright ^1.63.0 with axe-core; `go test` | `requirements-dev.txt`, `spa/package.json` |
| CI | GitHub Actions, every action pinned to a commit SHA | `.github/workflows/tests.yml` |

## Where each scope is documented

| Doc | Covers |
|---|---|
| [project.md](../project.md) | hub and reading order |
| [architecture/design-decisions.md](design-decisions.md) | every non-obvious decision and trap, with why and the guarding test |
| [backend/overview.md](../backend/overview.md) | the Python policy engine: runtime homes, flat-import model, conventions |
| [backend/common-library.md](../backend/common-library.md) | every `common/*.py` module |
| [backend/proxy-helpers.md](../backend/proxy-helpers.md) | Squid helper protocol and decision logic |
| [backend/controller.md](../backend/controller.md) | `controller/`: control loop, discovery, syncs, health |
| [backend/seed-data.md](../backend/seed-data.md) | `defaults/` and `common/data/` |
| [server/overview.md](../server/overview.md) | the host: services, ports, volumes, capabilities, host units |
| [server/deployment.md](../server/deployment.md) | `setup.sh`, every `.env` variable, compose operations, upgrades, backup/restore, image builds |
| [server/host-services.md](../server/host-services.md) | nic-tuning, conntrack-tuning, diagnostic-poller |
| [server/proxy.md](../server/proxy.md) | the Squid container and `squid.conf.template` |
| [server/sni-router.md](../server/sni-router.md) | the HAProxy SNI router |
| [server/dashboard-tls.md](../server/dashboard-tls.md) | the HAProxy TLS front for the dashboard |
| [server/interception.md](../server/interception.md) | `arp-worker` and `nftables-manager` |
| [server/g1-runbook.md](../server/g1-runbook.md) | enabling interception on a real LAN |
| [dashboard/overview.md](../dashboard/overview.md) | the Flask app: processes, request lifecycle, auth, the two admin UIs |
| [dashboard/routes.md](../dashboard/routes.md) | every URL outside the API: public routes, old classic-address redirects, the SPA host, Kids and Watch |
| [dashboard/side-services.md](../dashboard/side-services.md) | block page, captive portal, TLS issuance, background threads |
| [dashboard/api.md](../dashboard/api.md) | the JSON API at `/api/v1` |
| [dashboard/services.md](../dashboard/services.md) | the `dashboard/services/` layer |
| [dashboard/watch-backend.md](../dashboard/watch-backend.md) | `/watch` and `/watch/api/v1` |
| [frontend/overview.md](../frontend/overview.md) | the SPA: toolchain, structure, routing, data, state, i18n |
| [frontend/pages.md](../frontend/pages.md) | every admin page |
| [frontend/components.md](../frontend/components.md) | shared components, hooks, stores |
| [frontend/watch-app.md](../frontend/watch-app.md) | the kid-facing Watch app |
| [features/youtube.md](../features/youtube.md) | YouTube integration end to end |
| [features/youtube-api-key.md](../features/youtube-api-key.md) | getting and saving a YouTube Data API key |
| [features/crunchyroll.md](../features/crunchyroll.md) | Crunchyroll show filtering end to end |
| [features/dns-filtering.md](../features/dns-filtering.md) | categories, schedules, SafeSearch, pause, allowlists, overrides |
| [features/devices-and-identity.md](../features/devices-and-identity.md) | people, devices, groups, bindings, enrollment, policy classes |
| [database/schema.md](../database/schema.md) | every table, column, setting key, enum; the `access_log` reason table |
| [security/overview.md](../security/overview.md) | threat model, auth, CSRF/CSP, CA trust, secrets, privileges |
| [testing/overview.md](../testing/overview.md) | test layers, commands, CI, fixtures, conventions |

## Gotchas

The complete catalogue is [design-decisions.md](design-decisions.md); these are the architecture-level ones.

- **Without the `interception` profile nothing pulls LAN traffic into the box.** The six default services then see no household traffic (Technitium listens on 5356, not 53, and Squid and sni-router only receive redirected connections), and every controller-driven sync (the DNS policy, sni-router lists, YouTube catalogue) stops. Enabling it is a deliberate human step with no defaults for `ARP_WORKER_IFACE`/`GATEWAY_IP`/`GATEWAY_MAC`; follow the [G1 runbook](../server/g1-runbook.md).
- **`common/*.py` is flat-copied into the `proxy`, `dashboard` and `controller` images.** A change there needs every one of those images rebuilt, and `docker compose up -d --build dashboard` also recreates `proxy` (its `depends_on`, and the image content changed). Imports are bare (`import db`), never `from common import db`.
- **Host networking everywhere means bind addresses are the exposure control.** `DASHBOARD_BIND` and `HAPROXY_STATS_BIND` default to `127.0.0.1`, and Technitium's API is loopback-only; `DNS_PORT` must equal nftables-manager's `-dns-redirect-port` (compose passes the same variable to both).
- **Two tiers must agree on "authorized".** `common/matching.py` `device_domain_reason()` is the single check used by both Squid helpers and `dns_rules.py`; never reimplement it in one tier (`tests/test_controller_dns_rule_sources.py::test_a_bump_device_is_allowed_a_bump_domain_once_assigned`).
- **The interception layer fails open, the policy layer fails closed.** A dead controller lets the arp-worker lease expire into repair-only mode and restore real ARP; nftables-manager deletes its table on shutdown. The Health page marks a subsystem stale when it stops reporting (30 s; 90 s for sni-router), because a crashed process cannot report its own failure (`tests/test_api_health.py::test_a_stale_report_is_flagged_and_counts_as_down`).
