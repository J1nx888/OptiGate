# AdGuard Home container

The `adguard` service: the DNS filter every intercepted device uses. Covers how the container configures itself on first boot, what it enforces on every start, how its admin login is changed, and how OptiGate reads and writes AdGuard through its `/control` API; read it before touching `adguard/` or `common/adguard_client.py`, or when DNS filtering misbehaves.

**Source:** `adguard/Dockerfile`, `adguard/entrypoint.sh`, the `adguard` service in `docker-compose.yml`, `common/adguard_client.py`, `dashboard/adguard_config_sync.py`, `dashboard/adguard_report_sync.py`; the controller's pushes (`controller/adguard_sync.py`, `controller/adguard_discovery.py`) are summarized here and documented in the controller doc.
**Related:** [../backend/controller.md](../backend/controller.md), [../features/dns-filtering.md](../features/dns-filtering.md), [interception.md](interception.md), [../dashboard/side-services.md](../dashboard/side-services.md), [deployment.md](deployment.md), [../security/overview.md](../security/overview.md)

## At a glance

- Container `optigate-adguard`: `FROM adguard/adguardhome:v0.107.79` plus a wrapper entrypoint; the AdGuard binary and its Alpine base are unchanged.
- Runs as root with `cap_drop: ALL` plus `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `NET_BIND_SERVICE`, and `no-new-privileges` (internal #83). `network_mode: host`, so AdGuard sees each device's real LAN address.
- DNS on `0.0.0.0:${ADGUARD_DNS_PORT:-5354}` (UDP and TCP); admin UI and `/control` API on `${ADGUARD_WEB_BIND:-127.0.0.1}:3000`, plain HTTP.
- Devices reach it through the interception profile's nftables redirect of ports 53 and 853. Port 5354 avoids avahi-daemon's mDNS on 5353; nothing on the LAN would use it by itself.
- First boot configures AdGuard through its own install API: no setup wizard, no hand-written YAML. Every later start forces three DNS settings (shared cache off, rate limit 1000, two DoT fallbacks) and then runs AdGuard under a small supervisor loop.
- OptiGate drives it only through HTTP Basic-auth calls to `/control/*` (`common/adguard_client.py`). Per-device policy is `$client=`-scoped custom rules keyed on device IPs; AdGuard's own persistent-client settings are not used.
- `controller/adguard_sync.py` owns the block between the `! === optigate managed rules ...` markers in the custom rules, AdGuard's SafeSearch master switch and the native subscriptions of large categories; `common/optigate_rewrite.py` (called by the dashboard and the controller) owns the `optigate.home` rewrite. Everything else in AdGuard is the admin's and is preserved.
- OptiGate's account (settings `adguard_username`/`adguard_password`) is also the login for AdGuard's UI. It changes only through a handoff file that the entrypoint applies with AdGuard stopped.
- The dashboard back-fills the Report page from AdGuard's query log every 15 s; the controller reads the same log to refresh device last-seen times.
- Volumes: `optigate_adguard_conf` (`/opt/adguardhome/conf`, `AdGuardHome.yaml`, also mounted read-write by the dashboard) and `optigate_adguard_work` (`/opt/adguardhome/work`: query log, statistics, downloaded filter lists, `leases.db`).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| First-boot configuration (lists, update interval, DNS settings) | fresh-install path of `adguard/entrypoint.sh` | a matching `_..._via_file()` if existing installs need it too; [deployment.md](deployment.md) |
| Force a setting on existing installs | a new `_..._via_file()` sed in `adguard/entrypoint.sh`, called in the existing-config branch before `_supervise` | match only AdGuard's stock value so an admin's choice survives; a test like `tests/test_adguard_ratelimit.py` |
| Upgrade AdGuard | `FROM` in `adguard/Dockerfile` | re-check the API shapes listed in `common/adguard_client.py`'s docstring and the exact YAML lines the entrypoint's seds and awk match |
| Add or change an API call | `common/adguard_client.py` | `tests/test_adguard_client.py`; rebuild the dashboard and controller images (it's a `common/` module) |
| Change what DNS rules OptiGate pushes | `controller/adguard_sync.py` | `tests/test_controller_adguard_sync.py`; [../backend/controller.md](../backend/controller.md); [../features/dns-filtering.md](../features/dns-filtering.md) |
| Change the admin-login handoff | `dashboard/adguard_config_sync.py` (`PENDING_LOGIN_NAME`) and `adguard/entrypoint.sh` (`PENDING`, `_apply_pending_login()`) | `tests/test_adguard_config_sync.py` |
| Change what the Report back-fills | `dashboard/adguard_report_sync.py` | `tests/test_adguard_report_sync.py`; reason table in [../database/schema.md](../database/schema.md); [../dashboard/side-services.md](../dashboard/side-services.md) |
| Change the DNS port | `ADGUARD_DNS_PORT` in `.env` | compose passes the same variable to nftables-manager (`-dns-redirect-port`) and proxy; existing installs need `AdGuardHome.yaml` changed too (see Gotchas) |
| Expose AdGuard's UI to the LAN | `ADGUARD_WEB_BIND=0.0.0.0` before first boot | existing installs: the `http` `address` in `AdGuardHome.yaml` |
| Change the `optigate.home` rewrite | `common/optigate_rewrite.py` | [../dashboard/side-services.md](../dashboard/side-services.md) |

## Container

| Setting | Value |
|---|---|
| Image | `adguard/adguardhome:v0.107.79`, `ENTRYPOINT ["/entrypoint.sh"]` (copied from `adguard/entrypoint.sh`) |
| Binary, config, data | `/opt/adguardhome/AdGuardHome`, `/opt/adguardhome/conf/AdGuardHome.yaml`, `/opt/adguardhome/work` |
| Launch | `AdGuardHome --no-check-update -c <conf> -w <work>` (no self-update) |
| Restart policy | `unless-stopped` |
| Capabilities | `CHOWN`, `FOWNER` (the entrypoint's chown/chmod), `DAC_OVERRIDE` (the work volume's root is owned by nobody, mode 700; without it AdGuard can't create `work/leases.db`), `NET_BIND_SERVICE` (only for a DNS port below 1024) |

| Port | Bind | Purpose |
|---|---|---|
| `ADGUARD_DNS_PORT` (5354) | `0.0.0.0`, UDP and TCP | DNS for redirected devices; also queried by `common/destination_check.py` in the proxy |
| 3000 | `ADGUARD_WEB_BIND` (default `127.0.0.1`) | admin UI and `/control` API |
| 3003 | `127.0.0.1` | first boot only: the unauthenticated setup wizard while the entrypoint configures it |

Environment (all consumed by the entrypoint's first boot only):

| Variable | Default | Effect |
|---|---|---|
| `ADGUARD_USERNAME` | `admin` | AdGuard's first user |
| `ADGUARD_PASSWORD` | blank | its password; blank generates 20 random alphanumerics, printed once to `docker compose logs adguard` |
| `ADGUARD_DNS_PORT` | `5354` | DNS listener port |
| `ADGUARD_WEB_BIND` | `127.0.0.1` | address of the UI/API on port 3000 |
| `ADGUARD_SKIP_EXTRA_BLOCKLISTS` | blank | `1` skips the uBlock Origin lists and the update-interval call |
| `ADGUARD_FILTERS_UPDATE_INTERVAL_HOURS` | `168` | how often AdGuard re-checks its filter lists |

The dashboard and controller also read `ADGUARD_URL` (default `http://127.0.0.1:3000`) to find the API; see [deployment.md](deployment.md).

## First boot

The fresh-install path runs when `AdGuardHome.yaml` doesn't exist:

1. Pick the password (`ADGUARD_PASSWORD` or a generated one, printed in a banner).
2. Start AdGuard with `--web-addr 127.0.0.1:3003`. Until configured it serves an unauthenticated setup wizard; on the host network the default bind would put that on the LAN, where any device could claim the instance (internal #130). It's a separate port because configure test-binds its new address (`0.0.0.0:3000`) before releasing the old listener.
3. Wait up to 30 s for `GET /control/install/get_addresses`; exit 1 if it never answers.
4. `POST /control/install/configure` with `{"web":{"ip":"0.0.0.0","port":3000},"dns":{"ip":"0.0.0.0","port":<ADGUARD_DNS_PORT>},"username":...,"password":...}` (backslash and quote JSON-escaped). AdGuard writes a complete, version-correct `AdGuardHome.yaml` and enables its default "AdGuard DNS filter"; the new DNS port takes effect immediately. Exit 1 if no config file appears.
5. Unless `ADGUARD_SKIP_EXTRA_BLOCKLISTS=1`: `POST /control/filtering/add_url` for each list below, then `POST /control/filtering/config` `{"enabled":true,"interval":<ADGUARD_FILTERS_UPDATE_INTERVAL_HOURS>}`. A failure is a warning, not an exit.
6. `POST /control/dns_config` `{"cache_enabled":false,"ratelimit":1000,"fallback_dns":["tls://1.1.1.1","tls://8.8.8.8"]}`.
7. Stop AdGuard, rewrite `  address: 0.0.0.0:3000` to `  address: <ADGUARD_WEB_BIND>:3000` (a no-op for `0.0.0.0`), and start it again under `_supervise`.

Steps 5 and 6 authenticate with HTTP Basic using the new credential.

The extra lists, all from `https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/` and added as blocklists. Only their domain-blocking rules apply in a DNS server; cosmetic and scriptlet rules are ignored:

| Name in AdGuard | File |
|---|---|
| `uBO - filters` | `filters.txt` |
| `uBO - Badware` | `badware.txt` |
| `uBO - Privacy` | `privacy.txt` |
| `uBO - Resource abuse` | `resource-abuse.txt` |
| `uBO - Unbreak (exceptions)` | `unbreak.txt` (the exception list that offsets the others' false positives) |

## Settings the entrypoint enforces

Existing installs get the same three DNS settings through `sed` edits of `AdGuardHome.yaml` before AdGuard starts. The entrypoint has no way to know an existing install's password, and AdGuard only reads the file at startup. Each sed matches AdGuard's exact stock line, so a value an admin deliberately changed is left alone.

| `AdGuardHome.yaml` key | Enforced value | Existing-install edit | Why |
|---|---|---|---|
| `cache_enabled` | `false` | `_disable_dns_cache_via_file()`: `  cache_enabled: true` becomes `false` on every start | AdGuard answers from its shared cache before evaluating `$client=` rules, so once any device resolved a name, a device that should be denied got the cached answer |
| `ratelimit` | `1000` | `_raise_dns_ratelimit_via_file()`: only `  ratelimit: 20` | the stock 20 queries/s applies per /24 (`ratelimit_subnet_len_ipv4: 24`), shared by the whole redirected household; bursts (a game joining a server) were silently dropped |
| `fallback_dns` | `tls://1.1.1.1`, `tls://8.8.8.8` | `_add_fallback_dns_via_file()`: only `  fallback_dns: []` | AdGuard ships one upstream and no fallback; a transient outage of that upstream made sites fail with nothing shown as blocked. DoT keeps lookups encrypted; plain IPs need no lookup of their own |
| `http` `address` | `<ADGUARD_WEB_BIND>:3000` | not re-applied | first boot only |
| `upstream_dns`, `bootstrap_dns` | AdGuard's defaults | untouched | Quad9 over DNS-over-HTTPS, bootstrapped via `9.9.9.10`/`149.112.112.10`; Squid's `dns_nameservers` uses the same Quad9 addresses ([proxy.md](proxy.md)) |
| query log settings | AdGuard's defaults | untouched | the log must stay enabled for the Report back-fill and controller discovery |

## Supervisor loop and permissions

After either path, `_supervise` runs AdGuard as a background child instead of `exec`-ing it:

1. `_apply_pending_login` (see below), then launch AdGuard.
2. `_wait_for_control_api`: poll `http://127.0.0.1:3000/control/status` for up to 30 s. A 401 counts as up, because a configured instance requires a login the script doesn't have. On timeout it logs and carries on.
3. `_grant_dashboard_access`: `chown root:13` and `chmod 660` on `AdGuardHome.yaml` and on `optigate-pending-login` (creating it empty if missing). The dashboard runs as uid 13 and the conf directory belongs to AdGuard's user.
4. `_repair_loop` in the background: every 5 s re-run `_grant_dashboard_access` (AdGuard resets these files to `root:root 0600` at start and when it saves its config, also mid-uptime), and if the pending-login file has content, create `/tmp/optigate-adguard-restart` and send AdGuard `SIGTERM`.
5. When AdGuard exits: if the restart flag exists, remove it, log "Restarting AdGuard Home to apply the dashboard's new admin login" and go back to step 1; otherwise exit with AdGuard's status, so Docker's restart policy takes over.

`SIGTERM`/`SIGINT` to the container are forwarded to AdGuard and the repair loop.

## The admin login

AdGuard's REST API has no password field (`PUT /control/profile/update` takes only name, language and theme). The login is `users[0]` in `AdGuardHome.yaml` (a bcrypt hash), read only at startup and re-serialized from memory whenever AdGuard saves its config, so an edit under a running AdGuard is silently reverted (internal #55).

OptiGate's side:

| Item | Where |
|---|---|
| Stored credential | settings `adguard_username`, `adguard_password` (the password is stored encrypted, `common/stored_secrets.py`, and decrypted to be replayed as HTTP Basic auth; only a full backup exports it, encrypted, internal #176) |
| Initial value | seeded from `ADGUARD_USERNAME`/`ADGUARD_PASSWORD` the first time the dashboard starts (`set_setting_if_absent` in `dashboard/dashboard.py`); `setup.sh` writes a random `ADGUARD_PASSWORD` to `.env` so both containers start with the same one |
| Who changes it | `ensure_separate_adguard_account()` in `dashboard/services/settings.py`, run at every dashboard start and after a backup restore: if the stored AdGuard password verifies against the admin password hash, AdGuard is switched to a generated account `optigate-api` with a `secrets.token_urlsafe(32)` password, and an `adguard_account` event is logged (internal #81). `sync_adguard_api_credentials()` re-hands a restored backup's credential. The admin-password form doesn't touch AdGuard. |
| Who reads it | the controller, through `adguard_client.set_credential_source()`, re-reads the settings on every call; the dashboard reads them on every call and every poll |

The handoff:

1. `sync_adguard_credentials(username, password)` in `dashboard/adguard_config_sync.py` refuses a password longer than bcrypt's 72 bytes (`MAX_PASSWORD_BYTES`), a missing `AdGuardHome.yaml` and a missing handoff file. It writes `json.dumps(username)` and a bcrypt hash (`rounds=10`) as two lines into `/opt/adguardhome/conf/optigate-pending-login`, truncating and rewriting it in place (the dashboard can't create files in that directory), retrying up to 3 times, 2 s apart, on `PermissionError` only. Any failure raises `AdGuardConfigSyncError`, which callers report as a notice.
2. Within 5 s the repair loop sees content and stops AdGuard.
3. `_apply_pending_login` empties the file, then validates: line 1 must be a double-quoted string and line 2 must match `^\$2[aby]\$[0-9]{2}\$[./A-Za-z0-9]{53}$`. A malformed handoff is logged and dropped. An `awk` pass replaces the first `  - name:` and `    password:` lines under `users:`, leaving every other key alone; with no users entry it logs and changes nothing.
4. AdGuard starts again with the new login. DNS is down for a few seconds.

Between the database change and AdGuard's restart, API calls get HTTP 401: `AdGuardError.status_code == 401`, which `optigate_rewrite_status()` reports as "AdGuard may still be switching over".

## How OptiGate drives AdGuard

### The client

`common/adguard_client.py` is stdlib-only (`urllib`):

- Every call sends HTTP Basic auth. When a credential source is set (`set_credential_source()`), it replaces whatever credential the caller passed.
- The opener ignores proxy environment variables. The default timeout is 5 s (`DEFAULT_TIMEOUT`).
- A response larger than 16 MiB (`MAX_RESPONSE_BYTES`) raises instead of being parsed truncated.
- Every failure (unreachable, timeout, non-2xx, a reset mid-read, malformed JSON or shape) raises `AdGuardError`, whose `status_code` is the HTTP status or `None` for a connection failure. Callers log it and retry next cycle.

### API surface

| Function | Endpoint | Called by |
|---|---|---|
| `get_custom_rules()` | `GET /control/filtering/status`, key `user_rules` (`null` means none yet) | `adguard_sync._sync_custom_rules()`, `sni_router_sync._check_ech_strip_divergence()`, `readiness.wait_for_adguard()` |
| `set_custom_rules()` | `POST /control/filtering/set_rules` `{"rules": [...]}`, a full replace | `adguard_sync._sync_custom_rules()` |
| `get_filters_status()` | `GET /control/filtering/status`, key `filters` | `adguard_sync.sync_category_subscriptions()`, `adguard_report_sync.correlate_once()` |
| `check_host()` | `GET /control/filtering/check_host?name=&client=` | `FilterLists.block()` in `dashboard/services/filter_lists.py` (the Kids Dashboard's site check, internal #208) |
| `add_filter_url()` | `POST /control/filtering/add_url` `{"name","url","whitelist":false}` | `sync_category_subscriptions()` |
| `set_filter_url_enabled()` | `POST /control/filtering/set_url` `{"url","whitelist":false,"data":{"enabled","name","url"}}` | `sync_category_subscriptions()` |
| `remove_filter_url()` | `POST /control/filtering/remove_url` `{"url","whitelist":false}` | no runtime caller (tests only) |
| `set_filters_update_interval()` | `POST /control/filtering/config` `{"enabled":true,"interval":N}` | no runtime caller; the entrypoint makes the same call with `wget` |
| `refresh_filters()` | `POST /control/filtering/refresh` `{"whitelist":false}`, returns `updated` | `refresh_adguard()` in `dashboard/services/settings.py` (the Settings button "Check for filter updates now") |
| `get_safesearch_status()` | `GET /control/safesearch/status` | `adguard_sync.sync_safesearch()` |
| `set_safesearch_settings()` | `PUT /control/safesearch/settings` (the whole object) | `adguard_sync.sync_safesearch()` |
| `get_rewrites()` | `GET /control/rewrite/list` | `optigate_rewrite.sync_optigate_rewrite()`, `optigate_rewrite_status()` in `dashboard/services/settings.py` |
| `add_rewrite()`, `delete_rewrite()` | `POST /control/rewrite/add`, `/control/rewrite/delete` `{"domain","answer"}` | `optigate_rewrite.sync_optigate_rewrite()` |
| `get_query_log()` | `GET /control/querylog?limit=N[&older_than=<time>]`, newest first | `adguard_report_sync.correlate_once()`, `adguard_discovery.correlate_once()` |
| `normalize_query_log_time()` | none (truncates AdGuard's nanosecond timestamps to whole seconds) | the same two |

### Who calls AdGuard, and when

| Process | Caller | When |
|---|---|---|
| controller (`interception` profile) | `adguard_sync.run_loop()` → `sync_once()` | every `--adguard-interval` (30 s) |
| controller | `adguard_discovery.run_loop()` | every `--adguard-discovery-interval` (60 s), unless `--no-adguard-discovery` |
| controller | `readiness.wait_for_adguard()` | at start, up to 30 s, never fatal |
| controller | `sni_router_sync._check_ech_strip_divergence()` | every sni-router sync (30 s) |
| dashboard | `adguard_report_sync` thread | every 15 s |
| dashboard | `sync_optigate_rewrite_now()` | at start when `DASHBOARD_URL` is set; on the "Check for filter updates now" button; after saving the household card |
| dashboard | `optigate_rewrite_status()` | when the Settings page renders |
| proxy | `common/destination_check.py` (plain DNS to `127.0.0.1:<ADGUARD_DNS_PORT>`, not the API) | a plain-HTTP request whose Host Quad9 didn't confirm |

The API address is the `adguard_url` setting (seeded once from `ADGUARD_URL`, editable in Settings). The controller prefers that setting over its `--adguard-url` flag (internal #87) but reads it only at startup. Without a stored password the controller skips all its AdGuard loops and logs an `adguard_sync` event instead of sending failing requests.

### The managed rules block

`controller/adguard_sync.py` `_sync_custom_rules()` reads the current custom rules, removes the previous managed block (`_strip_managed_block()`), and appends a fresh one after the admin's own rules:

```text
||example.org^                                   <- the admin's own rules, kept as-is
! === optigate managed rules -- do not edit below this line, see docs/security/overview.md ===
/(?i)(?:^|\.)(?:example\.com)$/$client=192.0.2.21|192.0.2.22,dnsrewrite=NOERROR;A;192.0.2.10
/(?i)(?:^|\.)(?:example\.com)$/$client=192.0.2.23,dnstype=HTTPS
/(?i)(?:^|\.)(?:use-application-dns\.net)$/
@@/(?i)(?:^|\.)(?:example\.net)$/$client=192.0.2.21
! === end optigate managed rules ===
```

- Rule sources, concatenated and then merged by `_merge_duplicate_domain_rules()`: `build_rules()` (bump-domain hard deny), `build_splice_deny_rules()`, `build_category_deny_rules()`, `build_youtube_stage_rules()`, `build_anti_doh_rules()`, `build_ech_strip_rules()` (`$dnstype=HTTPS`), `build_adguard_allow_rules()` (`@@`).
- Domain, category and YouTube deny rules carry `dnsrewrite=NOERROR;A;<box IP>` when `DASHBOARD_URL` holds a plain IPv4 address, so plain HTTP to a blocked name lands on the dashboard's port-80 block page; otherwise, and always for the anti-DoH rules, AdGuard's default block answer applies.
- The write is skipped when nothing changed: every `set_rules` makes AdGuard recompile, and a query answered in that window can be cached by the device.
- A begin marker without an end marker drops everything from it to the end of the list.

The same `sync_once()` also runs `sync_category_subscriptions()` (enables or disables AdGuard's own subscription to a large category's list; never removes one), `sync_safesearch()` (only the master `enabled` flag, from the `safesearch_enabled` setting) and `sync_optigate_rewrite()`. All four steps run even if one fails (internal #51). Details: [../backend/controller.md](../backend/controller.md); feature view: [../features/dns-filtering.md](../features/dns-filtering.md).

What is safe to change in AdGuard's own UI:

| Kept | Overwritten or reset by OptiGate |
|---|---|
| custom rules outside the markers | anything between the markers (next sync, within 30 s) |
| per-service SafeSearch toggles (`google`, `youtube`, ...) | the SafeSearch master switch |
| filter lists OptiGate didn't add; the uBO lists | the enabled state of category subscription lists |
| rewrites other than OptiGate's own `optigate.home` entry (internal #60) | that entry (prefix or IP changes are reconciled) |
| upstream servers, rate limit (unless set back to exactly 20), fallback servers (unless emptied) | `cache_enabled: true` (back to `false` at the next container start) |

## Query log consumers

`dashboard/adguard_report_sync.py` runs in the always-on dashboard because DNS-tier blocks happen whether or not the `interception` profile (and so the controller) is running. Every 15 s (`DEFAULT_INTERVAL_SECONDS`) it reads AdGuard's URL and credential from the settings and:

1. Fetches pages of 200 entries (`_QUERYLOG_LIMIT`), paging back with `older_than` up to 5 pages (`_QUERYLOG_MAX_PAGES`) until reaching the watermark in the `adguard_report_sync_watermark` setting (internal #123), plus `get_filters_status()` once per cycle.
2. Reads per entry: `time`, `client` (an IP; DNS carries no MAC), `question.name`, `answer[]` (`type`, `value`), `reason`, `filterId`.
3. Writes `access_log` rows through `logging_util.log_access()`, attributed with `device_identity.resolve_device()` and the entry's own timestamp:

| Condition | Reason written |
|---|---|
| an A answer equals the block-page IP from `DASHBOARD_URL`, and the name is a bump/splice domain or a category domain OptiGate manages | `dns_hard_deny` |
| `reason` is `FilteredBlackList`, `FilteredSafeBrowsing`, `FilteredParental`, `FilteredInvalid` or `FilteredBlockedService` and the filter's URL is a household category's `subscription_url` | `dns_category_deny` (with the category name as `block_source`) |
| the same reasons, any other filter (AdGuard's default filter, the uBO lists, an unknown id) | `dns_native_filter_deny` (filter name as `block_source`) |
| any other entry with a non-empty answer from a device OptiGate tracks | `dns_tier_allowed`, keyed on the name's last two labels |

A block-reason entry from `filterId` 0 (the custom rules without a block-page rewrite: OptiGate's anti-DoH and ECH-strip rules, the admin's own) is skipped entirely, and a `FilteredSafeSearch` answer is an allowed lookup, never a block row (internal #54). A cycle is skipped while the URL or password setting is empty. Once an hour it also prunes: `dns_tier_allowed` and `dns_native_filter_deny` rows after 30 days, other `access_log` rows after 365 days (never one with a pending approval request), `network_events` after 90 days. The reason strings are defined in [../database/schema.md](../database/schema.md); the thread itself is covered in [../dashboard/side-services.md](../dashboard/side-services.md).

`controller/adguard_discovery.py` (interception profile) reads the newest 100 entries every 60 s and refreshes `device_bindings.last_seen_at` for addresses that already have an active binding (`identity.touch_binding_by_ip()`). It never creates a binding.

## How DNS reaches AdGuard

nftables-manager's baseline rules ([interception.md](interception.md)) redirect, by source set:

| Set | Redirected to `:<ADGUARD_DNS_PORT>` |
|---|---|
| `authenticated_v4` (bump devices are members too) | udp/53, tcp/53, tcp/853 |
| `unauthenticated_v4` | udp/53, tcp/853 |
| `bypass_v4` | nothing (returns before any redirect) |

DNS-over-TLS (tcp/853) is redirected to the plain-DNS port on purpose: the TLS handshake fails and clients fall back to plain DNS, which is filtered. The redirect port comes from the same `ADGUARD_DNS_PORT` variable in `docker-compose.yml`; the two must agree.

A name hard-denied with the block-page rewrite resolves to the box: plain HTTP reaches `dashboard/block_page_server.py` on port 80, HTTPS finds nothing listening, which is why the Report back-fill exists. The `optigate.home` name (prefix configurable) is an AdGuard DNS rewrite to the same address, so it only resolves for devices whose DNS goes through AdGuard.

## AdGuard's own admin UI

- Address: `http://127.0.0.1:3000` on the box by default (use an SSH port-forward), or `http://<box>:3000` when `ADGUARD_WEB_BIND=0.0.0.0` was set before first boot. It's plain HTTP: exposed on the LAN, its login crosses the network unencrypted.
- The dashboard links to it (`adguard_ui_url()`: the host the browser used, plus the port from `adguard_url`).
- Login: OptiGate's account, the `adguard_username`/`adguard_password` settings. That's the `.env` credential (or the generated one from the first-boot log) unless the dashboard switched it to `optigate-api`.
- It shows what OptiGate doesn't duplicate: the full query log, statistics, per-list rule counts.

## Operations

```bash
docker compose logs adguard                      # generated first-boot login, supervisor and login-apply messages
docker compose restart adguard                   # re-run the start-time fixes; DNS pauses briefly
ssh -L 3000:127.0.0.1:3000 <user>@<box>          # reach the loopback-bound UI, then open http://127.0.0.1:3000
dig @127.0.0.1 -p 5354 example.com               # on the host: is AdGuard answering?
```

If the stored credential and AdGuard's login have drifted apart (every call answers 401, for example after the AdGuard volumes were reset), hand AdGuard the stored account again; the repair loop applies it within a few seconds:

```bash
docker compose exec dashboard python3 -c "import db, adguard_config_sync as s; c = db.get_conn(); s.sync_adguard_credentials(db.get_setting(c, 'adguard_username'), db.get_setting(c, 'adguard_password'))"
```

Removing the `optigate_adguard_conf` volume re-runs first boot with the `.env` credential, without OptiGate's managed rules until the controller's next sync.

## Gotchas

- **The adguard container applies its `ADGUARD_*` variables only at first boot.** Later changes to the username, password, web bind or extra lists do nothing. `ADGUARD_DNS_PORT` is the dangerous one: compose also passes it to nftables-manager's redirect (and the proxy), so changing it on an existing install sends all DNS to a port AdGuard isn't listening on until the DNS `port` in `AdGuardHome.yaml` is changed to match (with AdGuard stopped). No test.
- **Edit `AdGuardHome.yaml` only while AdGuard is stopped.** AdGuard reads it only at start and rewrites it from memory on every config save, so edits under a running instance are silently lost. This is why logins go through the handoff file (internal #55). Guard: `tests/test_adguard_config_sync.py::test_entrypoint_applies_a_login_written_by_the_dashboard`, `tests/test_adguard_config_sync.py::test_entrypoint_ignores_and_clears_a_malformed_pending_login`.
- **`PENDING_LOGIN_NAME` in Python and `PENDING` in the entrypoint must name the same file.** The tests feed the shell function the Python name, so a mismatch passes CI and only fails live.
- **Applying a new login restarts AdGuard.** Every intercepted device loses DNS for a few seconds.
- **The handoff needs the permission repair loop.** AdGuard resets its conf files to `root:root 0600` at start and on config saves; the 5 s re-grant plus the dashboard's `PermissionError` retry cover the window. Guard: `tests/test_adguard_config_sync.py::test_sync_retries_a_transient_permission_error`; a missing handoff file (an old adguard image) is an explicit error: `tests/test_adguard_config_sync.py::test_sync_raises_when_the_handoff_file_is_missing`.
- **A wrong stored credential means 401s on every cycle.** Enough of them trip AdGuard's failed-login lockout, which then blocks the dashboard's calls too; this is why the controller skips its loops when no password is stored. Re-hand the stored account (Operations) rather than letting the loops keep failing.
- **Edits inside the managed block are overwritten; rules outside it are kept.** Guard: `tests/test_controller_adguard_sync.py::test_sync_once_preserves_admin_rules_and_replaces_the_managed_block`, `tests/test_controller_adguard_sync.py::test_strip_managed_block_handles_a_dangling_begin_marker`.
- **Never rename the marker lines.** `_strip_managed_block()` finds the block by exact text; with a renamed marker, the old block stays in place as if it were the admin's own rules and is never cleaned up. No test.
- **A malformed rules read must fail, not look like "no rules".** Only `user_rules: null` means empty; a missing key or a non-object raises, so the full-replace write never runs on a bad read and can't wipe an admin's rules. Guard: `tests/test_adguard_client.py::test_get_custom_rules_treats_null_user_rules_as_empty`, `tests/test_adguard_client.py::test_get_custom_rules_rejects_missing_user_rules_key`.
- **Write the rules only when they changed.** Each `set_rules` triggers a recompile during which a denied name can resolve and stay cached on the device. Guard: `tests/test_controller_adguard_sync.py::test_sync_once_skips_the_write_when_nothing_changed`.
- **The shared DNS cache must stay off.** It answers before `$client=` rules are applied. Re-enabling it in AdGuard's UI lasts until the next container start. No test.
- **The stock rate limit is raised only when it is exactly 20.** Any other value is the admin's choice and kept. Guard: `tests/test_adguard_ratelimit.py::test_stock_limit_is_raised`, `tests/test_adguard_ratelimit.py::test_a_deliberately_changed_limit_is_left_alone`, `tests/test_adguard_ratelimit.py::test_existing_installs_and_fresh_installs_both_get_it`.
- **The setup wizard must never be on the LAN.** First boot binds it to `127.0.0.1:3003` (internal #130). No test.
- **An interrupted first boot is not resumed.** Once `AdGuardHome.yaml` exists, the next start takes the existing-install path: missing uBO lists, the update interval and the `ADGUARD_WEB_BIND` rewrite are never applied, so the UI can stay on `0.0.0.0:3000`. Check `docker compose logs adguard` after the first start. No test.
- **`ADGUARD_WEB_BIND` is `127.0.0.1` or `0.0.0.0` in practice.** `ADGUARD_URL`'s default and the entrypoint's readiness probe both use `127.0.0.1:3000`. With a specific LAN address, the `adguard_url` setting has to be changed in Settings before OptiGate can reach the API, and every container start waits out the probe's 30 s. No test.
- **`ADGUARD_FILTERS_UPDATE_INTERVAL_HOURS` is applied only together with the extra lists.** With `ADGUARD_SKIP_EXTRA_BLOCKLISTS=1`, AdGuard keeps its own default interval.
- **SafeSearch answers and custom-rule hits are never approvable Report rows.** Approving them disabled SafeSearch or re-opened DoH/ECH for that child (internal #54). Guard: `tests/test_adguard_report_sync.py::test_a_safesearch_rewrite_is_not_logged_as_a_block`, `tests/test_adguard_report_sync.py::test_own_custom_rule_blocks_are_not_logged_as_approvable_or_allowed`.
- **Compare query-log times only after `normalize_query_log_time()`.** AdGuard uses fractional seconds and `.` sorts before `Z`, so raw strings order wrongly against `db.now_iso()` values. Guard: `tests/test_adguard_client.py::test_normalize_query_log_time_truncates_nanosecond_fraction`.
- **`dns_hard_deny` rows need `DASHBOARD_URL` with a plain IPv4 host.** Without one, the rules carry no rewrite and the back-fill can't recognize them; native blocks and allowed lookups are still recorded. Guard: `tests/test_adguard_report_sync.py::test_native_block_detection_works_without_a_block_page_ip_configured`.
- **Every network failure must surface as `AdGuardError`.** Callers only catch that type; a raw reset mid-read used to escape (internal #101). Guard: `tests/test_category_fetch.py::test_a_mid_read_network_error_becomes_the_modules_own_error`, `tests/test_adguard_client.py::test_request_raises_a_clear_error_on_a_truncated_response`.
- **The uBO lists are fetched from GitHub during first boot.** Without internet at that moment they're skipped with a warning and never retried; add them later in AdGuard's UI.
