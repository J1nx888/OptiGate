# Deployment

How OptiGate gets onto a Linux box and stays healthy there: what `setup.sh` does, every `.env` variable, the Compose commands an operator uses, first login, the CA certificate, upgrades, backup and restore, and how each image is built. Read it before installing, upgrading, or changing `setup.sh`, `.env.example` or a `Dockerfile`.

**Source:** `install.sh`, `setup.sh`, `.env.example`, `docker-compose.yml`, `proxy/Dockerfile`, `sni-router/Dockerfile`, `technitium/Dockerfile`, `technitium/entrypoint.sh`, `technitium/builder/`, `dashboard/Dockerfile`, `dashboard-tls/Dockerfile`, `controller/Dockerfile`, `phase3/arp-worker/Dockerfile`, `phase3/nftables-manager/Dockerfile`, `phase3/gocommon/`, `.dockerignore`, `.gitattributes`, `common/backup.py`, `dashboard/services/settings_backup.py` (`BackupExport.zip`), `dashboard/services/settings_restore.py` (`BackupRestore.restore`), `dashboard/services/settings_ca.py` (`CaStore.replace`), `dashboard/dashboard.py` (`bootstrap_admin`, `ca_cert`, `download_backup`, `BackupRestore.restore`), `dashboard/webapi/settings.py`, `.github/workflows/tests.yml`
**Related:** [Server overview](overview.md) · [Host services](host-services.md) · [G1 runbook](g1-runbook.md) · [Security overview](../security/overview.md) · [Testing overview](../testing/overview.md) · [YouTube API key](../features/youtube-api-key.md)

## At a glance

- Supported target: a native Linux host with Docker Engine and the `docker compose` plugin. On a fresh machine `curl -fsSL https://raw.githubusercontent.com/J1nx888/OptiGate/main/install.sh | sudo bash` installs git and Docker when missing, clones into `/opt/optigate` and runs `setup.sh`; in a checkout, `sudo ./setup.sh` is the one-command install; `docker compose up -d --build` is the manual equivalent for the containers.
- `setup.sh` writes `.env` (mode 600, single-quoted values) only if it does not exist, installs (and on a re-run restarts) the host units when run as root on Linux, starts the six default services, and then checks that they, the units and the dashboard actually came up. It never starts the interception layer; when it already runs, a re-run rebuilds it with the rest.
- 14 variables can be set in `.env`; all have workable defaults except `ARP_WORKER_IFACE`, `GATEWAY_IP` and `GATEWAY_MAC`, which the interception profile needs. Many are read once, on first start, and afterwards live in the database.
- The dashboard is `https://<box>:8787/` (HTTPS via `dashboard-tls`, certificate signed by the OptiGate CA). By default it listens on `127.0.0.1` only; `DASHBOARD_BIND=0.0.0.0` exposes it to the LAN.
- The CA certificate for devices downloads from `http://<optigate hostname>/ca-cert` (port 80; also on ports 443 and 8787) as `optigate-ca.crt`.
- Backups are a zip from Settings: `config.json` (format version 19, no usable secrets) and, in a full backup, `secrets.enc` (the CA pair and credentials, encrypted with a passphrase). Restore is a full replace of configuration, never of history. In the new interface it first shows which integrations it will turn on or off and needs Agree.
- The dashboard image builds the SPA in a digest-pinned Node stage; only `spa/dist` reaches the Python runtime image, whose `/app` is a flat directory with an explicit COPY list.
- CI never builds an image. Docker, Squid and real-network behavior are verified by hand on a disposable VM.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change the one-line installer | `install.sh` | the [One-line install](#one-line-install-installsh) section below; README Quickstart; `tests/test_install_script.py` |
| Add a setup question or `.env` key | `setup.sh` (prompt block and the `cat > .env << EOF` heredoc) | `.env.example`; `docker-compose.yml`; the variable table below; `tests/test_setup_script.py::test_every_variable_without_a_default_is_written_by_setup` and `::test_fresh_install_writes_every_setting_and_reports_its_checks` |
| Add a Compose variable | `docker-compose.yml` `${VAR:-default}` | `.env.example` (`tests/test_setup_script.py::test_every_compose_variable_is_documented_in_env_example`); the variable table below |
| Change the firewall advice | `setup.sh` `lan_ports()` and the UFW/firewalld block | `tests/test_setup_script.py::test_firewall_ports_cover_every_port_devices_are_sent_to`, `::test_firewall_ports_follow_env`, `::test_a_disabled_ufw_gets_no_rules` |
| A default service listens on a new host port | `setup.sh` `listen_ports()` (the first-install port check); `lan_ports()` too if LAN devices reach it | `tests/test_setup_script.py::test_a_first_install_names_ports_something_else_already_holds` |
| Change setup's end-state checks | `setup.sh` (`containers_down()`, the unit loop, the `curl` check) | `tests/test_setup_script.py::test_a_container_that_is_not_running_fails_the_run` |
| Install a new host unit | `setup.sh` (`install` lines in both the root branch and the printed fallback; `systemctl enable` + `systemctl restart` in the root branch, `enable --now` in the fallback) | [host-services.md](host-services.md); `tests/test_setup_script.py::test_every_systemd_unit_and_sysusers_file_is_installed` |
| Add a top-level `dashboard/*.py` module | `dashboard/Dockerfile`'s `COPY dashboard/... /app/` line | `tests/test_dashboard_dockerfile.py::test_every_local_dashboard_module_that_is_imported_is_copied_into_the_image` |
| Bump the Node build image | `dashboard/Dockerfile` `FROM node:24-bookworm-slim@sha256:...` | `tests/test_dashboard_dockerfile.py::test_the_node_build_image_is_pinned_by_digest`; `spa/.nvmrc` if the major version changes |
| Bump a base image or a pip package | Every Dockerfile's `FROM <tag>@sha256:<index digest>` (`docker buildx imagetools inspect <tag>`); `controller/requirements.txt`, `dashboard/requirements.txt`: `name==version --hash=sha256:...` from `pip download --no-deps` and `pip hash` in the image's base, every package the image installs listed | `tests/test_image_pins.py` |
| Change what a backup contains | `common/backup.py` (`SETTINGS_ALLOWLIST`, `EXCLUDED_SETTINGS`, table tuples, `EXCLUDED_TABLES`, `FORMAT_VERSION`) | `tests/test_backup.py`, `tests/test_backup_youtube.py`; the backup section below; [database/schema.md](../database/schema.md) |
| Change backup zip handling or restore notices | `dashboard/services/settings_backup.py` `BackupExport.zip()` / `settings_restore.py` `BackupRestore.restore()` | `tests/test_api_settings.py`, `tests/test_api_auth.py::test_a_restore_that_changes_the_admin_login_ends_every_session`; server message codes need English text in `spa/src/i18n/locales/en/server.json` (`tests/test_i18n_server_codes.py`) |
| Keep something out of every image build | `.dockerignore` | `tests/test_dashboard_dockerfile.py::test_secrets_and_host_build_outputs_never_enter_the_build_context` |

## Prerequisites

- A Linux host on the LAN it will filter, reachable by the devices. Debian/Ubuntu package names are what `setup.sh` suggests; other distributions work with equivalent packages.
- Docker Engine with the `docker compose` plugin, its daemon running and reachable from the account running `setup.sh` (root, or a member of the `docker` group). `setup.sh` exits before changing anything if any of these is missing.
- Free host ports for the default services (all use host networking): TCP 80, 443, 3128 to 3131, 3140, 8404, 8787, 8788, 8789 (loopback), `DNS_PORT` (5356) and `TECHNITIUM_API_PORT` (5380), UDP 5356, and port 53 on `127.0.0.153` (Technitium's own listener for the box: a DNS server already on `0.0.0.0:53` blocks it). A web server already on 80 or 443 is the usual clash; a first run names any port already taken.
- Host tools the host units use: `ethtool`, `conntrack`, `nft` (nftables), `tc` and `ip` (iproute2), `ping` (iputils-ping), `python3`, `systemd-sysusers` (systemd). `setup.sh` offers to install the missing ones with `apt-get` when it runs as root.
- The machine set to **power on by itself when power returns**, a firmware setting: see [Power after an outage](#power-after-an-outage).
- Root (or `sudo`) for the host pieces. Without it `setup.sh` still builds and starts the containers and prints the commands to run later.
- For the interception layer: the LAN interface name and the router's IPv4 and MAC address. `setup.sh` detects all three.
- Network access during image builds to Docker Hub, `mcr.microsoft.com` (the .NET SDK image for `technitium` and `technitium-builder`), `deb.debian.org` (HTTPS), PyPI, `proxy.golang.org` (Go modules), and for the dashboard image `registry.npmjs.org` and `repo.yarnpkg.com` (Corepack's Yarn).

## One-line install (install.sh)

```bash
curl -fsSL https://raw.githubusercontent.com/J1nx888/OptiGate/main/install.sh | sudo bash
```

The URL is the public repository's `main`, which is always the latest release, so the script is only there once a release includes it. Everything runs inside `main()`, called on the last line, so a download cut off part-way runs nothing. In order:

1. Refuses unless the machine is Linux and the script runs as root.
2. Installs `git`, `curl` and `ca-certificates` if missing (`apt-get`, else `dnf`, else it names them and stops).
3. Docker: if `docker compose version` fails, asks `Install Docker Engine now, with Docker's own install script (https://get.docker.com)? [Y/n]`, downloads that script to a temporary file and runs it with `sh`. Without a terminal it installs Docker only with `OPTIGATE_INSTALL_DOCKER=yes` (and `no` refuses without asking). Then `systemctl enable --now docker` if the daemon isn't answering.
4. Code: clones `OPTIGATE_REPO` into `OPTIGATE_DIR`, or in an existing checkout fetches (refusing if tracked files were changed; untracked files such as `.env` are fine). It then checks out `OPTIGATE_REF`, else the remote's default branch, fast-forwarding a branch to its remote. A non-empty directory that isn't a git checkout is left alone. git runs with `safe.directory` set to the checkout, so a checkout made by another account isn't refused as "dubious ownership".
5. Runs `bash ./setup.sh` in the checkout with its input from `/dev/tty`, since under `curl | bash` the script's own input is the download. Without a terminal (cloud-init, a CI job) setup's input is `/dev/null`, so it takes every default and prints the generated admin password. The installer exits with setup's status.

| Variable | Default | Meaning |
|---|---|---|
| `OPTIGATE_DIR` | `/opt/optigate` | Where the checkout lives; `.env` is written there, owned by root |
| `OPTIGATE_REF` | the default branch (the latest release) | A release tag (`v1.0.1`) or branch; the next run without it goes back to the default branch |
| `OPTIGATE_REPO` | `https://github.com/J1nx888/OptiGate.git` | The repository to clone |
| `OPTIGATE_INSTALL_DOCKER` | ask | `yes` or `no`: install Docker without asking |

Pass them to `bash`, after `sudo`: `curl -fsSL .../install.sh | sudo OPTIGATE_REF=v1.0.1 bash`. Running the same command again is an upgrade: it updates the checkout and re-runs `setup.sh`, which keeps `.env` (see [Upgrades](#upgrades)). Test hooks: `OG_INSTALL_TTY` (where questions are read from) and `OG_DOCKER_SCRIPT_URL`; `tests/test_install_script.py` runs the script from a pipe against a real git repository in a temporary directory, with fake `docker`, `curl`, `uname` and `id`.

## setup.sh, step by step

`setup.sh` changes into its own directory, runs with `set -euo pipefail`, and does the following in order.

1. **Prerequisites.** Exits 1 with an install link if `docker` is not on `PATH`, if `docker compose version` fails, or if `docker info` fails (the daemon is not running, or this account may not use it).
2. **Detection** (used only as prompt defaults): this machine's address from `ip route get 1.1.1.1` (`src`), falling back to `ipconfig` under Git Bash, turned into a `/24` guess; the LAN interface (`detect_iface()`, the `dev` of that route); the router IP (`detect_gateway_ip()`, `ip route show default`); the router MAC (`detect_gateway_mac()`: one `ping`, then `ip neigh show`); the time zone (`detect_time_zone()`: `timedatectl`, then `/etc/timezone`, then the `/etc/localtime` link).
3. **`.env`.** If it exists, nothing in it is rewritten ("delete `.env` first to redo the questions"). Otherwise the prompts below run and `.env` is written in one heredoc inside `( umask 077 ... )`, every value single-quoted so Compose takes `$` and ` #` literally. An answer containing a single quote (username, password, time zone or interface) aborts the run.
4. **Self-repair on every run**, never overwriting a set value: blank or missing `ARP_WORKER_IFACE`, `GATEWAY_IP`, `GATEWAY_MAC` and `HOUSEHOLD_TIME_ZONE` are filled from detection (`env_fill()`), with the IP and MAC validated (`valid_ipv4()`, `valid_mac()`). What it filled is printed. Then `chmod 600 .env`.
5. **Port check (first install only, when no `optigate-*` container exists yet).** `busy_ports()` compares `ss -ltn` and `ss -lun` with `listen_ports()` and prints a warning naming each port already in use and the service that needs it (`tcp/80(dashboard)`). It only warns: that service then fails the container check below. Skipped without `ss`.
6. **Host pieces (Linux only).** See below.
7. **Build and start:** `docker compose up -d --build` (the six default services). `interception_state()` reads the `optigate-controller`, `optigate-arp-worker` and `optigate-nftables-manager` containers: when one is running, the command becomes `docker compose --profile interception up -d --build`, so an upgrade does not leave the controller on old `common/` code (devices' traffic pauses for a few seconds); when they exist but are stopped, their images are built (`docker compose --profile interception build ...`) and they stay stopped. A first install never builds or starts them. An upgrade also keeps what the box was started with: `read_compose_files()` takes the Compose files from the running dashboard's or controller's `com.docker.compose.project.config_files` label (each passed as `-f`, only when every file is inside the checkout and exists), and `upgrade_services()` names every service in those files plus every service the project is running, so a service from an extra Compose file or profile is rebuilt rather than left on old code. A running service those files no longer define is left out (`--profile '*' config --services`), since Compose refuses the whole command for one unknown name; a 1.0.x box still runs `adguard`. A Compose too old to list every profile leaves none out. The restart after removing the first-run password uses the same files and services. `safety-worker` is never part of this command: `apply_checker()` has it (step 8). Then a container named `optigate-adguard`, left from 1.0.x, is removed with `docker rm -f`, its volumes kept ([Moving from AdGuard](#moving-from-adguard)).
8. **Verify** the end state, then print next steps. The exit status is 0 only when every check passed. After the checks, `apply_checker()` brings **safety scanning's checker** in line with `SAFETY_CHECKER` in `.env`: `yes` runs `docker compose --profile safety up -d --build safety-worker` (the first time downloads about 5 GB), `no` removes its container. A checker that doesn't start is a `warn`, not a failed check. `choose_checker()` settles the answer before anything is built: a box that has the container already keeps it (`yes`); otherwise it asks once, only on a machine that can run it (`checker_cannot()`: four cores, AVX2, FMA and F16C; `checker_short_of()`: 14 GB of memory reported, 30 GB of free disk). A run without a terminal, or on a machine that can't, leaves the setting blank and the checker out.
9. **Safety scanning's box models**, when every check passed: if the models volume's `shipped.json` (read through `docker compose exec -T dashboard cat /models/shipped.json`) isn't the checkout's `safety-models/shipped.json`, `python3 -I safety-models/fetch.py --where box` downloads the box's files (about 170 MB) from the public repository's `models-N` release into a temporary folder, each refused unless its size and SHA-256 match, and `install_box.py` puts them in the volume of the running dashboard. A failure is a `warn`, not a failed check: the phones scan with the models inside the app until the box has its own. `OG_SKIP_SAFETY_MODELS=1` skips the step; a box without internet access to GitHub installs the files by hand ([safety-models/README.md](../../safety-models/README.md), step 6).

### Prompts on a first run

| Prompt | Default | `.env` key |
|---|---|---|
| LAN CIDR devices will connect from | the detected `/24`, else `192.168.1.0/24`; one or more IPv4 CIDRs or addresses separated by spaces, asked again (up to three times) when not; `none`, `NONE`, `off` or `disabled` writes an empty value | `LOCAL_NETWORK` |
| Household time zone, for schedules | the detected zone, else `UTC` | `HOUSEHOLD_TIME_ZONE` |
| Dashboard admin username | `admin` | `DASHBOARD_USER` |
| Dashboard admin password (input hidden) | blank: a random one (`random_secret 12`, `openssl rand -base64` or `/dev/urandom`) is generated and printed once | `DASHBOARD_PASSWORD` |
| Allow the dashboard from other devices on your LAN? `[y/N]` | No: `127.0.0.1`; yes: `0.0.0.0` | `DASHBOARD_BIND` |
| This machine's LAN IP address, which devices reach it at | the detected address; asked again when not IPv4 | `DASHBOARD_URL='http://<ip>:8787'`. Blank only when no address is detected or typed, which leaves the port-80 block page and `/ca-cert`, https://optigate.home and the quarantine page off (the run says so). A re-run fills a blank one from the detected address |
| Install safety scanning's checker? `[y/N]` (asked last, and also on an upgrade that has no answer yet; only on a machine that can run it) | No | `SAFETY_CHECKER` (`yes` or `no`) |
| LAN network interface | detected; a name `ip link` doesn't know gets a warning | `ARP_WORKER_IFACE` |
| Your router's IP address | detected | `GATEWAY_IP` (blank if not IPv4) |
| Your router's MAC address | detected, re-detected if the router IP answer differed | `GATEWAY_MAC` (blank if not a MAC) |

Technitium's API token and admin password are never in `.env`: its entrypoint makes them at its first start ([technitium.md](technitium.md)).

### Host pieces (Linux only)

Each step needs root. Without root it prints the exact `sudo` commands instead and moves on; on a non-Linux host all of them are skipped with a message saying so.

| Step | What it does |
|---|---|
| Host tools | `missing_host_packages()` checks `HOST_TOOLS`; as root with `apt-get`, asks `Install them now with apt-get? [Y/n]` |
| NIC tuning | Installs `nic-tuning/optigate-nic-tuning.sh` to `/usr/local/bin/` and its unit to `/etc/systemd/system/`, `daemon-reload`, `enable`, `restart` (so a re-run applies a changed script now, not at the next boot) |
| Diagnostics | Installs `diagnostic-poller/optigate-diag.sysusers.conf` as `/etc/sysusers.d/optigate-diag.conf` and runs `systemd-sysusers` on it, then installs, enables and restarts `optigate-diagnostic-poller`, `optigate-path-probe` and `optigate-ipv6-watch` |
| Conntrack and redirects | Installs `conntrack-tuning/modules-load/optigate-nf_conntrack.conf` to `/etc/modules-load.d/`, runs `modprobe nf_conntrack`, then installs every `conntrack-tuning/*.conf` to `/etc/sysctl.d/` and applies it with `sysctl -p` |
| Firewall check | See below |

What each unit does: [host-services.md](host-services.md).

### Firewall check

`lan_ports()` lists what other LAN devices must reach: TCP `80,443,3129,3130,3131,<DNS port>` plus `8787` unless `DASHBOARD_BIND` is `127.*` or `localhost`, and UDP `<DNS port>` (`DNS_PORT`, default 5356, where devices' DNS is redirected). An older `.env`'s `ADGUARD_DNS_PORT` is ignored: nothing listens on it now, and a host firewall rule for 5354 can be removed. Then:

- **UFW active** (as root: `ufw status`; without root: `ENABLED=yes` in `/etc/ufw/ufw.conf`, because Ubuntu runs the ufw service even when the firewall is disabled): prints `ufw allow from <CIDR> to any port <list> proto tcp comment 'OptiGate'` and the UDP equivalent for each CIDR in `LOCAL_NETWORK`. As root it asks `Add them now? [y/N]`; nothing is applied without a yes. With an empty `LOCAL_NETWORK` it suggests no rule.
- **firewalld running**: prints one `firewall-cmd --permanent --add-rich-rule=...` per port and CIDR, plus `--reload`. Changes nothing.
- **Neither**: says so.

### A run cut short

Just before it builds and starts the containers, `setup.sh` writes `.setup-unfinished` in the checkout: whether the interception layer runs, the compose files and the services. It removes the file once `docker compose up` has worked. A power cut or a lost connection in between leaves containers that were never started, and Docker doesn't start those at boot. The next run reads the file, so it starts everything that ran before, the interception layer included, instead of taking a half-started layer for one stopped on purpose. An upgrade from the dashboard is finished by itself at the next boot ([host-services.md](host-services.md#upgrade-service)); after a run by hand, run `sudo ./setup.sh` again. To leave the layer stopped, delete the file first.

`docker compose up` is tried twice. If it still fails, the containers there are get started and the run ends with an error. When every container that ran before runs again, the file is removed too, so an interception layer you stop afterwards stays stopped at the next run. It stays when something didn't come back, or when an earlier run was cut short.

### End-state checks

| Check | Pass condition |
|---|---|
| Containers | Every service from `docker compose config --services` (with `--profile interception` when that layer was running) is `running`, polled every 3 seconds up to `OG_SETUP_VERIFY_TIMEOUT` (120) seconds, then re-checked after `OG_SETUP_SETTLE_SECONDS` (5) so a crash loop is not counted as up |
| Host units | Each unit this run installed is `systemctl is-active` |
| Dashboard | `curl -sk https://<host>:8787/` answers 2xx, 3xx or 401 (the host is `127.0.0.1` unless `DASHBOARD_BIND` is a specific address); skipped when `curl` is missing |

Each check prints `ok` or `FAIL`; the final banner says how many failed. The next-steps text names the dashboard URL, the `/ca-cert` download (`http://<box>/ca-cert`, port 80), creating people and devices, and how to start and stop the interception layer, listing any of `ARP_WORKER_IFACE`, `GATEWAY_IP`, `GATEWAY_MAC` still blank, and saying so on Linux when `net.ipv4.ip_forward` is 0 (only Docker turns it on; OptiGate never sets it).

**First-run passwords.** When every check passed and `.env` still holds `DASHBOARD_PASSWORD` or an older install's `ADGUARD_PASSWORD`, the script asks the dashboard container what it has stored. `DASHBOARD_PASSWORD` is blanked once the admin login's hash is stored, and `docker compose up -d` runs again so the `dashboard` container restarts without it in its environment. `ADGUARD_PASSWORD` is blanked without a restart: nothing reads it since AdGuard was removed, and no container is given it. `DASHBOARD_PASSWORD` is kept, with a line saying so, until the dashboard confirms the admin login. Details: [Stored secrets and first-run passwords](../security/stored-secrets.md).

Test hooks: `OG_SETUP_LIB=1` makes `source ./setup.sh` define the helpers and return before running anything; `OG_SETUP_VERIFY_TIMEOUT`, `OG_SETUP_SETTLE_SECONDS`, `OG_UFW_CONF` and `OG_IP_FORWARD_PATH` override the values above. `tests/test_setup_script.py` runs the whole script against fake `docker`, `ip`, `systemctl`, `ufw` and `curl` commands.

### What a fresh install ends up with

- `.env` with 9 keys: `LOCAL_NETWORK`, `HOUSEHOLD_TIME_ZONE`, `DASHBOARD_USER`, `DASHBOARD_PASSWORD`, `DASHBOARD_BIND`, `DASHBOARD_URL`, `ARP_WORKER_IFACE`, `GATEWAY_IP`, `GATEWAY_MAC`. The password is blank again by the end of the run. Everything else uses the Compose default.
- On Linux as root: the four host units enabled and running, the `optigate-diag` account, `nf_conntrack` loaded at boot, both sysctl drop-ins applied; firewall rules only if accepted.
- Six running containers. On their first start: `proxy` seeds and migrates the database (`defaults/seed_defaults.py`, `db.init_db()`), generates the CA pair and Squid's certificate cache; `technitium` makes its API token and admin password and runs its first-start setup (DNS on `DNS_PORT`, API on `127.0.0.1:TECHNITIUM_API_PORT`); `dashboard` seeds the admin login and its settings and issues the HTTPS certificate; the key file for stored secrets is created on the `optigate_secrets` volume; `dashboard-tls` starts serving 8787 once that certificate exists.
- No interception: nothing on the LAN is redirected until the profile is started.

## Environment variables

Compose reads `.env` from the checkout directory. Each value reaches only the services whose `environment:` or `command:` names it. "First start" means the value only seeds a database setting (`set_setting_if_absent`) or Technitium's first-start setup; change it later in the dashboard, not in `.env`.

| Variable | Default | Needed | Consumed by | Read | Meaning |
|---|---|---|---|---|---|
| `LOCAL_NETWORK` | `192.168.1.0/24` | no | `proxy` (`entrypoint.sh`), `dashboard` (`bootstrap_admin()`) | first start: seeds setting `local_network` | The LAN CIDR(s), space-separated. A blank value does not disable it (see [Gotchas](#gotchas)) |
| `HOUSEHOLD_TIME_ZONE` | blank: Settings detects it from the browser | no | `dashboard` | first start: seeds `household_time_zone` | Default IANA zone for new schedules; each schedule keeps its own zone |
| `DASHBOARD_USER` | `admin` | no | `dashboard` | first start: seeds `admin_username` | Admin username |
| `DASHBOARD_PASSWORD` | blank: generated and printed to the dashboard log | no | `dashboard` | first start only: seeds `admin_password_hash` (PBKDF2) | Admin password. `setup.sh` blanks it again once the hash is stored |
| `DASHBOARD_BIND` | `127.0.0.1` | no | `dashboard-tls` (`haproxy.cfg` bind) | every start | Listen address of port 8787; `0.0.0.0` for LAN access |
| `DASHBOARD_URL` | blank | for the block page, the troubleshooting hostname and the interception self-address | `proxy` (whether the `deny_info` line is written; its address is the kids' origin), `dashboard` (port-80 server, hostname rewrite, certificate names, report back-fill, Watch-page origins), `controller` (`--dashboard-url`), `nftables-manager` (`-dashboard-url`) | every start | The dashboard's LAN URL, for example `http://192.0.2.10:8787` |
| `HAPROXY_STATS_BIND` | `127.0.0.1` | no | `sni-router` | every start | Listen address of the HAProxy stats page on 8404 (its password: [sni-router](sni-router.md#stats-page)) |
| `DNS_PORT` | `5356` | no | `technitium` (entrypoint: first-start setup, then the probe, watchdog and healthcheck at every start), `controller` (`--dns-port`, every start), `nftables-manager` (`-dns-redirect-port`), `dashboard` (Check a name and the Kids Dashboard's site check, `services/dns_explain.py`) | mixed (the controller sets the listener every cycle; see [technitium.md](technitium.md#gotchas)) | Technitium's DNS port: every intercepted device's DNS and DNS-over-TLS is redirected here; not 5353, which `avahi-daemon` holds on many hosts |
| `TECHNITIUM_API_PORT` | `5380` | no | `technitium` (first start), `sni-router` (`localnet_guard`, every start), `controller` (`--technitium-url`), `dashboard` (`services/technitium.py`) | mixed (see [technitium.md](technitium.md#gotchas)) | Port of Technitium's console and API on `127.0.0.1` |
| `ARP_WORKER_IFACE` | none | interception | `arp-worker` (`-iface`), `controller` (`--lan-iface`) | every start | The LAN interface, for example `enp1s0` |
| `GATEWAY_IP` | none | interception | `controller` (`--gateway-ip`), `nftables-manager` (`-gateway-ip`, keeps the router out of unseen-sender detection) | every start | The router's IPv4 address |
| `GATEWAY_MAC` | none | interception | `controller` (`--gateway-mac`) | every start | The router's MAC address |
| `SAFETY_CHECKER` | blank: `setup.sh` asks | no | `setup.sh`; `dashboard` (`services/safety_checker.py`) | every start | `yes`: this box has safety scanning's checker (`safety-worker`); `no`: it's left out, or removed. Change it, then run `setup.sh` |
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
docker compose up -d --build                          # build and start the six default services
docker compose --profile interception up -d --build   # build and start all ten: the decision to intercept the LAN
docker compose ps                                     # container states
docker compose logs -f dashboard                      # follow one service (proxy, sni-router, technitium, controller, ...)
docker compose restart proxy                          # restart without re-reading .env or docker-compose.yml
docker compose up -d                                  # apply .env or docker-compose.yml edits (recreates changed containers)
docker compose up -d --build dashboard                # rebuild one service (and its dependency proxy, recreated if its image changed)
docker compose up -d --build --no-deps dashboard      # rebuild only that service
docker compose stop controller arp-worker nftables-manager   # stop the interception layer only (or System → Interception switch)
docker compose --profile interception down            # stop and remove all ten containers; volumes are kept
```

`docker compose down -v` also deletes every named volume: the database, the CA pair (every device would have to trust a new CA), Technitium's configuration and the dashboard certificate. Take a backup first.

**Rebuilding the dashboard can restart Squid.** `dashboard` declares `depends_on: [proxy]`, and both images copy `common/*.py`, so after any `common/` change `docker compose up -d --build dashboard` also rebuilds and recreates `proxy`: a brief, live Squid restart nobody named. Warn whoever is using the network first, or use `--no-deps` and rebuild `proxy` deliberately later (until then Squid runs the old `common/` code).

## First login

- **URL:** `https://<box>:8787/` when `DASHBOARD_BIND=0.0.0.0`. With the default `127.0.0.1`, open `https://127.0.0.1:8787/` on the box itself or through an SSH tunnel:

  ```bash
  ssh -L 8787:127.0.0.1:8787 <user>@<box>      # then browse to https://127.0.0.1:8787/
  ```

  Plain `http://` on port 8787 redirects to `https://`. The browser warns about the certificate until the OptiGate CA is trusted (next section).
- **Where to go:** `/` opens the admin app at `/app/`, which asks for the sign-in on its own page (`/app/login`). Old bookmarks to classic pages (`/report`, `/users`, ...) still work: they redirect to the same page in the admin app. There is no browser sign-in prompt any more (the classic interface's Basic auth was removed in 2.0).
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

- **Next:** create a person per household member (Users), turn on "Single pages and shows" (SSL-Bump) for the devices that need it and trust the CA on them, and for YouTube Curated add an API key ([youtube-api-key.md](../features/youtube-api-key.md)). People, devices and enrollment: [devices-and-identity.md](../features/devices-and-identity.md).

## Installing the CA certificate on devices

- **Who needs it:** every device with "Single pages and shows" (SSL-Bump) on (bump-mode sites such as Crunchyroll show checks, YouTube Curated, any domain set to `bump`), plus any browser used for the dashboard if you want no warning. Devices that only get DNS filtering never need it, and are never asked to trust it.
- **Where:** `http://<optigate hostname>/ca-cert` or `http://<box>/ca-cert` on port 80, which needs nothing from the admin port; also `https://<optigate hostname>/ca-cert`, and `http://<box>:8787/ca-cert` where the admin port is open to the LAN (`dashboard-tls` deliberately does not redirect this one path). A new device can so fetch the CA before it trusts the certificate. The route is unauthenticated and downloads `optigate-ca.crt` (PEM). The same link is under More on the Children page, and the "Download CA certificate" button at System > Settings, Certificate.
- **Reachability:** port 80 serves it to every device while `DASHBOARD_URL` is set; `http://<box>:8787/ca-cert` only when `DASHBOARD_BIND` is not loopback.
- **After the CA changes** (Settings regenerate or upload, or a restore that brings another CA): run `docker compose restart proxy` (Squid reads `cert=`/`key=` only at startup) and re-trust the new certificate on every device. The dashboard reissues its own HTTPS certificate from the new CA within about five minutes, and `dashboard-tls` reloads within a minute of the file changing.
- Apps that pin certificates fail to connect through SSL-Bump rather than being filtered.

## Upgrades

**From the dashboard (2.0.0 and later).** A box installed from a release checks GitHub once a day and shows a banner when a newer release is out. System → General → OptiGate version has the release notes and **Upgrade now**, which asks for the admin password, then the host's upgrade service installs the release: it accepts only a tag signed with OptiGate's release key, copies the database first, and runs `setup.sh` as below. The dashboard is away for 10 to 30 minutes while the images build. If it fails, or you change your mind, **Go back** restores the previous release and the database copy (changes made since are lost), for 7 days after the upgrade. The check can be turned off on the same card. A box on a development checkout (not on a release tag) is upgraded by hand. How it works: [host-services.md](host-services.md#upgrade-service). Upgrade now works only from home (as for other network changes).

By hand, installed with `install.sh`: run the same `curl ... | sudo bash` command again. In any checkout:

```bash
cd <checkout>
git pull
sudo ./setup.sh   # keeps .env; reinstalls and restarts the host units, re-applies the sysctls; rebuilds and starts the default services, the interception layer when it runs, and the safety checker when .env says yes; verifies
```

- Without `setup.sh`, `docker compose up -d --build` does the container half (add `--profile interception` when that layer is in use); re-run the `install` lines for any changed file under `nic-tuning/`, `diagnostic-poller/` or `conntrack-tuning/` and restart the units ([host-services.md](host-services.md#installation-and-updates)).
- An install from before Technitium was added needs nothing new in `.env`: `technitium` makes its own API token and admin password at its first start.
- Database schema changes apply automatically when the new images start (`db.init_db()` runs in the proxy entrypoint, the dashboard and the controller). There is no downgrade path in the code: to roll back, return to the older code together with a whole-volume copy (or a dashboard backup) taken before the upgrade.
- **Rebuild `proxy`, `dashboard` and `controller` together.** They share the encrypted form of the stored secrets (the YouTube key, the alert keys, ...); an image from before internal #176 reads it as garbage. Before rolling back to such an image, run `docker compose exec dashboard python3 stored_secrets.py decrypt`. [Stored secrets and first-run passwords](../security/stored-secrets.md) has the upgrade steps.
- If `dashboard/requirements.txt`, `spa/package.json` or `spa/yarn.lock` changed, the dashboard build fetches packages again; otherwise the Docker layer cache makes rebuilds quick. Old build cache can be cleared with `docker builder prune` (cache only, never volumes).
- **Rebuild the DNS server with the controller and the dashboard when the filter-list format changes.** The controller writes the filter lists' rules files and `policy.json`, and the DNS App inside the `technitium` image reads them; rule options (rules file v2, `own`, `rewrite_scope` and `client_refs` in `policy.json`) changed both sides together, so such an upgrade rebuilds `proxy`, `dashboard`, `controller`, `technitium` and `technitium-builder` in one `docker compose --profile interception up -d --build`. Until the controller has compiled every list again, the DNS App still reads the older rules files (v1); a DNS App older than the policy refuses it and keeps its last policy, which Health shows.
- **Moving from AdGuard.** A 1.0.x box (AdGuard Home) upgrades straight to the current version the usual way. Settings made in AdGuard's own screens don't carry over, so note them first: [Moving from AdGuard](#moving-from-adguard).
- **A Technitium release chosen on the box** survives OptiGate updates. When an update changes the OptiGate DNS App, the bundled release runs until the controller has the App rebuilt for the chosen one (minutes), then it switches back by itself ([technitium.md](technitium.md#technitium-versions)).

## Moving from AdGuard

OptiGate 1.0.x answered devices' DNS with AdGuard Home; later versions use Technitium DNS Server with OptiGate's DNS App. A 1.0.x box upgrades straight to the current version, as any upgrade (above): `install.sh` again, or `git pull` and `sudo ./setup.sh`. What the upgrade does:

- **OptiGate's own settings carry over:** people, devices, groups, categories, schedules, approvals, sites, Activity and the stored secrets. The database is upgraded at the first start of the new images.
- **Devices move to the new DNS server by themselves.** The interception layer is rebuilt with the rest, and `nftables-manager` then sends devices' DNS to `DNS_PORT` (5356) instead of AdGuard's 5354. A box whose interception layer is stopped moves when it is started again.
- **Ads, trackers and malware** are blocked by OptiGate's own filter lists, on by default (Rules → Filters → Filter lists): the AdGuard DNS filter and the uBlock Origin lists 1.0 added to AdGuard.
- **AdGuard's container is removed** by `setup.sh` once the new containers are up ("Removing the AdGuard Home container left from OptiGate 1.0"). Its two volumes, with AdGuard's saved settings, stay until you delete them (below).
- **What was set in AdGuard's own admin screens does not carry over.** OptiGate 1.0 managed AdGuard's rules itself, so most households have nothing there. If you changed anything in AdGuard's screens (port 3000), note it before upgrading, or read it afterwards from `AdGuardHome.yaml` on AdGuard's volume (below), and set it again here:

| In AdGuard Home | Key in `AdGuardHome.yaml` | Set it again in OptiGate |
|---|---|---|
| Custom filtering rules | `user_rules` | Rules → Filters → Custom rules (same syntax) |
| Extra blocklists and allowlists | `filters`, `whitelist_filters` | Rules → Filters → Filter lists |
| DNS rewrites | `filtering.rewrites` | System → Network → Local DNS names |
| Safe search per engine | `filtering.safe_search` | Rules → Filters → SafeSearch |
| Upstream DNS servers | `dns.upstream_dns` | Rules → Filters → DNS resolver |
| Blocked services | `filtering.blocked_services` | Categories → Services |
| Clients, allowed and disallowed clients | `clients`, `dns.allowed_clients`, `dns.disallowed_clients` | Devices and People (no per-client DNS settings) |

To read the file after the upgrade (it holds AdGuard's login hash: delete the copy when done):

```bash
cd <checkout>
project=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' optigate-proxy)
sudo install -m 600 -o "$USER" "$(docker volume inspect -f '{{ .Mountpoint }}' "${project}_optigate_adguard_conf")/AdGuardHome.yaml" ~/AdGuardHome.yaml
```

**Going back to 1.0.x** needs a whole-volume copy or a dashboard backup taken before the upgrade (there is no downgrade path, as for any upgrade). AdGuard's volumes are still there until you delete them, so 1.0.x's AdGuard starts with its old settings.

### AdGuard's leftovers

The current version doesn't mount AdGuard's two volumes, `optigate_adguard_conf` (its settings) and `optigate_adguard_work` (its query log and statistics). Its first start deletes the settings rows AdGuard left in OptiGate's database: AdGuard's address and login, the rewrite pair, Activity back-fill position, and the rows of the move from AdGuard (`db._delete_retired_dns_settings()`, once). Once you have what you need from `AdGuardHome.yaml` and no longer want to go back to 1.0.x, delete the volumes by hand:

```bash
cd <checkout>
project=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' optigate-proxy)
docker volume ls --format '{{.Name}}' | grep -E "^${project}_optigate_adguard_(conf|work)$"
docker volume rm "${project}_optigate_adguard_conf" "${project}_optigate_adguard_work"
docker volume ls --format '{{.Name}}' | grep -c adguard
```

What the commands print:
- The `grep -E` line lists what will be deleted.
- The last line prints `0`.
- If `docker volume rm` says a volume is in use, `docker ps -a --filter volume=<name>` names the container still holding it: AdGuard's old container, which `setup.sh` couldn't remove. Remove it with `docker rm -f <container>` and run `docker volume rm` again.

Then the `.env` lines AdGuard used can go too. Nothing reads them, `ADGUARD_DNS_PORT` included (`DNS_PORT` chooses the DNS port; `setup.sh` already blanked `ADGUARD_PASSWORD`):

```bash
sed -i -E '/^ADGUARD_(URL|USERNAME|PASSWORD|WEB_BIND|DNS_PORT|SKIP_EXTRA_BLOCKLISTS|FILTERS_UPDATE_INTERVAL_HOURS)=/d' .env
```

After this, 1.0.x's AdGuard can't come back with the household's settings: going back to 1.0.x would start it empty.

## Power after an outage

Most mini PCs stay off after a power cut until someone presses the power button. Until then the household's devices are unfiltered, or have no internet if they still send through the box. Everything above the hardware recovers by itself once the machine is on, so the one setting that matters is in the firmware (BIOS/UEFI). Nothing in Docker, systemd or `setup.sh` can change it.

**Set it once, at the box with a keyboard and a screen:**

1. Restart the machine and press the setup key while it starts: usually **Delete**, sometimes **F2** or **Esc**.
2. Find the AC power-loss option. Its name depends on the vendor: **Restore on AC Power Loss**, **AC Power Recovery**, **After Power Failure**, **Power On After Power Fail** or **State After G3**. It is usually under Advanced, Chipset or Power.
3. Choose **Power On** (for State After G3, **S0 State**). Avoid **Last State**: a box shut down during a cut, or one that crashed, would stay off.
4. Save and exit (usually **F4** or **F10**).

On a Beelink Mini S (firmware American Megatrends, version ADLNV105), the option is expected at **Chipset → PCH-IO Configuration → State After G3 → S0 State**, the usual place on these boards. Not yet confirmed on the box.

**Check it.** Shut the box down from its own console (`sudo poweroff`), unplug it for ten seconds, and plug it back in. It should start by itself. A few minutes later the dashboard opens, its Health page is green, and a filtered device's blocked site is blocked again. `uptime -s` on the box shows the new start time.

**What recovers by itself once it is on:**

- Every container has `restart: unless-stopped`, including the interception profile, and the host units start at boot ([host-services.md](host-services.md)).
- **If the box starts before the router**, the controller's first generations are rejected because the gateway doesn't answer (`gateway_unverified`, see [interception.md](interception.md)). Devices stay on the router directly, online but unfiltered, and each cycle tries again until the router answers.
- The controller's gateway keepalive keeps the box's own neighbour entry for the router fresh. Without it, a box that had just restarted could forward nothing for devices it intercepts until something made it ask for the router.

**A UPS is optional.** A small one rides through short cuts and lets the machine shut down cleanly on long ones, which protects the database. Short of that, the setting above is what brings the box back.

## Backup and restore

### The dashboard backup

| | Classic interface | New admin app | API |
|---|---|---|---|
| Download | the old link (`GET /settings/backup/download`) redirects to the admin app | System → Backup (`/app/settings/backup`) | `POST /api/v1/settings/backup` |
| Restore | "Restore from a backup file" (`POST /settings/backup/restore`, fields `backup_file`, `backup_passphrase`) | same page | `POST /api/v1/settings/backup/restore/preview`, then `POST /api/v1/settings/backup/restore` (fields `backup_file`, `passphrase`, `preview_token`, `admin_password`) |

Both interfaces call `services/settings_backup.py` `BackupExport.zip()` and `services/settings_restore.py` `BackupRestore.restore()`; the API is described in [dashboard/api.md](../dashboard/api.md).

**Two kinds.** A **full backup** (`optigate-backup-<YYYYMMDDTHHMMSSZ>.zip`) asks for a passphrase of at least 12 characters and is what moving to new hardware needs. A **configuration-only backup** (`optigate-config-only-<stamp>.zip`) has no secrets. Both ask for the admin password again and are recorded on the Events page; so does a restore. Details and the file format: [Backup secrets and encryption](../security/backup-encryption.md).

**The file** contains:

| Member | Content |
|---|---|
| `config.json` | `common/backup.py` `export_config()`: `format_version` (currently 19), a `settings` object without the stored secrets (the YouTube API key, the alert keys, ...), one list of row objects per table, and a `secrets` note of which secrets exist |
| `secrets.enc` (full backup only) | The stored secrets (the YouTube API key, the alert keys, ...) and the CA pair, encrypted with AES-256-GCM under a key derived from the passphrase |

OptiGate never stores the passphrase: without it the secrets in a full backup cannot be recovered. Either kind still holds every login's password hash and the whole household configuration, so keep the file private. A backup made by OptiGate 1.0.x holds its secrets in plain text; it still restores, with a warning to replace it.

**Included:** the settings in `SETTINGS_ALLOWLIST`; the tables `users`, `groups`, `devices`, `domains`, `categories`, `schedules` and their children (`user_domains`, `domain_paths`, `user_shows`, `group_domains`, `device_domains`, `category_overrides`, `category_users`, `category_groups`, `category_devices`, `schedule_windows`, `schedule_categories`, `schedule_users`, `schedule_groups`, `schedule_devices`, `schedule_overrides`); `category_domains` rows with `source='manual'`; Global Always Allow (`allowlist_groups`, `adguard_allowlist` and their six scope tables); YouTube approvals (`yt_channels`, directly approved `yt_videos` rows, six scope tables) and the block list `yt_blocked`.

**Excluded, by design:** subscription-sourced `category_domains` (re-fetched from each category's `subscription_url`), every table in `EXCLUDED_TABLES` (history such as `access_log` and `system_events`, network-observed state such as `device_bindings`, caches, live sessions, YouTube watch and search state) and every key in `EXCLUDED_SETTINGS` (for example `secret_key`, live pause state, sync status). `tests/test_backup.py::test_every_table_is_backed_up_or_deliberately_excluded` and `::test_every_setting_is_backed_up_or_deliberately_excluded` fail when a new table or setting is in neither list. Also not in the zip: `.env`, the host units, AdGuard's leftover volumes, sni-router's lists (the controller rebuilds them), Technitium's volumes and the dashboard's HTTPS certificate (reissued).

**Restore** (cap 50 MB, `BACKUP_UPLOAD_MAX_BYTES`):

1. The zip must contain `config.json`; it is validated before anything is written: `format_version` 1 to 19 (older files are converted: version 1/2 schedules get their single window moved into `schedule_windows`), every required section present, schedule time zones and window times valid, and every column name a real column of its table. A refusal changes nothing.
2. In one transaction, the six root tables are deleted (children cascade) and every section is reinserted with its original row ids. Sections an older file lacks (Global Always Allow before version 2, YouTube approvals before version 4, the block list before version 5) keep their current content, with their per-person grants re-attached by username, group name or MAC. Kids' favorites, the items they hid from their own Watch page and their YouTube requests hang from a user or device, so any restore clears the current ones; only a version 6 or later file brings its own back. Settings are upserted only for allowlisted keys; others are untouched. Device bindings are re-linked to the restored devices by MAC (`db.relink_orphaned_bindings()`).
3. A full backup's `secrets.enc` is decrypted before anything is written; a missing or wrong passphrase restores nothing. Its CA pair is validated like an upload. A bad pair skips only the CA (the rest is restored, with a warning); the same pair as installed changes nothing; a different pair is swapped in with the old one kept as timestamped `.bak` files, and the notice asks for `docker compose restart proxy` and a re-trust on every device. A configuration-only backup leaves the CA and the stored secrets as they are.
4. If the admin login changed, every dashboard session ends (`admin_sessions.revoke_all()`).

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

This copies only `optigate_config`; the other volumes are separate. Copy `<project>_optigate_secrets` the same way: it holds the key file without which the stored secrets in that database cannot be read.

## Image builds

Every service image is built locally from this repo by `docker compose build` (or `up --build`); only the base images come from Docker Hub.

| Service | Build context | Base image(s) | Pinned by | Adds |
|---|---|---|---|---|
| `proxy` | repo root | `debian:bookworm-slim`; CA bundle copied from `python:3.12-slim` | index digests; apt packages float with bookworm | `squid-openssl` (never plain `squid`), `openssl`, `python3`, `python3-cryptography` (Debian's, for the stored secrets the helpers read), `ca-certificates`, `libcap2-bin`; `setcap cap_net_admin=+ep /usr/sbin/squid`; `common/*.py`, `proxy/sni_helper.py`, `proxy/authz_helper.py` flat in `/opt/optigate/`; every integration folder in `/opt/optigate/integrations/`; `defaults/seed_defaults.py` and `defaults/ai_sites_seed.py` in `/opt/optigate/defaults/`; `squid.conf.template`; `entrypoint.sh`; `/config` pre-owned by `proxy` |
| `sni-router` | repo root | `debian:bookworm-slim` (+ CA bundle) | index digest; HAProxy is bookworm's package | `haproxy`, `iproute2`, `nftables`, `ca-certificates`; `haproxy.cfg.template`; `entrypoint.sh` |
| `technitium` | repo root | `technitium/dns-server:15.6.0@sha256:1045db38fd2f2e4d9578f9168b7eb4862575469ed0ffc79e03f36bdc772a93b5` | tag and index digest | `technitium/entrypoint.sh`; `technitium/lib/*.sh` in `/opt/optigate/entrypoint-lib/` |
| `technitium-builder` | repo root | `mcr.microsoft.com/dotnet/sdk:10.0@sha256:e70cdb7f80b0348f5cb85f19a8f670fca061f033d57eed12fa003d58b0e06317` | tag and index digest (the plugin stage's) | `technitium/builder/*.sh`, `technitium/versions.json`, the plugin's inputs and `plugin-build-id.sh` |
| `dashboard` | repo root | `node:24-bookworm-slim@sha256:...` (build stage), `python:3.12-slim` (runtime) | both stages by index digest; pip packages by version and SHA-256 (`--require-hashes`) | see below |
| `dashboard-tls` | repo root | `debian:bookworm-slim` (+ CA bundle) | index digest | `haproxy`; `haproxy.cfg`; `entrypoint.sh`; `/tls` owned by `proxy`; `USER proxy` |
| `controller` | repo root | `python:3.12-slim` | index digest; pip packages by version and SHA-256 (`--require-hashes`) | `iproute2`; `pyroute2`, `tzdata`, `cryptography` (with `cffi` and `pycparser`) from `controller/requirements.txt`; `common/*.py` and `controller/*.py` flat in `/app`, `common/data` in `/app/data`, `technitium/versions.json` as `/app/technitium_versions.json`, every integration folder in `/app/integrations/`; `ENTRYPOINT ["python3", "main.py"]` |
| `arp-worker` | `phase3` (`arp-worker/Dockerfile`), for the shared `phase3/gocommon` module | `golang:1.25-bookworm` (build), `debian:bookworm-slim` (runtime) | index digests; Go modules by `go.sum` | Static `pp-arp-worker` (`CGO_ENABLED=0`) |
| `nftables-manager` | `phase3` (`nftables-manager/Dockerfile`), as arp-worker | `golang:1.25-bookworm` (build), `debian:bookworm-slim` (+ CA bundle) | index digests; `go.sum` | Static `pp-nftables-manager`; `nftables` (knftables shells out to `nft`), `conntrack`, `ca-certificates`; runs as root |

### The dashboard image

Stage `spa-build` (`node:24-bookworm-slim`, pinned by index digest):

1. `COREPACK_ENABLE_DOWNLOAD_PROMPT=0`, `CI=1`, `corepack enable`: Corepack runs the exact Yarn pinned (with its sha512) in `spa/package.json` `packageManager`.
2. `COPY spa/package.json spa/yarn.lock spa/.yarnrc.yml spa/.npmrc ./` then `yarn install --immutable`. `.yarnrc.yml` carries the 7-day release-age gate (`npmMinimalAgeGate`) and `enableScripts: false`, so it must be copied before the install. This layer is cached until the lockfile changes.
3. `COPY spa/ ./` (`.dockerignore` keeps the host's `node_modules`, `dist` and test outputs out), then `yarn build`: type-check (`tsc -b`) and Vite bundle of both entries (the admin app and `watch.html`). A type error fails the image build.

Runtime stage (`python:3.12-slim`, Python only, no Node.js):

| Step | Detail |
|---|---|
| `WORKDIR /app`; `pip install --no-cache-dir -r requirements.txt` | `flask`, `waitress`, `tzdata` and the rest, pinned by hash |
| `COPY common/*.py /app/`, `COPY common/data /app/data` | Shared modules flat next to the app (bare imports such as `import db`), plus `oui_prefixes.tsv` and `v2fly_category_catalog.tsv` |
| `COPY dashboard/<module>.py ... /app/` | An explicit list, not a glob: `dashboard.py`, `ca_download.py`, `kids_front.py`, `kids_page.py`, `managed_api.py`, `block_page_server.py`, `captive_portal_server.py`, `dns_report_sync.py`, `dashboard_tls.py`, `diagnostic_poller_status.py`, `nic_live_recorder.py`, `host_tuning_status.py`, `device_performance.py`, `ipv6_watch.py`, `schedule_coverage.py`, `traffic_counts.py`, `spa_host.py`, `admin_sessions.py`, `watch_page.py`, `landing_page.py`, `alert_sender.py`. `dev_server.py` and `e2e_server.py` are deliberately left out |
| `COPY dashboard/services /app/services`, `dashboard/webapi /app/webapi`, `dashboard/static /app/static` | The service layer, the JSON API and static assets |
| `COPY --from=spa-build /spa/dist /app/spa_dist` | The built SPA; `spa_host.py` serves it at `/app/` and answers 503 if it is missing |
| apt `libcap2-bin openssl`; `setcap cap_net_bind_service=+ep` on the real `python3` binary | `openssl` backs CA regenerate/validate and TLS issuance; the file capability lets the non-root process bind port 80 |
| `chown -R proxy:proxy /config /tls /app`; `USER proxy`; `EXPOSE 8788 80 3131`; `CMD ["python3", "dashboard.py"]` | Runs as uid 13 |

### Build hygiene shared by every image

- **apt over HTTPS.** Every Debian-based Dockerfile rewrites `/etc/apt/sources.list.d/debian.sources` from `http://deb.debian.org` to `https://` before `apt-get update`; plain-HTTP fetches were corrupted on one build host's network path. `debian:bookworm-slim` ships no CA bundle, so those images first `COPY --from=python:3.12-slim@sha256:... /etc/ssl/certs/ca-certificates.crt` (pinned by digest like every base image; a plain copy of a standard root bundle; the `ca-certificates` package then manages it).
- **Build context.** `.dockerignore` keeps `.git`, `.github`, `.claude`, `.env`, caches, `docs`, `tests` and every SPA output out of the repo-root context, so `.env`'s passwords never reach the build daemon. The Go images build from their module directories, which have no `.dockerignore`.
- **Line endings.** `.gitattributes` forces LF for `*.sh`, `*.py`, `*.service`, `*.template`, every `Dockerfile`, `docker-compose.yml` and `.env.example`, so a Windows checkout still builds working images (a CRLF entrypoint fails with "bad interpreter").

## Continuous integration

`.github/workflows/tests.yml` runs on pushes to `main` and on pull requests (on GitHub-hosted or self-hosted runners, chosen by the repository variable `CI_RUNNER`), with every action pinned to a commit SHA: `pytest` (Python 3.12, `pytest -v`, including `setup.sh` run against fake system commands), `go` (`gofmt`, `go vet`, `go test` for both Go modules), `dotnet` (the DNS plugin's C# tests: `dotnet test dns-plugin/OptiGate.Dns.sln`), `shell` (`bash -n` on `setup.sh`, every `*/entrypoint.sh`, `nic-tuning/*.sh`, `diagnostic-poller/*.sh`, `.github/self-hosted-runner/*.sh`, `dns-plugin/tools/*.sh` and `technitium/builder/*.sh`), `spa` (lint, format check, typecheck, coverage thresholds, build) and `e2e` (Playwright with axe against the built SPA and `dashboard/e2e_server.py`). No job builds or runs a Docker image; containers, Squid and real networking are verified by hand on a disposable VM before the real box. Details: [testing/overview.md](../testing/overview.md).

## Gotchas

- **A blank `LOCAL_NETWORK` in `.env` does not disable the LAN range.** Compose's `${LOCAL_NETWORK:-192.168.1.0/24}` and the proxy entrypoint's own `${LOCAL_NETWORK:-...}` both turn an empty value into the default, so `setup.sh`'s `none` answer still seeds `192.168.1.0/24`. Clear the range in Settings instead. No test.
- **Most identity variables are read once.** `DASHBOARD_USER`, `DASHBOARD_PASSWORD`, `LOCAL_NETWORK` and `HOUSEHOLD_TIME_ZONE` only seed the database; later `.env` edits are ignored. Change them in Settings. The password is removed from `.env` by `setup.sh` for that reason (`tests/test_setup_script.py::test_first_run_passwords_are_removed_once_the_dashboard_has_stored_them`).
- **Recreating nftables-manager pauses every intercepted device.** Its SIGTERM deletes the whole `optigate` table, and the new container builds it again within a poll or two. Recreate it with an image built from the same checkout: an image whose flags don't match compose exits at start, with the table already gone. No test.
- **Technitium's `DNS_SERVER_*` settings and `TECHNITIUM_API_PORT` are read at its first start.** Later `.env` edits don't move the API port; see [technitium.md](technitium.md#gotchas). No test.
- **`docker compose restart` does not apply `.env` changes.** It restarts the existing containers with their old configuration; `docker compose up -d` recreates the ones whose configuration changed. No test.
- **A plain `docker compose up -d --build` never touches the interception services.** The controller image also copies `common/*.py`, so after a manual upgrade run `docker compose --profile interception up -d --build` or it keeps running old code. `setup.sh` does this itself when the layer is running, and only builds the images when it is stopped. `tests/test_setup_script.py::test_a_running_interception_layer_is_rebuilt_with_the_rest`, `::test_a_stopped_interception_layer_gets_new_images_and_stays_stopped`.
- **Rebuilding the dashboard after a `common/` change restarts Squid too.** See [Compose operations](#compose-operations); use `--no-deps` when a live Squid restart is not acceptable. No test.
- **`docker compose down -v` destroys the CA.** Every bump device would then need a new CA trusted and all configuration is gone; download a backup first. No test.
- **A backup is still private, and its passphrase is not recoverable.** Secrets are encrypted in a full backup and absent from a configuration-only one, but both hold password hashes and the whole configuration. `tests/test_api_settings.py::test_a_full_backup_holds_its_secrets_only_encrypted` and `::test_a_configuration_only_backup_has_no_secrets_at_all` scan the zips for plain secrets.
- **A restored or replaced CA is not used until `docker compose restart proxy`.** Squid reads its certificate only at startup, and every device must re-trust the new one. `tests/test_api_settings.py::test_restore_with_a_bad_ca_restores_the_rest`, `::test_restore_with_the_same_ca_says_unchanged`.
- **A new top-level `dashboard/*.py` module must be added to `dashboard/Dockerfile`'s COPY line.** The image is flat and copies modules by name; a missing one only shows up as a crash-looping container. `tests/test_dashboard_dockerfile.py::test_every_local_dashboard_module_that_is_imported_is_copied_into_the_image`, `tests/test_host_tuning_status.py::test_dashboard_dockerfile_copies_every_dashboard_module_the_app_imports`.
- **The Node build stage is pinned by digest on purpose.** A moved tag cannot change what gets built; update the digest deliberately. `tests/test_dashboard_dockerfile.py::test_the_node_build_image_is_pinned_by_digest`, `::test_the_age_gate_and_script_block_travel_into_the_build`.
- **`CAPTIVE_PORTAL_DISABLED`, `CA_ORG` and `CA_COMMON_NAME` in `.env` have no effect.** The code reads them but `docker-compose.yml` does not pass them to any container. No test.
- **Running `sudo ./setup.sh` on a fresh checkout leaves `.env` owned by root with mode 600.** Later `docker compose` commands must run as root too, or `.env` must be handed to the deploy account. No test.
- **`.env` never enters a build context.** Keep it in `.dockerignore`. `tests/test_dashboard_dockerfile.py::test_secrets_and_host_build_outputs_never_enter_the_build_context`.
