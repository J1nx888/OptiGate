# Security Overview

How OptiGate decides whom to trust and what it protects: the threat model, admin authentication, request protections, TLS and the SSL-Bump CA, device identity, the DNS policy, unauthenticated surfaces, secrets, privileges, privacy, and the accepted gaps. Read it before touching authentication, device identity, certificates, container privileges, or anything that widens network exposure.

**Source:** `common/auth.py`, `common/rate_limit.py`, `common/device_identity.py`, `common/identity.py`, `common/backup.py`, `dashboard/admin_sessions.py`, `dashboard/dashboard.py` (auth, response headers, CA and backup routes), `dashboard/webapi/guards.py`, `dashboard/webapi/errors.py`, `dashboard/webapi/auth_routes.py`, `dashboard/spa_host.py`, `dashboard/watch_page.py`, `dashboard/captive_portal_server.py`, `dashboard/block_page_server.py`, `dashboard/dashboard_tls.py`, `dashboard/services/settings_ca.py`, `settings_backup.py`, `settings_restore.py`, `settings_accounts.py`, `controller/move_verifier.py`, `controller/dns_rules.py`, `controller/dns_policy.py`, `proxy/entrypoint.sh`, `proxy/squid.conf.template`, `technitium/entrypoint.sh`, `technitium/builder/`, `sni-router/entrypoint.sh`, `dashboard-tls/`, `docker-compose.yml`, every `Dockerfile`, `diagnostic-poller/*.service`, `nic-tuning/optigate-nic-tuning.service`, the internal publishing tools

**Related:** [Architecture overview](../architecture/overview.md) · [Design decisions](../architecture/design-decisions.md) · [Interception](../server/interception.md) · [Dashboard overview](../dashboard/overview.md) · [Devices and identity](../features/devices-and-identity.md)

## At a glance

- **A LAN appliance with one door out.** Every listener is either loopback-only or meant for devices on the household LAN, with one exception: while protection away from home is on (the `away` profile), the router forwards the tunnel's UDP port (51820 by default) to the box. That port answers only phones holding a key the box issued, and through it a phone reaches only the resolver, the proxy ports, port 443 (the kids' pages and the managed-phone API, `/managed/api/v1/*`) and the block page; an admin phone also reaches the admin login. Nothing else is designed to be reachable from the internet, and nothing in the code would make that safe.
- **The admin is the only authenticated principal.** Household devices are *identified*, never authenticated per request: source IPv4 address → active `device_bindings` row (keyed by MAC) → `devices` row → its user, group or direct grants (`common/device_identity.py`).
- **Admin login:** PBKDF2-HMAC-SHA256, 260,000 iterations, in `settings.admin_password_hash`. Sessions are the only admin sign-in: server-side, `og_session` cookie, 12 h idle, 7 days absolute, created by `POST /api/v1/auth/login` behind an in-memory limiter (5 failures per 60 s per client IP). The classic interface's HTTP Basic auth was removed with it.
- **Writes** must pass a same-host Origin/Referer check (whole app). `/api/v1` writes, the only admin writes there are, must also be JSON (or multipart for uploads) and carry the session's `X-CSRF-Token`. No CORS preflight is ever answered.
- **The dashboard is HTTPS-only from the LAN:** `dashboard-tls` (HAProxy, TLS 1.2+) owns `DASHBOARD_BIND:8787`; Flask listens on `127.0.0.1:8788` and trusts `X-Forwarded-For`/`X-Forwarded-Proto` from `127.0.0.1` for exactly one hop.
- **One self-signed SSL-Bump CA** (`/config/ssl_cert/ca_cert.pem`, `ca_key.pem`, key mode 0600) can mint a trusted certificate for any hostname. Only bump-eligible devices' connections to `mode='bump'` domains (plus blocked connections when `block_page_mode='redirect'`) are decrypted.
- **Surfaces without an admin session** (`/blocked`, `/ca-cert`, `/sw.js`, the old classic page addresses (redirects only), `/watch`, `/watch/api/v1/*`, `/kids`, `/kids/api/v1/*`, the port-80 block page, the port-3131 captive portal, `POST /api/v1/auth/login`) identify the caller by source IP and can only touch that device's own rows. The managed-phone API (`/managed/api/v1/*`) is the exception: every request is signed with the phone's own key.
- **Fail-closed by convention:** helper error → `ERR`, unknown device → deny, unrecognized URL shape → deny, unresolvable show → deny. The deliberate exceptions (unconfigured domains, interception-layer failure, a stale DNS policy) are listed in [Fail-closed design rules](#fail-closed-design-rules).
- **A backup's secrets are encrypted or left out.** A full backup carries the CA private key and the stored secrets (the YouTube API key, the alert keys, ...) only inside a passphrase-encrypted file; a configuration-only backup has none of them. Either kind still holds the admin and kid password hashes, so keep the file private. Backups made by OptiGate 1.0.x hold everything in plain text. See [Backup secrets and encryption](backup-encryption.md).
- **Turning interception off asks for the admin password again.** A signed-in session alone can't turn filtering off for the house (an unlocked admin session a kid finds): `POST /api/v1/health/interception/off` re-checks the password on the server (`webapi/reauth.py`, shared with backups), counts wrong attempts against the login's limits, and logs each change and each refusal in Events. Turning it back on needs no password. Changing the admin login and restoring a backup ask for it the same way: otherwise an unlocked session could set a new password, sign everyone else out, and then pass every re-check. The dashboard still has no Docker access: the services stand down on a setting ([interception](../server/interception.md#turned-off-from-the-dashboard)).
- **`controller/dns_policy.py` is the one writer of the DNS policy** (`policy.json`), which the OptiGate DNS App enforces and fails closed on (see [The DNS policy](#the-dns-policy)).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change password hashing (iterations, algorithm) | `common/auth.py` (`ITERATIONS`, `hash_password()`, `verify_password()`) | `tests/test_auth.py`; this doc |
| Change admin login rate limiting | `dashboard/webapi/sign_in_limits.py` `AdminSignInLimits` (built as `dashboard/dashboard.py` `_ADMIN_SIGN_IN_LIMITS`); `common/rate_limit.py` `RateLimiter` | `tests/test_api_auth.py` (`test_sixth_attempt_within_a_minute_is_rate_limited_even_with_the_right_password`), `tests/test_rate_limit.py` |
| Change captive-portal login limits | `dashboard/captive_portal_server.py` (`_MAX_ATTEMPTS`, `_WINDOW_SECONDS`, `_ACCOUNT_MAX_ATTEMPTS`, `_ACCOUNT_WINDOW_SECONDS`) | `tests/test_captive_portal_server.py`; [Side services](../dashboard/side-services.md) |
| Change session lifetime, cookie flags, session cap | `dashboard/admin_sessions.py` (`IDLE_TIMEOUT`, `ABSOLUTE_LIFETIME`, `TOUCH_INTERVAL`, `MAX_SESSIONS`, `set_cookie()`) | `tests/test_api_auth.py`; [API reference](../dashboard/api.md) |
| Make an API endpoint reachable without a session | `dashboard/webapi/guards.py` `PUBLIC_ENDPOINTS` | `tests/test_api_foundation.py`; the [unauthenticated surfaces](#unauthenticated-surfaces) table here |
| Return `users` or `settings` data from a new endpoint | the service: build the response from an explicit list of keys (never `dict(row)`) | `tests/test_api_no_secrets.py` (`FORBIDDEN`) |
| Change the SPA or Watch Content-Security-Policy | `dashboard/spa_host.py` `SPA_CSP`; `dashboard/watch_page.py` `WATCH_CSP` | `tests/test_api_foundation.py`, `tests/test_watch_api.py::test_watch_page_has_its_own_csp_and_referrer_policy` |
| Change the app-wide headers (framing, no-store) | `dashboard/dashboard.py` `_no_store_html()` | `tests/test_api_foundation.py::test_every_kind_of_response_forbids_framing` |
| Add a public route outside the API | `dashboard/dashboard.py`, with a comment saying why it needs no sign-in | `tests/test_public_routes.py`; the unauthenticated surfaces table here; [Routes](../dashboard/routes.md) |
| Add a secret or any new setting key | `common/backup.py` `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS`; a credential also goes in `HASHED_SETTINGS` or `ENCRYPTED_SETTINGS` | `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded` and `::test_every_credential_setting_declares_how_a_backup_protects_it`; `tests/test_api_no_secrets.py` `FORBIDDEN`; the [secrets inventory](#secrets-inventory); [Backup secrets and encryption](backup-encryption.md); [Schema](../database/schema.md) |
| Change what a backup contains or how its secrets are protected | `common/backup.py`; `common/secret_envelope.py`; `dashboard/services/settings_backup.py` `BackupExport.zip()`, `dashboard/services/settings_restore.py` `BackupRestore.restore()` | `tests/test_backup.py`, `tests/test_secret_envelope.py`, `tests/test_api_settings.py`; [Backup secrets and encryption](backup-encryption.md); [Deployment](../server/deployment.md) |
| Change how the CA is generated | `proxy/entrypoint.sh` and `dashboard/services/settings_ca.py` `CaStore.regenerate()` (keep them identical) | `tests/test_api_settings.py` (`test_ca_upload`, `test_ca_regenerate`); [Proxy](../server/proxy.md) |
| Change the dashboard's HTTPS front or certificate | `dashboard-tls/haproxy.cfg`; `dashboard/dashboard_tls.py` | `tests/test_dashboard_tls_front.py`, `tests/test_dashboard_tls.py`; [Dashboard TLS](../server/dashboard-tls.md) |
| Change which proxy headers Flask trusts | `dashboard/dashboard.py` `_waitress_options()` | `tests/test_dashboard_tls_front.py::test_dashboard_trusts_forwarded_headers_only_from_the_local_front` |
| Change the MAC-spoof guard | `common/identity.py` `_hold_move()`; `controller/move_verifier.py` (`SETTLE_SECONDS`, `ANSWER_SECONDS`) | `tests/test_mac_spoof_guard.py` |
| Change a DNS rule source | `controller/dns_rules.py`, `controller/dns_policy.py` | `tests/test_controller_dns_rule_sources.py`, `tests/test_controller_dns_rules.py`; [DNS filtering](../features/dns-filtering.md) |
| Change the anti-DoH list | `controller/dns_rules.py` `DOH_CANARY_DOMAINS`, `DOH_PROVIDER_DOMAINS` | `tests/test_controller_dns_rules.py::test_the_anti_doh_canary_is_nxdomain_and_providers_are_plain_suffix_denies_off_the_report`; [DNS filtering](../features/dns-filtering.md) |
| Change a container's user, capabilities or volumes | `docker-compose.yml`; the service's `Dockerfile` | the [privileges tables](#container-and-host-privileges); [Server overview](../server/overview.md) |
| Change a host unit's sandboxing | `diagnostic-poller/*.service`, `nic-tuning/optigate-nic-tuning.service` | [Host services](../server/host-services.md) |
| Change log retention | `dashboard/dns_report_sync.py` (`ACCESS_LOG_RETENTION_DAYS` and siblings), `controller/yt_sync.py` `HISTORY_DAYS`, `common/system_events.py` `_MAX_STORED_EVENTS` | the [privacy table](#what-is-recorded-about-household-members); [Schema](../database/schema.md) |

## Threat model and trust boundaries

### Who is trusted

| Party | Trust | What they can do |
|---|---|---|
| The admin (a parent) | Trusted | Holds the dashboard login; everything is configured through it. Backups and the YouTube credentials flow through the admin. |
| Code and accounts on the OptiGate host | Trusted | Anything running on the box can read the database and the CA key, reach every loopback listener (host networking), and set the proxy headers on `127.0.0.1:8788`. Membership in the `docker` group is root-equivalent. |
| A household member on a managed device | **Primary adversary** | Wants around the filter: another DNS server, DoH/DoT, a hosts-file entry, a VPN, another browser, dev tools, a copied MAC, a guessed password. Must never widen their own access or see anyone else's data. |
| A guest or any other LAN device | Adversary | Starts PREAUTH (captive portal, nothing forwarded) until the admin decides; can probe every LAN-facing port. |
| Upstream sites, DNS answers, third-party lists | Untrusted input | Hostnames, SNI, paths, `Referer`, list contents and API responses are parsed defensively and size-capped. |

### Trust boundaries

| Boundary | What crosses it | What guards it |
|---|---|---|
| Admin browser → `dashboard-tls` (8787) | admin requests | TLS 1.2+, admin auth on every non-public route, Origin check, CSRF token (API), login limiter |
| `dashboard-tls` → Flask (`127.0.0.1:8788`) | proxied HTTP plus `X-Forwarded-For`/`-Proto` | HAProxy deletes any client-sent `X-Forwarded-For` and sets its own; waitress trusts those headers from `127.0.0.1` only, one hop (`_waitress_options()`) |
| LAN device → block page, portal, Watch API | unauthenticated requests | identity by source IP; each handler reads or writes only the caller's own rows |
| Squid → `sni_helper.py`/`authz_helper.py` | one request per stdin line | local pipes only (no socket); `common/squid_helper.run()` checks the field count and turns any exception into `ERR` |
| Dashboard → OptiGate DNS App (Check a name) | one TXT query from `127.0.0.1` to Technitium's DNS port | the App answers explain names only for the box (127.0.0.0/8, ::1, 0.0.0.0, ::), so a LAN device can't read the household's rules; the API route needs the admin session; an explanation writes no event |
| Dashboard → sni-router credentials | a handoff file on a shared volume | file modes and dedicated volumes; no Docker socket anywhere |
| Controller → arp-worker | IPC on `/run/optigate/arp-worker.sock` | `SO_PEERCRED` UID check against `-controller-uid` (`CONTROLLER_UID`, default 0); volume `optigate_run` mounted by those two only |
| Controller → Technitium | HTTP API on `127.0.0.1:${TECHNITIUM_API_PORT}` | loopback bind with `--stop-if-bind-fails`, sni-router's LAN drop for the port, the token file (read-only mount, never an environment variable), and the controller's bind check every cycle (`dns_server` events) |
| Controller → sni-router | HAProxy admin socket `/run/sni-router/haproxy-admin.sock` (`mode 600 level admin`) | volume `optigate_sni_router_run`, shared with the controller only |
| technitium (parses LAN DNS as root) → dashboard | `/config/dns/events/*.jsonl`, `/config/dns/counts/*.jsonl` | the dashboard opens `events/` and `counts/` itself without following a link (Linux: one `O_DIRECTORY|O_NOFOLLOW` descriptor for every listing, open and delete), reads only regular files, never follows links, caps each at 1 MiB, parses each line strictly and keeps only lower-case DNS names; a count must be a whole number from 1 to 1,000,000,000 with a valid hour, address and reason (`dashboard/dns_report_sync.py`) |
| sni-router (parses LAN TLS as root) → the rest of the box | — | its own volume `optigate_sni_router`; never mounts the database or the CA key |
| Internet → `technitium-builder` (release archives, source, NuGet packages) | third-party code, built unprivileged | uid 1000 with no capabilities and `no-new-privileges`; its own volume only, no secret, bridge network; archive SHA-256 known, recorded at first download or checked against the release tags' commits |
| `technitium-builder` → `technitium` (runs as root) | builds on `optigate_technitium_versions` | the entrypoint copies a build into root-owned `active/` once and runs it only when its tree hash matches the one the builder reported when it finished, which the controller passed in the switch request; later changes under `dns/` can't reach what runs |

### Network exposure and the DASHBOARD_BIND decision

All compose services but `technitium-builder` run with `network_mode: host`, so each program's own bind address is the only thing deciding exposure; Docker port publishing plays no part.

| Port | Listener | Bind | Reached by | Authentication |
|---|---|---|---|---|
| 8787 | `dashboard-tls` (HTTPS; plain HTTP is redirected) | `DASHBOARD_BIND` (default `127.0.0.1`) | the admin's browser only: `/blocked` and `/watch` there redirect to port 443 | per route (see [Unauthenticated surfaces](#unauthenticated-surfaces)) |
| 8788 | Flask under waitress | `127.0.0.1` (`DASHBOARD_HOST`) | `dashboard-tls` only | same app |
| 80 | `block_page_server.py` | `0.0.0.0`, started only when `DASHBOARD_URL` is set | any LAN device (the DNS App answers denied names with the box) | none |
| 443 | `kids-tls` (HAProxy, `dashboard-tls/kids.cfg`) | `0.0.0.0` | any LAN device opening `https://optigate.home`; the handshake is refused for any other name and for none | none: the landing page, and the kids' paths of the dashboard app only (`dashboard/kids_front.py`), each computed for the caller's own device |
| 8789 | `block_page_server.py` `start_behind_front()` | `127.0.0.1`, started only when `DASHBOARD_URL` is set | `kids-tls` only | none (the device's own details; the client address comes from `kids-tls`) |
| 3131 | `captive_portal_server.py` | `0.0.0.0`, unless `CAPTIVE_PORTAL_DISABLED` is set | PREAUTH devices' port 80, redirected by nftables | kid login |
| 3129 | Squid `http_port 3129 intercept` | all addresses | `bump_v4` devices' tcp/80 (nftables redirect) | identity by source IP |
| 3130 | sni-router `bind :3130 transparent` | all addresses | `bump_v4` devices' tcp/443 (nftables redirect); a connection made to the port itself is refused | identity by source IP (in Squid) |
| UDP 51820 (`-listen-port`) | `tunnel-manager`'s tunnel interface (`away` profile, `phase3/tunnel-manager`) | all addresses; the only port meant to be forwarded from the internet | managed and admin phones, at home or away | the phone's key; a peer reaches only the ports its firewall set allows ([tunnel-manager](../server/tunnel-manager.md)) |
| `DNS_PORT` (5356) | Technitium DNS | `0.0.0.0` | every intercepted device's DNS (ports 53/853 redirected) | per-client policy in the OptiGate DNS App; recursion for private networks only |
| 53 on `127.0.0.153` | Technitium DNS, the box's own resolver (`dns_layout.BOX_RESOLVER`) | `127.0.0.153`, loopback; `localnet_guard` drops LAN packets to `127.0.0.0/8` | Squid and `common/destination_check.py` while Technitium answers the devices | none: the plugin leaves lookups from the box (`127.0.0.0/8`) unfiltered. It keys on the client's source address, not on the listener, so a LAN packet that got here would still be filtered as its sender |
| 5380 (`TECHNITIUM_API_PORT`) | Technitium web console and API | `127.0.0.1`, kept there by `--stop-if-bind-fails`; sni-router's `localnet_guard` drops LAN packets to this port | OptiGate only (the console by SSH port-forward) | static API token; admin login |
| 8404 | sni-router stats page | `HAPROXY_STATS_BIND` (default `127.0.0.1`) | debugging escape hatch | user `optigate`, a random password made at every start |
| 3128, 3140 | Squid's internal ports | `127.0.0.1` | Squid itself; sni-router's relay to 3140 | — |


`DASHBOARD_BIND` is the one exposure decision the admin makes. `127.0.0.1` keeps the admin login on the box (remote access via SSH port forwarding). `0.0.0.0` puts the login page in front of every LAN device, protected only by TLS and the login limiter. No kid-facing page needs it since internal #209: the friendly `/blocked` page with its Request approval button is at `https://<optigate hostname>/blocked` (Squid's `deny_info` points there), and the certificate downloads from `http://<optigate hostname>/ca-cert` on port 80. A household can keep the admin login on the box and lose nothing a child's device uses. The Watch page does not need it either: it is served at `https://<optigate hostname>/watch` on port 443 by `kids-tls`, a separate origin from the admin dashboard, so a script on a kids' page cannot reach an admin session.

Loopback-only listeners also depend on sni-router's `localnet_guard` chain: `net.ipv4.conf.all.route_localnet=1` (required by the sni-router relay) disables the kernel's own drop of LAN packets addressed to `127.0.0.0/8`, and `localnet_guard` restores it (see [Known, accepted gaps](#known-accepted-gaps)). The same chain drops LAN packets addressed to the box on Technitium's API port, so that API stays private even if it were bound more widely.

### Out of scope

- Internet-facing deployment, multiple households, untrusted or multiple admins.
- IPv6: nothing is intercepted over IPv6. IPv6 must stay off on the router; `optigate-ipv6-watch.service` and `dashboard/ipv6_watch.py` (event source `ipv6_watch`) only report it. AAAA filtering (Rules → Filters → DNS protections, on by default) withholds IPv6 addresses from filtered devices while a name has an IPv4 one. It narrows the gap, it doesn't close it: IPv6 literals, names with only IPv6 addresses, HTTPS-record `ipv6hint` values and unfiltered devices still reach IPv6.
- Devices the admin sets to "Not filtered" (BYPASS): outside the system by choice.
- Native apps that pin certificates, and anything that reaches its server by IP literal without DNS (see the DNS-pinning gap below).
- Physical access to the box, and a compromised admin browser or admin account.

## Admin authentication

### Password hashing

`common/auth.py` is stdlib-only because `common/` is copied into the proxy image, which never runs pip.

| Item | Value |
|---|---|
| Algorithm | PBKDF2-HMAC-SHA256 (`ALGORITHM = "pbkdf2_sha256"`) |
| Iterations | `ITERATIONS = 260_000`; stored in each hash, so raising it keeps existing hashes valid |
| Salt | 16 random bytes (`os.urandom(16)`) |
| Encoded form | `pbkdf2_sha256$<iterations>$<salt hex>$<digest hex>` |
| Comparison | `hmac.compare_digest` |
| Malformed or `None` hash | `verify_password()` returns `False`, never raises |
| Used for | `settings.admin_password_hash`; `users.password_hash` (kids' captive-portal passwords, set by `dashboard/services/users.add_user()` and `reset_password()`) |

`verify_admin_credentials()` always runs the PBKDF2 check and compares the username with `hmac.compare_digest`, so response time doesn't reveal whether the username was right. An unset expected username or hash fails closed. PBKDF2 has no length limit.

### The initial admin password

`bootstrap_admin()` in `dashboard/dashboard.py` runs at import time. If `settings.admin_username` is missing it stores `DASHBOARD_USER` (default `admin`). If `settings.admin_password_hash` is missing it hashes `DASHBOARD_PASSWORD`, or generates `secrets.token_urlsafe(12)` and prints it once to stderr (`docker compose logs dashboard`). `setup.sh` normally generates the password itself (`random_secret 12`) and writes it to `.env`. After the first run neither variable is read again: the login lives in the database and changes through `PUT /api/v1/settings/admin` (`dashboard/services/settings_accounts.AdminLogin.update()`). A blank password keeps the current one; the username may not contain `:` or control characters.

### Admin sessions

| Aspect | Implementation (`dashboard/admin_sessions.py`, `dashboard/webapi/auth_routes.py`) |
|---|---|
| Sign-in | `POST /api/v1/auth/login` with JSON `{username, password}`: the limits first (`429` with `Retry-After: 60` for the address or `900` for the account, before the body is read), a 16 KB body cap, then `verify_admin_credentials()`. A failure records a limiter failure (against the account only when the username was right), a log warning and a `dashboard_admin_login` Events row and answers `401` with no `WWW-Authenticate` header, so a browser never shows its own prompt; a success clears that address's failures, never the account's |
| Token | `secrets.token_urlsafe(32)` in cookie `og_session`: `HttpOnly`, `SameSite=Strict`, `Path=/`, `Secure` when `request.is_secure` (always behind `dashboard-tls`), `Max-Age` 7 days |
| Storage | `admin_sessions` row keyed by the token's SHA-256 (`token_hash`), plus `csrf_token`, timestamps, `client_ip`, `user_agent` (first 200 characters). A copied database can't be replayed as a cookie. |
| Lifetime | `IDLE_TIMEOUT` 12 h on `last_seen_at` (written at most once per `TOUCH_INTERVAL`, 1 min); `ABSOLUTE_LIFETIME` 7 days. Expired rows are deleted on lookup and at every sign-in. At most `MAX_SESSIONS` (50) live rows; the least recently used go first. |
| Fixation | Sign-in revokes the browser's current cookie and issues a new token |
| Oversized cookie | Values over `_MAX_TOKEN_LEN` (100) are rejected without a database lookup |
| CSRF token | `secrets.token_urlsafe(32)` per session, returned by sign-in and `GET /api/v1/auth/session`; the SPA keeps it in memory only, never in `localStorage` (`spa/src/auth/authStore.ts`) |
| Sign-out | `POST /api/v1/auth/logout` deletes the row and clears the cookie; a replayed cookie is refused afterwards |
| Password change | `revoke_all(keep_token=...)`: every other session ends, the one making the change stays |
| Backup restore | A restore that changes `admin_username` or `admin_password_hash` revokes every session |
| Not revoked by | A username-only change |
| From an admin phone away from home | A sign-in from a tunnel address records the phone (`admin_peer_id`). That session works only from that phone, ends after 30 min idle or 12 h, and goes when the phone is removed; a home session never works from a phone, nor a phone's session at home. Every remote sign-in writes an Events entry and sends a content-free ntfy alert |

### Remote callers

The away-from-home tunnel can carry admin phones to the dashboard (design and threat model). Off by default (`admin_tunnel_enabled`), and it turns on only at home, with away from home on, ntfy alerts set up and a `DASHBOARD_BIND` the tunnel can reach.

- **The firewall** (`phase3/tunnel-manager`, set `t_admin`): an admin phone skips every redirect, may open only TCP 8787 on the box's home address (`DASHBOARD_URL`'s host, the only address in its configuration) or tunnel address (forwarded to `DASHBOARD_BIND` when that is one other address), and is never forwarded. A child's peer still gets no 8787.
- **The API guard** (`dashboard/webapi/guards.py`, `dashboard/services/remote_admin.py`) is the second line: an address inside the tunnel range is served only if it is in `admin_peers` and both switches are on; any other gets `403 remote.refused` before the sign-in.
- **Away or at home:** the phone is at home while its tunnel connects from inside `local_network` or from the home's own public address, where the router loops back a phone whose traffic doesn't go through the box (`admin_peers.last_endpoint`, from `tunnel-manager` every 10 seconds; `tunnel.HomeNetwork`). Away, a write must be remote-OK (`dashboard/webapi/remote_policy.py`); the at-home list (the admin account, adding admin phones, away from home's settings, a device's key, backups, the CA, network, interception and DNS server settings) and anything not listed answer `403 remote.at_home_only` and write an Events entry. A test fails if a write endpoint is in neither list. Every change made away goes into Events with the phone's name, and a session's first use away sends a content-free alert. Reads are all remote-OK: no API read returns a secret.
- **Accepted:** passing as at home from outside would need the phone's key, the password and a forged home-network or home public source address carried by the internet and the home router (replies to it go to the router; a forger whose provider passes it could count as at home for up to about 10 seconds); on the home network, the phone with the password gets what the home address already gives. Away with the tunnel off, another network's device on the box's home address gets the phone's bookmark: the certificate warning is the stop sign (the setup steps say so). A password saved in the phone's browser without a screen-lock prompt removes the second factor (the setup steps say not to save it, or to require the fingerprint for autofill); until a stolen phone is removed, a thief who also knows the password has the remote-OK actions; the phone's tunnel key sits in the VPN app's own storage, not hardware-backed storage (threat model rows 4 to 6).

A stolen cookie works until it expires, the admin signs out, or the password changes. A Basic `Authorization` header opens nothing (`tests/test_api_auth.py::test_basic_auth_opens_nothing_even_with_the_right_password`), and a signed-out request never counts against the limiter.

### Login rate limiting

`common/rate_limit.RateLimiter` is a sliding window of failure timestamps per key: thread-safe, in memory, per process. It holds only keys with a failure inside the window: checking an unknown key stores nothing, and expired keys are dropped once more than 1,024 are held.

| Limiter | Module | Key | Limit | Shared with | Cleared on success |
|---|---|---|---|---|---|
| `AdminSignInLimits` per address | `dashboard/webapi/sign_in_limits.py` | client IP (`request.remote_addr`) | 5 failures / 60 s | `POST /api/v1/auth/login` and every admin-password re-check, through `webapi.context.Deps.sign_in_limits` | yes |
| `AdminSignInLimits` account | `dashboard/webapi/sign_in_limits.py` | the one admin account; a guess counts only when it named the admin username | 10 failures / 15 minutes, from any address; a browser that has signed in before has 10 of its own instead (`webapi/known_browser.py`), so a device at home can't keep the admin out and a copied cookie can't guess without a limit, and the lock sends an alert (`services/sign_in_alert.py`) | the same | no: a guesser's failures keep counting while the admin signs in |
| `_LOGIN_LIMITER` | `dashboard/captive_portal_server.py` | client IP | 5 failures / 60 s | — | no: one kid's success must not hand a guesser on the same device a fresh budget |
| `_ACCOUNT_LIMITER` | `dashboard/captive_portal_server.py` | lowercased username of an existing account (a made-up name holds nothing) | 10 failures / 300 s | — | no |

A limited request is refused before the password is checked, so even the right password is refused and no PBKDF2 time is spent. An attempt is counted before its check (`try_acquire()`) and given back when the password was right, so guesses sent at the same moment can't all get through. The portal, with a thread for every connection, runs at most two password checks at once (`_PASSWORD_CHECKS`). The per-account limiters exist because a LAN device can change its IP. The admin limiter and the portal limiters are separate instances on purpose: a flood against one surface must not lock out the other. All state is lost on a dashboard restart (an accepted gap). The client IP is the real one because `dashboard-tls` sets `X-Forwarded-For` and Flask trusts exactly one hop.

### Failed-login records

- `system_events` rows (Events page): source `dashboard_admin_login` (admin sign-in) or `captive_portal_login`, severity `error`, message with the source IP and the attempted username truncated to 100 characters (`_LOGGED_USERNAME_MAX_LEN`). The attempted password is never logged. Portal rows put the device MAC in `detail`, which the "New on the network" card reads.
- A successful admin sign-in records nothing; a successful kid login records one `info` row (username, MAC, IP).
- The same facts go to the dashboard container's log.

## Request protections

### Cross-origin write rejection

`_reject_cross_origin_writes()` is an app-level `before_request`, so it runs before every blueprint, including the API and the Watch API. For `POST`, `PUT`, `PATCH` and `DELETE`, the first header present out of `Origin`, `Referer` must name this host (`urlparse(value).netloc == request.host`), or the request gets a plain-text `403 Cross-origin request blocked.`. A request with neither header passes: it comes from a non-browser client that has no ambient credential to abuse. Only host and port are compared, not the scheme. Nothing enforces that `GET` never changes state; keep it that way.

### API layers

`dashboard/webapi/guards.py` `install()` adds a blueprint `before_request` that runs, in order:

1. The method must be `GET`, `HEAD`, `POST`, `PUT`, `PATCH` or `DELETE`. Anything else, including a CORS `OPTIONS` preflight, gets `405 http.405`.
2. A write must be `application/json`, or `multipart/form-data` for the five upload endpoints (the CA pair, a backup's preview and its restore, the device CSV import, the OptiGate app's APK); otherwise `415 request.json_required`. A bodyless `DELETE` is allowed. A cross-site HTML form can only send urlencoded, multipart or plain-text bodies and can't set headers, so it never reaches a JSON endpoint; this is also what keeps the public sign-in endpoint safe from login CSRF.
3. The caller's address is checked (`services/remote_admin.caller()`): an address inside the tunnel range that isn't an enrolled admin phone, or any tunnel address while remote admin is off, gets `403 remote.refused` before anything else, the sign-in included.
4. Except for `PUBLIC_ENDPOINTS` (`api.auth_login`), a live session is required, and it must have been started where the request comes from: at home, or from that one admin phone (`admin_sessions.admin_peer_id`). `401 auth.required` otherwise, with no `WWW-Authenticate`, so the browser never shows its Basic prompt. A session's first use from away alerts the admin.
5. A write must carry `X-CSRF-Token` equal to the session's `csrf_token` (`hmac.compare_digest`): `403 auth.csrf` otherwise. From away, a write must also be one `webapi/remote_policy.py` allows remotely (`403 remote.at_home_only`); each one that succeeds goes into Events.

The blueprint's `after_request` sets `Cache-Control: no-store`. No `Access-Control-*` header is ever sent, so another origin can't read an API response.

### Response headers per surface

The app-level `_no_store_html()` adds `X-Frame-Options: DENY` to every Flask response and `Content-Security-Policy: frame-ancestors 'none'` with `setdefault`, so a route that sets its own stricter policy keeps it.

| Surface | Content-Security-Policy | Caching | Other headers |
|---|---|---|---|
| Classic pages and `/blocked` | `frame-ancestors 'none'` only. The pages use inline `<script>` and `<style>`, so CSP gives no script protection there; Jinja autoescaping does. | HTML: `no-store, must-revalidate` and `Pragma: no-cache` | `X-Frame-Options: DENY` |
| SPA `/app/` (`spa_host.SPA_CSP`) | `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; manifest-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'` (`'unsafe-inline'` styles because MUI's Emotion injects `<style>` elements) | `index.html` `no-store`; `/app/assets/*` `public, max-age=31536000, immutable` | `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`; assets resolved with `send_from_directory` (no path escape) |
| API `/api/v1/*` | `frame-ancestors 'none'` | `no-store` | JSON bodies only |
| Watch `/watch`, `/watch/yt/<name>` (`watch_page.WATCH_CSP`) | as the SPA, except `img-src 'self' data: https://i.ytimg.com https://yt3.ggpht.com`, `frame-src https://www.youtube-nocookie.com`, and no `manifest-src`/`worker-src` | page `no-store`; player scripts `no-cache` | `Referrer-Policy: origin` (the embedded player must send the Watch origin as its Referer, which the proxy's embed check compares), `nosniff` |
| Watch API `/watch/api/v1/*` | `frame-ancestors 'none'` | `no-store` | — |
| `/sw.js` | `frame-ancestors 'none'` | `no-cache` | the worker only caches `/static/` assets, never a page |
| Block page server (port 80) | none (not Flask) | none | static HTML, no script; the `Host` header is HTML-escaped |
| Captive portal (port 3131) | none (not Flask) | `no-store` | static HTML, no script; every dynamic value HTML-escaped |

There is no HSTS header: the certificate comes from a private CA, and HSTS would turn an untrusted-certificate warning into a hard failure.

### Request size limits

| Limit | Where | Value |
|---|---|---|
| Any admin request body | `dashboard/dashboard.py` `ADMIN_MAX_BODY_BYTES`, and the same in `dashboard-tls/haproxy.cfg` | 8 MiB |
| A body on a path that needs no sign-in (`/kids`, `/watch`, `/managed/api/v1/*`, `/blocked/request-approval`, ...) | `dashboard/kids_front.py` `KidsFront.MAX_BODY_BYTES`, and the same in `kids.cfg` and `haproxy.cfg` | 1 MiB (the OptiGate app's largest request is a 256 KB part) |
| The backup restore and the app upload | `RESTORE_REQUEST_MAX_BYTES`, `UPLOAD_LIMIT_BYTES`; the fronts allow these sizes only with a session cookie, and take one body over 8 MiB at a time (`backend dashboard_uploads`) | 50 MB + 1 MiB; 201 MiB |
| Anything waitress stores before Flask sees it | `_waitress_options()` `max_request_body_size` | 201 MiB (its default is 1 GiB) |
| Connections from one address, ports 443 and 8787 | `dashboard-tls/kids.cfg`, `haproxy.cfg` (`sc0_conn_cur`) | 40 |
| Connections to sni-router, port 3130 | `sni-router/haproxy.cfg.template` | 1,000 from one address, 10,000 in all |
| Connections to the dashboard in all | `dashboard.CONNECTION_LIMIT` | 500 (waitress's default is 100) |
| Chunked request bodies | both HAProxy configs | refused (400) |
| Sign-in body | `webapi/auth_routes.SIGN_IN_MAX_BYTES` | 16 KiB |
| Backup upload | `dashboard/services/settings_backup.BACKUP_UPLOAD_MAX_BYTES` | 50,000,000 bytes |
| Backup, unpacked | `dashboard/services/settings_backup.BACKUP_UNPACKED_MAX_BYTES` | 50,000,000 bytes, from the sizes the zip states (zipfile reads no more than that) |
| CA certificate or key upload | `dashboard/services/settings_ca.CA_UPLOAD_MAX_BYTES` | 64,000 bytes each |
| Captive portal POST | `captive_portal_server._MAX_BODY_BYTES` | 16 KiB; a negative or larger `Content-Length` is refused (400/413) without reading |
| Idle connection on port 80 or 3131 | handler `timeout` | 15 s |
| API text fields | `dashboard/webapi/payload.py` `max_len` per field | e.g. sign-in username 200, password 1024 characters |
| Watch search query | `dashboard/services/youtube_watch.MAX_QUERY_LEN` | 100 characters |
| Pending Watch requests | `dashboard/services/youtube_watch.REQUESTS.max_pending` (enforced by `curated_requests.create()`) | 20 per person |
| Session cookie | `admin_sessions._MAX_TOKEN_LEN` | 100 characters |
| Usernames written to logs | `_LOGGED_USERNAME_MAX_LEN` | 100 characters |

### Error responses

`dashboard/webapi/errors.py` gives the whole API one shape: `{"error": {"code", "text", "params", "field"?}}`. An unhandled exception is logged with its traceback (`log.exception`) and answered `500 server.internal` with a generic sentence; unknown `/api/` paths get JSON 404/405 from `install_app_handlers()`. Classic routes use Werkzeug's default error pages (the app never runs in debug mode). Service errors (`dashboard/services/result.ServiceError`) carry admin-facing text, never internals.

### Output escaping and query construction

- The one server-rendered admin-side page left, `/blocked`, renders through `render_template_string`, which autoescapes. The admin app (React) escapes everything it shows. A moved classic address redirects to a target built from `ui_links`' fixed route table and query-key allowlist, never from the request (no open redirect).
- The two stdlib servers (`block_page_server.py`, `captive_portal_server.py`) build HTML with `str.format` and `html.escape()` every dynamic value.
- SQL values always go through `?` parameters. A few queries splice in fixed fragments with f-strings (`dashboard/services/pausing.set_quarantine()`'s `where_sql`, Activity filters in `dashboard/services/report.py`, the column choice in `dashboard/services/youtube_watch.live_searches_today()`); never build those fragments from request data. `common/backup.restore_config()` takes column names from the uploaded file, so each is checked against `PRAGMA table_info` before the INSERT.
- Admin-typed regexes (`domains.pattern`, `domain_paths.pattern`, category patterns) run through `matching._search_with_timeout()`: a 0.5 s cap via `SIGALRM` on the main thread, or a killable isolated worker process elsewhere. A timeout counts as no match.
- Outbound HTTP (category lists, the YouTube API and player scripts, Technitium's API) uses `ProxyHandler({})`, ignoring proxy environment variables. Category and filter-list subscription URLs are refused unless they are `http`/`https`, not `localhost`, and not an address outside the public internet in any spelling the resolver accepts (`127.1`, `2130706433` and `0x7f000001` are loopback). One class decides, `common/fetch_target.FetchTarget`, and it runs when a URL is saved (`dashboard/services/categories.validate_subscription_url()`, which `services/filter_lists.py` uses too), at every fetch (`common/category_fetch._fetch()`, so a restored URL and an `include:` line are checked too) and at every redirect (`_PublicOnlyRedirects`). A host with a `%` escape or a non-ASCII character is refused, since urllib decodes those later. `PublicConnector` looks a name up once, refuses it if any address is private, and connects to the addresses it checked, so DNS rebinding doesn't get past it either.
- The blocked-services list (`common/service_catalog.py`) is a third party's file, fetched from a fixed public address through the same `category_fetch._fetch` (public-only redirects, 20 s, 64 MiB). It is checked whole before it replaces the stored copy (at most 8 MiB, 1,000 services, 2,000 rules of at most 1,024 characters each, ids and groups `[a-z0-9_]{1,64}`, printable names); one bad service refuses the download. A hostile or broken list can add names to a turned-on service (more blocking) but can't allow anything, change who is blocked or reach any other setting; a service it drops keeps its last domains. Its icons (SVG markup) are neither stored nor shown.

## TLS and certificates

### The SSL-Bump CA

| Item | Value |
|---|---|
| Created by | `proxy/entrypoint.sh`, on any start where `ca_cert.pem` or `ca_key.pem` is missing |
| Shape | Self-signed RSA 2048, SHA-256, 3650 days; `basicConstraints=critical,CA:TRUE`, `keyUsage=critical,keyCertSign,cRLSign`. No name constraints: it can sign a certificate for any hostname. |
| Subject | `/O=${CA_ORG:-OptiGate}/CN=${CA_COMMON_NAME:-OptiGate CA}`; compose passes neither variable, so the defaults apply unless the admin regenerates with other names |
| Files | `/config/ssl_cert/ca_cert.pem` and `/config/ssl_cert/ca_key.pem` on the `optigate_config` volume, owned by `proxy` (uid 13) |
| Key permissions | Generated under `umask 077`; `chmod 600` again at every proxy start. The dashboard writes keys with `dashboard/services/settings_ca.PrivateFile.write()`, 0600 from creation. |
| Used by | Squid (`https_port 127.0.0.1:3140 ... cert=... key=...`, read only when Squid starts); the dashboard (signs its own HTTPS certificate, CA management, backups) |
| Also readable by | `controller` and `nftables-manager`: they mount `optigate_config` for the database and run as root with `DAC_OVERRIDE`. Both also hold `CHOWN` (for the database's WAL files), which gives them no access to the key they did not already have |
| Never mounted by | `dashboard-tls`, `sni-router`, `technitium` |
| Dashboard paths | `OG_CA_CERT_PATH` (compose: `/config/ssl_cert/ca_cert.pem`); `OG_CA_KEY_PATH` defaults to `ca_key.pem` in the same directory |
| Minted leaves | Squid's `security_file_certgen` caches them in `/var/lib/squid/ssl_db` inside the proxy container |

Trusting this CA means trusting the box to read *any* TLS connection the device makes, not only the domains OptiGate bumps. Install it only on devices the admin will enable for SSL-Bump. A bump-enabled device that doesn't trust it yet sees certificate warnings on bump-mode sites, which is the intended signal that trust isn't set up.

### Downloading, replacing and regenerating the CA

The classic interface's own routes are gone; its old page addresses only redirect into the admin app.

| Action | Route | Notes |
|---|---|---|
| Download the certificate | `GET /ca-cert` (public) | `optigate-ca.crt`, `application/x-x509-ca-cert`; 404 until the proxy has created it; reachable over plain HTTP on purpose. Only the file's certificate blocks leave the box, here, at `/managed/api/v1/ca` and in the enrolment fingerprint (`ca_download.PublicCertificate`), whatever else the file holds. A dashboard start takes a private key out of the file and writes an Events entry that asks for a new CA |
| Upload a pair | `POST /api/v1/settings/ca-cert/upload` | The admin password again (a pair whose key is known decrypts every device's HTTPS once trusted); `CaPair.problem()`: an X.509 certificate with `CA:TRUE` and certificate signing, an unencrypted PEM private key, and matching public keys. Only the certificate blocks of the certificate file are stored (a DER certificate is converted); a private key found in it is left out and the notice says so |
| Regenerate | `POST /api/v1/settings/ca-cert/regenerate` | The admin password again; `CaStore.regenerate()`: the same openssl command as `proxy/entrypoint.sh`; Org and Common Name at most 200 characters and no `/` (it would inject subject fields) |
| Download a backup | `POST /api/v1/settings/backup` | asks for the admin password again; the CA pair travels only in a full backup's encrypted `secrets.enc` ([Backup secrets and encryption](backup-encryption.md)) |
| Restore a backup | `POST /api/v1/settings/backup/restore/preview`, then `POST /api/v1/settings/backup/restore` | asks for the admin password again; a full backup needs its passphrase; the API restores only with the token of a preview the admin agreed to; the pair inside is validated like an upload; a bad pair skips only the CA half |

`CaStore.replace()` first copies the current pair next to itself as `ca_cert.<UTC stamp>.bak.pem` and `ca_key.<UTC stamp>.bak.pem` (both 0600) and never deletes those copies; a second replacement within the same second gets `<UTC stamp>-2`, then `-3`, so no earlier pair is overwritten. The new key and certificate are both written to temporary files first and then renamed into place, key first, so a failed write leaves the installed pair whole. Squid only reads the pair at start, so every change needs `docker compose restart proxy` (`CA_CERT_RESTART_NOTICE`), and every bump device must then trust the new certificate. The dashboard's own HTTPS certificate follows by itself (see [Dashboard HTTPS](#dashboard-https)). Mechanics: [Proxy](../server/proxy.md).

### What is decrypted and what never is

| Traffic | Path | Decrypted |
|---|---|---|
| Any device not in `bump_v4` (PREAUTH, AUTHENTICATED without SSL-Bump, BYPASS) | DNS redirect only; QUARANTINE devices are dropped | Never |
| `bump_v4` tcp/443 to a name not configured `bump`/`splice` (and not an ECH placeholder) | sni-router `direct_backend`, straight to the real destination | Never; Squid never sees it |
| `bump_v4` tcp/443 to a `mode='trusted'` name | sni-router relays it directly; Squid's `ssl_bump splice step2 sni_trusted` is the backstop | Never, and never logged |
| `bump_v4` tcp/443 to a `mode='splice'` name | sni-router → Squid `127.0.0.1:3140`; `ssl_bump peek step1`, then `splice step2 sni_splice_allowed` (SNI-only check) | No |
| `bump_v4` tcp/443 to a `mode='bump'` name | `ssl_bump bump step2 sni_bump`; `authz_helper.py` decides on host, path, show or video | **Yes** |
| A `bump_v4` connection about to be denied | `ssl_bump bump step2 sni_show_block_page` only when `block_page_mode='redirect'` (so a real deny page can be served); otherwise `ssl_bump terminate step2 all` | Only in `redirect` mode |
| `bump_v4` tcp/80 | nftables → Squid 3129, parsed and checked by `authz_helper.py` (including `common/destination_check.py`) | Plaintext already |
| `bump_v4` udp/443 (QUIC) | dropped by nftables; browsers fall back to TCP | — |
| `bump_v4` TCP and UDP 2053, 2083, 2087, 2096, 8443 (HTTPS on Cloudflare's other ports) | refused by nftables, except to the home's own addresses | — |

On a bumped connection Squid verifies the upstream server certificate against the SNI, sends neither `X-Forwarded-For` nor `Via` upstream (`forwarded_for delete`, `via off`), never caches responses (`cache deny all`, so one person's decrypted content can't be served to another), and strips `Alt-Svc`. The client-facing `https_port` accepts TLS 1.2+. `proxy/entrypoint.sh` seeds `block_page_mode=terminate`, because `redirect` shows a certificate warning on every blocked site to a device that doesn't trust the CA. Mechanics: [Proxy](../server/proxy.md), [SNI router](../server/sni-router.md).

### Dashboard HTTPS

- `dashboard/dashboard_tls.py` runs a thread (`dashboard-tls-cert`, every 300 s) that issues an ECDSA P-256 leaf signed by the OptiGate CA: `CA:FALSE`, `digitalSignature`, `serverAuth`, 397 days, a random 128-bit serial. Its names are `localhost`, the optigate hostname (`db.optigate_hostname()`), the host in `DASHBOARD_URL`, and `127.0.0.1`.
- It reissues when the file is missing or empty, isn't signed by the current CA (the admin replaced it), expires within 30 days, or covers different names.
- The certificate and key go atomically to `/tls/dashboard.pem` (`OG_DASHBOARD_TLS_PATH`), mode 0600, on the `optigate_dashboard_tls` volume. The dashboard holds the CA key; `dashboard-tls` only ever sees this leaf.
- `dashboard-tls/haproxy.cfg` serves HTTPS and plain HTTP on one port (the first bytes decide), with TLS 1.2 minimum, ECDHE-ECDSA AES-GCM and ChaCha20 suites only, no session tickets, and ALPN `http/1.1`. Plain HTTP gets a 302 to HTTPS, except `/ca-cert`, which a new device needs before it can trust anything. The internal hops are Unix sockets in the container's own `/tmp` with PROXY protocol v2, not abstract sockets, which every process on a host-networked box could reach and use to forge a client address.
- `dashboard-tls/entrypoint.sh` waits for the certificate and reloads HAProxy (`SIGUSR2`) within 60 s of a change.
- Flask trusts `X-Forwarded-For` and `X-Forwarded-Proto` from `127.0.0.1` for one hop and clears untrusted proxy headers (`_waitress_options()`); HAProxy deletes whatever `X-Forwarded-For` a client sent. A process on the box itself could still connect to `127.0.0.1:8788` and pick its own address; local code is trusted with far more anyway.

Details: [Dashboard TLS](../server/dashboard-tls.md).

## Device identity trust

### Identity is the source address

No per-request credential exists anywhere in the filtering path. `device_identity.resolve_device(conn, client_ip)` returns the `devices` row behind the most recently seen active `device_bindings` row for that IPv4 address; `resolve_user_for_device()` adds the person when the device has a `user_id` (a group- or device-only assignment is still a real identity). Squid's helpers (`%>a`), the block page server, the captive portal and the Watch API all resolve identity this way. Identity therefore means "whichever device currently holds this IP": whoever controls a device, or its IP and MAC, gets that device's policy.

Bindings come from the controller's discovery sources (`controller/discovery.py`, `controller/rtnetlink_listener.py`, active nudges) through `identity.record_binding()`, which:

- drops any IP outside `local_network` (the off-LAN guard), so Docker bridge addresses never become devices;
- runs inside `BEGIN IMMEDIATE`, so two observers can't leave two active rows for one IP;
- lets an unconfirmed neighbour entry (`STALE`, `DELAY`, `PROBE`; forged ARP requests create these) refresh a binding, but never take an IP or a MAC from an active holder;
- holds a move of an Ignore/Bypass device for verification (below);
- auto-creates a PREAUTH `devices` row (`is_authenticated = 0`, overriding the column's default of 1) for a MAC it has never seen.

`resolve_device()` also heals an orphaned active binding (its device was deleted) by attaching it to a PREAUTH row, so a deleted device comes back gated rather than unfiltered. Full model: [Devices and identity](../features/devices-and-identity.md).

Protection away from home adds a second kind of address. While `tunnel_enabled` is on, an address inside `tunnel_range` resolves through `tunnel_peers` and nowhere else, never through a binding, and `record_binding()` refuses one. The VPN proves it: each phone's key is allowed only its own `/32`, and the box drops any packet with a tunnel source that didn't arrive on the tunnel interface. So a tunnel address is a stronger identity than a LAN one, but it still means "whoever holds this device's key" ([Away from home](../features/away-from-home.md)).

### Deny on unknown or spoofed device

| Situation | Outcome |
|---|---|
| Source IP outside `local_network` | `sni_helper.handle_splice()` and `authz_helper.decide()` deny with `outside_lan`, checked before identity; an unparseable IP counts as outside |
| No active binding for the IP | `sni_helper`: deny, logged `not_authenticated`; `authz_helper`: deny, unlogged; captive portal: "couldn't identify your device"; Watch API: `403 watch.unknown_device` |
| A MAC never seen before | PREAUTH: nftables `unauthenticated_v4` redirects its DNS and port 80 to the box and forwards nothing (`forward_contain` chain) |
| An orphaned binding (device deleted) | `unauthenticated_v4`, never "no set"; the DNS policy still covers it (`dns_rules.EligibleDevices` LEFT JOINs from `device_bindings`) |
| A copy of an Ignore/Bypass device's MAC while the real one is online | the move is held and verified; the copy's IP is quarantined (next section) |
| Device quarantined, person or household paused, lockout schedule active | QUARANTINE: the device reaches the box's own tcp 80 and 443 (the Troubleshooting Page and the Kids Dashboard) and DNS, where the DNS App answers every name with the box's address and looks nothing up; everything else is dropped, forwarded traffic included. Never port 8787 |

Deny-by-default applies to traffic that reaches the box. A device that discovery hasn't recorded yet has no binding, so `controller/desired_state.py` doesn't make it an ARP target and its traffic goes straight to the router, unfiltered, until the controller's next cycle after discovery; the same holds for a new address during a held move. Discovery and its timing: [Interception](../server/interception.md).

A managed phone is not an ARP target while its heartbeat (under 45 minutes old) says always-on VPN and lockdown are on and its tunnel connects from home (`controller/unintercepted_phones.py`): Android then sends all its traffic through the tunnel, where the same policy applies. Nor is one whose heartbeat names an emergency bypass, which only a parent's code starts: it is meant to be unfiltered but for its backup filter. What is left alone is the address in the heartbeat's `wifi_address`, not the MAC, when it is held by the phone's own device or by an unassigned device with a randomized MAC (the phone itself, under a MAC the box doesn't know). So a laptop using the phone's MAC is intercepted at any other address, and also while the phone is away, because the tunnel then doesn't come from home. The MAC-spoof guard below doesn't cover a managed phone's MAC: it watches only Ignore and Bypass devices.

Residuals. A copy of the phone's MAC that also takes the phone's address, once the phone is switched off, is intercepted when the box has heard nothing from the phone (tunnel handshake or check-in) for 20 minutes; the wait is that long because a sleeping phone may check in only every 15. In a bypass, and on a randomized MAC, the wait stays 45 minutes, because interception could cut the phone's internet there; and a bypassed phone whose app doesn't report its address yet is known by its MAC alone. While the phone is at home, a device that takes its address fights with it over that address.

A blank `local_network` turns the LAN check off everywhere (`matching.ip_in_configured_lan()` returns `True`); that exists only for Docker Desktop testing, where real client addresses aren't visible.

### MAC-spoof guard and quarantine

The guard covers devices whose own or group's `ignored` or `bypass_login` flag is set: the ones whose identity is worth stealing.

```text
discovery confirms MAC M (an Ignore/Bypass device, active at IP A) at a new IP B
  -> identity._hold_move(): binding unchanged; binding_move_checks row (M, A, B)
  -> controller/move_verifier.check_once(), SETTLE_SECONDS (60 s) after detection:
       active_scan.nudge(A): one UDP datagram, so the kernel ARPs for A
  -> ANSWER_SECONDS (10 s) later:
       A re-confirmed after the nudge -> two machines share M: spoofing
            spoof_quarantine row for B; system_events source 'mac_spoof' (error)
       A silent                       -> genuine DHCP move:
            identity.record_binding(..., allow_held_move=True)
  -> controller/policy_state.py puts every spoof_quarantine IP in quarantine_v4;
     controller/desired_state.py keeps it an ARP target so the drop applies
```

- `record_binding()` never binds the copied MAC to a quarantined IP; a different MAC confirmed at that IP clears the quarantine.
- The admin releases it on the Devices page: `POST /devices/spoof-quarantine/clear` or `DELETE /api/v1/spoof-quarantine/<ipv4>` (`dashboard/services/devices.clear_spoof_quarantine()`, which logs a `mac_spoof` recovery event).
- A genuine DHCP move of such a device takes about 70 s to apply; until then its new address isn't intercepted.
- An address borrowed from another device goes the same way: a device confirmed at an address it held before, while its own address still answers and the device bound there now is silent. It is quarantined with a `mac_spoof` event instead of keeping the silent device's policy, until that device is confirmed there or the borrower's own address stops answering. This covers every device, not only Ignore and Bypass ones.
- `binding_move_checks` and `spoof_quarantine` are network-observed state and never backed up.
- Not covered: a copy used while the real device is offline, and copies of ordinary devices (see [Known, accepted gaps](#known-accepted-gaps)).

### Enrollment: captive portal, no sign-in, not filtered

| Path | Effect | Where |
|---|---|---|
| Kid login on the portal (port 3131, plain HTTP) | `is_authenticated = 1`; sets `user_id` only when the device has no group and isn't ignored (an existing assignment is kept); stores a device name if it had none. Never sets `bump_enabled`. Refused while the kid or the whole household is paused. | `captive_portal_server._handle_login()` |
| Admin assigns a person or group | `is_authenticated = 1` (assigning is vouching for the device) | `dashboard/services/devices.update_device()` |
| Go online without signing in (`bypass_login`, on a device or a group) | AUTHENTICATED without logging in, still filtered by its assignment; not the same as "Not filtered" | `POST /devices/bypass_login`, `POST /api/v1/devices/<id>/bypass-login`; `POST /groups/bypass-login`, `PUT /api/v1/groups/<id>/bypass-login` |
| Not filtered (`ignored`, on a device or a group) | BYPASS: not ARP-targeted, excluded from every DNS rule, never filtered | device assignment, group setting |
| Single pages and shows, SSL-Bump (`bump_enabled`) | in `bump_v4` only while also AUTHENTICATED (`policy_class.bump_eligible()`); set only by the admin | device settings |

The portal page shows the device's IP and MAC so a parent can act from the dashboard's "New on the network" card. It offers no admin action and never asks for the admin password, which would cross the LAN unencrypted. A kid's own password does cross the LAN unencrypted: the portal is plain HTTP because no certificate a not-yet-enrolled device trusts could be presented.

### What a household member on a managed device can and cannot do

| They try to | What happens |
|---|---|
| Point the device at another DNS server (port 53 or DoT on 853) | nftables redirects both to Technitium; DoT fails its TLS handshake against its plain-DNS port |
| Switch on DoH in the browser | The Firefox canary `use-application-dns.net` and the common DoH providers are denied network-wide (`build_anti_doh_rules()`); an unlisted provider gets through |
| Add a hosts-file entry or hard-code an address | Not stopped on a DNS-only device, nor on a bump device for names not configured bump/splice; DNS pinning only reports it. Plain HTTP on a bump device is checked against the Host's real addresses (`address_mismatch`, `address_unverified`). |
| Use QUIC | udp/443 is dropped for bump devices; DNS-only devices are filtered at DNS anyway |
| Open a site on another port (`https://<site>:8443/`) | Refused on a bump device for the ports Cloudflare answers on; a site that answers HTTPS or plain HTTP on some other port gets past the proxy's rules, not DNS blocking |
| Use dev tools on a block page | Nothing to flip: block pages are static HTML, and every decision comes from DNS answers, nftables and Squid helpers that read only connection facts and database state |
| See another person's data on the Watch page or a block page | Not possible: every answer is computed for the caller's own device and person |
| Change the device's IP to another device's | The kernel confirms the address with the attacker's MAC, so the binding, and the policy, move to the attacker's own device record. Added next to its own address, one it held before is quarantined after 70-90 s, if the device it belongs to is silent |
| Copy an Ignore/Bypass device's MAC | Caught and quarantined while the real device is online; undetectable while it's offline |
| Guess the admin password | 5 attempts per minute per IP, shared by both sign-in pages |
| Guess another kid's portal password | 5 per minute per IP and 10 per 5 minutes per account |
| Use IPv6 | Not filtered; relies on IPv6 being off on the router |

YouTube-specific attempts (dev tools on the Watch page, forged Referer, the apps) are covered in [YouTube](../features/youtube.md).

## The DNS policy

`controller/dns_policy.py` (interception profile, every `--dns-policy-interval`, 10 s) is the one writer of `policy.json` on the `optigate_dns` volume; the OptiGate DNS App in Technitium enforces it for every intercepted device ([DNS filtering](../features/dns-filtering.md#the-policy-file), [DNS App](../backend/dns-plugin.md)).

- **One writer, written whole.** The file is replaced (temp file, `os.replace`) only when its version changes; the rule sources are `controller/dns_rules.py` classes, so there is no hand-editable block.
- **The App fails closed.** With no policy loaded every client but the box gets SERVFAIL; a file the App refuses leaves the previous policy in force and is reported on Health ([DNS App, fail-closed rules](../backend/dns-plugin.md#fail-closed-rules)).
- **A bump domain resolves only for a device that is both `bump_eligible()` and granted it,** so a device whose traffic doesn't pass through Squid can never resolve a domain only Squid can police. The YouTube embed host is the one exemption (`dns_rules.EmbeddedPlayerRules`). An integration's own site is left out of that deny too, so people it isn't switched on for keep the service; a switched-on person's devices that aren't bump-eligible are denied the site instead (`dns_rules.SiteRules`), and all of that person's devices are denied the other hosts the integration lists (`Site.denied_hosts`).
- **BYPASS devices are in no rule; orphaned bindings stay covered.**
- **The anti-DoH rules are unconditional;** a deny always beats a bypass, so an Always Allow entry can't reopen DoH.
- **Rules name devices by IP.** While the policy can't be written, the previous one stays in force, and a device that changes IP or newly authenticates gets only the household-wide rules until a cycle succeeds; failures show as `dns_policy` rows on the Events page.
- **Technitium's API is loopback-only** (`127.0.0.1`, `--stop-if-bind-fails`, sni-router's LAN drop), and the controller checks where it listens every cycle ([Technitium](../server/technitium.md#keeping-the-api-private)).

## DNS protections

The DNS plugin's answer steps ([DNS filtering](../features/dns-filtering.md#protections)), both on by default:

- **DNS rebinding protection** removes home-network addresses (0.0.0.0/8, 10/8, 100.64/10, 127/8, 169.254/16, 172.16/12, 192.168/16, 224/4 (multicast), 255.255.255.255, `::`, `::1`, fc00::/7 and fe80::/10 (IPv4-mapped forms included, and NAT64 `64:ff9b::/96` and 6to4 `2002::/16` addresses carrying a listed IPv4 address)) from public names' answers for every client except the box, with admin exceptions (Rules → Filters → DNS protections). It defends LAN devices without their own authentication (routers, printers, NAS) against a browser being steered to them by a website that answers its own name with a LAN address. Local names are exempt; each removal is an unapprovable Activity row.
- **AAAA filtering** withholds IPv6 addresses from the policy's devices while a name has an IPv4 one, keeping dual-stack devices on IPv4, which OptiGate filters.

## Unauthenticated surfaces

| Surface | Module | Caller identified by | What it can do | Guards |
|---|---|---|---|---|
| `GET /blocked` | `dashboard/dashboard.py` `blocked()` | `request.remote_addr` | show the blocked page; offer Request approval for the newest denial with a person, from the same IP, in the last 30 s (`BLOCKED_REQUEST_LOOKBACK_SECONDS`), unless no approval can fix its reason (`UNAPPROVABLE_REASONS`); then for an older one at the same host and for the same person within those 30 s, if there is one | only the caller's own rows; status 403; framing denied |
| `POST /blocked/request-approval` | `request_approval()` | `request.remote_addr` | stamp `access_log.approval_requested_at` on a denied row from the same IP that has no request yet and an approvable reason, within the Kids Dashboard's limits (`AskLimits`: a week after a no, 10 waiting) | Origin check (`_reject_cross_origin_writes()`: a POST naming another origin is refused), and on port 443 `kids-tls` refuses a connection under any other name, so another site cannot press the button; through the admin port nothing is written; worst case is a pending request the admin dismisses |
| `GET /ca-cert` | `ca_cert()`; on port 80 `block_page_server._send_certificate()` | — | download the CA certificate (public data) | plain HTTP allowed on purpose; on port 80 only for OptiGate's own name or an address, never under a blocked site's name |
| `GET /sw.js` | `service_worker()` | — | the service-worker script | `no-cache` |
| `GET /logout` and the old classic page addresses | `classic_page_moved()` | — | a redirect into the admin app | no state change; the target comes from `ui_links`, never the request |
| `POST /api/v1/auth/login` | `dashboard/webapi/auth_routes.py` | `request.remote_addr` | sign in | JSON only, Origin check, login limiter, session rotation |
| `/watch`, `/watch/yt/<name>`, `/watch/api/v1/*` | `dashboard/watch_page.py`, `dashboard/services/youtube_watch.py` | `request.remote_addr` → `resolve_viewer()` | browse approved videos, search, request, favorites, playback events | below |
| `/kids`, `/kids/api/v1/home` | `dashboard/kids_page.py`, `dashboard/services/kid_home.py` | `request.remote_addr` → `KidDevice.at()` | read only: the caller's own person, device name and status, the schedules that reach it, its service tiles. Never an IP or MAC address, never another person | no input is read from the request; `KIDS_CSP`; `no-store` |
| `GET`, `POST /kids/api/v1/requests` | the same, `KidRequests` | the same | lists the caller's own recent blocks and the requests of its person; a POST marks one request for a parent on Activity. Grants nothing. Worst case is noise on Activity, bounded: one waiting request per site, 10 per person, none for a week after a parent's no | JSON plus `X-OptiGate-Kids: 1`; a row id is accepted only when it is in the caller's own recent list; a typed site goes through the same host-name check as the checker |
| `POST /kids/api/v1/youtube/requests`, and `youtube` in a `POST .../check` answer | `dashboard/kids_page.py`, `services/youtube_watch.py` `linked_video()`, `create_request()` | `request.remote_addr` → `youtube_watch.resolve_viewer()` | a pasted YouTube video link: the video's title and channel, and a request for it or its channel on the parents' YouTube list, the same as the Watch page's. Grants nothing. Only with Curated YouTube on for the person. An unseen video costs one API unit and one of the person's daily searches, so the YouTube quota is bounded by the search allowance; the check's per-device rate limit applies too | JSON plus `X-OptiGate-Kids: 1`; the id is parsed by `yt_urls.parse_video_input()` (11-character id only); kind is `video` or `channel`; the Watch page's refusals (blocked, already approved, 20 waiting) |
| `GET /kids/api/v1/news`, `POST .../news/seen`, `.../news/clear` | the same; `common/integration_news.py` | the same | the "New for you" list of the caller's own person: titles and pictures of what a parent approved for them, and a parent's note on their own request. Marking it seen or clearing it touches only that person's rows. Grants nothing | JSON plus `X-OptiGate-Kids: 1` for the writes; no input is read; titles are text; pictures only `https` from a registered integration's `image_hosts`, which are the only image hosts `KIDS_CSP` allows |
| `GET /kids/api/v1/approved`, `GET .../approved/<integration>/<kind>`, `POST .../approved/remove`, `.../approved/put-back` | the same; `dashboard/services/approved_lists.py` | the same | what is approved for the caller's own person in each integration on for them, 48 items a page, and the child's own tidy-up of that list. Remove and put back change only that person's list; the approval and what a device may reach are unchanged. Grants nothing | JSON plus `X-OptiGate-Kids: 1` for the writes; integration, kind and id are looked up only among the person's own approvals (anything else is 404, the same as a switched-off integration); titles are text; pictures only from the integration's `image_hosts` |
| `GET /kids/push-worker.js`, `POST /kids/api/v1/alerts`, `.../alerts/remove` | the same; `dashboard/services/kids_alerts.py` | the same | turn alerts on or off for the caller's own device. The posted push URL is a place the box will connect to later, so it is checked when stored and before every send (`services/web_push.py`): `https` on a known push service only (`fcm.googleapis.com`, `updates.push.services.mozilla.com`, `web.push.apple.com`, `*.notify.windows.com`), no port, user name or fragment, every address the name resolves to public, the connection made to the checked address, no redirects, 10 s timeout, 4 KB read. At most 3 per device. The worker has no fetch listener, no cache and its own `default-src 'none'` policy, and answers 404 while alerts are off | 403 while alerts are off for the household or the person; JSON plus `X-OptiGate-Kids`; `tests/test_web_push.py`, `tests/test_kids_alerts.py` |
| `POST /kids/api/v1/check` | the same, `SiteCheck`; `common/site_policy.py` | the same | whether one typed site is blocked for the caller's own device, and by which category or schedule, or by one of the household's filter lists (the DNS App's explain query on this box, with the caller's address, at most 2 s). Changes nothing. It tells a child which category a site is in, one site at a time; it never lists a category or says who else a site is for | JSON plus `X-OptiGate-Kids: 1`; only a host name is accepted (never an IP address) and it is never resolved or fetched; 20 checks a minute per device (`CHECKS_PER_MINUTE`, in memory) |
| Port 80 block page | `dashboard/block_page_server.py` | socket address | "This site isn't approved" for any host (logged as `dns_tier_denied` only when OptiGate itself hard-denies that host, the name is no longer than DNS allows, and the address added fewer than 100 rows in the last hour); for the optigate hostname, the caller's own device details | `Host` escaped; logging failures never break the page; 15 s timeout |
| `/managed/api/v1/*` (the OptiGate app) | `dashboard/managed_api.py`, `services/managed_devices.py` | the phone's key: every request is signed (method, path, time, body) and later than the last one accepted; after enrolment it must also come from the phone's own tunnel address | enrol with the one-time token from the QR code (each enrolment is an Events entry, and a code for a phone managed already needs an explicit `replace`); report a heartbeat; read the phone's own policy, approvals, time, limits and messages; send safety-scanning records | port 443 only (`KidsFront`, 404 elsewhere); no cookies; enrolment failures limited (10 per 10 min); `no-store`, `nosniff`; body cap as the kids' paths |
| Port 3131 captive portal | `dashboard/captive_portal_server.py` | socket address | kid login for the caller's own device | both limiters, 16 KiB body cap, 15 s timeout, `no-store`; never sets bump; paused accounts refused |

The Watch page's guards:

- Every endpoint except `GET /watch/api/v1/me` passes through `youtube_watch.require_curated()`, which refuses an unknown device (`watch.unknown_device`), a person not switched on for the Curated stage or a household switch that's off (`watch.not_curated`), a device that isn't bump-eligible (`watch.needs_bump`), and a device for which YouTube is blocked right now by a category, schedule or domain rule (`watch.blocked_now`).
- `me` answers anyone, with the caller's own device only: display name, stage, bump eligibility, block reason, Shorts setting and search allowance (including today's searches), and whether the page was opened at an accepted origin.
- Writes need `Content-Type: application/json` and `X-OptiGate-Watch: 1` (`403 watch.bad_request` otherwise). A page on another site can't send either without a CORS preflight, and none is ever answered.
- Reads and writes are scoped to the caller's person (or device, when it has no person): catalogue, search results' approval flags, requests, favorites, removals, history.
- A request's title, channel and thumbnail come from OptiGate's own tables (saved search results or the video cache), never from the request body; something the device never saw can't be requested.
- At most 20 pending requests per person; live YouTube searches are capped per person per day and by the household's search allowance, after which searches answer from saved results; queries are cut to 100 characters.
- "Check for live streams" spends household quota from a kid's device: 2 units a look, only for a channel already approved for that kid and not blocked, a look by anyone in the last 5 minutes reused, 10 looks per person a day, and none past 80 % of the day's units, so a kid can't run the household out. Trade-off, accepted: a kid can still use up to 20 units a day this way. It reads only public stream details, and nothing it finds plays until a parent answers; the proxy's per-person live check (`yt_policy.channel_includes_live()`) is unchanged by a look.
- `/watch/yt/<name>` serves only the two names in `youtube_assets.NAMES`; their fetch from YouTube is capped at 512 KiB and ignores proxy settings.
- The page is a convenience, not the gate: the proxy's embed check (`authz_helper._decide_youtube()`: the Referer must be a Watch origin and the video approved) and the DNS policy's per-person rules decide what plays. See [YouTube](../features/youtube.md) and [Watch backend](../dashboard/watch-backend.md).

## Fail-closed design rules

When a check can't reach a confident answer, it denies. Keep new code that way.

| Rule | Where | Guarding test |
|---|---|---|
| A malformed helper line or any handler exception answers `ERR`, and the helper keeps running | `common/squid_helper.run()` | `tests/test_helpers_protocol.py::test_protocol_wrong_field_count_is_err`, `::test_protocol_handler_exception_is_err_and_does_not_kill_the_loop` |
| An unknown device is denied | `sni_helper.handle_splice()`, `authz_helper.decide()` | `tests/test_helpers_protocol.py::test_sni_handle_splice_unresolved_identity_denied_and_logged`, `::test_authz_unresolved_identity_denied`, `::test_authz_unknown_devices_are_denied_before_any_lookup` |
| An off-LAN or unparseable client IP is denied | `matching.ip_in_configured_lan()` | `tests/test_matching.py::test_ip_in_configured_lan_bad_client_ip_fails_closed` |
| A Crunchyroll URL shape that looks guarded but isn't recognized is denied (`blocked_shape`) | `cr_urls.classify()` → `RequestKind.BLOCKED_SHAPE` | `tests/test_helpers_protocol.py::test_authz_crunchyroll_blocked_shape_denied` |
| A path that could be read as another one is denied on a decrypted site with path rules (`path_hidden`) and on Crunchyroll (`blocked_shape`) | `common/sent_path.py`, `authz_helper.decide()`, `_decide_crunchyroll()` | `tests/test_hidden_paths.py` |
| A show that can't be resolved and has no usable cache history is denied (`resolution_failed`) | `common/series_resolve.py` | `tests/test_series_resolve.py::test_resolver_failure_with_no_prior_cache_fails_closed` |
| Crunchyroll on a device with no person is denied (`show_requires_user`) | `authz_helper.decide()` | `tests/test_helpers_protocol.py::test_authz_crunchyroll_denied_when_device_has_no_resolvable_user` |
| A bump domain with no path rules allows only its bare root | `authz_helper._path_allowed_or_bare_root()` | `tests/test_helpers_protocol.py::test_authz_generic_bump_domain_no_path_rules_denies_beyond_root` |
| A YouTube embed with an unknown shape, a foreign Referer or a failed lookup is denied | `authz_helper._decide_youtube()` (`yt_blocked_shape`, `yt_bad_referer`) | `tests/test_authz_youtube.py::test_shapes_that_could_load_other_videos_are_denied`, `::test_an_embed_not_from_the_watch_page_is_denied`, `::test_a_failed_lookup_fails_closed` |
| Plain HTTP whose Host doesn't resolve to the real destination is denied, also when no resolver answers | `common/destination_check.py` (`address_mismatch`, `address_unverified`) | `tests/test_helpers_protocol.py::test_authz_plain_http_to_another_address_is_denied_and_logged` |
| A decrypted request whose Host isn't the SNI its connection was opened to is denied (Squid checks the certificate against the SNI only) | `authz_helper.decide()` (`address_mismatch`) | `tests/test_authz_host_sni.py` |
| A regex match that times out counts as no match | `matching._search_with_timeout()` | `tests/test_matching.py::test_search_with_timeout_fails_closed_off_the_main_thread`, `::test_path_allowed_does_not_hang_on_catastrophic_backtracking` |
| Domain patterns are anchored suffixes, never substrings | `matching.domain_suffix_regex_body()`, shared by the Squid, DNS policy and HAProxy rule builders | `tests/test_matching.py::test_find_domain_rejects_substring_prefix_bypass` |
| Squid's status pages (`manager`) are refused before any other rule, for the box too: they list every device's open requests; Squid's catch-alls stay `ssl_bump terminate step2 all` and `http_access deny all`; the step ACLs stay CONNECT-qualified; a CONNECT is refused on every port but the https_port; past step1 a tunnel needs the mark (`mark_spliced`) only the two `ssl_bump splice` rules set, so a connection Squid splices for want of an answer, or a CONNECT sent inside a decrypted connection, is refused | `proxy/squid.conf.template` | `tests/test_squid_conf_regressions.py::test_ssl_bump_catchall_is_still_terminate_not_splice`, `::test_http_access_catchall_is_still_deny_not_allow`, `::test_step_acls_in_http_access_are_qualified_with_connect`, `::test_a_connect_is_refused_on_every_port_but_the_tls_one`, `::test_a_tunnel_passes_only_when_a_splice_rule_chose_it` |
| More SNI checks than the helpers take at once wait (`queue-size`): Squid skips a check its queue has no room for | `proxy/squid.conf.template` | `tests/test_squid_conf_regressions.py::test_a_burst_of_connections_waits_for_its_checks` |
| A site's name with dots after it goes to Squid like the name without them | `sni_router_sync._acl_patterns_for_domains()` | `tests/test_controller_sni_router_sync.py::test_a_names_trailing_dots_do_not_take_it_past_squid` |
| A device on the tunnel can't be left unfiltered: the tunnel carries only filtered devices | `tunnel.create_peer()`, `services/devices.py` `refuse_unfiltered()` | `tests/test_api_devices.py::test_a_device_on_the_tunnel_cannot_be_left_unfiltered` |
| An unknown `block_page_mode` value terminates | `sni_helper.handle_block_page()` | `tests/test_helpers_protocol.py::test_sni_handle_block_page_unrecognized_mode_value_denies` |
| No admin configured means no admin login | `auth.verify_admin_credentials()` | `tests/test_auth.py::test_verify_admin_credentials_fails_closed_with_no_expected_hash` |
| PREAUTH and QUARANTINE devices get nothing forwarded | nftables-manager's `forward_contain` chain | Go: `TestEnsureBaseline_ContainsUnauthenticatedAndQuarantinedForwarding` (`phase3/nftables-manager/internal/nft/fault_test.go`) |

### Deny, never impersonate

OptiGate never terminates TLS for a connection a device wasn't set up to trust. `kids-tls` answers port 443 for OptiGate's own name only (the landing page and the kids' pages, with a certificate that covers that name) and refuses the handshake for every other name, and for a client that sends none, before a certificate is shown (`strict-sni`), so a hard-denied HTTPS site simply fails to connect. Redirected DNS-over-TLS fails its handshake against Technitium's plain-DNS port instead of meeting a forged certificate. The captive portal doesn't intercept tcp/443. Squid terminates a connection it is going to deny instead of bumping it, unless the admin chose `block_page_mode='redirect'`. A failed connection is always preferred to a certificate warning.

### Deliberate fail-open exceptions

| Exception | Why | Where |
|---|---|---|
| Unconfigured domains are allowed: default-allow at DNS, `unconfigured_domain` (allowed) in Squid, relayed directly by sni-router | Squid is a refinement layer for configured domains, not a stricter gate than DNS; enabling SSL-Bump mustn't turn a device into allow-list-only | `sni_helper.handle_splice()`, `authz_helper.decide()`, sni-router `direct_backend` |
| A blank `local_network` disables the LAN check | Docker Desktop testing, where real client addresses aren't visible | `matching.ip_in_configured_lan()` |
| The interception layer releases the LAN when it fails | arp-worker's lease expires after missed controller heartbeats: it stops forging and sends corrective ARP to every target, and the controller records `fail_open` in `interception_runtime`. The household keeps internet access, unfiltered. | [Interception](../server/interception.md) |
| A failed DNS policy cycle keeps the last policy | a failing cycle mustn't cost DNS; new IPs get only household-wide rules until a cycle succeeds | `controller/dns_policy.run_loop()` |

The interception safety rules (no ARP spoofing until an operator brings up the `interception` profile with `ARP_WORKER_IFACE`, `GATEWAY_IP` and `GATEWAY_MAC` set; arp-worker's `ValidateTargets` refuses the gateway, itself, broadcast, multicast and bypass targets; nftables-manager re-asserts its baseline every tick) are in [Interception](../server/interception.md) and the [G1 runbook](../server/g1-runbook.md).

## Secrets inventory

| Secret | Stored in | Read by | In a config backup | How to rotate |
|---|---|---|---|---|
| Admin password | `settings.admin_password_hash` (PBKDF2). `.env` `DASHBOARD_PASSWORD` holds it only until the first start has stored the hash: `setup.sh` then blanks it and restarts the dashboard, so no copy stays in `.env` or the container's environment. A generated one is printed once to the dashboard's container log. | dashboard | hash only | Settings → admin login (`AdminLogin.update()`): ends every other session. |
| Admin sessions | `admin_sessions` (token SHA-256 plus the CSRF token); the browser's `og_session` cookie | dashboard | no (`EXCLUDED_TABLES`) | Sign out; changing the password ends all others |
| Flask `secret_key` (old) | `settings.secret_key` on installs from before internal #463 | nothing: no longer made or set as `app.secret_key`, since nothing uses Flask's cookie session | no (`EXCLUDED_SETTINGS`) | delete the setting; nothing reads it |
| Kids' portal passwords | `users.password_hash` (PBKDF2) | captive portal | hash only (the whole `users` table) | their page → Account → Change password |
| sni-router stats page password | `/etc/haproxy/stats-password` and `haproxy.cfg` inside the container, mode 0600, root | HAProxy; read it with `docker compose exec sni-router cat /etc/haproxy/stats-password` | no | every container start makes a new one |
| Technitium admin password | `/etc/dns/optigate-admin-password` on `optigate_technitium` (mode 0400, root), made by `technitium/entrypoint.sh` at the first start; hashed in Technitium's `auth.config` | `technitium/entrypoint.sh`, for the first-start setup only | no | Technitium's console (SSH port-forward); never in `.env` |
| Technitium API token | `/auth/api-token` on `optigate_technitium_auth` (mode 0440, `root:13`), made by `technitium/entrypoint.sh`; in Technitium's own process environment only (`DNS_SERVER_AUTH_STATIC_SESSIONS`, set on its start command and never exported, so not in `docker inspect` nor the watchdog's environment) | Technitium (a static session for `admin`); the controller and the dashboard, through read-only mounts; never from an environment variable. It never appears in an API response (`tests/test_api_no_secrets.py` runs every GET endpoint with a readable token) | no | `docker compose exec technitium rm /auth/api-token`, then restart `technitium`; the controller reads the new token when the old one is refused; never in `.env` |
| YouTube Data API key | `settings.yt_api_key`, encrypted the same way as the other stored secrets | dashboard, `controller/yt_sync.py` and the proxy's `authz_helper.py`; sent to Google only in the `X-goog-api-key` header, never in a URL | full backup only, encrypted | `PUT /api/v1/integrations/youtube/api-key` (write-only; checked against Google before it is kept), `DELETE` to remove. Restrict it in Google Cloud ([how](../features/youtube-api-key.md)). |
| Alerts signing key (VAPID) | `settings.kids_alerts_vapid_key`, encrypted like the YouTube key | dashboard only (`services/kids_alerts.AlertKey`); the public half goes to the Kids Dashboard, the private half signs each alert's `Authorization` header | full backup only, encrypted | Switch alerts off, delete the setting, switch on again: a new key is made and every device must turn alerts on again |
| Box VPN key (protection away from home) | `settings.tunnel_box_key`, encrypted like the YouTube key; while the feature is on, also `/tunnel/box.key` (mode 0600) on its own volume, which only the controller (writer) and the tunnel service (read-only) mount | controller (`common/tunnel_key.BoxKey`, `controller/tunnel_key_file.py`); the dashboard needs only the public half, for the QR code | full backup only, encrypted, so a restored box keeps every phone's tunnel | Switch the feature off, delete the setting, switch on again: a new key is made and every phone needs a new QR code |
| Parents' ntfy topic and token | `settings.ntfy_topic` and `settings.ntfy_token`, encrypted like the YouTube key | the controller's alerts and the dashboard's test alert (`common/ntfy_sender.py`); the dashboard never sends either back to the browser; the token is sent only to the configured ntfy server, as a bearer token, and redirects are never followed | full backup only, encrypted | Make a new token (and topic) on the ntfy server and save them under Integrations > Away from home; the old token stops working when it is revoked there |
| deSEC token | `settings.ddns_token`, encrypted like the YouTube key | the controller's updater (`common/ddns.py`); never sent back to the browser; sent only to `update.dedyn.io` in an `Authorization` header, never in the URL, and redirects are never followed. It can change the endpoint's DNS, which would send the phones' tunnels elsewhere: they would fail to connect (the box's key is pinned in each phone), not leak | full backup only, encrypted | Delete the token in deSEC, make a new one limited to the name, and save it under Integrations > Away from home |
| Alert subscriptions | `push_subscriptions` (each browser's push URL, public key and auth secret) | `dashboard/alert_sender.py` | yes, readable: useless without the signing key | Remove on the device page, or switch alerts off |
| SSL-Bump CA private key | `/config/ssl_cert/ca_key.pem` (0600) and every `ca_key.<stamp>.bak.pem` | Squid, dashboard; readable by the root containers that mount `optigate_config` | full backup only, encrypted (inside `secrets.enc`) | Regenerate or upload in Settings, restart `proxy`, re-trust on every bump device; delete the `.bak` copies if the old key was exposed |
| Dashboard TLS key | `/tls/dashboard.pem` (leaf certificate and ECDSA key, 0600) on `optigate_dashboard_tls` | `dashboard-tls` | no | automatic; deleting the file forces a reissue within 300 s |

Rules that keep secrets in place:

- API responses never contain one: each endpoint builds its answer from named columns, never a whole row. `tests/test_api_no_secrets.py` sets a YouTube key and scans every parameterless GET for `password_hash`, `admin_password_hash`, `secret_key`, `token_hash`, `yt_api_key`, `api_key`, `kids_alerts_vapid_key` and `p256dh`.
- `common/backup.py` backs up settings by allowlist (`SETTINGS_ALLOWLIST`); every other key must be listed in `EXCLUDED_SETTINGS` with a reason, and every table is either exported or listed in `EXCLUDED_TABLES`, so a new secret forces a decision.
- `setup.sh` writes `.env` under `umask 077` and sets it to 0600, and blanks `DASHBOARD_PASSWORD` in it once the dashboard confirms it is stored, and an older install's `ADGUARD_PASSWORD`, which nothing reads.
- The stored secrets are read and written only through `stored_secrets.get_secret()` / `set_secret()`, which keep them encrypted in the database under a key file on another volume; `tests/test_stored_secrets.py::test_no_code_reads_or_writes_a_secret_setting_directly` fails on any other access. [Stored secrets and first-run passwords](stored-secrets.md).
- A backup's `config.json` holds no usable secret. The ones a restore needs (`ENCRYPTED_SETTINGS` and the CA pair) travel only in a full backup's `secrets.enc`, encrypted with AES-256-GCM under a key derived from a passphrase by Argon2id; OptiGate never stores the passphrase. Making a backup needs the admin password again and writes an Events row. [Backup secrets and encryption](backup-encryption.md).

## Container and host privileges

### Containers

All services but `technitium-builder` (on the project's bridge network) use `network_mode: host`; none mounts the Docker socket.

| Service | Runs as | Capabilities | Other hardening | Volumes |
|---|---|---|---|---|
| `proxy` | entrypoint as root; Squid drops to `proxy` (uid 13), and so do its helpers | Docker's default set plus `NET_ADMIN`; file capability `cap_net_admin=+ep` on `/usr/sbin/squid`, so it survives Squid's setuid | — | `optigate_config`, `optigate_secrets` (the helpers read the stored-secrets key) |
| `sni-router` | root (no `user` directive in HAProxy) | Docker's default set plus `NET_ADMIN` (`usesrc clientip`, nft, policy routing) | its own volumes only | `optigate_sni_router`, `optigate_sni_router_run` |
| `technitium` | root | `cap_drop: ALL`, then `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `NET_BIND_SERVICE` | `no-new-privileges`; its own volumes only | `optigate_technitium`, `optigate_dns`, `optigate_technitium_auth`, `optigate_technitium_versions` |
| `dashboard` | `proxy` (uid 13) | `NET_BIND_SERVICE`, with the file capability `cap_net_bind_service=+ep` on the Python binary (port 80) | — | `optigate_config`, `optigate_secrets`, `optigate_technitium_auth` (read-only), `optigate_sni_router`, `optigate_dns` (read-write: deletes the DNS App's event files), `optigate_dashboard_tls`, the safety scanning volumes (`optigate_models` read-only, `optigate_safety_media`, `optigate_safety_keys`, `optigate_safety_jobs`), the host's `/var/lib/optigate/diagnostics`, `/var/log/optigate` and `/var/lib/optigate/upgrade` (read-only), and `/var/lib/optigate/upgrade-request` (read-write: where it asks the host's upgrade service for an upgrade) |
| `dashboard-tls` | `proxy` (uid 13) | `cap_drop: ALL` | `read_only: true`, `tmpfs: /tmp`, `no-new-privileges` | `optigate_dashboard_tls` (read-only) |
| `kids-tls` | `proxy` (uid 13) | `cap_drop: ALL`, then `NET_BIND_SERVICE` with the file capability on the image's `haproxy-lowport` copy (port 443) | `read_only: true`, `tmpfs: /tmp`; no `no-new-privileges`, which would void the file capability | `optigate_dashboard_tls` (read-only) |
| `safety-worker` | `proxy` (uid 13) | `cap_drop: ALL` | `network_mode: none`, `read_only: true`, `no-new-privileges`, two cores, 8 GB memory with no swap, no core dumps | `optigate_safety_media` and `optigate_models` (read-only), `optigate_safety_jobs` |
| `arp-worker` (interception profile) | root | Docker's default set plus `NET_RAW` | IPC accepts only `-controller-uid` peers | `optigate_run` |
| `nftables-manager` (interception profile) | root | Docker's default set plus `NET_ADMIN` | — | `optigate_config` |
| `controller` (interception profile) | root (the UID arp-worker expects) | `cap_drop: ALL`, then `CHOWN` (SQLite hands new WAL files to uid 13) and `DAC_OVERRIDE`; no `NET_RAW`: its nudges are plain UDP | `no-new-privileges` | `optigate_config`, `optigate_sni_router`, `optigate_run`, `optigate_sni_router_run`, `optigate_secrets`, `optigate_technitium_auth` (read-only), `optigate_dns` (writes `policy.json`), `optigate_technitium_versions` |
| `tunnel-manager` (`away` profile, `phase3/tunnel-manager/compose.yml`) | root | Docker's default set plus `NET_ADMIN` (the tunnel interface, its nft table, the `DOCKER-USER` rule) | — | `optigate_config`, `optigate_tunnel` (read-only) |
| `technitium-builder` (interception profile) | root for its first lines, then uid 1000 via `setpriv` with no capabilities | `cap_drop: ALL`, then `CHOWN`, `SETGID`, `SETUID` (only to create its directories and drop to uid 1000) | `no-new-privileges`; bridge network; `mem_limit: 2g`, `cpus: 1.0` | `optigate_technitium_versions` |

| Volume | Mounted by | Holds |
|---|---|---|
| `optigate_config` | proxy, dashboard, nftables-manager, controller, tunnel-manager | the database, the CA pair |
| `optigate_sni_router` | sni-router, controller | sni-router's pattern lists |
| `optigate_sni_router_run` | sni-router, controller | HAProxy admin socket |
| `optigate_run` | arp-worker, controller | arp-worker IPC socket |
| `optigate_technitium` | technitium | Technitium's configuration, admin password and its hash, statistics |
| `optigate_dns` | technitium, controller (writes `policy.json`), dashboard (reads and deletes `events/` and `counts/`) | OptiGate's DNS policy files (`common/dns_layout.py`) |
| `optigate_technitium_versions` | technitium, technitium-builder, controller | Technitium releases built on the box, their sealed copies, switch requests and state, `/etc/dns` tars |
| `optigate_technitium_auth` | technitium (read-write), controller and dashboard (read-only) | Technitium's API token |
| `optigate_dashboard_tls` | dashboard (read-write), dashboard-tls and kids-tls (read-only) | `dashboard.pem` |
| `optigate_secrets` | proxy, dashboard, controller | `stored-secrets.key`, the key that opens the encrypted settings ([Stored secrets](stored-secrets.md)); never on the database's volume |
| `optigate_tunnel` | controller (writes, `away` profile), tunnel-manager (read-only) | `box.key`, the box's tunnel key, while away from home is on |
| `optigate_models`, `optigate_safety_media`, `optigate_safety_keys`, `optigate_safety_jobs` | dashboard; safety-worker reads the models and media and shares the jobs folder | safety scanning's model files, the sealed photos and videos, their wrapped keys (the dashboard only), and the transcript jobs |

One host folder can be written from a container: `/var/lib/optigate/upgrade-request` (0700, uid 13), mounted in the dashboard at `/upgrade-request`. It holds one request, an action and a version number. The upgrade service trusts neither: it reads at most 4 KB of a plain file, and installs only a release signed with the release key.

### Host units

Installed by `setup.sh` when run as root (internal #34 least privilege); mechanics in [Host services](../server/host-services.md).

| Unit | Account | Capabilities | Sandboxing |
|---|---|---|---|
| `optigate-diagnostic-poller.service` | `optigate-diag` (`optigate-diag.sysusers.conf`: no login shell) | `CAP_NET_ADMIN` (ambient and bounding) | `NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp`, `PrivateDevices`, `ProtectKernelTunables`, `ProtectKernelModules`, `ProtectKernelLogs`, `ProtectControlGroups`, `ProtectClock`, `ProtectHostname`, `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK`, `RestrictNamespaces`, `RestrictRealtime`, `RestrictSUIDSGID`, `LockPersonality`, `MemoryDenyWriteExecute`, `SystemCallFilter=@system-service`; writes only `/var/log/optigate` and `/var/lib/optigate/diagnostics` |
| `optigate-path-probe.service` | `optigate-diag` | `CAP_NET_RAW` (ping) | the same set; writes `/var/log/optigate` |
| `optigate-ipv6-watch.service` | `optigate-diag` | `CAP_NET_RAW` (ICMPv6 router advertisements and solicitations) | the same set with `RestrictAddressFamilies=AF_UNIX AF_INET6`; Python runs isolated (`-I -B`) |
| `optigate-nic-tuning.service` (oneshot) | root | bounding set `CAP_NET_ADMIN` only | the same set except `ProtectKernelTunables`, because writing sysctls and `/sys` is its job |

## Privacy

### What is recorded about household members

Only the admin sees these records (Report, Events, Devices, YouTube pages); a kid's Watch page shows only that kid's own history.

| Record | Contents | Retention | Pruned by |
|---|---|---|---|
| `access_log` | per decision: time, person, device, source IP, domain, path (decrypted and plain-HTTP requests), Crunchyroll show or YouTube video id and title, allowed, reason, approval request | `dns_tier_allowed` samples 30 days; filter-list blocks 30 days; everything else 365 days; rows with a pending approval request are kept | `dashboard/dns_report_sync.py` `RetentionPruner.prune_allowed()`, `.prune_old()` |
| `network_events` | MAC/IP binding changes | 90 days | `dns_report_sync.RetentionPruner.prune_old()` |
| `device_bindings` | every MAC's IP history | no time limit | — |
| `system_events` | operational events, including failed logins (IP, attempted username) and kid logins (username, MAC, IP) | newest 5,000 rows | `common/system_events.log_event()` |
| `admin_sessions` | the admin's sign-in IP and user agent | until the session expires | `dashboard/admin_sessions.py` |
| `yt_watch_events`, `yt_searches` (search text), `yt_api_calls`, answered `yt_requests` | Watch page activity | 30 days (`HISTORY_DAYS`) | `controller/yt_sync.prune()` |
| `yt_search_items` | saved search results | `yt_search_retention_days` (default 5, range 1–30) | `controller/yt_sync.prune()` |
| `yt_watch_progress`, `yt_favorites`, `yt_user_removed` | where each person stopped, favorites, removed items | kept as live state | — |
| Technitium's statistics | per-client query counts and top names | 30 days (`maxStatFileDays`) | Technitium |
| Squid's own logs | `squid.conf.template` sets no log directives, so the package defaults apply inside the proxy container (not on a volume) | container lifetime | — |
| Container logs | failed-login usernames and IPs; kid logins with MAC; the generated first-run admin password | Docker's log settings | — |

Passwords are never logged anywhere. Technitium's query logging is off. `mode='trusted'` domains are never logged. Host service logs (`/var/log/optigate`) are covered in [Host services](../server/host-services.md).

### The public snapshot


## Known, accepted gaps

| Gap | Consequence | Status |
|---|---|---|
| Identity is the device's address, with no per-request proof | Whoever controls a device, or its IP and MAC, gets that device's policy | by design for a LAN appliance |
| A device discovery hasn't recorded yet isn't intercepted | Its traffic bypasses the box entirely until the controller targets it | bounded by discovery speed ([Interception](../server/interception.md)) |
| A copy of an Ignore/Bypass device's MAC used while that device is offline | Indistinguishable from the real device on the network; copies of ordinary devices aren't checked at all | accepted |
| Login limiters are in memory, per process | A dashboard restart gives a guesser a fresh budget | accepted for LAN use |
| Kids' portal passwords travel over plain HTTP | Anyone who can watch LAN traffic can read them | accepted; no certificate an unenrolled device trusts exists |
| No IPv6 enforcement | Enabling IPv6 on the router bypasses all filtering; `optigate-ipv6-watch.service` raises an alarm, it doesn't block; AAAA filtering keeps filtered dual-stack devices on IPv4 but doesn't block IPv6 | deployment precondition |
| DNS rebinding protection covers device lookups' A/AAAA answers only | The box's own lookups, HTTPS-record address hints, and every name under an admin exception can still point into the LAN | accepted |
| DNS-only devices: hosts-file entries, hard-coded IPs, unlisted DoH providers | Filtering skipped entirely | DNS pinning is report-only (`dns_pinning_mode`: `off` or `report`) |
| SSL-Bump devices: sni-router relays every name not configured bump/splice straight through | The same bypasses apply; domain fronting through a shared CDN defeats any SNI-based filter | accepted |
| A site an integration checks (registry `Site`): a hand-made request over another, undecrypted name of the same operator | The check never sees it: a program that connects as a name OptiGate doesn't decrypt and asks for the checked site inside is answered if the operator's servers allow it. Needs the child's own tool; Chrome keeps the name and the connection the same | accepted |
| A site an integration checks: the same pages under its content network's own name, in a browser | A script typed into developer tools can read pages that need no sign-in, such as free samples; the site's cookies aren't sent there (signed-in requests weren't tried). DNS can't deny that name when the site is an alias of it, because alias targets are re-checked | accepted |
| SSL-Bump devices: only ports 80 and 443 reach the proxy | A site that answers on a port other than those and the five refused ones, such as plain HTTP on 8080, is opened with no path, show or video rule and isn't logged. DNS blocking still applies | accepted: games, calls and speed tests use other ports |
| The anti-DoH list is fixed | A hand-configured unlisted DoH provider works | accepted |
| Plaintext secrets | the CA key file (0600; Squid must read it); backups made by OptiGate 1.0.x hold the CA key and credentials unencrypted; anyone who can read both the `optigate_config` and `optigate_secrets` volumes, or run code in the proxy, dashboard or controller container, can decrypt the stored secrets; an install made without `setup.sh` keeps its first-run passwords in `.env` until they are blanked by hand (the dashboard says so at each start) | treat the volumes as secrets; delete old backups wherever they were saved |
| `route_localnet=1` | If sni-router's `localnet_guard` table is missing, 127.0.0.1-only services (Technitium's API, the Flask app, Squid's internal ports, the stats page) are reachable from the LAN until sni-router re-asserts it (every 30 s) | accepted |
| A Technitium release OptiGate doesn't know is trusted on its first download | Its checksum is recorded then and later downloads must match; a source build trusts the commits GitHub's tags named when the list was read | accepted; add the release to `technitium/versions.json` to vouch for it |
| Root containers with Docker's default capabilities | `proxy`'s entrypoint, `sni-router`, `arp-worker` and `nftables-manager`, several parsing LAN traffic; `controller` and `nftables-manager` can read the CA key | partly hardened |
| Host access is root access | The `docker` group is root-equivalent, and `setup.sh` installs root host units from the checkout, so whoever can write the checkout controls what a re-run installs | accepted |
| The Origin check passes requests with neither `Origin` nor `Referer` | Safe only because such clients carry no ambient credential | by design |
| The admin login is LAN-reachable when the admin chooses `DASHBOARD_BIND=0.0.0.0` | Every household device can reach the sign-in page (TLS and the limiter only) | the admin's choice, for administering from another device; no kids' page needs it |
| No HSTS; private CA | A browser that doesn't trust the CA shows a warning the user can click through | accepted |
| Old CA keys are kept as `ca_key.<stamp>.bak.pem` | Replacing a leaked key doesn't remove it | delete by hand |
| Category list URLs: DNS rebinding | A hostname resolving to a private address at fetch time isn't refused | documented residual (the box's lookups are outside the plugin's rebinding protection: the box is never filtered) |
| `system_events` keeps 5,000 rows | Enough distinct errors can roll failed-login records over (identical errors are suppressed for 600 s) | accepted |
| Protection away from home: the child switches the VPN off or removes the app | The phone is unfiltered; the parent gets a "not seen" push after the "not seen" time (15 minutes by default) while it is away, and the device page shows VPN off while it is at home | accepted for Phase 1: detection only; Phase 2 (an OptiGate app as device owner) prevents it |
| Protection away from home: the child imports a second VPN setup in the same app and switches to it | The same as switching it off: the box sees no handshake and a "not seen" push follows | accepted for Phase 1; Phase 2's own app can't import a setup |
| Protection away from home: someone copies a device's QR code (a photo of the screen) | The copy works on any phone, filtered as the child and counted under the child's name, until an admin makes a new QR code; issuing one needs only the admin's session, not the password again | accepted: the code is shown once and never stored, and New QR code revokes the copy at once |
| Protection away from home: the endpoint follows the address deSEC's check service reports, when it is an address and not a name | The service sees the home's public address every 5 minutes while the switch is on. A wrong answer, twice in a row, would move the endpoint: phones would fail to connect there (the box's key is pinned in each) and go back to the one that worked, not leak | accepted |
| Watch page on a desktop browser | Dev tools can load an unapproved video (logged `yt_unapproved_play`); the YouTube apps aren't covered (an installed app keeps working for a switched-on person) | see [YouTube](../features/youtube.md) |

## Before exposing anything beyond the LAN

- [ ] Don't, if it can be avoided: reach the box over SSH port forwarding or a VPN into the LAN. Keep `DASHBOARD_BIND` and `HAPROXY_STATS_BIND` at `127.0.0.1` unless LAN access is needed, and never forward 80, 3129–3131, 8787 or the DNS port on the router.
- [ ] Replace the in-memory login limiters with a persistent lockout, and add a second factor.
- [ ] Serve the dashboard with a publicly trusted certificate and send HSTS.
- [x] Retire the classic pages' HTTP Basic login so sessions are the only way in.
- [ ] Keep every caller-by-IP surface (Watch API, `/blocked`, the block page, the captive portal) unreachable from outside: a source address means nothing off the LAN.
- [x] Secrets out of `.env` and container environments after the first start, the stored secrets encrypted, and backups encrypted ([Stored secrets and first-run passwords](stored-secrets.md)).
- [ ] For protection away from home, forward only its one UDP port, never another port for it. That port answers only phones holding a key, and a peer reaches only the resolver, the proxy ports, the kids' page and the block page ([tunnel-manager](../server/tunnel-manager.md)).
- [ ] Revisit `local_network`: the LAN check only means something when every client is on the administered LAN.
- [ ] Re-audit the root containers and the host units (`systemd-analyze security`).

## Gotchas

- **Sessions are the only admin sign-in; don't add a second one.** A second path (Basic auth, a token header) needs its own limiter wiring, CSRF story and sign-out, which is why the classic one was removed. `tests/test_api_auth.py::test_basic_auth_opens_nothing_even_with_the_right_password`
- **A limited sign-in is refused before the password is checked.** Checking first would let a guesser slip the right password in at the end and spend PBKDF2 time on every flood request. `tests/test_api_auth.py::test_sixth_attempt_within_a_minute_is_rate_limited_even_with_the_right_password`
- **An attempt is counted before the password check, never after it.** Counting afterwards let every guess sent at the same moment through. `tests/test_captive_portal_server.py::test_guesses_sent_together_are_checked_five_times_at_most_and_two_at_once_gh823`, `tests/test_api_known_browser.py::test_guesses_sent_together_are_checked_ten_times_at_most_and_alert_once_gh764`
- **Signed-out requests must never count against the admin limiter.** Every page load before sign-in asks the API something; counting those would lock the household out, not an attacker. `tests/test_api_auth.py::test_signed_out_requests_never_count_against_the_limit_or_log_an_event`
- **Never `clear()` the captive portal's limiters on success.** One kid's login would hand a guesser on the same device a fresh budget; failures age out on their own (see `_handle_login()`).
- **`request.remote_addr` is only the real client behind `dashboard-tls`.** The limiter, `/blocked` and the Watch API key on it; changing `_waitress_options()` or HAProxy's `del-header` lets a client choose its own address. `tests/test_dashboard_tls_front.py::test_dashboard_trusts_forwarded_headers_only_from_the_local_front`, `::test_https_frontend_sets_forwarded_headers_from_the_real_connection`
- **Never `dict(row)` a `users` or `settings` row into an API response.** Build the response from an explicit list of keys, as every service does: `password_hash`, `admin_password_hash`, `yt_api_key` and `secret_key` must never leave the server. `tests/test_api_no_secrets.py::test_no_parameterless_get_endpoint_returns_a_secret`
- **Every new setting key needs a backup decision.** It must go into `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS`, and an allowlisted credential must also be in `ENCRYPTED_SETTINGS` (or `HASHED_SETTINGS` for a one-way hash), or it would land in every backup's readable `config.json`. `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded`, `::test_every_credential_setting_declares_how_a_backup_protects_it`
- **The CA key must never reach `dashboard-tls` or `sni-router`.** Both parse traffic from the network; each gets only its own volume. `tests/test_dashboard_tls_front.py::test_compose_keeps_the_ca_key_out_of_dashboard_tls`
- **Create private keys 0600; never chmod after writing.** The file is world-readable in between. `tests/test_api_settings.py::test_ca_upload`, `tests/test_dashboard_tls.py::test_issued_file_is_owner_readable_only`
- **Replacing the CA does nothing until `proxy` restarts, and then every device must re-trust.** Squid reads `cert=`/`key=` only at start; the dashboard's certificate reissues itself. `tests/test_dashboard_tls.py::test_ensure_reissues_after_the_ca_is_replaced`
- **`bump_eligible()`, not the raw `bump_enabled` column, decides who may resolve a bump domain.** A bump-enabled device that isn't authenticated yet isn't in `bump_v4`; giving it the real address was a full bypass. `tests/test_controller_dns_rule_sources.py::test_a_bump_device_not_yet_signed_in_is_still_denied`
- **The captive portal must never set `bump_enabled`.** A kid login grants DNS-tier access only. `tests/test_captive_portal_server.py::test_login_never_sets_bump_enabled`
- **Write `policy.json` only when it changed.** Each write makes the DNS App reload. `tests/test_controller_dns_policy.py::test_an_unchanged_version_leaves_the_file_bytes_and_mtime_alone`
- **The spoof guard holds only Ignore/Bypass devices' moves, including group-level flags.** Holding every device would delay every DHCP change by about 70 s. `tests/test_mac_spoof_guard.py::test_an_ignored_devices_move_is_held_not_applied`, `::test_a_skip_login_groups_devices_moves_are_held_too`, `::test_an_ordinary_devices_move_is_applied_immediately`
- **An unconfirmed neighbour entry must never displace an active binding.** Forged ARP requests create STALE entries, which used to hand one device's IP and policy to another. `tests/test_identity_bindings.py::test_an_unconfirmed_sighting_never_takes_an_ip_from_its_active_holder`
- **A blank `local_network` switches the LAN check off everywhere,** including the off-LAN binding guard. `tests/test_matching.py::test_ip_in_configured_lan_disabled_when_blank`
- **Watch API writes need both JSON and `X-OptiGate-Watch: 1`.** For an unauthenticated API, that pair is the cross-site write defense. `tests/test_watch_api.py::test_writes_need_the_watch_header_and_json`
- **The Watch page's `Referrer-Policy` must stay `origin`.** The proxy's embed check compares the Referer's origin; `same-origin` or `no-referrer` would block every approved video. `tests/test_watch_api.py::test_watch_page_has_its_own_csp_and_referrer_policy`
- **Watch API request bodies never supply display text.** Titles come from OptiGate's own tables, so a kid can't plant text on the parent's dashboard. `tests/test_watch_api.py::test_requests_use_stored_titles_never_the_body_and_dedupe`
- **`/blocked` must only ever attach the caller's own denial.** Matching household-wide offered the parent an unrelated grant. `tests/test_public_routes.py::test_blocked_page_only_attaches_the_requesting_devices_own_denial`
- **The port-80 block page logs only hosts OptiGate itself hard-denies.** Port scanners and arbitrary `Host` headers used to create approvable rows. `tests/test_block_page_server.py::test_a_host_optigate_does_not_block_is_not_logged`
- **The admin password can be longer than 72 bytes.** PBKDF2 has no limit. `tests/test_api_settings.py::test_a_password_can_be_longer_than_72_bytes_gh117`
