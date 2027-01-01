# Technitium DNS Server

The `technitium` service: Technitium DNS Server with the OptiGate DNS App, the DNS server for every intercepted device and for the box itself. Covers the image, the secrets and first-start setup its entrypoint handles, the ports and volumes, the settings the controller enforces, the upstream resolver choice, the API client, how its API is kept private to OptiGate, and how to reach its console. Read it before touching `technitium/`, the `technitium` service in `docker-compose.yml`, `common/dns_layout.py`, `common/technitium_client.py`, `common/dns_resolver.py` or `controller/technitium_sync.py`.

**Source:** `technitium/Dockerfile`, `technitium/entrypoint.sh`, `technitium/lib/*.sh`, the `technitium` service in `docker-compose.yml`, `common/dns_layout.py`, `common/technitium_client.py`, `common/dns_resolver.py`, `controller/technitium_sync.py`, the Technitium part of `.env.example`, `localnet_guard` in `sni-router/entrypoint.sh`.
**Related:** [overview.md](overview.md), [../backend/controller.md](../backend/controller.md#technitium-sync), [interception.md](interception.md), [sni-router.md](sni-router.md), [deployment.md](deployment.md), [../security/overview.md](../security/overview.md)

## At a glance

- Container `optigate-technitium`: `technitium/dns-server:15.6.0` pinned by index digest, plus OptiGate's entrypoint.
  - Root with `cap_drop: ALL` plus `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `NET_BIND_SERVICE`; `no-new-privileges`; `network_mode: host`.
  - A base service: `docker compose up -d` starts it.
- A box-only listener on `127.0.0.153:53` (UDP and TCP, `dns_layout.BOX_RESOLVER`) is Squid's and `common/destination_check.py`'s resolver. Lookups from the box are never filtered, and they share the cache the devices fill ([proxy.md](proxy.md#dns-resolution)).
- DNS on `0.0.0.0:${DNS_PORT}` (default 5356, UDP and TCP). With the interception profile running, nftables-manager redirects every filtered device's DNS and DNS-over-TLS here, and tunnel-manager sends away devices' DNS here (see "How devices reach it"). There is no second DNS server to fall back to.
- Web console and HTTP API on `127.0.0.1:${TECHNITIUM_API_PORT}` (default 5380) only.
  - Technitium starts with `--stop-if-bind-fails`, so a busy port stops it instead of moving the API to `0.0.0.0`.
  - sni-router's `localnet_guard` drops LAN packets addressed to the box on that port.
- **No secret in `.env` or compose**. The entrypoint makes both:
  - the API token OptiGate uses, `/auth/api-token` on `optigate_technitium_auth` (64 lowercase hex characters, mode 0440, `root:13`);
  - the admin password, `/etc/dns/optigate-admin-password` on `optigate_technitium` (mode 0400, root).
- Technitium loads the token as a static session at every start; there is no login step.
- With the interception profile, `controller/technitium_sync.py` keeps Technitium's settings equal to OptiGate's every 60 s. A change made in the console lasts at most a minute, and an API found listening beyond `127.0.0.1` is set back and reported as a `dns_server` event. The controller reads the token from `/auth/api-token` (mounted read-only), never from its environment.
- The first start runs Technitium once in the background to apply the settings no environment variable covers, then starts it for real. A marker file records that this worked.
- Settings:
  - built-in blocking off;
  - forwarding to Quad9 over DNS-over-HTTPS (`https://dns10.quad9.net/dns-query (9.9.9.10)`);
  - recursion only for private networks;
  - query logging off;
  - statistics kept 30 days;
  - a 100,000-entry cache, saved across restarts.
- Volumes:
  - `optigate_technitium` (`/etc/dns`): Technitium's own configuration, statistics and apps, and the admin password;
  - `optigate_dns` (`/config/dns`): OptiGate's DNS policy files, laid out in `common/dns_layout.py`;
  - `optigate_technitium_auth` (`/auth`): the API token. The controller and the dashboard mount it read-only;
  - `optigate_technitium_versions` (`/opt/technitium/versions`): the Technitium releases built on this box, the sealed copies that run and the switch state (see "Technitium versions").

  Never `optigate_config` or `optigate_secrets`.
- The release that runs is the admin's choice (System → Network → DNS server version): the bundled 15.6.0 or any release from 15.6.0 on, built on the box by `technitium-builder`. A failed switch rolls back by itself; see "Technitium versions".
- Docker healthcheck: the OptiGate plugin's probe (a TXT query for `optigate-probe.home.arpa` from the box) every 30 s; healthy only once a policy is loaded (see "Health check and watchdog").

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Move the box's own resolver | `BOX_RESOLVER` in `common/dns_layout.py` | `bootstrap()` in `technitium/lib/bootstrap.sh`; `tests/test_destination_check.py`, `tests/test_technitium_service.py`, `tests/test_controller_technitium_sync.py`. Keep port 53: Squid's `dns_nameservers` takes no port |
| Upgrade Technitium | `FROM` in `technitium/Dockerfile` (tag and digest together) | re-check, in that release: the `/api/settings/get` key names, `DockerEnvironmentVariables.md`, `--stop-if-bind-fails` in `DnsServerApp/Program.cs` and when static sessions load (`AuthManager.cs`); `tests/test_technitium_service.py::test_the_image_is_pinned_by_tag_and_digest`; in `dns-plugin/tools/fetch-technitium-refs.sh`, `VERSION`, `ARCHIVE_SHA256` and the two release commits (`tests/test_technitium_pins.py`); `technitium/versions.json` (`bundled` and that release's line) and `ENV TECHNITIUM_BUNDLED_VERSION` in `technitium/Dockerfile` (`tests/test_technitium_pins.py`) |
| Vouch for a release (its checksum and commits) | a line in `releases` of `technitium/versions.json`: the SHA-256 technitium.com lists, the DnsServer `v<version>` and TechnitiumLibrary `dns-server-v<version>` commits | `tests/test_technitium_pins.py` |
| Change the oldest release offered | `floor` in `technitium/versions.json` (the owner's: 15.6.0) | `tests/test_technitium_pins.py`; the builder refuses anything older |
| Change how a switch is checked, timed or rolled back | `SwitchStage`, `BuildStage` and `PostSwitchCheck` in `controller/technitium_switch.py`; `begin_switch`, `trial_passed`, `roll_back` in `technitium/lib/switch.sh` | `tests/test_controller_technitium_versions.py`, `tests/test_technitium_version_switch.py` |
| Change how a release is built | `technitium/builder/build-version.sh` | `tests/test_technitium_builder.py` |
| Change a first-start setting | the `technitium` service's `environment:` (settings Technitium reads from variables) or `bootstrap()` in `technitium/lib/bootstrap.sh` (settings with no variable) | existing installs keep the old value; `tests/test_technitium_service.py` |
| Change the API or DNS port | `TECHNITIUM_API_PORT` or `DNS_PORT` in `.env`, before the first start | see Gotchas for existing installs; sni-router reads `TECHNITIUM_API_PORT` too |
| Change what lives on `/config/dns` | `common/dns_layout.py` | `prepare_dns_dir()` in `technitium/lib/secrets.sh`; `tests/test_technitium_service.py::test_dns_layout_holds_the_shared_contract_values` |
| Change how the secrets are made or kept | `ensure_api_token()`, `ensure_admin_password()` and `write_secret()` in `technitium/lib/secrets.sh`; `DEFAULT_API_TOKEN_FILE` in `common/dns_layout.py` | `tests/test_technitium_service.py` (the secret tests run those functions); [../security/overview.md](../security/overview.md#secrets-inventory) |
| Add or change an enforced setting | `FIXED_SETTINGS` or `DesiredTechnitiumSettings.params()` in `controller/technitium_sync.py` | check the key's shape in `/api/settings/get` and how `SettingsDiff` compares it; `tests/test_controller_technitium_sync.py::test_desired_settings_from_the_defaults`; the table below |
| Change the resolver choices or the accepted forwarder forms | `common/dns_resolver.py` | `tests/test_dns_resolver.py`; the forms table below |
| Add a call to Technitium's API, or change how the client reads the token | `common/technitium_client.py` | `tests/test_technitium_client.py` |
| Change the plugin build | `technitium/Dockerfile` stage `plugin-build` | `tests/test_technitium_pins.py` |
| Change the watchdog or healthcheck | `technitium/lib/watchdog.sh`, `docker-compose.yml` | `tests/test_technitium_pins.py`; [../backend/dns-plugin.md](../backend/dns-plugin.md) |
| Change where devices' DNS is redirected | `-dns-redirect-port` (nftables-manager) and `-dns-port` (tunnel-manager), both from `DNS_PORT` in compose | `tests/test_technitium_service.py::test_every_dns_redirect_goes_to_the_port_technitium_listens_on`; [interception.md](interception.md) |
| Change the Technitium-trouble alert | `TroubleAlert` in `controller/technitium_sync.py`; the stored shape in `common/technitium_alert.py` | `tests/test_controller_dns_server_alert.py`; the alert's text is quoted in "The Technitium-trouble alert" |
| Change the LAN drop rule for the API | `localnet_guard` in `sni-router/entrypoint.sh` | `tests/test_haproxy_conf_regressions.py::test_entrypoint_drops_lan_packets_addressed_to_technitiums_api_port`; [sni-router.md](sni-router.md) |

## Container

| Setting | Value |
|---|---|
| Image | `technitium/dns-server:15.6.0@sha256:1045db38fd2f2e4d9578f9168b7eb4862575469ed0ffc79e03f36bdc772a93b5` (Ubuntu 24.04, .NET 10 runtime, `curl` and `dig` included); `ENTRYPOINT ["/entrypoint.sh"]` |
| Program | `/usr/bin/dotnet /opt/technitium/dns/DnsServerApp.dll /etc/dns --stop-if-bind-fails`; another selected release runs from its sealed copy, `/opt/technitium/versions/active/<version>/app/DnsServerApp.dll` ("Technitium versions") |
| Logs | `docker compose logs technitium`: the entrypoint's lines, and Technitium's own once the controller has set `loggingType=Console` (interception profile). Before that, and without the profile, Technitium writes its own log to `/var/log/technitium/dns/<date>.log` inside the container. The image creates that folder, because Technitium's log clean-up lists it about a minute after each start even when logging to the console (without it: a `DirectoryNotFoundException` in the log). |
| Restart policy | `unless-stopped`. A bind failure makes the program exit with status 0, and this policy restarts it anyway. |
| Capabilities | `CHOWN`, `FOWNER`, `DAC_OVERRIDE` (the entrypoint's work on `/config/dns`, `/auth` and the secret files); `NET_BIND_SERVICE` (a DNS port below 1024) |

| Port | Bind | Purpose |
|---|---|---|
| `DNS_PORT` (5356) | `0.0.0.0`, UDP and TCP | Every intercepted device's DNS: the redirect target (`-dns-redirect-port`) |
| 53 | `127.0.0.153`, UDP and TCP | The box's own resolver: Squid's `dns_nameservers` and `common/destination_check.py` while Technitium answers the devices. Loopback only; lookups from the box are unfiltered. |
| `TECHNITIUM_API_PORT` (5380) | `127.0.0.1` | Web console and HTTP API; OptiGate only |

| Variable (compose) | Value | Read |
|---|---|---|
| `DNS_SERVER_DOMAIN` | `optigate-dns` | first start only |
| `DNS_SERVER_WEB_SERVICE_LOCAL_ADDRESSES` | `127.0.0.1` | first start only |
| `DNS_SERVER_WEB_SERVICE_HTTP_PORT` | `TECHNITIUM_API_PORT` | first start only |
| `DNS_SERVER_RECURSION` | `AllowOnlyForPrivateNetworks` | first start only |
| `DNS_SERVER_ENABLE_BLOCKING`, `DNS_SERVER_ALLOW_TXT_BLOCKING_REPORT` | `false` | first start only |
| `DNS_SERVER_FORWARDERS`, `DNS_SERVER_FORWARDER_PROTOCOL` | `https://dns10.quad9.net/dns-query (9.9.9.10)`, `Https` | first start only |
| `DNS_SERVER_STATS_MAX_STAT_FILE_DAYS` | `30` | first start only |
| `DNS_PORT`, `TECHNITIUM_API_PORT` | from `.env` | the entrypoint |

Two more variables reach Technitium only from the entrypoint, never from compose: `DNS_SERVER_ADMIN_PASSWORD` (the bootstrap start only) and `DNS_SERVER_AUTH_STATIC_SESSIONS=admin:<token>` (the real start, set on that command only, never exported, so the watchdog and its `dig` never see it). Neither shows in `docker inspect`; inside the container only root can read a process's environment.

## Every start

`technitium/entrypoint.sh` runs under `/bin/sh` with `set -eu`. It holds the settings and the start order; its functions are in `technitium/lib/`, one file per role (`common`, `shared` with the builder, `versions`, `switch`, `watchdog`, `secrets`, `bootstrap`), copied root-owned to `/opt/optigate/entrypoint-lib/` and sourced at start:

1. `check_ports`: `DNS_PORT` and `TECHNITIUM_API_PORT` must be numbers.
2. `prepare_dns_dir`:
   - `/config/dns` and `/config/dns/sets` are set to `0755 root:root`;
   - `/config/dns/events` and `/config/dns/counts` are set to `2775 root:13`, because the dashboard (uid 13) deletes the event and count files it has read.
3. `ensure_api_token`: `/auth` is created if missing and set to `0750 root:13`, and temporary files a crashed write left are removed. A missing token file gets a new token (that is how the token is rotated); a damaged one is replaced and logged. A good one is kept.
4. `install_plugin`: the image's plugin replaces `/etc/dns/apps/OptiGate/` (see "Plugin install"), before any start of Technitium.
5. The first-start setup below, unless `/etc/dns/.optigate-bootstrapped` exists.
6. `run_with_watchdog`: `/usr/bin/dotnet /opt/technitium/dns/DnsServerApp.dll /etc/dns --stop-if-bind-fails` in the background, with `DNS_SERVER_AUTH_STATIC_SESSIONS=admin:<token>` on that command only, and the watchdog beside it (see "Health check and watchdog"). The script stays in front: it forwards TERM and INT to the server and exits 1 when the watchdog stopped it.

Between steps 3 and 4, `prepare_versions` and `select_version` choose the release this start runs (the bundled one, or the selected release's sealed copy; see "Technitium versions"), and `install_plugin` copies that release's OptiGate DNS App into `/etc/dns/apps/OptiGate`. The watchdog of step 6 also takes the controller's switch requests, and the start line in step 6 is the only one a switch or a rollback uses.

Secret files are written under a temporary name and renamed into place (a failed step removes the temporary copy), with a `umask` of 077 set only in a subshell: Technitium inherits the script's own umask, and the files it writes on `/config/dns` must stay readable to the dashboard.

## First start

Three things make this setup necessary:
- Technitium reads its `DNS_SERVER_*` variables only while its config files don't exist.
- It loads static API tokens only when `auth.config` already exists.
- The DNS listener (`dnsServerLocalEndPoints`) has no variable at all.

So `bootstrap()`:

1. Makes the admin password (`ensure_admin_password`) unless `/etc/dns/optigate-admin-password` already holds one, so a repeated first start uses the same one.
2. Starts Technitium in the background without `--stop-if-bind-fails`, with `DNS_SERVER_ADMIN_PASSWORD` in that process's environment only. On this run it listens on its default `0.0.0.0:53`, which `systemd-resolved` may hold.
3. Waits up to 90 s for `/api/status` to answer `"status":"ok"`.
4. Logs in as `admin` (`POST /api/user/login`). The password reaches `curl` on stdin, never on its command line.
5. Sends `POST /api/settings/set` with:
   - `dnsServerLocalEndPoints=0.0.0.0:<DNS_PORT>,127.0.0.153:53`;
   - `dnsAppsEnableAutomaticUpdate=false`, `dnsServerEnableCheckForUpdate=false`;
   - `logQueries=false`;
   - `saveCache=true`, `cacheMaximumEntries=100000`;
   - `eDnsClientSubnet=false`.
6. Logs out (`POST /api/user/logout`).
7. Stops Technitium with TERM. Having to KILL it after 30 s counts as a failure.
8. Writes `/etc/dns/.optigate-bootstrapped`, holding a UTC timestamp.

Every reply is checked for `"status":"ok"`, because Technitium answers errors with HTTP 200. Any failure exits 1 without writing the marker, so the next container start tries again. Secrets never reach the log or a command line.

## Keeping the API private

Only OptiGate may reach the console and API, because they can change every DNS answer:

- The web service binds `127.0.0.1` only (`DNS_SERVER_WEB_SERVICE_LOCAL_ADDRESSES`).
- `--stop-if-bind-fails`: without it, Technitium falls back to `0.0.0.0` when it can't bind its configured address. With it, startup fails instead.
- sni-router's `localnet_guard` chain drops every non-loopback packet addressed to the box on `TECHNITIUM_API_PORT` (`iif != "lo" fib daddr type local tcp dport <port> counter drop`). That keeps the API private even if it were bound more widely. It runs whether or not the interception profile does.
- The token lives only in `/auth/api-token` and in Technitium's own process. Only Technitium mounts that volume read-write; the controller and the dashboard mount it read-only, and the proxy never does.
- With the interception profile, the controller checks the `webServiceLocalAddresses` setting and the address actually listening every cycle, sets the setting back to `127.0.0.1`, and reports either finding (below).

## Settings OptiGate enforces

`controller/technitium_sync.py` runs with the interception profile. Every `--technitium-interval` (60 s) it reads `/api/settings/get` and sends `/api/settings/set` with only the keys that differ.

| Setting | Value | Why |
|---|---|---|
| `dnsServerLocalEndPoints` | `0.0.0.0:<DNS_PORT>`, `127.0.0.153:53` | the listener devices use, and the box-only listener Squid and `common/destination_check.py` ask (`dns_layout.BOX_RESOLVER`) |
| `webServiceLocalAddresses` | `127.0.0.1` | the API is OptiGate's only |
| `webServiceHttpPort` | the port of `--technitium-url` (`TECHNITIUM_API_PORT`) | where OptiGate reaches the API |
| `webServiceEnableTls` | `false` | loopback only; no certificate to manage |
| `enableDnsOverHttp`, `enableDnsOverTls`, `enableDnsOverHttps`, `enableDnsOverHttp3`, `enableDnsOverQuic`, `enableDnsOverUdpProxy`, `enableDnsOverTcpProxy` | `false` | no encrypted DNS is served to devices; each extra listener would be a way around the policy |
| `recursion` | `AllowOnlyForPrivateNetworks` | never an open resolver |
| `enableBlocking`, `allowTxtBlockingReport`, `blockListUrls` | `false`, `false`, none | OptiGate decides every block itself; built-in allow lists would override it |
| `forwarders`, `forwarderProtocol` | from the resolver settings below; `false` when resolving recursively | the admin's upstream choice |
| `dnssecValidation` | `dns_dnssec_validation` (default on) | the admin's choice |
| `eDnsClientSubnet` | `false` | the household's subnet is never sent upstream |
| `qnameMinimization` | `true` | each upstream step sees only what it needs |
| `serveStale` | `true` | expired answers keep working while the upstream is down |
| `saveCache`, `cacheMaximumEntries` | `true`, `100000` | a warm cache after a restart, with room for a household |
| `logQueries` | `false` | privacy: OptiGate records what it needs itself |
| `loggingType` | `Console` | Technitium's own log lines, including the plugin's (`IDnsServer.WriteLog`), appear in `docker compose logs technitium`. The default `File` hides them inside the container. |
| `maxStatFileDays` | `30` | statistics for Activity's DNS activity section |
| `dnsAppsEnableAutomaticUpdate`, `dnsServerEnableCheckForUpdate` | `false` | updates arrive only with OptiGate's pinned image |
| `qpmPrefixLimitsIPv4`, `qpmPrefixLimitsIPv6` | none (`false`) | no query-rate limits. Technitium's defaults (600 queries a minute per address, 6,000 per /24, averaged over 5 minutes; over the limit, UDP gets truncated or dropped answers) would cut DNS for a busy household or for every device behind a second router. AdGuard Home, which OptiGate ran before, allowed 1000 queries a second per client. Loopback (Squid, `destination_check`) is never limited either way. |

- The first cycle after a fresh install sends `loggingType`, `qpmPrefixLimitsIPv4` and `qpmPrefixLimitsIPv6` once: the first-start setup leaves Technitium's defaults for those three. Every other enforced value already matches.
- The web-service keys go in a last call of their own, because changing them restarts Technitium's web service two seconds after it answers.
- `forwarders` and `forwarderProtocol` always travel together: Technitium reads the protocol only alongside the forwarders, and assumes `Udp` without it.
- A changed listener or optional protocol restarts Technitium's DNS listeners. That happens only when a value really differs.

Each cycle also checks where the API is, two ways, and logs a `dns_server` error event once per distinct finding, then a `recovery` event once the API is back:
- the setting `webServiceLocalAddresses`: anything but exactly `["127.0.0.1"]` is set back ("Technitium's API was listening on ...; set back to 127.0.0.1");
- the addresses actually listening on the API port, from `/proc/net/tcp` and `/proc/net/tcp6` (the controller shares the host's network namespace): a web-service restart that finds its port busy falls back to another address without changing the setting, so resending it would do nothing. The event says to restart Technitium once the port is free ("Technitium's API is listening on ... although it is set to 127.0.0.1; ...").

A failed write of that event never stops the corrective `settings/set`.

A failed cycle (Technitium unreachable, the token refused or missing, a key Technitium doesn't report) writes nothing and records a `technitium_sync` error event; the next cycle tries again. An identical error within 10 minutes isn't recorded again (`system_events.log_event`).

## The upstream resolver

`common/dns_resolver.py` `ResolverSettings`, read every cycle, so a saved change applies within a minute. The admin chooses in Rules → Filters → DNS resolver; `PUT /api/v1/settings/resolver` (`dashboard/services/settings_dns.py` `ResolverCard.update()`) validates through `ResolverSettings` and saves the four settings in one transaction.

| Setting | Values | Default |
|---|---|---|
| `dns_upstream_mode` | `forward` or `recursive` | `forward` |
| `dns_forwarders` | JSON list of forwarders, in the form of their protocol (below) | `["https://dns10.quad9.net/dns-query (9.9.9.10)"]` |
| `dns_forwarder_protocol` | `Https`, `Tls`, `Udp`, `Tcp` or `Quic` | `Https` |
| `dns_dnssec_validation` | `1` or `0` | `1` |

| Protocol | Accepted form | Refused ports |
|---|---|---|
| `Https` | `https://<host>[:<port>]/<path> (<IPv4>)` | 53, 853 |
| `Tls`, `Quic` | `tls://<host>:<port> (<IPv4>)`, `quic://<host>:<port> (<IPv4>)` | 53 |
| `Udp`, `Tcp` | `<IPv4>[:<port>]` (`:53` is dropped) | 853 |

These forms come back from Technitium's settings unchanged; any other form would be rewritten by Technitium and resent every cycle.

A missing or invalid stored value falls back to its default. Forwarders that don't fit the stored protocol fall back, together with the protocol, to Quad9 over DNS-over-HTTPS. Invalid input raises `ResolverSettingsError`, with the codes `settings.resolver.unknown_mode`, `settings.resolver.no_forwarder`, `settings.resolver.bad_forwarder` (param `value`) and `settings.resolver.bad_protocol`.

| Preset (`PRESETS`) | Forwarders | Protocol |
|---|---|---|
| `quad9` (unfiltered `dns10`) | `https://dns10.quad9.net/dns-query (9.9.9.10)`, `https://dns10.quad9.net/dns-query (149.112.112.10)` | `Https` |
| `cloudflare` | `https://cloudflare-dns.com/dns-query (1.1.1.1)`, `https://cloudflare-dns.com/dns-query (1.0.0.1)` | `Https` |
| `google` | `https://dns.google/dns-query (8.8.8.8)`, `https://dns.google/dns-query (8.8.4.4)` | `Https` |

These are the providers' published DNS-over-HTTPS endpoints and IPv4 addresses. A saved choice shows as a preset when every saved forwarder is one of that preset's, so the single default Quad9 forwarder shows as Quad9. `cloudflare-dns.com` and `dns.google` are on the anti-DoH list. That list applies to devices only: Technitium connects to the address in brackets, and its own lookups come from `0.0.0.0`, the box, which is never filtered.

### The backup resolver

AdGuard Home, which OptiGate ran before, had a backup-only upstream (`fallback_dns`); Technitium has none. With two forwarders it either asks both for every lookup (concurrent forwarding) or asks them one at a time ordered by recent speed, so a second forwarder would see everyday lookups. The OptiGate DNS App keeps the backup instead: when Technitium's lookup for a device fails (SERVFAIL), the App asks the backups' servers the same question, all at once, and passes the first completed answer on, still through the protections and the check of CNAME targets ([DNS App, Answer steps](../backend/dns-plugin.md#answer-steps)). Nothing else reaches the backups. The box's own lookups (Squid's, for bumped devices) and the App's SafeSearch and local-alias lookups use the backup too.

The choice is the setting `dns_backup_resolver`: a JSON list of the presets above (always DNS-over-HTTPS), `[]` for none, default `["cloudflare", "google"]`. It is saved with the resolver (`PUT /api/v1/settings/resolver` field `backup`, a list, absent = unchanged; Rules → Filters → DNS resolver → Backup, one checkbox per preset), is backed up, and reaches the App through `policy.json`'s `backup_resolver` (`controller/dns_policy.py`), so it applies within about 11 s while the interception profile runs, and needs no Technitium change. An unknown choice is refused with `settings.resolver.bad_backup`; a damaged stored row reads as the default, never as none; a row in the first, single-value form (`off`, or one preset id) keeps its meaning. The Health page's DNS server card counts `backup_answered` and `backup_failed`.

## The API client

`common/technitium_client.py` `TechnitiumClient(base_url, token_file="/auth/api-token", timeout=5.0)`:
- every call is a form-encoded POST, never through an environment proxy;
- the token is read from `token_file` on the first authenticated call and kept; after an `invalid-token` reply the file is read again, and the call is retried once if it now holds another token (a rotation needs no restart of the reader);
- a missing, unreadable or malformed token file fails closed: no request, `TechnitiumError` with status `missing-token` (`MISSING_TOKEN`);
- the token travels only in the `Authorization: Bearer` header;
- replies are capped at 4 MiB;
- any failure, including a JSON `status` other than `ok`, raises `TechnitiumError` (`.status` is that status, `missing-token`, or `None` without a reply).

Methods: `health_check()` (no token); `get_settings()`; `set_settings(params)`; `get_stats_between(start, end)` (`type=Custom`, UTC); `flush_cache()`; `delete_cached(domain)`.

## The console

For troubleshooting only: OptiGate owns the settings, and with the interception profile a change to any setting in the table above is reverted within a minute.

```bash
ssh -L 5380:127.0.0.1:5380 <user>@<box>                              # then open http://127.0.0.1:5380 and sign in as admin
docker compose exec technitium cat /etc/dns/optigate-admin-password   # on the box, in the checkout: the admin password
```

## Operations

```bash
docker compose up -d --build technitium        # build and start it (a base service)
docker compose logs technitium                 # first-start setup and start messages
docker compose exec technitium sh -c 'tail -n 50 /var/log/technitium/dns/*.log'   # Technitium's own log, before the controller sets loggingType=Console
dig @127.0.0.1 -p 5356 example.com +short      # on the box: is it answering?
curl -s http://127.0.0.1:5380/api/status       # is the API up? ("status":"ok")
```

Rotating the API token: delete the file and restart Technitium. The controller reads the file again when Technitium refuses the old token, so it needs no restart. Technitium keeps static sessions only in memory, read from `DNS_SERVER_AUTH_STATIC_SESSIONS` at each start and never written to `auth.config` (`AuthManager.cs` in 15.6.0: `_staticSessions`, apart from the saved `_sessions`), so the old token stops working at the restart. VM step V13 checks it.

```bash
docker compose exec technitium rm /auth/api-token
docker compose restart technitium              # once section 13 lands, also: dashboard
```

## Image build stages

| Stage | From | What it does |
|---|---|---|
| `technitium` | the pinned official image | the runtime base, and the source of the SDK DLLs the plugin compiles against |
| `plugin-build` | the digest-pinned .NET 10 SDK | copies three DLLs from `technitium` to `/technitium-refs`, publishes `dns-plugin/src/OptiGate.Dns.App` to `/out`, and checks that `/out` holds exactly the plugin's six files (no host DLL may ship) |
| runtime | `technitium` | `/out` → `/opt/optigate/dns-app`, then the entrypoint |

The Technitium pin appears once, here. Builds outside the image take the same version's DLLs from `dns-plugin/tools/fetch-technitium-refs.sh`: Technitium's release archive (SHA-256 checked), or a source build at the release's commits if that fails. `tests/test_technitium_pins.py` fails when the versions differ. Tests don't run in the image build: CI runs them.

## Plugin install

`install_plugin` runs before any start of Technitium, the first-start bootstrap included: it replaces `/etc/dns/apps/OptiGate/` with the image's `/opt/optigate/dns-app/`, so the image is the only source of the plugin and of its `dnsApp.config`. A missing plugin stops the entrypoint with exit 1. Technitium loads it at start, before it opens its DNS listener; the folder name `OptiGate` matches no App Store app, so auto-update never replaces it.

## Health check and watchdog

- **The probe**: a TXT query for `optigate-probe.home.arpa` on `127.0.0.1:${DNS_PORT}`. The plugin answers the box with `"policy=<version>"`, or `"policy=none"` before a policy loads.
- **The compose healthcheck** runs the probe every 30 s (3 retries, start period 60 s) and is healthy only with a 64-hex policy version: unhealthy, by design, until the controller has written a policy, and on a box without the interception profile. Nothing may wait for this service with `condition: service_healthy`.
- **The watchdog** (`watch_plugin`, beside the server): at start-up it probes every second for at most 60 s, and Technitium's first answer decides (the plugin's TXT means loaded, any other answer means not loaded); then every 10 s, and three misses in a row stop it. Either way it logs `OptiGate DNS plugin isn't answering; stopping Technitium so devices get no DNS rather than unfiltered DNS` and stops the server with TERM, then KILL if it hasn't stopped within 30 s (a hanging shutdown would keep answering devices without the plugin); the entrypoint exits 1 and Docker restarts the container.

## Health and statistics

OptiGate judges the DNS server in one place, `common/dns_status.py`, from three inputs: whether Technitium answers `/api/dnsClient/healthCheck` (allowed without a token from loopback), the OptiGate DNS App's `/config/dns/status.json` (fresh when at most 30 s old), and the policy the controller last wrote (setting `dns_policy_version`, with `policy.json`'s modification time as the write time). The problems, worst first:

| Problem | Meaning |
|---|---|
| `unreachable` | the health check failed |
| `status_missing` | the plugin never wrote status.json |
| `status_stale` | status.json is older than 30 s: the plugin or Technitium stopped |
| `policy_error` | a policy.json is there and the plugin refused it (the previous policy stays in force) |
| `no_policy` | the plugin has no policy: devices that ask get SERVFAIL |
| `policy_pending` | the plugin enforces an older version than the controller's newest |

A loaded policy with no `dns_policy_version` to compare it with (a fresh database over an old DNS volume) is not a problem: the controller writes the setting within a cycle.

The three policy problems wait 60 s after the controller writes (`POLICY_GRACE_SECONDS`); the plugin reloads within a second.

- **Controller.** Every `technitium-sync` cycle (60 s) runs `DnsServerWatch` before the settings sync and records a `dns_server` event when a problem appears, changes or clears. Policy problems are ignored for the first minute after the controller starts. A watch that fails (a locked database, say) is logged and never stops that cycle's settings sync. The same problems also drive the Technitium-trouble alert (see "The Technitium-trouble alert").
- **Dashboard.** System → Interception shows the DNS server card (Technitium, the plugin's version and last report, the policy in force, its counters, skipped patterns, lost Report entries) with a link to Activity's DNS activity section; System → Health has the area "DNS server". Without the interception profile the area is `off`: no controller, no policy. Technitium not answering, or a stale status.json, is red even then, because the box resolves through Technitium. `GET /meta`'s summary never asks Technitium; a stopped Technitium reaches the sidebar within 30 s as a stale status.json.
- **Token.** The dashboard reads the token from `/auth/api-token` (`optigate_technitium_auth`, mounted read-only; `TECHNITIUM_API_TOKEN_FILE` overrides the path) in `dashboard/services/technitium.py`, and calls Technitium only while the file holds a usable token. Without one Technitium isn't asked, the card's server line says the token can't be read, and Activity's household card says "not configured"; with the interception profile running the card's state is `token_missing` (amber, after the DNS server's own problems), without it `not_running` as usual. The token never appears in an API response (`tests/test_api_no_secrets.py`).
- **Statistics.** Activity's DNS activity section reads `/api/dashboard/stats/get` (`type=Custom`, `start` and `end` for Activity's period, `utc=true`) on demand for the household-wide part: the top 10 names and blocked names and `cachedEntries`; **Clear DNS cache** calls `/api/cache/flush`. Technitium keeps 30 days (`maxStatFileDays`, `dns_activity.STATS_DAYS`, pinned by a test), so a longer period starts at its oldest day and one that ended before it shows nothing; OptiGate stores none of these. The section's totals, chart and devices are OptiGate's own counts (`traffic_counts`), which follow the chosen person. Technitium's totals differ: they include the box's own lookups and count OptiGate App blocks as blocked.

## How devices reach it

nftables-manager's baseline rules ([interception.md](interception.md)) redirect DNS to `:<DNS_PORT>` by source set:

| Set | Redirected to `:<DNS_PORT>` |
|---|---|
| `authenticated_v4` (bump devices are members too) | udp/53, tcp/53, tcp/853 |
| `unauthenticated_v4` | udp/53, tcp/853 |
| `quarantine_v4` (only when `DASHBOARD_URL` gives the box's address) | udp/53, tcp/53 |
| `bypass_v4` | nothing (returns before any redirect) |

- **One variable, three places.** Compose passes `DNS_PORT` to Technitium's listener, to nftables-manager's `-dns-redirect-port` and to tunnel-manager's `-dns-port` (away devices, [tunnel-manager.md](../server/tunnel-manager.md)), and `setup.sh` prints the firewall rule for it. Guards: `tests/test_technitium_service.py::test_every_dns_redirect_goes_to_the_port_technitium_listens_on`, `::test_away_devices_dns_goes_to_the_port_technitium_listens_on`.
- **DNS-over-TLS fails on purpose.** tcp/853 goes to the plain-DNS port, so the TLS handshake fails and clients fall back to plain DNS, which is filtered.
- **Some names resolve to the box.** A hard-denied name answers with the box's address when `DASHBOARD_URL` gives one (`policy.json`'s `block_page_ip`). Plain HTTP then reaches `dashboard/block_page_server.py` on port 80; HTTPS reaches its port-443 server, which refuses the handshake for every name but OptiGate's own, and Activity row comes from the DNS App's event. OptiGate's own hostname (`optigate.home` by default) answers with the same address, from `policy.json`'s `local_names`, and opens the household's landing page over http and https.
- **Bypass and ignored devices aren't redirected,** so they use their own resolver and OptiGate's hostname doesn't resolve for them.

## The Technitium-trouble alert

`TroubleAlert`, in the controller's `technitium-sync` cycle (every 60 s), with the interception profile:

- **Raised** after a DNS server problem in 3 checks in a row, about 2 to 3 minutes after the problem starts. Besides `common/dns_status.py`'s checks, each check asks the DNS port itself to look up `example.com`, because the API health check doesn't use that port: a dead listener or an upstream failing every lookup counts too (`dns_port_silent`).
- **What it does:** logs one `error` event (source `dns_server`) and stores the alert in the `dns_server_alert` setting (`common/technitium_alert.py`). The event says "Technitium isn't working properly: <problem>."; System → Health lists the DNS server as a problem in plain words (`technitium_trouble` in `health.json`), and its DNS server card shows the event's text and since when, because every other line there can be fine (`dns_port_silent`).
- **Cleared** by 3 good checks, with a `recovery` event. While the controller isn't running, Health ignores a stored alert (only the controller clears it).

**The alert's row.** `dns_server_alert` holds the alert while Technitium is in trouble. A restore never changes it (`EXCLUDED_SETTINGS` in `common/backup.py`). The `dns_server`, `dns_server_applied` and `dns_server_changed` rows of the old switch were deleted once with AdGuard's leftovers ([deployment.md](deployment.md#adguards-leftovers)).

## Technitium versions

The admin chooses the Technitium DNS Server release on System → Network → DNS server version. The image bundles one (`TECHNITIUM_BUNDLED_VERSION`, 15.6.0); any release from `floor` in `technitium/versions.json` (15.6.0) on can be chosen. The list comes from GitHub's tags: DnsServer `vX.Y.Z` paired with TechnitiumLibrary `dns-server-vX.Y.Z`.

| Container | Does | Writes on the volume |
|---|---|---|
| `controller` (`controller/technitium_versions.py` and `technitium_switch.py`, thread `technitium-versions`, every 5 s) | reads the tags once a day and on "Check for versions"; relays one switch at a time; checks the result through the API; switches back when the check fails; mirrors everything into the settings the dashboard reads | `requests/` |
| `technitium-builder` (`technitium/builder/`, uid 1000, no capabilities after its first lines) | downloads or builds the release, publishes the OptiGate DNS App against it, reports progress and the tree hashes | `dns/`, `status/`, `cache/` |
| `technitium` (`technitium/entrypoint.sh` and `technitium/lib/`, root) | seals a build into `active/`, switches, rolls back, records what runs | `active/`, `state/`, `backups/` |

The volume `optigate_technitium_versions` is mounted at `/opt/technitium/versions` by those three only; the dashboard reads the controller's settings (`common/dns_versions.py`).

| Path | Owner | Holds |
|---|---|---|
| `requests/build.json`, `requests/switch.json` | root | the controller's current requests, each with an `id` |
| `status/builder.json`, `status/build.json` | uid 1000 | the builder's plugin build id and .NET SDK; the build in progress or the last one, with its log tail |
| `dns/<version>/` | uid 1000 | the release as unpacked or built, with `.optigate.json` (source, trust, checksum, commits, .NET runtime, tree hash) |
| `dns/plugins/<version>/<build id>/` | uid 1000 | the OptiGate DNS App published against that release, with its `.optigate.json` |
| `cache/` | uid 1000 | downloads, NuGet packages, source checkouts |
| `active/<version>/app/`, `active/<version>/plugin/<build id>/` | root | the sealed copies that run, each with `.sealed` (its tree hash) |
| `state/current`, `state/previous`, `state/start-failures`, `state/request-id` | root | the selected release (`bundled` or `X.Y.Z`), the one before it, failed starts in a row, the last switch request taken (the controller's request stays in `requests/` after it ran, and is never taken twice) |
| `state/running.json`, `state/switch.json` | root | what this start runs (release, plugin build id, .NET runtimes); the last switch and how it ended |
| `backups/*.tar` | root, and only root can read it (folder 0700): it holds the admin password | `/etc/dns` from before each of the last three switches |

**A switch.**

1. The dashboard stores the request (setting `technitium_version_requested`). The controller takes it within 5 s. The bundled release needs no build; a release the builder already holds, unchanged (its tree hash still matches), is reused at once.
2. **Build.** `requests/build.json` → `technitium-builder`: the release archive (`DnsServerPortable.tar.gz` from download.technitium.com, SHA-256 checked), or, only when the admin ticked Build from source in the switch dialog, a source build at the release tags (each tag checked against its commit); then `dotnet publish` of the OptiGate DNS App against it. A download that can't be used (no download, a different checksum, links in the archive) fails the build with that reason; nothing falls back to a source build on its own. The builder must take the request within 2 minutes and finish within 45.
3. **Switch.** The controller checks the release's .NET needs against the image's runtimes (same major version, at least that minor and patch), then writes `requests/switch.json` with the two tree hashes the builder reported. The entrypoint's watchdog loop sees it within a few seconds, copies the build into root-owned `active/<version>/` and compares the hashes (once; a mismatch is never sealed), checks the runtime again, stops Technitium (up to 30 s), takes a tar of `/etc/dns`, installs that release's plugin and starts it, with `--stop-if-bind-fails` as always.
4. **Start-up check.** The probe must answer within 60 s, as at every start. Otherwise the entrypoint restores `/etc/dns` from the tar and starts the release that ran before (`rolled_back`).
5. **OptiGate's check.** Within 2 minutes Technitium's API must answer with the token, hold every setting OptiGate enforces, and the DNS server check (`common/dns_status.py`) must report no problem with a status the DNS App wrote since this start (the previous server's `status.json` stays fresh for 30 s after its stop). Otherwise the controller switches back to the release before. A switch that ends after the controller stopped waiting (6 minutes) is still checked this way when its result arrives.

Devices get no DNS from the stop to the first answer, a few seconds (about 1 s when measured), and never unfiltered DNS. Each step is a `dns_version` event; the card shows the phase and the builder's last log lines.

**How far a build is trusted** (the card's labels):

| Trust | When |
|---|---|
| `known` | the release is in `technitium/versions.json`: its checksum and commits are OptiGate's own |
| `recorded` | the archive matched the checksum recorded at this release's first download (setting `technitium_version_hashes`) |
| `first_use` | the first download of a release OptiGate doesn't know: its checksum is recorded now and later downloads must match |
| `tags` | a source build the admin asked for, checked against the commits GitHub's tags named when the list was read |

A known release whose tags no longer point at its known commits is listed as "Tags moved" and can't be chosen.

- **OptiGate updates.** Every plugin build sits under the plugin build id of the source it came from (`dns-plugin/tools/plugin-build-id.sh`, run the same way in both images). After an update changes the plugin, the selected release has no plugin for the new id: the bundled release runs (`needs_build`) and the controller has the plugin rebuilt, the release kept as it was built (archive or source), and switches back by itself.
- **Building from the other path.** Build from source for a release built from its archive builds it again from source; `dns/<version>/` is swapped in whole, and the sealed copy that runs changes only at the next switch. A switch without Build from source takes either build.
- **Start-up guard.** A selected release that fails its start-up check at two starts in a row gives way to the release before it.
- **A switch cut short** (the container stopped mid-switch) is undone at the next start: `/etc/dns` comes back from its tar. Stopped before the tar was taken, nothing had changed, and the record says so.
- **Health** shows the release that runs, and the last switch for 24 hours after it.
- **Pruning.** The builder keeps the current and previous releases and the three newest builds; `active/` keeps the current and previous; `backups/` the newest three.

```bash
docker compose logs technitium-builder                 # builds
docker compose logs technitium | grep -i switch        # switches and rollbacks
docker compose exec technitium cat /opt/technitium/versions/state/switch.json
# Back to the bundled release by hand (when the dashboard can't do it):
docker compose exec technitium sh -c 'echo bundled > /opt/technitium/versions/state/current'
docker compose restart technitium
```

## Gotchas

- **Nothing else may hold port 53 on all addresses.** Technitium binds `127.0.0.153:53`. A process listening on `0.0.0.0:53` or `[::]:53` can make that bind fail, and with `--stop-if-bind-fails` Technitium then exits at every start. `systemd-resolved`'s `127.0.0.53` and `127.0.0.54` don't conflict. A listener added while Technitium runs (the controller's settings sync) that can't bind is only logged (`DNS Server failed to bind.`); the other listeners keep running. Check with `sudo ss -lunp '( sport = :53 )'`. No test.
- **An install set up before the box listener existed gets it from the controller.** The first-start setup runs once, so `controller/technitium_sync.py` adds `127.0.0.153:53` on its first cycle, which needs the interception profile. Guard: `tests/test_controller_technitium_sync.py::test_an_install_without_the_box_listener_gets_it`.
- **The box never gets local names.** Lookups from the box (Technitium's own, Squid, `dig @127.0.0.1` on the host) are never filtered and never answered from local names. Test a local name from a device.

- **The `DNS_SERVER_*` variables apply only on the first start.** Afterwards Technitium's settings live in its own config on `optigate_technitium`. Guard: `tests/test_technitium_service.py::test_first_start_environment_keeps_the_api_on_loopback_and_forwards_to_quad9`.
- **The static API token works only after a first start.** Technitium loads static sessions only when `auth.config` exists. That is why the entrypoint's setup starts Technitium once and then again. Guard: `tests/test_technitium_service.py::test_entrypoint_writes_the_marker_only_after_stopping_the_bootstrap_server`.
- **Never put Technitium's secrets in `.env` or compose**. `.env` holds no secret after the first run, and the token is needed at every start. Guard: `tests/test_technitium_service.py::test_no_technitium_secret_is_in_compose_env_example_or_setup`.
- **Deleting the `optigate_technitium_auth` volume** gives Technitium a new token at its next start. Recreate the controller too, so its read-only mount points at the new volume. Deleting `optigate_technitium` starts Technitium over with a new admin password and its first-start setup. Neither needs anything in `.env`. No test.
- **A missing or damaged admin password file** is replaced only while Technitium has no admin yet (no `auth.config`). After that the entrypoint refuses to start and its log says to remove the `optigate_technitium` volume, which starts Technitium over. Guard: `tests/test_technitium_service.py::test_a_damaged_password_is_replaced_only_before_technitium_has_an_admin`.
- **Changing `DNS_PORT` after Technitium's first start needs a fresh start.** Technitium keeps the listener it stored at its first start. The controller's settings sync moves it (`dnsServerLocalEndPoints`), but only with the interception profile and at most once a minute, while the watchdog probes the new port and stops Technitium when nothing answers there within its 60 s start grace. The two can race into a restart loop. Stop the service, remove `<project>_optigate_technitium` (Technitium's own config, statistics and cache; the password and token are made again, and the token stays on `optigate_technitium_auth`) and start it again; the first start binds the new port. No test.
- **Technitium down means no DNS for any intercepted device.** There is no fallback DNS server; the redirect stays. Docker restarts it (`restart: unless-stopped`), the watchdog stops one that answers without the plugin, and the Technitium-trouble alert turns Health red after 3 bad checks. No test.
- **Changing `TECHNITIUM_API_PORT` after the first start breaks OptiGate's access.** Technitium keeps the port it started with. Change it in the console as well, or remove the `optigate_technitium` volume to start over. No test.
- **The API must stay on loopback.** Never set `webServiceLocalAddresses` to anything else, and never drop `--stop-if-bind-fails`. Guards: `tests/test_technitium_service.py::test_entrypoint_bootstraps_without_stop_if_bind_fails_then_runs_with_it`, `tests/test_haproxy_conf_regressions.py::test_entrypoint_drops_lan_packets_addressed_to_technitiums_api_port`.
- **`events/` must get its mode before its group.** The container has no `CAP_FSETID`. A `chmod 2775` on a directory whose group root isn't in silently drops the setgid bit. Guard: `tests/test_technitium_service.py::test_entrypoint_prepares_the_dns_volume_with_the_contracts_modes`.
- **Technitium creates a conditional-forwarder zone `ntp.org` on its first start.** It turns DNSSEC off for that name, so a box without a real-time clock can sync its time. OptiGate leaves it alone.
- **Settings changed in Technitium's console are reverted within one cycle.** OptiGate owns every setting in "Settings OptiGate enforces". Guard: `tests/test_controller_technitium_sync.py::test_only_the_keys_that_differ_are_sent`.
- **`forwarders` and `forwarderProtocol` must be sent together.** Sent alone, the forwarders get the protocol `Udp`. Guard: `tests/test_controller_technitium_sync.py::test_a_changed_protocol_resends_the_forwarders_with_it`.
- **Web-service keys go last.** They restart the web service, and that restart uses Technitium's fallback chain (`--stop-if-bind-fails` covers only process start). A busy port can therefore leave the API on its old address or `0.0.0.0` with the setting unchanged; the next cycle sees the listener in `/proc/net/tcp*` and reports it, and the LAN drop rule protects it meanwhile. Guards: `tests/test_controller_technitium_sync.py::test_web_service_keys_are_sent_last_in_their_own_call`, `::test_an_api_actually_bound_beyond_loopback_is_reported_even_when_its_setting_is_right`.
- **A Technitium upgrade that renames a setting stops the sync loudly.** The cycle fails before writing anything, with a `technitium_sync` event naming the key. Guard: `tests/test_controller_technitium_sync.py::test_a_setting_technitium_does_not_report_fails_the_cycle_before_any_write`.
- **The controller never reads the token from its environment**. It reads `/auth/api-token`; a missing file makes each cycle fail closed with a `technitium_sync` event instead of turning the sync off, so a controller that starts before Technitium has written the token recovers by itself. Guards: `tests/test_controller_technitium_sync.py::test_main_never_reads_a_token_from_its_environment`, `tests/test_technitium_client.py::test_a_missing_or_damaged_token_file_fails_closed_before_sending`.
- **Without the interception profile, nothing reverts console changes or checks the API's address.** sni-router's LAN drop rule still holds. No test.
- **Never give `technitium-builder` more.** It runs code from the internet (archives, NuGet packages, source builds). It holds no secret (never `optigate_technitium_auth`), mounts only `optigate_technitium_versions`, runs on the project's bridge network rather than the host's, and keeps no capability after its first lines; what it writes runs only after the entrypoint has sealed it. Guard: `tests/test_technitium_builder.py::test_the_builder_is_an_unprivileged_interception_service_with_only_its_volume`.
- **A failed download never falls back to a source build** (the owner's rule). The switch fails with the reason, such as no download or a checksum that differs from `versions.json` or from the first download's; tick Build from source in the switch dialog to build the release from its GitHub release tags instead. Guard: `tests/test_technitium_builder.py::test_a_checksum_mismatch_fails_the_build_with_a_hint_and_never_falls_back`.
- **Both images must compute the same plugin build id.** If they differ, every build is for an id the `technitium` image never asks for, and a selected release stays on the bundled one (`needs_build`). Guard: `tests/test_technitium_builder.py::test_the_builder_image_builds_the_plugin_like_the_technitium_image`.
- **A release needing a newer .NET than the image has is refused before Technitium stops** ("update OptiGate first"). Guard: `tests/test_technitium_version_switch.py::test_a_version_needing_a_newer_dotnet_is_refused_before_technitium_stops`.
- **`docker compose down -v` deletes every build and the selection.** The next start runs the bundled release. No test.
- **GitHub allows 60 unauthenticated API requests an hour per address.** A check needs a few (100 tags per page, two repositories). A failed check keeps the old list, shows why, and is retried after an hour. Guard: `tests/test_controller_technitium_versions.py::test_a_failed_check_keeps_the_list_and_says_why`.
- **A newer release must keep loading static sessions** (`DNS_SERVER_AUTH_STATIC_SESSIONS`, R1's API token). Every start passes the token that way, a switch's too. A release that stops loading it fails OptiGate's check after the switch (the API refuses the token) and is switched back within two minutes. Guard: `tests/test_controller_technitium_versions.py::test_a_version_failing_the_check_for_two_minutes_is_switched_back`.
