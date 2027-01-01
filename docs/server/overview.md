# Server overview

The Linux host that runs OptiGate: the eleven Docker Compose services (and tunnel-manager, in its own file), the ports they bind, the volumes they share, the privileges each gets, the systemd units installed next to them, and the order everything starts in. Read this before touching `docker-compose.yml`, any `Dockerfile`, or anything `setup.sh` installs on the host.

**Source:** `docker-compose.yml`, `proxy/Dockerfile`, `sni-router/Dockerfile`, `technitium/Dockerfile`, `technitium/entrypoint.sh`, `technitium/builder/`, `dashboard/Dockerfile`, `dashboard-tls/Dockerfile`, `controller/Dockerfile`, `phase3/arp-worker/Dockerfile`, `phase3/nftables-manager/Dockerfile`, `.dockerignore`, `setup.sh`, `nic-tuning/`, `conntrack-tuning/`, `diagnostic-poller/`
**Related:** [Deployment](deployment.md) · [Host services](host-services.md) · [Interception daemons](interception.md) · [Architecture overview](../architecture/overview.md) · [Security overview](../security/overview.md) · [Design decisions](../architecture/design-decisions.md)

## At a glance

- One Linux box running Docker Engine with the `docker compose` plugin. Every service but `technitium-builder` (the project's bridge network) and `safety-worker` (`network_mode: none`) uses `network_mode: host`, so there are no `ports:` mappings: each service's own config decides its listen address.
- Eleven services in `docker-compose.yml`. Six start by default (`proxy`, `sni-router`, `technitium`, `dashboard`, `dashboard-tls`, `kids-tls`); `safety-worker` is optional, behind the `safety` profile (`SAFETY_CHECKER` in `.env`); four sit behind the `interception` profile (`arp-worker`, `nftables-manager`, `controller`, `technitium-builder`) and start only on `docker compose --profile interception up -d`.
- One SQLite database, `/config/optigate.db` (WAL mode), on the `optigate_config` volume. `proxy`, `dashboard`, `controller`, `nftables-manager` and `tunnel-manager` all open it directly and coordinate through it; the only other channels are files on shared volumes, two Unix sockets (`arp-worker`'s IPC socket, HAProxy's admin socket) and Technitium's HTTP API on loopback.
- The SSL-Bump CA pair lives in `/config/ssl_cert/` (`ca_cert.pem`, `ca_key.pem`). Only `proxy` and `dashboard` mount that volume among the default services; `sni-router` and `dashboard-tls` never see it.
- Fourteen named volumes (a fifteenth, `optigate_tunnel`, with tunnel-manager) plus four host bind mounts, all in the dashboard (`/var/lib/optigate/diagnostics` → `/diagnostics:ro`, `/var/log/optigate` → `/diagnostics-log:ro`, `/var/lib/optigate/upgrade` → `/upgrade:ro`, `/var/lib/optigate/upgrade-request` → `/upgrade-request`, the only one it can write). The split between volumes is a security boundary, not tidiness.
- LAN-facing ports: TCP 80, 3129, 3130, 3131 and Technitium's DNS port (`DNS_PORT`, default 5356, TCP and UDP), where every intercepted device's DNS goes, plus 8787 when `DASHBOARD_BIND` is not loopback. Everything else binds `127.0.0.1` by default.
- Four host systemd units (`optigate-nic-tuning`, `optigate-diagnostic-poller`, `optigate-path-probe`, `optigate-ipv6-watch`), one sysusers file, one modules-load file and two sysctl drop-ins. `setup.sh` installs all of them when run as root on Linux.
- Every service is `restart: unless-stopped`; only `technitium` has a Compose `healthcheck:` (the OptiGate plugin's probe). Liveness and function are reported on the dashboard's Health page instead.
- Starting the `interception` profile is the decision to intercept the LAN. Nothing starts it automatically, and `arp-worker`/`controller` refuse to start without `ARP_WORKER_IFACE`, `GATEWAY_IP` and `GATEWAY_MAC`.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add or change a Compose environment variable | `docker-compose.yml` (`environment:` or `command:`) | `.env.example` (`tests/test_setup_script.py::test_every_compose_variable_is_documented_in_env_example`); `setup.sh`'s `.env` heredoc if it has no default (`::test_every_variable_without_a_default_is_written_by_setup`); [deployment.md](deployment.md) variable table |
| Change a port devices are redirected to | `phase3/nftables-manager/internal/nft/knftables_adapter.go` (`redirect to :N` rules) and the receiving service | `setup.sh` `lan_ports()` (`tests/test_setup_script.py::test_firewall_ports_cover_every_port_devices_are_sent_to`); the port map below; [interception.md](interception.md) |
| Change the DNS port | `DNS_PORT` in `.env` (feeds `technitium`, `controller`, `nftables-manager` and `dashboard`) | Before Technitium's first start; afterwards see [technitium.md](technitium.md#gotchas) |
| Give a container a capability or mount | `docker-compose.yml` `cap_add` / `volumes` with a comment saying why | [Security overview](../security/overview.md); the services and volumes tables below; check internal #82/#92 isolation |
| Add a service | `docker-compose.yml`, a new `Dockerfile` | `.dockerignore` if it uses the repo-root context; this doc; [deployment.md](deployment.md); `setup.sh` verification already covers it via `docker compose config --services` |
| Change what an image contains | the service's `Dockerfile` | [deployment.md](deployment.md#image-builds); for `dashboard/Dockerfile`, `tests/test_dashboard_dockerfile.py` |
| Add a host unit or host script | `nic-tuning/` or `diagnostic-poller/`, plus `install` lines in `setup.sh` | `tests/test_setup_script.py::test_every_systemd_unit_and_sysusers_file_is_installed` and `::test_every_script_a_unit_runs_is_installed_where_the_unit_looks`; [host-services.md](host-services.md) |
| Add a kernel sysctl the box depends on | a `conntrack-tuning/*.conf` file (installed by glob) or `nic-tuning/optigate-nic-tuning.sh` | `TUNING_SYSCTLS` in `diagnostic-poller/optigate-diagnostic-poller.sh` (`tests/test_host_tuning_status.py::test_the_poller_expects_what_the_boot_configuration_sets`) |
| Change start order | `depends_on` in `docker-compose.yml`, or a wait loop in the service's entrypoint | the startup section below |
| Expose the dashboard on the LAN | `DASHBOARD_BIND` in `.env` (read by `dashboard-tls`) | nothing else; `setup.sh` adds 8787 to its firewall advice automatically |

## The host model

OptiGate is a single appliance box. All services but `technitium-builder` share the host's network namespace, which makes the deployment Linux-only: Docker Desktop on macOS or Windows does not implement `network_mode: host` the same way. The default services still start there for trying the dashboard out, but interception cannot work and Squid sees an internal address for every client.

| Service | Why it needs the host network namespace |
|---|---|
| `proxy` | Squid recovers each intercepted connection's real destination with `SO_ORIGINAL_DST`, which only works in the same namespace as the nftables redirect that fired. In a bridge network Squid saw its own container address instead. |
| `sni-router` | Must receive the redirected port 3130 and share Squid's namespace for its own `nft` redirect and reply route to `127.0.0.1:3140`. |
| `technitium` | The DNS redirect fires in the host namespace, and the DNS policy is keyed on devices' real LAN addresses. Its API binds the host's `127.0.0.1`, which only host-networked OptiGate services reach. |
| `technitium-builder` | Not host-networked: it needs only outbound HTTPS (GitHub, download.technitium.com, NuGet), and the bridge keeps it away from every loopback-only API on the box. |
| `dashboard` | Must reach Technitium's API on `127.0.0.1:${TECHNITIUM_API_PORT}`, which a loopback bind only accepts from the same namespace. |
| `dashboard-tls` | Its `DASHBOARD_BIND` listen address is what gates LAN exposure; it reaches the app on `127.0.0.1:8788`. |
| `arp-worker` | Sends and receives real ARP on the LAN interface (`ARP_WORKER_IFACE`). |
| `nftables-manager` | Manages the host's own `inet optigate` nftables table. |
| `controller` | Calls Technitium's loopback API and reads the host's neighbour table (`ip neigh`, rtnetlink). |

Consequences: a port another program on the box already holds stops the OptiGate service that wants it; the host firewall, not Docker, decides who reaches each port; and Squid's `LOCAL_NETWORK` check sees real client addresses.

## Services

All of them use `restart: unless-stopped`; only `technitium` defines a `healthcheck:` (`dig` of the plugin's probe name, `optigate-probe.home.arpa` TXT, on loopback every 30 s; healthy only with a loaded policy). `proxy` additionally sets `ulimits: nofile` to 16384 (soft and hard), because Squid auto-sizes its descriptor table from that limit and Docker's default of 1024 ran out under concurrent bumped streams.

### Build and lifecycle

| Service | Container | Build context → Dockerfile | Profile | `depends_on` | Runs |
|---|---|---|---|---|---|
| `proxy` | `optigate-proxy` | `.` → `proxy/Dockerfile` | default | none | `proxy/entrypoint.sh`, then `squid -N` |
| `sni-router` | `optigate-sni-router` | `.` → `sni-router/Dockerfile` | default | `proxy` | `sni-router/entrypoint.sh`, then HAProxy |
| `technitium` | `optigate-technitium` | `.` → `technitium/Dockerfile` | default | none | `technitium/entrypoint.sh` (API token, first-start setup), then `dotnet DnsServerApp.dll /etc/dns --stop-if-bind-fails` |
| `dashboard` | `optigate-dashboard` | `.` → `dashboard/Dockerfile` | default | `proxy` | `python3 dashboard.py` (waitress) |
| `dashboard-tls` | `optigate-dashboard-tls` | `.` → `dashboard-tls/Dockerfile` | default | `dashboard` | `dashboard-tls/entrypoint.sh`, then `haproxy -W` |
| `kids-tls` | `optigate-kids-tls` | `.` → `dashboard-tls/Dockerfile` (the same image) | default | `dashboard` | `dashboard-tls/entrypoint.sh`, then `haproxy-lowport -W -f kids.cfg` |
| `arp-worker` | `optigate-arp-worker` | `phase3/arp-worker` → its `Dockerfile` | `interception` | none | `pp-arp-worker -iface=${ARP_WORKER_IFACE} -socket=/run/optigate/arp-worker.sock -controller-uid=${CONTROLLER_UID:-0}` |
| `nftables-manager` | `optigate-nftables-manager` | `phase3/nftables-manager` → its `Dockerfile` | `interception` | none | `pp-nftables-manager -db-path=/config/optigate.db -poll-interval -gateway-ip -dns-redirect-port -dashboard-url` |
| `controller` | `optigate-controller` | `.` → `controller/Dockerfile` | `interception` | `proxy`, `arp-worker`, `sni-router` | `python3 main.py --socket --db-path --gateway-ip --gateway-mac --lan-iface --full-duplex --dashboard-url --dns-dir --technitium-url --dns-port --technitium-versions-dir` |
| `technitium-builder` | `optigate-technitium-builder` | `.` → `technitium/builder/Dockerfile` | interception | none | `technitium/builder/build-loop.sh`: creates its directories as root, then runs as uid 1000 and polls for the controller's build requests every 5 s |

The two Go services build from their own module directories, so the repo-root `.dockerignore` does not apply to them. Image contents and base images: [deployment.md](deployment.md#image-builds).

### Runtime privileges, mounts and listeners

| Service | Runs as | Privileges | Volumes and mounts | Listens on |
|---|---|---|---|---|
| `proxy` | entrypoint as root; Squid and its helpers drop to `proxy` (uid 13) | `cap_add: NET_ADMIN`; file capability `cap_net_admin=+ep` on `/usr/sbin/squid` (survives Squid's `setuid()`) | `optigate_config:/config`, `optigate_secrets:/secrets` | `127.0.0.1:3128`, `*:3129`, `127.0.0.1:3140` |
| `sni-router` | root (HAProxy has no `user` directive) | `cap_add: NET_ADMIN` (for `usesrc clientip` source spoofing) | `optigate_sni_router:/config/sni_router`, `optigate_sni_router_run:/run/sni-router` | `*:3130`, `${HAPROXY_STATS_BIND}:8404`; admin socket `/run/sni-router/haproxy-admin.sock` |
| `technitium` | root | `cap_drop: ALL`; `cap_add: CHOWN, DAC_OVERRIDE, FOWNER, NET_BIND_SERVICE`; `no-new-privileges` | `optigate_technitium:/etc/dns`, `optigate_dns:/config/dns`, `optigate_technitium_auth:/auth`, `optigate_technitium_versions:/opt/technitium/versions` | `*:${DNS_PORT}` and `127.0.0.153:53` TCP and UDP, `127.0.0.1:${TECHNITIUM_API_PORT}` |
| `dashboard` | `proxy` (uid 13) | `cap_add: NET_BIND_SERVICE`; file capability `cap_net_bind_service=+ep` on the `python3` binary; `mem_limit: 2g` with no swap | `optigate_config:/config`, `optigate_sni_router:/config/sni_router`, `optigate_dns:/config/dns` (read-write), `optigate_technitium_auth:/auth:ro`, `optigate_dashboard_tls:/tls`, `optigate_secrets:/secrets`, `optigate_models:/models:ro`, `optigate_safety_media:/safety-media`, `optigate_safety_keys:/safety-keys`, `optigate_safety_jobs:/safety-jobs`, `/var/lib/optigate/diagnostics:/diagnostics:ro`, `/var/log/optigate:/diagnostics-log:ro`, `/var/lib/optigate/upgrade:/upgrade:ro`, `/var/lib/optigate/upgrade-request:/upgrade-request` | `127.0.0.1:8788`; `*:80` when `DASHBOARD_URL` is set; `*:3131` unless `CAPTIVE_PORTAL_DISABLED` is set |
| `dashboard-tls` | `proxy` (uid 13) | `cap_drop: ALL`; `no-new-privileges`; `read_only: true` root filesystem; `tmpfs: /tmp` | `optigate_dashboard_tls:/tls:ro` | `${DASHBOARD_BIND}:8787` |
| `kids-tls` | `proxy` (uid 13) | `cap_drop: ALL` + `cap_add: NET_BIND_SERVICE` (no `no-new-privileges`: the file capability on `haproxy-lowport` needs it off); `read_only: true` root filesystem; `tmpfs: /tmp` | `optigate_dashboard_tls:/tls:ro` | `0.0.0.0:443` |
| `safety-worker` | `proxy` (uid 13) | `cap_drop: ALL`; `no-new-privileges`; `read_only: true` root filesystem; `tmpfs: /tmp` (16 MB); `network_mode: none`; cores 2 and 3, `cpus: 2`, `mem_limit: 8g` with no swap; no core dumps | `optigate_safety_media:/safety-media:ro`, `optigate_models:/models:ro`, `optigate_safety_jobs:/safety-jobs` | none (the judge listens on the container's own loopback) |
| `arp-worker` | root | `cap_add: NET_RAW` (Docker default set otherwise) | `optigate_run:/run/optigate` | no TCP/UDP port; raw ARP on `ARP_WORKER_IFACE`; Unix socket `/run/optigate/arp-worker.sock` |
| `nftables-manager` | root | `cap_add: NET_ADMIN` (Docker default set otherwise) | `optigate_config:/config` | none |
| `controller` | root (uid 0 is what `arp-worker`'s peer check expects) | `cap_drop: ALL`; `cap_add: CHOWN` (new WAL files go to uid 13), `DAC_OVERRIDE` (to write uid-13-owned files); `no-new-privileges` | `optigate_config:/config`, `optigate_sni_router:/config/sni_router`, `optigate_run:/run/optigate`, `optigate_sni_router_run:/run/sni-router`, `optigate_secrets:/secrets`, `optigate_technitium_auth:/auth:ro`, `optigate_dns:/config/dns`, `optigate_technitium_versions:/opt/technitium/versions` | none |
| `technitium-builder` | root, then uid 1000 (`setpriv`, no capabilities left) | `cap_drop: ALL`; `cap_add: CHOWN, SETGID, SETUID`; `no-new-privileges`; `mem_limit: 2g`, `cpus: 1.0` | `optigate_technitium_versions:/opt/technitium/versions` | none |
| `tunnel-manager` (`away` profile, `phase3/tunnel-manager/compose.yml`) | root | `cap_add: NET_ADMIN` (Docker default set otherwise) | `optigate_config:/config`, `optigate_tunnel:/tunnel:ro` | UDP `TUNNEL_PORT` (51820) on its tunnel interface |

The away compose file also gives `controller` `optigate_tunnel:/tunnel`, where it writes the key file.

Container internals: [proxy.md](proxy.md), [sni-router.md](sni-router.md), [technitium.md](technitium.md), [dashboard-tls.md](dashboard-tls.md), [interception.md](interception.md), [tunnel-manager.md](tunnel-manager.md), [controller](../backend/controller.md), [dashboard side services](../dashboard/side-services.md).

## Host port map

Every socket below is bound directly on the host. `*` means all IPv4 addresses.

| Port | Proto | Bound by | Address | Present when | Purpose |
|---|---|---|---|---|---|
| 80 | TCP | `dashboard` (`block_page_server.py`) | `0.0.0.0` | `DASHBOARD_URL` is set | Block page for DNS-blocked sites and the troubleshooting hostname |
| 3128 | TCP | `proxy` (Squid) | `127.0.0.1` | always | Non-intercept `http_port` Squid needs to build internal URLs; carries no traffic |
| 53 | TCP, UDP | `technitium` | `127.0.0.153` | always | The box's own resolver, for Squid and `common/destination_check.py` while Technitium answers the devices; answers without filtering |
| 443 | TCP | `kids-tls` | `0.0.0.0` | always | `https://optigate.home`: the landing page and the kids' paths of the dashboard app; any other name is refused in the handshake |
| 3129 | TCP | `proxy` (Squid) | `*` | always | Intercepted plain HTTP of bump devices |
| 3130 | TCP | `sni-router` (HAProxy, `transparent`) | `*` | always | Intercepted HTTPS of bump devices; peeks SNI, relays bump/splice domains to 3140 |
| 3131 | TCP | `dashboard` (`captive_portal_server.py`) | `0.0.0.0` | unless `CAPTIVE_PORTAL_DISABLED` | Captive portal for devices not yet signed in |
| 3140 | TCP | `proxy` (Squid) | `127.0.0.1` | always | Intercept SSL-Bump port, reached only through `sni-router` |
| 5356 (`DNS_PORT`) | TCP, UDP | `technitium` | `*` | always | DNS for every intercepted device |
| 5380 (`TECHNITIUM_API_PORT`) | TCP | `technitium` | `127.0.0.1` | always | Technitium's web console and API; LAN packets to it are dropped by sni-router's `localnet_guard` |
| 8404 | TCP | `sni-router` | `HAPROXY_STATS_BIND` (default `127.0.0.1`) | always | HAProxy stats page at `/haproxy-stats` (its own password, new at every start) |
| 8787 | TCP | `dashboard-tls` | `DASHBOARD_BIND` (default `127.0.0.1`) | always | The dashboard over HTTPS; plain HTTP on the same port is redirected, except `/ca-cert` |
| 8788 | TCP | `dashboard` (waitress) | `127.0.0.1` | always | The Flask app behind `dashboard-tls` and `kids-tls` |
| 8789 | TCP | `dashboard` (`block_page_server.py`) | `127.0.0.1` | `DASHBOARD_URL` set | The landing page behind `kids-tls` |

`setup.sh`'s `lan_ports()` computes the set other LAN devices must reach (TCP 80, 3129, 3130, 3131, the DNS port, and 8787 unless `DASHBOARD_BIND` is loopback; UDP on the DNS port) and offers matching LAN-only firewall rules: [deployment.md](deployment.md#setupsh-step-by-step).

## Volumes and bind mounts

Compose prefixes named volumes with the project name, which defaults to the checkout directory's name in lower case: a checkout in `OptiGate/` gives `optigate_optigate_config` and so on (`docker volume ls`). `docker compose down` keeps them; `docker compose down -v` deletes them.

| Volume | Mounted by (path) | Holds | Why it is separate |
|---|---|---|---|
| `optigate_config` | `proxy`, `dashboard`, `nftables-manager`, `controller`, `tunnel-manager` (`/config`) | The database and the CA pair (table below) | The one shared datastore |
| `optigate_sni_router` | `sni-router`, `controller` (`/config/sni_router`) | `bump_splice_domains.lst`, `ech_placeholders.lst` (written by `controller/sni_router_sync.py`) | HAProxy parses untrusted ClientHellos as root and must not reach the CA key or the database. Persisted so a restart does not fail open before the first sync. |
| `optigate_sni_router_run` | `sni-router`, `controller` (`/run/sni-router`) | `haproxy-admin.sock` (mode 600, `level admin`) | Only the controller may drive HAProxy's runtime API |
| `optigate_run` | `arp-worker`, `controller` (`/run/optigate`) | `arp-worker.sock` | `arp-worker` trusts any uid-0 peer (`SO_PEERCRED`), so no other container may mount it |
| `optigate_dashboard_tls` | `dashboard` (`/tls`), `dashboard-tls` and `kids-tls` (`/tls:ro`) | `dashboard.pem`: the dashboard's HTTPS certificate and key, issued by `dashboard/dashboard_tls.py` | `dashboard-tls` must never mount `optigate_config`, where the CA key is |
| `optigate_secrets` | `proxy`, `dashboard`, `controller` (`/secrets`) | `stored-secrets.key`, the key to the secrets stored in the database ([stored-secrets.md](../security/stored-secrets.md)) | Kept off the database's volume, so a copy of the database alone exposes nothing |
| `optigate_technitium` | `technitium` (`/etc/dns`) | Technitium's `dns.config`, `webservice.config`, `auth.config`, statistics, `cache.bin`, apps; OptiGate's `.optigate-bootstrapped` marker and `optigate-admin-password` | Technitium's own state |
| `optigate_dns` | `technitium` (`/config/dns`), `controller` (`/config/dns`, writes `policy.json`), `dashboard` (`/config/dns`, reads and deletes `events/` and `counts/`) | OptiGate's DNS policy files (`common/dns_layout.py`): `sets/`, `events/`, `counts/` | Technitium parses LAN DNS as root and must not reach the database or the CA key |
| `optigate_technitium_versions` | `technitium`, `technitium-builder`, `controller` (`/opt/technitium/versions`) | Technitium releases built on the box, their sealed copies, the switch requests and state, `/etc/dns` tars ([technitium.md](technitium.md#technitium-versions)) | the builder runs third-party code unprivileged; only sealed, root-owned copies run |
| `optigate_technitium_auth` | `technitium` (`/auth`), `controller` and `dashboard` (`/auth`, read-only) | `api-token`, the token OptiGate uses on Technitium's API, made by its entrypoint | The token is needed at every start, so it can't be blanked from `.env` like the first-run passwords; only Technitium, and later the controller and dashboard (read-only), mount it |
| `optigate_models` | `dashboard`, `safety-worker` (`/models:ro`); written only by `safety-models/install_box.py` | Safety scanning's model files, each named by its SHA-256 | Read-only for every service: only the install script on the host changes it |
| `optigate_safety_media` | `dashboard` (`/safety-media`), `safety-worker` (read-only) | The photos and videos safety scanning sent, sealed (`dashboard/services/safety_vault.py`) | Kept off the database's volume; useless without the keys |
| `optigate_safety_keys` | `dashboard` (`/safety-keys`) | Those files' wrapped keys | Apart from the files, and never mounted by the worker |
| `optigate_safety_jobs` | `dashboard`, `safety-worker` (`/safety-jobs`) | One transcript or judging job at a time | The worker's only way in or out: it has no network |
| `optigate_tunnel` | `controller` (`/tunnel`), `tunnel-manager` (`/tunnel:ro`); only with `phase3/tunnel-manager/compose.yml` | `box.key`, the box's tunnel key, while away from home is on ([tunnel-manager.md](tunnel-manager.md)) | tunnel-manager can't open stored secrets, and must not mount `optigate_secrets` |
| bind `/var/lib/optigate/diagnostics` | `dashboard` (`/diagnostics:ro`) | `heartbeat`, `tuning`, `device`, `ipv6` written by the host diagnostics units | The dashboard reads host health without host access of its own |
| bind `/var/log/optigate` | `dashboard` (`/diagnostics-log:ro`) | the diagnostic poller's log | Read only while live NIC monitoring is on |
| bind `/var/lib/optigate/upgrade` | `dashboard` (`/upgrade:ro`) | what the host's upgrade service installed and how the last upgrade went | The dashboard shows upgrades without host access of its own |
| bind `/var/lib/optigate/upgrade-request` | `dashboard` (`/upgrade-request`, read-write) | one request for the upgrade service | The only host folder a container can write; the service checks the release itself ([host-services.md](host-services.md#upgrade-service)) |

### What lives in `/config`

| Path | Written by | Read by | Notes |
|---|---|---|---|
| `optigate.db`, `optigate.db-wal`, `optigate.db-shm` | proxy helpers, `dashboard`, `controller`, `nftables-manager` (runtime and DNS-pinning rows) | all four | Created and migrated by `db.init_db()` at proxy, dashboard and controller start. Schema: [database/schema.md](../database/schema.md) |
| `ssl_cert/ca_cert.pem` | `proxy/entrypoint.sh` on first start if either file is missing; replaced by the dashboard (Settings regenerate/upload, backup restore) | Squid (`https_port ... cert=`), `dashboard` (`/ca-cert`, TLS issuance) | 2048-bit RSA, 10-year self-signed CA |
| `ssl_cert/ca_key.pem` | same as above | Squid, `dashboard` | Mode 0600, re-applied at every proxy start |
| `ssl_cert/ca_cert.<UTC stamp>.bak.pem`, `ssl_cert/ca_key.<UTC stamp>.bak.pem` | `services/settings_ca.py` `CaStore.replace()` | nobody | The previous pair, kept whenever the CA is replaced |
| `sni_router/` | Docker (an empty mount-point directory) | | Containers that also mount `optigate_sni_router` see that volume's files here; in the `optigate_config` volume itself it stays empty |

The database and its sidecars must stay writable by uid 13. SQLite removes `-wal`/`-shm` when the last connection closes, and whichever container opens the database next recreates them: the uid-13 openers own them outright, and the root ones (`controller`, `nftables-manager`) hold `CAP_CHOWN`, which SQLite uses to give new sidecars to the database's owner. `proxy/entrypoint.sh` also runs `chown -R proxy:proxy /config` on every start, which repairs a volume left wrong by an older build.

Not on any volume: Squid's certificate cache `/var/lib/squid/ssl_db` (rebuilt at every start), and every container's stdout log (`docker compose logs`). On the host itself the diagnostics units write `/var/log/optigate/` and `/var/lib/optigate/diagnostics/`: [host-services.md](host-services.md).

## Host state the containers create

Some containers change the host's network configuration, and that state is not part of any volume:

| Created by | What | Removed when |
|---|---|---|
| `tunnel-manager` (protection away from home, its own compose file) | Interface `optigate0`, nftables tables `ip optigate_tunnel` and `ip optigate_tunnel_guard`, one commented `DOCKER-USER` rule accepting conntrack mark 0x214 | Takes all of it down, interface first, while the feature is off and on SIGTERM ([tunnel-manager.md](tunnel-manager.md)) |
| `nftables-manager` | nftables table `inet optigate` (redirects, sets, containment), plus one commented rule in Docker's `ip filter` `DOCKER-USER` chain accepting connections with conntrack mark 0x1 | On SIGTERM it deletes its table and that one rule; after an unclean exit, `sudo nft delete table inet optigate` (the next start reconverges either way) |
| `sni-router` | nftables table `ip optigate_sni_relay` (relay DNAT and the `localnet_guard` chain), policy rule `fwmark 0xc15 lookup 3140` and route `local 0.0.0.0/0 dev lo table 3140`, re-asserted every 30 seconds | Not removed on exit (the entrypoint has no cleanup trap); recreated idempotently at each start |
| `arp-worker` | ARP entries in LAN devices and the router | Its own corrective restore: [interception.md](interception.md) |

## Users and file ownership

- uid 13 is Debian's `proxy` user. Squid's helpers, the dashboard and `dashboard-tls` all run as it, which is how the database, the CA key (mode 600) and `dashboard.pem` (mode 600) are shared without group tricks.
- `controller` runs as root with two capabilities: `DAC_OVERRIDE`, which is enough to write uid-13-owned files, and `CHOWN`, without which the WAL files it creates stay root-owned and lock uid 13 out of the database.
- On the host, the diagnostics units run as the system account `optigate-diag`; their output directories are mode 0755 and files 0644 so uid 13 inside the dashboard can read them through the read-only bind mount.

## Host-level units

| Unit or file | Installed to | What it does | Runs | As |
|---|---|---|---|---|
| `optigate-nic-tuning.service` + `optigate-nic-tuning.sh` | `/etc/systemd/system/`, `/usr/local/bin/` | Conntrack sysctls, CPU performance policy, backlog, `route_localnet`, RPS/RFS, interrupt coalescing, offloads off, EEE off | Oneshot at every boot, after `network-online.target` | root, bounded to `CAP_NET_ADMIN` |
| `optigate-diagnostic-poller.service` + `.sh` | same | Logs NIC/softnet/conntrack counter changes; writes `heartbeat`, `tuning`, `device` | Continuously (5 samples a second), `Restart=always` | `optigate-diag` + `CAP_NET_ADMIN` |
| `optigate-path-probe.service` + `.sh` | same | Logs the box's own gateway, internet and TCP reachability when it goes wrong | Continuously (2-second cycles), `Restart=always` | `optigate-diag` + `CAP_NET_RAW` |
| `optigate-ipv6-watch.service` + `.py` | same | Records IPv6 router advertisements on the LAN; writes `ipv6` | Continuously, `Restart=always` | `optigate-diag` + `CAP_NET_RAW` |
| `optigate-diag.conf` (from `optigate-diag.sysusers.conf`) | `/etc/sysusers.d/` | Declares the `optigate-diag` system account | `systemd-sysusers` at install and boot | |
| `optigate-nf_conntrack.conf` | `/etc/modules-load.d/` | Loads `nf_conntrack` before sysctls are applied | `systemd-modules-load` at boot | |
| `98-optigate-no-send-redirects.conf`, `99-optigate-conntrack.conf` | `/etc/sysctl.d/` | No ICMP redirects; liberal TCP window tracking; no conntrack checksum validation | `systemd-sysctl` at boot | |

All are installed by `setup.sh` when it runs as root on Linux; without root it prints the exact commands. Details, hardening and troubleshooting: [host-services.md](host-services.md).

## Startup order

```text
proxy ──┬──> sni-router ──────────────────┐
        └──> dashboard ──> dashboard-tls   │
arp-worker ────────────────────────────────┴──> controller   (interception profile;
nftables-manager   (interception profile, no dependencies)    also depends on proxy)
technitium-builder (interception profile, no dependencies)
technitium         (no dependencies, and nothing depends on it)
```

- `depends_on` uses the short form, so Compose only waits for each dependency's container to *start*, not to be ready. It orders `docker compose up`; after a host reboot the Docker daemon restarts containers by their restart policy alone.
- Readiness is handled inside the services: `dashboard-tls/entrypoint.sh` waits for `/tls/dashboard.pem`, which the dashboard issues at startup; `controller/main.py` waits up to 30 seconds for `arp-worker`'s socket (`readiness.wait_for_worker`) and otherwise relies on its restart policy.
- `proxy` goes first because its entrypoint fixes `/config` ownership, seeds and migrates the database, and generates the CA before the dashboard opens them, and because `sni-router` relays to Squid's `127.0.0.1:3140`.
- Host units are not ordered against `docker.service`. Until `optigate-nic-tuning` has set `route_localnet`, `sni-router`'s relay to Squid fails (it logs a warning at start, and `controller/sni_router_sync.py` raises an `sni_router_relay` event while the setting is 0). The tuning script sets it before waiting for the default route, so the window is short.

## The interception profile switch

| Command | Effect |
|---|---|
| `docker compose up -d` | The six default services. The dashboard, Squid, sni-router and Technitium run, but nothing redirects any device's traffic to them and LAN routing is untouched. |
| `docker compose --profile interception up -d` | All ten. `arp-worker` starts poisoning, `nftables-manager` installs redirects, `controller` drives both from the database. `technitium-builder` idles until the controller asks for a build. |
| `docker compose stop controller arp-worker nftables-manager` | Stops only the interception layer; the default services keep running. |
| System → Health → Turn off for a while (dashboard) | The same effect on traffic without stopping anything: the three services stand down until turned back on, or for 15 minutes or an hour. Asks for the admin password. |

- `arp-worker` exits with `-iface and -controller-uid are both required` and `controller` with `--db-path requires --gateway-ip and --gateway-mac` when the `.env` values are blank. `nftables-manager` has no such check and creates its baseline table regardless.
- Because of `restart: unless-stopped`, a running interception layer comes back by itself after a reboot, and one stopped with `docker compose stop` stays stopped. An off from the dashboard is a database setting, so it survives a reboot too (a timed one still ends on time).
- Before the first start on a real LAN, follow [g1-runbook.md](g1-runbook.md). What happens to traffic when each daemon stops: [interception.md](interception.md).

## Gotchas

- **Every service shares the host's ports, so anything else listening on 80, 443, 3128-3131, 3140, 5380, 8404, 8787, 8788 or the DNS port stops an OptiGate service.** There is no Docker port remapping to fall back on. This is why the DNS port isn't 5353: `avahi-daemon` holds it on many distributions. No test.
- **The volume split is a security boundary: never mount `optigate_config` into `sni-router` or `dashboard-tls`, or `optigate_run` into anything but `arp-worker` and `controller`.** Root HAProxy parses untrusted TLS and must not reach the CA key, the database or `arp-worker`'s socket, which trusts any uid-0 peer. Only the `dashboard-tls` side is tested: `tests/test_dashboard_tls_front.py::test_compose_keeps_the_ca_key_out_of_dashboard_tls`.
- **A port change devices depend on must move in three places at once.** The nftables redirect, the receiving service and `setup.sh`'s firewall list; `tests/test_setup_script.py::test_firewall_ports_cover_every_port_devices_are_sent_to` catches a firewall list that falls behind.
- **`depends_on` is not readiness and does not apply after a reboot.** Each service must tolerate its dependencies being slow or absent at start (wait loops, `busy_timeout=5000` on SQLite, restart policies). No test.
- **A started interception profile restarts itself after a reboot.** `unless-stopped` restores whatever was running; stop the three services explicitly to keep the LAN un-intercepted across a reboot. No test.
- **`docker compose ps` saying "running" proves nothing about function.** Only `technitium` has a Compose healthcheck, and it proves only that the OptiGate plugin has a policy loaded; use the dashboard's Health page and the Events page. No test.
- **Squid's file-descriptor ceiling comes from Compose's `ulimits`, not `squid.conf`.** Squid sizes itself from the container limit; adding `max_filedescriptors` to `proxy/squid.conf.template` would create a second number to drift. No test.
- **`/var/lib/optigate/diagnostics` exists even when the diagnostics units are not installed.** Docker creates the bind-mount source empty, and the Health page reads that as "not installed". `tests/test_diagnostic_poller.py::test_dashboard_reads_the_heartbeat_read_only`.
- **`sni-router`'s host routing state survives the container.** Its nftables table and policy rule stay after a stop; they are harmless without the relay but show up in `nft list ruleset` and `ip rule`. No test.
