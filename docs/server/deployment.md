# Deployment

How OptiGate gets onto a Linux box and stays healthy there: what `setup.sh` does, every `.env` variable, the Compose commands an operator uses, first login, the CA certificate, upgrades, backup and restore, and how each image is built. Read it before installing, upgrading, or changing `setup.sh`, `.env.example` or a `Dockerfile`.

**Source:** `setup.sh`, `.env.example`, `docker-compose.yml`, `proxy/Dockerfile`, `sni-router/Dockerfile`, `adguard/Dockerfile`, `dashboard/Dockerfile`, `dashboard-tls/Dockerfile`, `controller/Dockerfile`, `phase3/arp-worker/Dockerfile`, `phase3/nftables-manager/Dockerfile`, `.dockerignore`, `.gitattributes`, `common/backup.py`, `dashboard/services/settings.py` (`backup_zip`, `restore_backup`, `replace_ca_cert_pair`), `dashboard/dashboard.py` (`bootstrap_admin`, `ca_cert`, `download_backup`, `restore_backup`), `dashboard/webapi/settings.py`, `.github/workflows/tests.yml`
**Related:** [Server overview](overview.md) · [Host services](host-services.md) · [G1 runbook](g1-runbook.md) · [Security overview](../security/overview.md) · [Testing overview](../testing/overview.md) · [YouTube API key](../features/youtube-api-key.md)

## At a glance

- Supported target: a native Linux host with Docker Engine and the `docker compose` plugin. `./setup.sh` is the one-command install; `docker compose up -d --build` is the manual equivalent for the containers.
- `setup.sh` writes `.env` (mode 600, single-quoted values) only if it does not exist, installs the host units when run as root on Linux, starts the five default services, and then checks that they, the units and the dashboard actually came up. It never starts the interception layer.
- 19 variables can be set in `.env`; all have workable defaults except `ARP_WORKER_IFACE`, `GATEWAY_IP` and `GATEWAY_MAC`, which the interception profile needs. Many are read once, on first start, and afterwards live in the database.
- The dashboard is `https://<box>:8787/` (HTTPS via `dashboard-tls`, certificate signed by the OptiGate CA). By default it listens on `127.0.0.1` only; `DASHBOARD_BIND=0.0.0.0` exposes it to the LAN.
- The CA certificate for devices downloads from `http://<optigate hostname>/ca-cert` (port 80; also on ports 443 and 8787) as `optigate-ca.crt`.
- Backups are a zip from Settings: `config.json` (format version 8, no usable secrets) and, in a full backup, `secrets.enc` (the CA pair and credentials, encrypted with a passphrase). Restore is a full replace of configuration, never of history. In the new interface it first shows which integrations it will turn on or off and needs Agree.
- The dashboard image builds the SPA in a digest-pinned Node stage; only `spa/dist` reaches the Python runtime image, whose `/app` is a flat directory with an explicit COPY list.
- CI never builds an image. Docker, Squid and real-network behavior are verified by hand on a disposable VM.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add a setup question or `.env` key | `setup.sh` (prompt block and the `cat > .env << EOF` heredoc) | `.env.example`; `docker-compose.yml`; the variable table below; `tests/test_setup_script.py::test_every_variable_without_a_default_is_written_by_setup` and `::test_fresh_install_writes_every_setting_and_reports_its_checks` |
| Add a Compose variable | `docker-compose.yml` `${VAR:-default}` | `.env.example` (`tests/test_setup_script.py::test_every_compose_variable_is_documented_in_env_example`); the variable table below |
| Change the firewall advice | `setup.sh` `lan_ports()` and the UFW/firewalld block | `tests/test_setup_script.py::test_firewall_ports_cover_every_port_devices_are_sent_to`, `::test_firewall_ports_follow_env`, `::test_a_disabled_ufw_gets_no_rules` |
| Change setup's end-state checks | `setup.sh` (`containers_down()`, the unit loop, the `curl` check) | `tests/test_setup_script.py::test_a_container_that_is_not_running_fails_the_run` |
| Install a new host unit | `setup.sh` (`install` + `systemctl enable --now` lines in both the root branch and the printed fallback) | [host-services.md](host-services.md); `tests/test_setup_script.py::test_every_systemd_unit_and_sysusers_file_is_installed` |
| Add a top-level `dashboard/*.py` module | `dashboard/Dockerfile`'s `COPY dashboard/... /app/` line | `tests/test_dashboard_dockerfile.py::test_every_local_dashboard_module_that_is_imported_is_copied_into_the_image` |
| Bump the Node build image | `dashboard/Dockerfile` `FROM node:24-bookworm-slim@sha256:...` | `tests/test_dashboard_dockerfile.py::test_the_node_build_image_is_pinned_by_digest`; `spa/.nvmrc` if the major version changes |
| Change what a backup contains | `common/backup.py` (`SETTINGS_ALLOWLIST`, `EXCLUDED_SETTINGS`, table tuples, `EXCLUDED_TABLES`, `FORMAT_VERSION`) | `tests/test_backup.py`, `tests/test_backup_youtube.py`; the backup section below; [database/schema.md](../database/schema.md) |
| Change backup zip handling or restore notices | `dashboard/services/settings.py` `backup_zip()` / `restore_backup()` | `tests/test_api_settings.py`, `tests/test_api_auth.py::test_a_restore_that_changes_the_admin_login_ends_every_session`; server message codes need English text in `spa/src/i18n/locales/en/server.json` (`tests/test_i18n_server_codes.py`) |
| Keep something out of every image build | `.dockerignore` | `tests/test_dashboard_dockerfile.py::test_secrets_and_host_build_outputs_never_enter_the_build_context` |

## Prerequisites

- A Linux host on the LAN it will filter, reachable by the devices. Debian/Ubuntu package names are what `setup.sh` suggests; other distributions work with equivalent packages.
- Docker Engine with the `docker compose` plugin (`setup.sh` exits if either is missing).
- Host tools the host units use: `ethtool`, `conntrack`, `nft` (nftables), `tc` and `ip` (iproute2), `ping` (iputils-ping), `python3`, `systemd-sysusers` (systemd). `setup.sh` offers to install the missing ones with `apt-get` when it runs as root.
- Root (or `sudo`) for the host pieces. Without it `setup.sh` still builds and starts the containers and prints the commands to run later.
- For the interception layer: the LAN interface name and the router's IPv4 and MAC address. `setup.sh` detects all three.
- Network access during image builds to Docker Hub, `deb.debian.org` (HTTPS), PyPI, `proxy.golang.org` (Go modules), and for the dashboard image `registry.npmjs.org` and `repo.yarnpkg.com` (Corepack's Yarn).

## setup.sh, step by step

`setup.sh` changes into its own directory, runs with `set -euo pipefail`, and does the following in order.

1. **Prerequisites.** Exits 1 with an install link if `docker` is not on `PATH`, or if `docker compose version` fails.
2. **Detection** (used only as prompt defaults): this machine's address from `ip route get 1.1.1.1` (`src`), falling back to `ipconfig` under Git Bash, turned into a `/24` guess; the LAN interface (`detect_iface()`, the `dev` of that route); the router IP (`detect_gateway_ip()`, `ip route show default`); the router MAC (`detect_gateway_mac()`: one `ping`, then `ip neigh show`); the time zone (`detect_time_zone()`: `timedatectl`, then `/etc/timezone`, then the `/etc/localtime` link).
3. **`.env`.** If it exists, nothing in it is rewritten ("delete `.env` first to redo the questions"). Otherwise the prompts below run and `.env` is written in one heredoc inside `( umask 077 ... )`, every value single-quoted so Compose takes `$` and ` #` literally (internal #128). An answer containing a single quote (username, password, time zone or interface) aborts the run.
4. **Self-repair on every run**, never overwriting a set value: a present-but-blank `ADGUARD_PASSWORD` gets a random one (adding `ADGUARD_USERNAME='admin'` if that line is missing), unless `FIRST_RUN_PASSWORDS_REMOVED` says the first-run passwords were already removed (below); blank or missing `ARP_WORKER_IFACE`, `GATEWAY_IP`, `GATEWAY_MAC` and `HOUSEHOLD_TIME_ZONE` are filled from detection (`env_fill()`), with the IP and MAC validated (`valid_ipv4()`, `valid_mac()`). What it filled is printed. Then `chmod 600 .env`.
5. **Host pieces (Linux only).** See below.
6. **Build and start:** `docker compose up -d --build` (the five default services).
7. **Verify** the end state (internal #136), then print next steps. The exit status is 0 only when every check passed.

### Prompts on a first run

| Prompt | Default | `.env` key |
|---|---|---|
| LAN CIDR devices will connect from | the detected `/24`, else `192.168.1.0/24`; `none`, `NONE`, `off` or `disabled` writes an empty value | `LOCAL_NETWORK` |
| Household time zone, for schedules | the detected zone, else `UTC` | `HOUSEHOLD_TIME_ZONE` |
| Dashboard admin username | `admin` | `DASHBOARD_USER` |
| Dashboard admin password (input hidden) | blank: a random one (`random_secret 12`, `openssl rand -base64` or `/dev/urandom`) is generated and printed once | `DASHBOARD_PASSWORD` |
| Allow the dashboard from other devices on your LAN? `[y/N]` | No: `127.0.0.1`; yes: `0.0.0.0` | `DASHBOARD_BIND` |
| Show a friendly 'blocked' page for blocked sites? `[Y/n]` | Yes | (gates the next prompt) |
| This machine's LAN IP, for the block-page link | the detected address | `DASHBOARD_URL='http://<ip>:8787'`, blank if declined or no address |
| Allow the dashboard from other devices on your LAN after all? `[Y/n]` (asked only with a block page and a local-only dashboard, internal #129) | Yes: `0.0.0.0` | `DASHBOARD_BIND` |
| LAN network interface | detected | `ARP_WORKER_IFACE` |
| Your router's IP address | detected | `GATEWAY_IP` (blank if not IPv4) |
| Your router's MAC address | detected, re-detected if the router IP answer differed | `GATEWAY_MAC` (blank if not a MAC) |
| (not asked) | `admin` and a random 15-byte secret | `ADGUARD_USERNAME`, `ADGUARD_PASSWORD` |

The AdGuard password is generated before any container exists so every service reads the same value from `.env`; AdGuard's own fallback only prints a generated password to its container log, where the controller could never learn it.

### Host pieces (Linux only)

Each step needs root. Without root it prints the exact `sudo` commands instead and moves on; on a non-Linux host all of them are skipped with a message saying so.

| Step | What it does |
|---|---|
| Host tools | `missing_host_packages()` checks `HOST_TOOLS`; as root with `apt-get`, asks `Install them now with apt-get? [Y/n]` |
| NIC tuning | Installs `nic-tuning/optigate-nic-tuning.sh` to `/usr/local/bin/` and its unit to `/etc/systemd/system/`, `daemon-reload`, `enable --now` |
| Diagnostics | Installs `diagnostic-poller/optigate-diag.sysusers.conf` as `/etc/sysusers.d/optigate-diag.conf` and runs `systemd-sysusers` on it, then installs and enables `optigate-diagnostic-poller`, `optigate-path-probe` and `optigate-ipv6-watch` |
| Conntrack and redirects | Installs `conntrack-tuning/modules-load/optigate-nf_conntrack.conf` to `/etc/modules-load.d/`, runs `modprobe nf_conntrack`, then installs every `conntrack-tuning/*.conf` to `/etc/sysctl.d/` and applies it with `sysctl -p` |
| Firewall check | See below |

What each unit does: [host-services.md](host-services.md).

### Firewall check

`lan_ports()` lists what other LAN devices must reach: TCP `80,443,3129,3130,3131,<DNS port>` plus `8787` unless `DASHBOARD_BIND` is `127.*` or `localhost`, and UDP `<DNS port>` (`ADGUARD_DNS_PORT`, default 5354). Then:

- **UFW active** (as root: `ufw status`; without root: `ENABLED=yes` in `/etc/ufw/ufw.conf`, because Ubuntu runs the ufw service even when the firewall is disabled): prints `ufw allow from <CIDR> to any port <list> proto tcp comment 'OptiGate'` and the UDP equivalent for each CIDR in `LOCAL_NETWORK`. As root it asks `Add them now? [y/N]`; nothing is applied without a yes. With an empty `LOCAL_NETWORK` it suggests no rule.
- **firewalld running**: prints one `firewall-cmd --permanent --add-rich-rule=...` per port and CIDR, plus `--reload`. Changes nothing.
- **Neither**: says so.

### End-state checks

| Check | Pass condition |
|---|---|
| Containers | Every service from `docker compose config --services` is `running`, polled every 3 seconds up to `OG_SETUP_VERIFY_TIMEOUT` (120) seconds, then re-checked after `OG_SETUP_SETTLE_SECONDS` (5) so a crash loop is not counted as up |
| Host units | Each unit this run installed is `systemctl is-active` |
| Dashboard | `curl -sk https://<host>:8787/` answers 2xx, 3xx or 401 (the host is `127.0.0.1` unless `DASHBOARD_BIND` is a specific address); skipped when `curl` is missing |

Each check prints `ok` or `FAIL`; the final banner says how many failed. The next-steps text names the dashboard URL, the `/ca-cert` download, creating people and devices, and how to start and stop the interception layer, listing any of `ARP_WORKER_IFACE`, `GATEWAY_IP`, `GATEWAY_MAC` still blank.

**First-run passwords.** When every check passed and `.env` still holds `DASHBOARD_PASSWORD` or `ADGUARD_PASSWORD`, the script asks the dashboard container what it has stored, blanks each confirmed variable, adds `FIRST_RUN_PASSWORDS_REMOVED='yes'` and runs `docker compose up -d` again so the `dashboard` and `adguard` containers restart without the values in their environment (DNS pauses for a few seconds). A variable that is not confirmed yet is kept, with a line saying so. Details: [Stored secrets and first-run passwords](../security/stored-secrets.md).

Test hooks: `OG_SETUP_LIB=1` makes `source ./setup.sh` define the helpers and return before running anything; `OG_SETUP_VERIFY_TIMEOUT`, `OG_SETUP_SETTLE_SECONDS` and `OG_UFW_CONF` override the values above. `tests/test_setup_script.py` runs the whole script against fake `docker`, `ip`, `systemctl`, `ufw` and `curl` commands.

### What a fresh install ends up with

- `.env` with 12 keys: `LOCAL_NETWORK`, `HOUSEHOLD_TIME_ZONE`, `DASHBOARD_USER`, `DASHBOARD_PASSWORD`, `DASHBOARD_BIND`, `DASHBOARD_URL`, `ADGUARD_USERNAME`, `ADGUARD_PASSWORD`, `ARP_WORKER_IFACE`, `GATEWAY_IP`, `GATEWAY_MAC`, `FIRST_RUN_PASSWORDS_REMOVED`. The two passwords are blank again by the end of the run. Everything else uses the Compose default.
- On Linux as root: the four host units enabled and running, the `optigate-diag` account, `nf_conntrack` loaded at boot, both sysctl drop-ins applied; firewall rules only if accepted.
- Five running containers. On their first start: `proxy` seeds and migrates the database (`defaults/seed_defaults.py`, `db.init_db()`), generates the CA pair and Squid's certificate cache; `adguard` configures itself through its own install API (admin login from `.env`, DNS on `ADGUARD_DNS_PORT`, UI on `ADGUARD_WEB_BIND:3000`, the curated extra block lists unless skipped); `dashboard` seeds the admin login and its settings and issues the HTTPS certificate; the key file for stored secrets is created on the `optigate_secrets` volume; `dashboard-tls` starts serving 8787 once that certificate exists.
- No interception: nothing on the LAN is redirected until the profile is started.

## Environment variables

Compose reads `.env` from the checkout directory. Each value reaches only the services whose `environment:` or `command:` names it. "First start" means the value only seeds a database setting (`set_setting_if_absent`) or AdGuard's first-boot configuration; change it later in the dashboard, not in `.env`.

| Variable | Default | Needed | Consumed by | Read | Meaning |
|---|---|---|---|---|---|
| `LOCAL_NETWORK` | `192.168.1.0/24` | no | `proxy` (`entrypoint.sh`), `dashboard` (`bootstrap_admin()`) | first start: seeds setting `local_network` | The LAN CIDR(s), space-separated. A blank value does not disable it (see [Gotchas](#gotchas)) |
| `HOUSEHOLD_TIME_ZONE` | blank: Settings detects it from the browser | no | `dashboard` | first start: seeds `household_time_zone` | Default IANA zone for new schedules; each schedule keeps its own zone |
| `DASHBOARD_USER` | `admin` | no | `dashboard` | first start: seeds `admin_username` | Admin username |
| `DASHBOARD_PASSWORD` | blank: generated and printed to the dashboard log | no | `dashboard` | first start only: seeds `admin_password_hash` (PBKDF2) | Admin password. `setup.sh` blanks it again once the hash is stored (internal #176) |
| `DASHBOARD_BIND` | `127.0.0.1` | no | `dashboard-tls` (`haproxy.cfg` bind) | every start | Listen address of port 8787; `0.0.0.0` for LAN access |
| `DASHBOARD_URL` | blank | for the block page, the troubleshooting hostname and the interception self-address | `proxy` (whether the `deny_info` line is written; its address is the kids' origin, internal #209), `dashboard` (port-80 server, hostname rewrite, certificate names, report back-fill, Watch-page origins), `controller` (`--dashboard-url`), `nftables-manager` (`-dashboard-url`) | every start | The dashboard's LAN URL, for example `http://192.0.2.10:8787` |
| `ADGUARD_USERNAME` | `admin` | no | `adguard`, `dashboard` | first start: AdGuard's first boot; seeds `adguard_username` | AdGuard Home's admin account |
| `ADGUARD_PASSWORD` | blank (`setup.sh` writes a random one) | for interception | `adguard`, `dashboard` | first start only: AdGuard's first boot (blank: generated and printed to the AdGuard log); seeds `adguard_password` (stored encrypted) | After first boot the dashboard's setting is the source of truth; the controller reads it from the database and skips its AdGuard sync loops while it is blank. `setup.sh` blanks it again once both sides have it (internal #176) |
| `ADGUARD_WEB_BIND` | `127.0.0.1` | no | `adguard` | first boot only (written into `AdGuardHome.yaml`) | Listen address of AdGuard's own UI and API on port 3000 |
| `ADGUARD_URL` | `http://127.0.0.1:3000` | no | `dashboard` (seeds `adguard_url`), `controller` (`--adguard-url`, a fallback used only while the `adguard_url` setting is empty) | first start | Where OptiGate reaches AdGuard's control API; afterwards the Settings value wins for both services, and the controller reads it only when it starts (internal #87) |
| `HAPROXY_STATS_BIND` | `127.0.0.1` | no | `sni-router` | every start | Listen address of the HAProxy stats page on 8404 |
| `ADGUARD_SKIP_EXTRA_BLOCKLISTS` | blank | no | `adguard` | first boot only | `1` keeps only AdGuard's own default filter instead of adding the curated uBlockOrigin/uAssets lists |
| `ADGUARD_FILTERS_UPDATE_INTERVAL_HOURS` | `168` | no | `adguard` | first boot only | How often AdGuard refreshes its filter lists |
| `ADGUARD_DNS_PORT` | `5354` | no | `adguard` (first boot only), `proxy` (`common/destination_check.py`), `nftables-manager` (`-dns-redirect-port`) | mixed (see [Gotchas](#gotchas)) | AdGuard's DNS port and the DNS redirect target; not 5353, which `avahi-daemon` holds on many hosts |
| `ARP_WORKER_IFACE` | none | interception | `arp-worker` (`-iface`), `controller` (`--lan-iface`) | every start | The LAN interface, for example `enp1s0` |
| `GATEWAY_IP` | none | interception | `controller` (`--gateway-ip`), `nftables-manager` (`-gateway-ip`, keeps the router out of unseen-sender detection, internal #131) | every start | The router's IPv4 address |
| `GATEWAY_MAC` | none | interception | `controller` (`--gateway-mac`) | every start | The router's MAC address |
| `CONTROLLER_UID` | `0` | no | `arp-worker` (`-controller-uid`) | every start | The uid `arp-worker` accepts on its IPC socket (`SO_PEERCRED`); the controller runs as root |
| `NFTABLES_POLL_INTERVAL` | `5s` | no | `nftables-manager` (`-poll-interval`, a Go duration) | every start | How often the kernel sets are reconciled with the database |

### Set by Compose, not by `.env`

| Variable | Service | Value | Meaning |
|---|---|---|---|
| `DASHBOARD_HOST` | `dashboard` | `127.0.0.1` | Where waitress listens, behind `dashboard-tls` |
| `DASHBOARD_PORT` | `dashboard` | `8788` | Its port (the code's own default is 8787, for running outside Docker) |
| `OG_DB_PATH` | `dashboard` (and exported by `proxy/entrypoint.sh`) | `/config/optigate.db` | Read by `common/db.py` at import |
| `OG_CA_CERT_PATH` | `dashboard` | `/config/ssl_cert/ca_cert.pem` | The CA certificate the dashboard serves and signs with |

### Read by the code but not passed by Compose

Setting these in `.env` does nothing unless they are also added to the service's `environment:` block.

| Variable | Read by | Default | Effect |
|---|---|---|---|
| `CAPTIVE_PORTAL_DISABLED` | `dashboard/dashboard.py` `main()` | unset | Any value skips the captive portal on port 3131 |
| `CA_ORG`, `CA_COMMON_NAME` | `proxy/entrypoint.sh` | `OptiGate`, `OptiGate CA` | Subject of a newly generated CA (the Settings regenerate form has its own fields) |
| `OG_CA_KEY_PATH` | `dashboard/dashboard.py` | `ca_key.pem` next to `OG_CA_CERT_PATH` | The CA key path |
| `OG_SECRETS_KEY_PATH` | `common/stored_secrets.py` (proxy, dashboard, controller) | `/secrets/stored-secrets.key` | The key file that encrypts the secrets stored in the database |
| `OG_DASHBOARD_TLS_PATH` | `dashboard/dashboard_tls.py` | `/tls/dashboard.pem` | Where the HTTPS certificate is written |
| `OG_SPA_DIST` | `dashboard/spa_host.py` | `spa_dist` next to the module (`/app/spa_dist`) | Where the built SPA is served from |
| `OG_DIAGNOSTICS_DIR` | `dashboard/diagnostic_poller_status.py`, `host_tuning_status.py`, `device_performance.py`, `ipv6_watch.py` | `/diagnostics` | Where the host diagnostics files are read |

## Compose operations

Run these from the checkout directory, as the account that can read `.env`.

```bash
docker compose up -d --build                          # build and start the five default services
docker compose --profile interception up -d --build   # build and start all eight: the decision to intercept the LAN
docker compose ps                                     # container states
docker compose logs -f dashboard                      # follow one service (proxy, sni-router, adguard, controller, ...)
docker compose restart proxy                          # restart without re-reading .env or docker-compose.yml
docker compose up -d                                  # apply .env or docker-compose.yml edits (recreates changed containers)
docker compose up -d --build dashboard                # rebuild one service (and its dependency proxy, recreated if its image changed)
docker compose up -d --build --no-deps dashboard      # rebuild only that service
docker compose stop controller arp-worker nftables-manager   # stop the interception layer only
docker compose --profile interception down            # stop and remove all eight containers; volumes are kept
```

`docker compose down -v` also deletes every named volume: the database, the CA pair (every device would have to trust a new CA), AdGuard's configuration and the dashboard certificate. Take a backup first.

**Rebuilding the dashboard can restart Squid.** `dashboard` declares `depends_on: [proxy]`, and both images copy `common/*.py`, so after any `common/` change `docker compose up -d --build dashboard` also rebuilds and recreates `proxy`: a brief, live Squid restart nobody named. Warn whoever is using the network first, or use `--no-deps` and rebuild `proxy` deliberately later (until then Squid runs the old `common/` code).

## First login

- **URL:** `https://<box>:8787/` when `DASHBOARD_BIND=0.0.0.0`. With the default `127.0.0.1`, open `https://127.0.0.1:8787/` on the box itself or through an SSH tunnel:

  ```bash
  ssh -L 8787:127.0.0.1:8787 <user>@<box>      # then browse to https://127.0.0.1:8787/
  ```

  Plain `http://` on port 8787 redirects to `https://`. The browser warns about the certificate until the OptiGate CA is trusted (next section).
- **Where to go:** `/` opens the admin app at `/app/`, which asks for the sign-in on its own page (`/app/login`). Old bookmarks to classic pages (`/report`, `/users`, ...) still work: they redirect to the same page in the admin app. There is no browser sign-in prompt any more (the classic interface's Basic auth was removed in SPA step 20c, 2026-10-15).
- **Credentials:** the username in `DASHBOARD_USER` and the password you typed into `setup.sh` (or the one it generated and printed). `.env` no longer holds the password after setup. If `.env` had no password, the dashboard generated one on its first start:

  ```bash
  docker compose logs dashboard | grep -A3 "Generated an admin login"
  ```

  Only the first-ever start prints it. Change the login afterwards in Settings; `.env` is not read again.
- **Lost admin password:** delete the stored hash and restart; `bootstrap_admin()` then generates and prints a new one, or uses `DASHBOARD_PASSWORD` if you set it in `.env` first (blank it again afterwards).

  ```bash
  docker compose exec dashboard python3 -c "import db; c = db.get_conn(); c.execute(\"DELETE FROM settings WHERE key = 'admin_password_hash'\"); c.close()"
  docker compose restart dashboard
  docker compose logs --since 5m dashboard
  ```

- **Next:** create a person per household member (Users), add devices that need SSL-Bump and trust the CA on them, and for YouTube Curated add an API key ([youtube-api-key.md](../features/youtube-api-key.md)). People, devices and enrollment: [devices-and-identity.md](../features/devices-and-identity.md).

## Installing the CA certificate on devices

- **Who needs it:** every device with SSL-Bump enabled (bump-mode sites such as Crunchyroll show checks, YouTube Curated, any domain set to `bump`), plus any browser used for the dashboard if you want no warning. Devices that only get DNS filtering never need it, and are never asked to trust it.
- **Where:** `http://<optigate hostname>/ca-cert` or `http://<box>/ca-cert` on port 80 (internal #209), which needs nothing from the admin port; also `https://<optigate hostname>/ca-cert`, and `http://<box>:8787/ca-cert` where the admin port is open to the LAN (`dashboard-tls` deliberately does not redirect this one path). A new device can so fetch the CA before it trusts the certificate. The route is unauthenticated and downloads `optigate-ca.crt` (PEM). The same link is the "Download CA certificate" button on the Users page and on Settings → Security.
- **Reachability:** other devices can only fetch it when `DASHBOARD_BIND` is not loopback.
- **After the CA changes** (Settings regenerate or upload, or a restore that brings another CA): run `docker compose restart proxy` (Squid reads `cert=`/`key=` only at startup) and re-trust the new certificate on every device. The dashboard reissues its own HTTPS certificate from the new CA within about five minutes, and `dashboard-tls` reloads within a minute of the file changing.
- Apps that pin certificates fail to connect through SSL-Bump rather than being filtered.

## Upgrades

```bash
cd <checkout>
git pull
sudo ./setup.sh                                       # keeps .env; reinstalls host units and sysctls; rebuilds and starts the default services; verifies
docker compose --profile interception up -d --build   # only if the interception layer is in use
sudo systemctl restart optigate-nic-tuning optigate-diagnostic-poller optigate-path-probe optigate-ipv6-watch
```

- Without `setup.sh`, `docker compose up -d --build` does the container half; re-run the `install` lines for any changed file under `nic-tuning/`, `diagnostic-poller/` or `conntrack-tuning/` ([host-services.md](host-services.md#installation-and-updates)).
- `setup.sh` uses `systemctl enable --now`, which does not restart a unit that is already running, hence the explicit restart above.
- Database schema changes apply automatically when the new images start (`db.init_db()` runs in the proxy entrypoint, the dashboard and the controller). There is no downgrade path in the code: to roll back, return to the older code together with a whole-volume copy (or a dashboard backup) taken before the upgrade.
- **Rebuild `proxy`, `dashboard` and `controller` together.** They share the encrypted form of the AdGuard password and the YouTube key; an image from before internal #176 reads it as garbage. Before rolling back to such an image, run `docker compose exec dashboard python3 stored_secrets.py decrypt`. [Stored secrets and first-run passwords](../security/stored-secrets.md) has the upgrade steps.
- If `dashboard/requirements.txt`, `spa/package.json` or `spa/yarn.lock` changed, the dashboard build fetches packages again; otherwise the Docker layer cache makes rebuilds quick. Old build cache can be cleared with `docker builder prune` (cache only, never volumes).

## Backup and restore

### The dashboard backup

| | Classic interface | New admin app | API |
|---|---|---|---|
| Download | the old link (`GET /settings/backup/download`) redirects to the admin app | Settings → Backup (`/app/settings/backup`) | `POST /api/v1/settings/backup` |
| Restore | "Restore from a backup file" (`POST /settings/backup/restore`, fields `backup_file`, `backup_passphrase`) | same page | `POST /api/v1/settings/backup/restore/preview`, then `POST /api/v1/settings/backup/restore` (fields `backup_file`, `passphrase`, `preview_token`) |

Both interfaces call `services/settings.py` `backup_zip()` and `restore_backup()`; the API is described in [dashboard/api.md](../dashboard/api.md).

**Two kinds.** A **full backup** (`optigate-backup-<YYYYMMDDTHHMMSSZ>.zip`) asks for a passphrase of at least 12 characters and is what moving to new hardware needs. A **configuration-only backup** (`optigate-config-only-<stamp>.zip`) has no secrets. Both ask for the admin password again and are recorded on the Events page. Details and the file format: [Backup secrets and encryption](../security/backup-encryption.md).

**The file** contains:

| Member | Content |
|---|---|
| `config.json` | `common/backup.py` `export_config()`: `format_version` (currently 7), a `settings` object without the AdGuard account or the YouTube API key, one list of row objects per table, and a `secrets` note of which secrets exist |
| `secrets.enc` (full backup only) | The AdGuard API account, the YouTube API key and the CA pair, encrypted with AES-256-GCM under a key derived from the passphrase |

OptiGate never stores the passphrase: without it the secrets in a full backup cannot be recovered. Either kind still holds every login's password hash and the whole household configuration, so keep the file private. A backup made before 2026-10-09 holds its secrets in plain text; it still restores, with a warning to replace it.

**Included:** the settings in `SETTINGS_ALLOWLIST`; the tables `users`, `groups`, `devices`, `domains`, `categories`, `schedules` and their children (`user_domains`, `domain_paths`, `user_shows`, `group_domains`, `device_domains`, `category_overrides`, `category_users`, `category_groups`, `category_devices`, `schedule_windows`, `schedule_categories`, `schedule_users`, `schedule_groups`, `schedule_devices`, `schedule_overrides`); `category_domains` rows with `source='manual'`; Global Always Allow (`allowlist_groups`, `adguard_allowlist` and their six scope tables); YouTube approvals (`yt_channels`, directly approved `yt_videos` rows, six scope tables) and the block list `yt_blocked`.

**Excluded, by design:** subscription-sourced `category_domains` (re-fetched from each category's `subscription_url`), every table in `EXCLUDED_TABLES` (history such as `access_log` and `system_events`, network-observed state such as `device_bindings`, caches, live sessions, YouTube watch and search state) and every key in `EXCLUDED_SETTINGS` (for example `secret_key`, live pause state, sync status). `tests/test_backup.py::test_every_table_is_backed_up_or_deliberately_excluded` and `::test_every_setting_is_backed_up_or_deliberately_excluded` fail when a new table or setting is in neither list. Also not in the zip: `.env`, the host units, AdGuard's own volumes, sni-router's lists (the controller rebuilds them) and the dashboard's HTTPS certificate (reissued).

**Restore** (cap 50 MB, `BACKUP_UPLOAD_MAX_BYTES`):

1. The zip must contain `config.json`; it is validated before anything is written: `format_version` 1 to 7 (older files are converted: version 1/2 schedules get their single window moved into `schedule_windows`), every required section present, schedule time zones and window times valid, and every column name a real column of its table (internal #109). A refusal changes nothing.
2. In one transaction, the six root tables are deleted (children cascade) and every section is reinserted with its original row ids. Sections an older file lacks (Global Always Allow before version 2, YouTube approvals before version 4, the block list before version 5) keep their current content, with their per-person grants re-attached by username, group name or MAC. Kids' favorites, the items they hid from their own Watch page and their YouTube requests hang from a user or device, so any restore clears the current ones; only a version 6 or later file brings its own back. Settings are upserted only for allowlisted keys; others are untouched. Device bindings are re-linked to the restored devices by MAC (`db.relink_orphaned_bindings()`).
3. A full backup's `secrets.enc` is decrypted before anything is written; a missing or wrong passphrase restores nothing. Its CA pair is validated like an upload. A bad pair skips only the CA (the rest is restored, with a warning); the same pair as installed changes nothing; a different pair is swapped in with the old one kept as timestamped `.bak` files, and the notice asks for `docker compose restart proxy` and a re-trust on every device. A configuration-only backup leaves the CA, the AdGuard account and the YouTube API key as they are.
4. If the admin login changed, every dashboard session ends (`admin_sessions.revoke_all()`); changed AdGuard credentials are pushed to AdGuard; an AdGuard password equal to the admin password is replaced by a generated `optigate-api` account (internal #81).

Restore replaces everything an admin configured, so it is for a fresh install or returning to a snapshot, not for merging.

### Moving to new hardware

1. On the old box: download a **full** backup and keep its passphrase.
2. On the new box: clone, run `./setup.sh` (new `.env`, host units, containers).
3. Restore the backup with its passphrase, then `docker compose restart proxy`. Devices keep trusting the same CA because it travels, encrypted, in the zip.
4. Start the interception profile when ready. Network-observed state (bindings, neighbours) rebuilds itself through discovery.

### Whole-volume copy

For a raw copy of the database (history included) and the CA, stop the stack so SQLite's `-wal`/`-shm` files are consistent, then archive the volume (Compose names it `<project>_optigate_config`; `docker volume ls`):

```bash
docker compose --profile interception stop
docker run --rm -v <project>_optigate_config:/config -v "$PWD":/backup alpine tar czf /backup/optigate-config.tar.gz -C /config .
docker compose up -d        # add --profile interception if it was running
```

This copies only `optigate_config`; AdGuard's two volumes and the others are separate. Copy `<project>_optigate_secrets` the same way: it holds the key file without which the stored AdGuard password and YouTube key in that database cannot be read.

## Image builds

Every service image is built locally from this repo by `docker compose build` (or `up --build`); only the base images come from Docker Hub.

| Service | Build context | Base image(s) | Pinned by | Adds |
|---|---|---|---|---|
| `proxy` | repo root | `debian:bookworm-slim`; CA bundle copied from `python:3.12-slim` | tags; apt packages float with bookworm | `squid-openssl` (never plain `squid`), `openssl`, `python3`, `ca-certificates`, `libcap2-bin`; `setcap cap_net_admin=+ep /usr/sbin/squid`; `common/*.py`, `proxy/sni_helper.py`, `proxy/authz_helper.py` flat in `/opt/optigate/`; `defaults/seed_defaults.py` and `defaults/ai_sites_seed.py` in `/opt/optigate/defaults/`; `squid.conf.template`; `entrypoint.sh`; `/config` pre-owned by `proxy` |
| `sni-router` | repo root | `debian:bookworm-slim` (+ CA bundle) | tag; HAProxy is bookworm's package | `haproxy`, `iproute2`, `nftables`, `ca-certificates`; `haproxy.cfg.template`; `entrypoint.sh` |
| `adguard` | repo root | `adguard/adguardhome:v0.107.79` | version tag | `adguard/entrypoint.sh` only |
| `dashboard` | repo root | `node:24-bookworm-slim@sha256:...` (build stage), `python:3.12-slim` (runtime) | Node stage by digest; runtime by tag; pip requirements are `>=` lower bounds | see below |
| `dashboard-tls` | repo root | `debian:bookworm-slim` (+ CA bundle) | tag | `haproxy`; `haproxy.cfg`; `entrypoint.sh`; `/tls` owned by `proxy`; `USER proxy` |
| `controller` | repo root | `python:3.12-slim` | tag; `pyroute2>=0.7`, `tzdata>=2024.1` | `iproute2`; `common/*.py` and `controller/*.py` flat in `/app`; `ENTRYPOINT ["python3", "main.py"]` |
| `arp-worker` | `phase3/arp-worker` | `golang:1.25-bookworm` (build), `debian:bookworm-slim` (runtime) | tags; Go modules by `go.sum` | Static `pp-arp-worker` (`CGO_ENABLED=0`) |
| `nftables-manager` | `phase3/nftables-manager` | `golang:1.25-bookworm` (build), `debian:bookworm-slim` (+ CA bundle) | tags; `go.sum` | Static `pp-nftables-manager`; `nftables` (knftables shells out to `nft`), `conntrack`, `ca-certificates`; runs as root |

### The dashboard image

Stage `spa-build` (`node:24-bookworm-slim`, pinned by index digest):

1. `COREPACK_ENABLE_DOWNLOAD_PROMPT=0`, `CI=1`, `corepack enable`: Corepack runs the exact Yarn pinned (with its sha512) in `spa/package.json` `packageManager`.
2. `COPY spa/package.json spa/yarn.lock spa/.yarnrc.yml spa/.npmrc ./` then `yarn install --immutable`. `.yarnrc.yml` carries the 7-day release-age gate (`npmMinimalAgeGate`) and `enableScripts: false`, so it must be copied before the install. This layer is cached until the lockfile changes.
3. `COPY spa/ ./` (`.dockerignore` keeps the host's `node_modules`, `dist` and test outputs out), then `yarn build`: type-check (`tsc -b`) and Vite bundle of both entries (the admin app and `watch.html`). A type error fails the image build.

Runtime stage (`python:3.12-slim`, Python only, no Node.js):

| Step | Detail |
|---|---|
| `WORKDIR /app`; `pip install --no-cache-dir -r requirements.txt` | `flask`, `waitress`, `tzdata`, `bcrypt` |
| `COPY common/*.py /app/`, `COPY common/data /app/data` | Shared modules flat next to the app (bare imports such as `import db`), plus `oui_prefixes.tsv` and `v2fly_category_catalog.tsv` |
| `COPY dashboard/<module>.py ... /app/` | An explicit list, not a glob: `dashboard.py`, `block_page_server.py`, `captive_portal_server.py`, `adguard_config_sync.py`, `adguard_report_sync.py`, `sni_router_config_sync.py`, `dashboard_tls.py`, `diagnostic_poller_status.py`, `host_tuning_status.py`, `device_performance.py`, `ipv6_watch.py`, `schedule_coverage.py`, `spa_host.py`, `admin_sessions.py`, `watch_page.py`. `dev_server.py` and `e2e_server.py` are deliberately left out |
| `COPY dashboard/services /app/services`, `dashboard/webapi /app/webapi`, `dashboard/static /app/static` | The service layer, the JSON API and static assets |
| `COPY --from=spa-build /spa/dist /app/spa_dist` | The built SPA; `spa_host.py` serves it at `/app/` and answers 503 if it is missing |
| apt `libcap2-bin openssl`; `setcap cap_net_bind_service=+ep` on the real `python3` binary | `openssl` backs CA regenerate/validate and TLS issuance; the file capability lets the non-root process bind port 80 |
| `chown -R proxy:proxy /config /tls /app`; `USER proxy`; `EXPOSE 8788 80 3131`; `CMD ["python3", "dashboard.py"]` | Runs as uid 13 |

### Build hygiene shared by every image

- **apt over HTTPS.** Every Debian-based Dockerfile rewrites `/etc/apt/sources.list.d/debian.sources` from `http://deb.debian.org` to `https://` before `apt-get update`; plain-HTTP fetches were corrupted on one build host's network path. `debian:bookworm-slim` ships no CA bundle, so those images first `COPY --from=python:3.12-slim /etc/ssl/certs/ca-certificates.crt` (a plain copy of a standard root bundle; the `ca-certificates` package then manages it).
- **Build context.** `.dockerignore` keeps `.git`, `.github`, `.claude`, `.env`, caches, `docs`, `tests` and every SPA output out of the repo-root context, so `.env`'s passwords never reach the build daemon. The Go images build from their module directories, which have no `.dockerignore`.
- **Line endings.** `.gitattributes` forces LF for `*.sh`, `*.py`, `*.service`, `*.template`, every `Dockerfile`, `docker-compose.yml` and `.env.example`, so a Windows checkout still builds working images (a CRLF entrypoint fails with "bad interpreter").

## Continuous integration

`.github/workflows/tests.yml` runs on pushes to `main` and on pull requests (on GitHub-hosted or self-hosted runners, chosen by the repository variable `CI_RUNNER`), with every action pinned to a commit SHA: `pytest` (Python 3.12, `pytest -v`, including `setup.sh` run against fake system commands), `go` (`gofmt`, `go vet`, `go test` for both Go modules), `shell` (`bash -n` on `setup.sh`, every `*/entrypoint.sh`, `nic-tuning/*.sh`, `diagnostic-poller/*.sh` and `.github/self-hosted-runner/*.sh`), `spa` (lint, format check, typecheck, coverage thresholds, build) and `e2e` (Playwright with axe against the built SPA and `dashboard/e2e_server.py`). No job builds or runs a Docker image; containers, Squid and real networking are verified by hand on a disposable VM before the real box. Details: [testing/overview.md](../testing/overview.md).

## Gotchas

- **A blank `LOCAL_NETWORK` in `.env` does not disable the LAN range.** Compose's `${LOCAL_NETWORK:-192.168.1.0/24}` and the proxy entrypoint's own `${LOCAL_NETWORK:-...}` both turn an empty value into the default, so `setup.sh`'s `none` answer still seeds `192.168.1.0/24`. Clear the range in Settings instead. No test.
- **Most identity and AdGuard variables are read once.** `DASHBOARD_USER`, `DASHBOARD_PASSWORD`, `LOCAL_NETWORK`, `HOUSEHOLD_TIME_ZONE`, the dashboard's copies of `ADGUARD_URL`, `ADGUARD_USERNAME` and `ADGUARD_PASSWORD`, and every `ADGUARD_*` variable AdGuard itself reads only seed the database or AdGuard's first boot; later `.env` edits are ignored. Change them in Settings, and restart the controller after changing the AdGuard address there: it reads the setting only when it starts. The two passwords are removed from `.env` by `setup.sh` for that reason (`tests/test_setup_script.py::test_first_run_passwords_are_removed_once_the_dashboard_has_stored_them`).
- **Changing `ADGUARD_DNS_PORT` after AdGuard's first boot breaks DNS for intercepted devices.** AdGuard keeps the port written into `AdGuardHome.yaml`, while `nftables-manager` and `proxy` read the new value at every start; change `AdGuardHome.yaml` (or reset AdGuard's volumes) in the same step. No test.
- **`docker compose restart` does not apply `.env` changes.** It restarts the existing containers with their old configuration; `docker compose up -d` recreates the ones whose configuration changed. No test.
- **A plain `docker compose up -d --build` never touches the interception services, and neither does `setup.sh`.** The controller image also copies `common/*.py`, so after an upgrade run `docker compose --profile interception up -d --build` or it keeps running old code. No test.
- **Rebuilding the dashboard after a `common/` change restarts Squid too.** See [Compose operations](#compose-operations); use `--no-deps` when a live Squid restart is not acceptable. No test.
- **`docker compose down -v` destroys the CA.** Every bump device would then need a new CA trusted and all configuration is gone; download a backup first. No test.
- **A backup is still private, and its passphrase is not recoverable.** Secrets are encrypted in a full backup and absent from a configuration-only one, but both hold password hashes and the whole configuration. `tests/test_api_settings.py::test_a_full_backup_holds_its_secrets_only_encrypted` and `::test_a_configuration_only_backup_has_no_secrets_at_all` scan the zips for plain secrets.
- **A restored or replaced CA is not used until `docker compose restart proxy`.** Squid reads its certificate only at startup, and every device must re-trust the new one. `tests/test_api_settings.py::test_restore_with_a_bad_ca_restores_the_rest`, `::test_restore_with_the_same_ca_says_unchanged`.
- **A new top-level `dashboard/*.py` module must be added to `dashboard/Dockerfile`'s COPY line.** The image is flat and copies modules by name; a missing one only shows up as a crash-looping container. `tests/test_dashboard_dockerfile.py::test_every_local_dashboard_module_that_is_imported_is_copied_into_the_image`, `tests/test_host_tuning_status.py::test_dashboard_dockerfile_copies_every_dashboard_module_the_app_imports`.
- **The Node build stage is pinned by digest on purpose.** A moved tag cannot change what gets built; update the digest deliberately. `tests/test_dashboard_dockerfile.py::test_the_node_build_image_is_pinned_by_digest`, `::test_the_age_gate_and_script_block_travel_into_the_build`.
- **`CAPTIVE_PORTAL_DISABLED`, `CA_ORG` and `CA_COMMON_NAME` in `.env` have no effect.** The code reads them but `docker-compose.yml` does not pass them to any container. No test.
- **Running `sudo ./setup.sh` on a fresh checkout leaves `.env` owned by root with mode 600.** Later `docker compose` commands must run as root too, or `.env` must be handed to the deploy account. No test.
- **`.env` never enters a build context.** Keep it in `.dockerignore`. `tests/test_dashboard_dockerfile.py::test_secrets_and_host_build_outputs_never_enter_the_build_context`.
