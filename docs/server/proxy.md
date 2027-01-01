# Squid proxy container

The `proxy` service: the SSL-Bump Squid that enforces per-device domain, path and show rules for bump-enabled devices. Covers the image, what `proxy/entrypoint.sh` does at every start, and `proxy/squid.conf.template` directive by directive; read it before touching any of those files.

**Source:** `proxy/Dockerfile`, `proxy/entrypoint.sh`, `proxy/squid.conf.template`, the `proxy` service in `docker-compose.yml`; the helpers it launches, `proxy/sni_helper.py` and `proxy/authz_helper.py`, are documented in the proxy-helpers doc.
**Related:** [sni-router.md](sni-router.md), [interception.md](interception.md), [../backend/proxy-helpers.md](../backend/proxy-helpers.md), [overview.md](overview.md), [../security/overview.md](../security/overview.md), [../architecture/design-decisions.md](../architecture/design-decisions.md)

## At a glance

- Container `optigate-proxy`, built from `proxy/Dockerfile` on `debian:bookworm-slim` with the `squid-openssl` package (Squid 5.7 from bookworm; the package version is not pinned).
- Base service (starts with a plain `docker compose up`) but receives traffic only when the `interception` profile's nftables rules redirect it. Devices never configure a proxy.
- `network_mode: host`, `cap_add: NET_ADMIN`, `ulimits.nofile` 16384, one volume: `optigate_config` at `/config` (the shared `optigate.db` and the OptiGate CA in `ssl_cert/`).
- Resolves names through Technitium's box-only listener `127.0.0.153:53`, the devices' own DNS server: `dns_nameservers 127.0.0.153` in `squid.conf.template`.
- Listeners: `3129` on all interfaces (plain HTTP, `intercept`), `127.0.0.1:3140` (HTTPS, `intercept ssl-bump`, reached only through sni-router's relay), `127.0.0.1:3128` (carries no traffic).
- Every allow/deny decision comes from two Python `external_acl_type` helpers that query SQLite on each call (`ttl=0 negative_ttl=0`), so a dashboard edit applies to the next connection with no reconfigure or restart.
- Identity is the client source address (`%>a`). sni-router spoofs the client IP on its relay hop so HTTPS keeps it.
- The first start creates the OptiGate CA (`/config/ssl_cert/ca_cert.pem` + `ca_key.pem`); Squid mints per-site leaf certificates from it with `security_file_certgen`.
- Nothing is cached (`cache deny all`), `Alt-Svc` response headers are stripped, and no `X-Forwarded-For` or `Via` header goes upstream.
- There is no Squid binary in dev or CI. The config is guarded by text checks in `tests/test_squid_conf_regressions.py`; real parsing (`squid -k parse`) only happens on a Linux host.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add, remove or reorder an `ssl_bump` rule | `proxy/squid.conf.template` (ssl_bump chain) | `proxy/sni_helper.py` `HANDLERS`; `tests/test_squid_conf_regressions.py`; [proxy-helpers.md](../backend/proxy-helpers.md); this doc |
| Add or remove a field in a helper's FORMAT | the helper's `external_acl_type` line | the field count passed to `squid_helper.run()` in that helper's `main()` and its handler signature (keep the trailing `_data`); field-count tests in `tests/test_squid_conf_regressions.py` |
| Add a new helper | new `external_acl_type` + `acl ... external` lines | the new `proxy/*.py` file in `proxy/Dockerfile`'s `COPY`; a field-count test in `tests/test_squid_conf_regressions.py` |
| Reorder or add `http_access` rules | template, "HTTP ACCESS RULES" | `tests/test_squid_conf_regressions.py::test_step_acls_in_http_access_are_qualified_with_connect`, `tests/test_squid_conf_regressions.py::test_http_access_catchall_is_still_deny_not_allow` |
| Change Squid's DNS resolver | `dns_nameservers` in `proxy/squid.conf.template` | `LOOKUPS` in `common/destination_check.py`; `BOX_RESOLVER` in `common/dns_layout.py` and Technitium's listener ([technitium.md](technitium.md)) (`tests/test_destination_check.py::test_squid_asks_what_the_check_asks`, `::test_the_check_asks_only_technitiums_box_listener`) |
| Change port 3129 | `http_port 3129 intercept` | `baselineRules()` in `phase3/nftables-manager/internal/nft/knftables_adapter.go`; `setup.sh` firewall list; `tests/test_squid_conf_regressions.py::test_ports_are_intercept_mode_not_explicit_proxy`; [interception.md](interception.md) |
| Change port 3140 | `https_port 127.0.0.1:3140 ...` | `SQUID_INTERCEPT_ADDR` in `sni-router/entrypoint.sh`; `tests/test_haproxy_conf_regressions.py::test_relay_redirects_only_spoofed_source_https_to_squid`; `tests/test_squid_conf_regressions.py::test_ports_are_intercept_mode_not_explicit_proxy` |
| CA key type, lifetime or subject | `proxy/entrypoint.sh` (CA block) | `CaStore.regenerate()` in `dashboard/services/settings_ca.py` runs the same `openssl` command; [../security/overview.md](../security/overview.md) |
| Block-page redirect | `deny_info` append in `proxy/entrypoint.sh` | `/blocked` in `dashboard/dashboard.py`; [../dashboard/routes.md](../dashboard/routes.md) |
| First-run settings seeded by the proxy | inline Python in `proxy/entrypoint.sh`; `defaults/seed_defaults.py` | [../backend/seed-data.md](../backend/seed-data.md) |
| Response-header handling | template, "RESPONSE HEADER HYGIENE" | `tests/test_squid_conf_regressions.py::test_alt_svc_response_header_is_stripped`, `tests/test_squid_conf_regressions.py::test_squid_does_not_leak_the_device_ip_or_its_own_version_upstream` |
| Base image or packages | `proxy/Dockerfile` | keep `squid-openssl` and the `setcap` line; rebuild |
| A `common/*.py` module the helpers import | `common/` | rebuild the `proxy` image too (it flat-copies `common/*.py`) |

## Image layout

| Path in the image | From | Purpose |
|---|---|---|
| `/usr/sbin/squid` | `squid-openssl` | Squid, with the file capability `cap_net_admin=+ep` set by the Dockerfile |
| `/usr/lib/squid/security_file_certgen` | `squid-openssl` | leaf-certificate generator run by `sslcrtd_program` |
| `/opt/optigate/*.py` | `common/*.py`, `proxy/sni_helper.py`, `proxy/authz_helper.py` | flat copy; the helpers put `/opt/optigate` on `sys.path` and use bare imports (`import db`) |
| `/opt/optigate/defaults/` | `defaults/seed_defaults.py`, `defaults/ai_sites_seed.py` | first-run seed, run by the entrypoint |
| `/etc/squid/squid.conf.template` | `proxy/squid.conf.template` | copied to `/etc/squid/squid.conf` at every start |
| `/entrypoint.sh` | `proxy/entrypoint.sh` | the `ENTRYPOINT` |
| `/config` | volume `optigate_config` | pre-created `proxy:proxy`, so a fresh volume first mounted here gets that owner |
| `/var/lib/squid/ssl_db` | created by the entrypoint | generated-certificate database; container filesystem, rebuilt at every start |
| `/var/log/squid/` | package default | `access.log`, `cache.log`; container filesystem |

Packages: `squid-openssl`, `openssl` (CA generation), `python3` (the helpers are stdlib-only, so the image has no pip), `ca-certificates`, `libcap2-bin` (for `setcap`). The apt sources are switched to HTTPS; because `debian:bookworm-slim` ships no CA bundle, the Dockerfile first copies `/etc/ssl/certs/ca-certificates.crt` from `python:3.12-slim`. Only `3129` is `EXPOSE`d; the other two listeners are loopback-only.

## Startup sequence

`proxy/entrypoint.sh` runs as root under `set -eu`:

1. `mkdir -p /config /config/ssl_cert`, then `chown -R proxy:proxy /config`. The dashboard also runs as `proxy` (uid 13); both processes write the same SQLite file and its `-wal`/`-shm` sidecars, and a root-owned file there gives "attempt to write a readonly database". This repairs the volume at proxy start only: the root containers that open the database later (`controller`, `nftables-manager`) keep `CAP_CHOWN` so SQLite gives the sidecars they create to uid 13 ([design-decisions.md](../architecture/design-decisions.md), "A container that opens the database as root keeps `CAP_CHOWN`").
2. `export OG_DB_PATH=/config/optigate.db`; Squid and its helpers inherit it.
3. As `proxy` (`runuser -u proxy --`, falling back to root if `runuser` is absent): `python3 /opt/optigate/defaults/seed_defaults.py` (idempotent), then an inline script that runs `db.init_db()` and seeds two settings only if absent: `local_network` from `LOCAL_NETWORK` (default `192.168.1.0/24`) and `block_page_mode` = `terminate`. This is the one place the schema is migrated before Squid starts; the helpers never call `init_db()`.
4. CA: if either `ca_cert.pem` or `ca_key.pem` is missing, a new pair is generated inside a `umask 077` subshell (the key is never world-readable, even briefly):

   ```bash
   openssl req -new -newkey rsa:2048 -sha256 -days 3650 -nodes -x509 \
     -keyout /config/ssl_cert/ca_key.pem -out /config/ssl_cert/ca_cert.pem \
     -subj "/O=${CA_ORG:-OptiGate}/CN=${CA_COMMON_NAME:-OptiGate CA}" \
     -addext "basicConstraints=critical,CA:TRUE" \
     -addext "keyUsage=critical,keyCertSign,cRLSign"
   ```

   The two extensions are explicit so leaf signing doesn't depend on the base image's `openssl.cnf`.
5. `mkdir -p /var/lib/squid` (the package doesn't create it), remove any `/var/lib/squid/ssl_db`, and create it afresh: `security_file_certgen -c -s /var/lib/squid/ssl_db -M 4MB`. It is only a cache, and one left half-written by a killed Squid would make the certificate helper crash at every start.
6. `chown -R proxy:proxy /var/lib/squid /config/ssl_cert /config`, then `chmod 600 ca_key.pem` on every start (repairs keys an older build left at 0644).
7. Render: `cp /etc/squid/squid.conf.template /etc/squid/squid.conf`; if `DASHBOARD_URL` is non-empty, append `deny_info https://<optigate hostname>/blocked authz_refused`. The address is `HouseholdOrigins.blocked_page`, read from the database at this point; if it cannot be read, holds any character outside `a-z0-9.:/-`, or is not of the form `https://*.home/blocked`, the line falls back to `${DASHBOARD_URL}/blocked`, which redirects to it. There is no `envsubst`: the template has no placeholders, and an optional line can't be expressed as a substitution.
8. `exec squid -N -f /etc/squid/squid.conf` (foreground, no daemon fork).

Environment the container reads:

| Variable | Default | Effect |
|---|---|---|
| `LOCAL_NETWORK` | `192.168.1.0/24` | seeds the `local_network` setting once (editable later in Settings) |
| `DASHBOARD_URL` | blank | when set, appends the `deny_info` line |
| `CA_ORG`, `CA_COMMON_NAME` | `OptiGate`, `OptiGate CA` | subject of a newly generated CA; `docker-compose.yml` doesn't pass them, so the defaults apply |

For the variables themselves see [deployment.md](deployment.md).

## How traffic reaches Squid

nftables-manager redirects only devices in the `bump_v4` set ([interception.md](interception.md)):

- `tcp/80` goes to `:3129` directly.
- `tcp/443` goes to sni-router on `:3130`. sni-router relays a connection toward Squid only when its SNI matches a `mode='bump'` or `mode='splice'` domain or a known ECH placeholder; everything else (unconfigured and `trusted` domains) goes straight to the real server and never reaches Squid ([sni-router.md](sni-router.md)).
- The relay connects to the real destination from the device's own IP; an `nft` DNAT in sni-router's table turns that into a connection to `127.0.0.1:3140`. Squid recovers the real destination with `SO_ORIGINAL_DST` and sees the device as `%>a`.
- `udp/443` (QUIC) from bump devices is dropped, so browsers fall back to TCP.

## squid.conf.template, in order

### DNS resolution

`dns_nameservers 127.0.0.153`: Technitium's box-only listener on port 53 (`dns_layout.BOX_RESOLVER`, [technitium.md](technitium.md)), written in the template itself.

For an intercepted TLS connection Squid re-resolves the SNI itself and answers HTTP 409 (`SECURITY ALERT: Host header forgery detected`) when the address the device connected to isn't in its own answer. That check is mandatory for intercepted CONNECTs; `host_verify_strict` doesn't govern it. Resolving through the server the device's DNS query went to keeps geo-routed and anycast names from failing it, and `dns_nameservers` takes no port, so the devices' port won't do. Technitium's box listener is the cache the device's own lookup has just filled, and OptiGate's DNS plugin doesn't filter lookups from the box, so Squid gets the real answer, never the block page's address; `127.0.0.53` and `127.0.0.54` belong to systemd-resolved, hence `127.0.0.153`. `common/destination_check.py` asks the same listener (`LOOKUPS`).

### Listening ports and TLS

| Directive | Bind | Carries |
|---|---|---|
| `http_port 127.0.0.1:3128` | loopback | nothing. An intercept-only Squid has no address to build its internal URLs from and dies at start with `mimeLoadIcon: cannot parse internal URL`. Because of `http_access allow localhost`, a process on the box could use it as an ordinary forward proxy. |
| `http_port 3129 intercept` | all interfaces | plain HTTP of `bump_v4` devices |
| `https_port 127.0.0.1:3140 intercept ssl-bump ...` | loopback | HTTPS of bump/splice domains, via sni-router's relay |

`https_port` options: `generate-host-certificates=on`, `dynamic_cert_mem_cache_size=4MB`, `cert=/config/ssl_cert/ca_cert.pem`, `key=/config/ssl_cert/ca_key.pem`, `tls-min-version=1.2`, `tls-options=NO_TLSv1,NO_TLSv1_1`.

Leaf certificates: `sslcrtd_program /usr/lib/squid/security_file_certgen -s /var/lib/squid/ssl_db -M 4MB` and `sslcrtd_children 5 startup=1 idle=1`. The `-M 4MB` size matches the entrypoint's `-c` initialisation.

Why `intercept` on 3140, not `tproxy` or PROXY protocol: Squid 5.7 rejects `require-proxy-header` on an `https_port`, and `tproxy` made Squid build its internal CONNECT for the listener's own address (`127.0.0.1:3140`), which `SSL_ports` denied and which, if allowed, looped back into Squid. `intercept` plus the relay's DNAT gives Squid the true destination, and DNAT doesn't touch the source address, so `%>a` stays the device.

Capabilities: intercept listeners need `CAP_NET_ADMIN` (`IP_TRANSPARENT` bind, `SO_ORIGINAL_DST`). Debian's Squid is built `--with-default-user=proxy` and drops to that user before opening listeners, which clears process capabilities; the file capability on `/usr/sbin/squid` survives that, `cap_add: NET_ADMIN` alone does not.

### Intercepted-destination check

`host_verify_strict off`: an intercepted plain-HTTP request whose Host doesn't resolve, in Squid's own fresh lookup, to the connected address is logged instead of refused. Multi-IP, short-TTL CDNs otherwise fail constantly. The compensating check lives in `authz_helper.py`: it receives the connected address and port (`%>la`, `%>lp`) and `common/destination_check.py` denies plain HTTP whose Host doesn't resolve to that address (`address_mismatch`, or `address_unverified` when nothing answers). HTTPS is covered by Squid validating the upstream certificate against the SNI, and `authz_helper.py` refusing a decrypted request whose Host isn't the SNI (it gets `%ssl::>sni`). The directive must stay before the `ssl_bump` rules.

### ACLs

| ACL | Definition | Meaning |
|---|---|---|
| `step1` | `at_step SslBump1` | TLS connection, ClientHello not yet peeked |
| `step2` | `at_step SslBump2` | ClientHello peeked, SNI known |
| `CONNECT` | `method CONNECT` | the internal CONNECT Squid builds for an intercepted TLS connection |
| `SSL_ports` | `port 443` | that CONNECT carries the original destination port, which the relay preserves |
| `sni_bump`, `sni_trusted`, `sni_splice_allowed`, `sni_show_block_page` | `external` | SNI-stage helpers, below |
| `authz_allowed` | `external authz_check` | HTTP-stage helper, below |
| `localhost`, `all` | built in | |

### External ACL helpers

| `external_acl_type` | ACL | Options | FORMAT | Command | `OK` means |
|---|---|---|---|---|---|
| `sni_bump_check` | `sni_bump` | `children-max=10 queue-size=100000 ttl=0 negative_ttl=0` | `%>a %ssl::>sni %DATA` | `/usr/bin/python3 /opt/optigate/sni_helper.py bump` | the domain is `mode='bump'` |
| `sni_trusted_check` | `sni_trusted` | same | same | `... sni_helper.py trusted` | the domain is `mode='trusted'` |
| `sni_splice_check` | `sni_splice_allowed` | same | same | `... sni_helper.py splice` | a splice-mode domain this device may use, or an unconfigured domain from a known LAN device |
| `sni_block_page_check` | `sni_show_block_page` | same | same | `... sni_helper.py block_page` | the `block_page_mode` setting is `redirect` |
| `authz_check` | `authz_allowed` | `children-max=20 ttl=0 negative_ttl=0` | `%>a %DST %PATH %>la %>lp %{Referer}>h %METHOD %ssl::>sni %DATA` | `/usr/bin/python3 /opt/optigate/authz_helper.py` | the decrypted (bump) or plain-HTTP request is allowed |

Protocol facts that bind the config to the Python side:

- Squid appends a `%DATA` field to every helper line unless the FORMAT already contains it, and nothing here passes a static argument, so the field is always `-`. It is declared explicitly so the count is visible: `sni_helper.py` registers 3 fields, `authz_helper.py` 9 (`FIELD_COUNT`), and every handler ends with an unused `_data: str = "-"`.
- `common/squid_helper.py` `run()` reads one line per request, splits on whitespace, answers `ERR` without calling the handler when the field count is wrong, percent-decodes the fields (keeping what Squid wrote, `Field.raw`), calls the handler and writes `OK` or `ERR`. A handler exception becomes `ERR` plus a line on stderr, which Squid writes to `cache.log`.
- `ttl=0 negative_ttl=0`: Squid caches no helper answer.
- No `concurrency=` option: `run()` doesn't speak the channel-ID protocol.
- Each `sni_helper.py` mode is its own pool of up to 10 processes; `authz_check` has up to 20. Helpers run as `proxy` and open their own SQLite connection.
- There is no `%LOGIN` and no `auth_param`: an intercepted connection can't answer a 407.

What each helper decides, and the reason strings it logs, is in [proxy-helpers.md](../backend/proxy-helpers.md).

### http_access order

Before all of them, `http_access deny manager` and `cachemgr_passwd disable all`: Squid's status pages list every device's open requests with their full addresses, and a decrypted device could ask for them. They are off for the box itself too. Guard: `tests/test_squid_conf_regressions.py::test_squids_status_pages_are_refused_before_anything_is_allowed`.

1. `http_access allow localhost`
2. `http_access deny CONNECT !SSL_ports`: CONNECT only to port 443, so Squid can't be used as a generic TCP tunnel.
3. `http_access deny CONNECT !tls_intercept_port`: a CONNECT is taken only on the https_port (`name=tls_intercept`, matched by `myportname`). Port 3129 takes every bump-enabled device's port 80, so without this rule a device could send its own `CONNECT host:443` there and get a tunnel nothing filters. Guard: `tests/test_squid_conf_regressions.py::test_a_connect_is_refused_on_every_port_but_the_tls_one`.
4. `http_access allow CONNECT step1`: admits the internal CONNECT of every intercepted TLS connection, before its name is read. The real decision for that stage is the `ssl_bump` chain.
5. `http_access allow CONNECT step2 marked_spliced`: the same CONNECT again once the connection is spliced, admitted only with the mark the two `ssl_bump splice` rules set (`mark_spliced`, an `annotate_client` ACL that always matches, so it goes last on a rule). `CONNECT` stays: Squid's `at_step` doesn't reset after a bump, so a bare `allow step2` would also match the first decrypted request and skip `authz_allowed` entirely.
6. `http_access deny CONNECT`: refuses a connection Squid spliced for want of an answer, and a CONNECT the device sends inside a decrypted connection, which `at_step` makes look like a spliced one (both seen on Squid 5.7). Guard: `tests/test_squid_conf_regressions.py::test_a_tunnel_passes_only_when_a_splice_rule_chose_it`.
7. `http_access allow authz_allowed`: every decrypted bump request and every plain-HTTP request.
8. `http_access deny authz_refused`: refuses what the helper refused, so the `deny_info` block page applies. `authz_refused` is `src all`, which matches every request; everything reaching this line was already refused by line 7, so the helper is asked once.
9. `http_access deny all`: the final deny.

There is no `deny !authenticated` rule: which devices reach Squid at all is decided by nftables' `bump_v4` set. `DASHBOARD_URL`'s `deny_info` line, when present, follows the whole file.

### ssl_bump decision chain

First match wins.

| # | Rule | Effect |
|---|---|---|
| 1 | `ssl_bump peek step1` | read the ClientHello (SNI) without decrypting |
| 2 | `ssl_bump splice step2 sni_trusted mark_spliced` | `trusted` domain: relay untouched, unchecked, unlogged |
| 3 | `ssl_bump bump step2 sni_bump` | `bump` domain: decrypt; each request then meets `authz_allowed` |
| 4 | `ssl_bump splice step2 sni_splice_allowed mark_spliced` | allowed `splice` domain: relay untouched |
| 5 | `ssl_bump bump step2 sni_show_block_page` | `block_page_mode = redirect`: decrypt only so the HTTP-layer deny can answer with a page |
| 6 | `ssl_bump terminate step2 all` | everything else: close the connection, nothing decrypted |

Because sni-router hands Squid only bump/splice domains and ECH placeholders, rule 2 is reached only while sni-router's list lags the database. An ECH placeholder such as `cloudflare-ech.com` is an unconfigured domain to the helpers, so rule 4 would splice it; what stops it is Squid's own forgery check, which kills it before any helper runs. Rule 6 is the actual deny for an unauthorized splice-mode domain under the default `terminate` mode; turning it into `splice` would pass those connections through unfiltered.

### Block page (deny_info)

With `DASHBOARD_URL` set (for example `http://192.0.2.10:8787`), the appended `deny_info https://<optigate hostname>/blocked authz_refused` is meant to answer a request that `authz_allowed` refused with a redirect to the `/blocked` page. Since internal #209 that page is on the kids' origin, port 443 through `kids-tls` ([dashboard-tls.md](dashboard-tls.md#the-kids-front-kids-tls)), so a device needs nothing from port 8787 and `DASHBOARD_BIND` can stay on the box. A device whose requests Squid decrypts already trusts the certificate. The host name is read once, when the container starts: after the household is renamed on the Settings page the proxy must be restarted (the Settings notice says so), and until then the old name no longer resolves. `/blocked` correlates by the device's address: it shows that device's most recent denial attributed to a person, from the last 30 seconds (`BLOCKED_REQUEST_LOOKBACK_SECONDS`), or an older one at the same host that can be asked for ([routes](../dashboard/routes.md#public-routes)), with a "Request approval" button.

Only decrypted bump requests and plain-HTTP requests can get a page. A connection closed by rule 6 shows the browser's own connection error; `block_page_mode = redirect` makes rule 5 decrypt such connections so they reach the HTTP-layer deny, which only renders cleanly on devices that trust the OptiGate CA. See the Gotchas for an unverified detail of this mechanism.

### Response headers and caching

| Directive | Why |
|---|---|
| `reply_header_access Alt-Svc deny all` | Chrome learns "this origin speaks HTTP/3" from `Alt-Svc` and then hits `ERR_QUIC_PROTOCOL_ERROR`, because udp/443 is dropped for bump devices. The DNS half of the fix is the DNS App withholding every name's HTTPS record from bump devices. Only HTTP-parsed traffic (bumped requests and plain HTTP) is affected; spliced connections are never parsed. The template notes that a live check that only `Alt-Svc`, and not Squid's generic "Other" header bucket, is removed is still pending. |
| `forwarded_for delete`, `via off` | no device LAN IP and no Squid version sent upstream |
| `cache deny all` | no disk cache is configured, and nothing is held in memory: on a bumped connection a cached response could reach a different person |
| `quick_abort_min -1 KB`, `quick_abort_max 0 KB`, `quick_abort_pct 95` | abort behavior for fetches whose client went away |
| `read_ahead_gap 1 MB` | server-side read-ahead buffer |
| `client_persistent_connections on`, `server_persistent_connections on`, `persistent_request_timeout 60 seconds` | keep-alive on both sides |
| `shutdown_lifetime 3 seconds` | how long a stopping Squid waits for open connections; its 30-second default outlasted Docker's 10-second stop timeout, so every stop ended in a kill |

There is no `max_filedescriptors`: Squid picks up the container's `ulimits.nofile` of 16384 from `docker-compose.yml`. With Docker's default 1024 it warned about running out of descriptors under a burst of concurrent TLS connections; every bumped or spliced connection needs a server-side socket too.

### YouTube embed host

The config has no YouTube-specific directive. Squid contributes two things to the YouTube Curated stage ([../features/youtube.md](../features/youtube.md)):

- `%{Referer}>h` is the sixth `authz_check` field: an embedded player (`/embed/<id>`) may load only when the embedding page is the Watch page. Squid sends `-` when there is no Referer and percent-encodes the value like every other field. Squid 5.7 also accepts the older `%>{Referer}` spelling but logs a deprecation warning at every start.
- `%METHOD` is the seventh: the request method (`CONNECT` for the tunnel itself). Nothing built in decides on it; it is handed to every integration's check (`method=`), so one can tell a write from a read on the same path.
- `www.youtube-nocookie.com` reaches Squid because `yt_policy.sync_embed_domain()` keeps a global, protected `mode='bump'` row for it while the integration is on and someone is switched on. It is therefore in sni-router's list and bumped by rule 3; `authz_helper.decide()` recognizes it by hostname (`yt_policy.EMBED_HOST`), not by `domains.kind`.

### Logs

| Where | What |
|---|---|
| `docker compose logs proxy` | entrypoint output (CA generation, seed). Squid itself logs to `cache.log`, so a startup crash often shows only there. |
| `/var/log/squid/cache.log` in the container | Squid errors and warnings, `SECURITY ALERT` forgery kills, helper stderr (`sni_helper[bump] error: ...`) |
| `/var/log/squid/access.log` in the container | one line per transaction in Squid's default format; forgery kills appear as `NONE_NONE/409` |
| `access_log` table | OptiGate's own decision log, written by the helpers through `logging_util.log_access()`; what Activity page shows ([../database/schema.md](../database/schema.md)) |

The template sets no `access_log`, `cache_log` or `logformat`; both files are the Debian package defaults on the container filesystem and are lost when the container is recreated.

## Changing the config safely

1. Edit `proxy/squid.conf.template`, never the rendered `/etc/squid/squid.conf` (re-copied from the image at every start).
2. Change a helper's FORMAT and its `squid_helper.run()` field count in the same commit.
3. Run the text-level guards:

   ```bash
   pytest tests/test_squid_conf_regressions.py tests/test_destination_check.py tests/test_haproxy_conf_regressions.py
   ```

4. On a Linux host, rebuild, recreate and parse the rendered file:

   ```bash
   docker compose up -d --build proxy
   docker exec optigate-proxy squid -k parse -f /etc/squid/squid.conf
   docker exec optigate-proxy tail -n 50 /var/log/squid/cache.log
   ```

`squid -k parse` catches unknown directives, invalid ACL types and a GnuTLS build's missing `ssl-bump`, but not semantics (which header bucket a name maps to, whether a rule order does what you meant). Behavior changes need a real bump device or a disposable test rig before production, and a new text-level assertion in `tests/test_squid_conf_regressions.py` so the fix can't be silently reverted.

## Operations

```bash
docker compose logs -f proxy                                    # entrypoint output
docker exec optigate-proxy tail -f /var/log/squid/cache.log     # Squid errors, helper stderr
docker exec optigate-proxy tail -f /var/log/squid/access.log    # per-request log
docker exec optigate-proxy squid -k parse -f /etc/squid/squid.conf
docker exec optigate-proxy squid -k reconfigure                 # re-read the rendered file in place (lost at the next start)
docker compose restart proxy                                    # after a CA change: cert=/key= are read at startup
docker compose up -d --build proxy                              # after a template, Dockerfile or common/ change
docker cp optigate-proxy:/var/log/squid/cache.log ./cache.log   # also works while the container is crash-looping
```

While Squid is down, a bump device's plain HTTP and its HTTPS to bump/splice domains fail; its HTTPS to every other domain is unaffected (sni-router relays it directly), and devices outside `bump_v4` never touch Squid.

CA replacement from the Settings page (regenerate or upload) writes the new pair into `/config/ssl_cert/`, keeps the old one as `ca_cert.<UTC stamp>.bak.pem` / `ca_key.<UTC stamp>.bak.pem`, and does not restart Squid: the notice `CA_CERT_RESTART_NOTICE` tells the admin to run `docker compose restart proxy`. Every bump device must then trust the new CA. The dashboard's own HTTPS certificate is reissued automatically ([dashboard-tls.md](dashboard-tls.md)).

## Gotchas

- **Install `squid-openssl`, never `squid`.** Debian's plain `squid` is built with GnuTLS and can't SSL-Bump; `squid -k parse` fails with "Unknown http_port option 'ssl-bump'". No test reads `proxy/Dockerfile`.
- **Keep `setcap 'cap_net_admin=+ep' /usr/sbin/squid` in the Dockerfile.** Squid drops to `proxy` before opening the intercept listeners, which clears process capabilities; without the file capability it exits at start with nothing at the default log level, even though the container has `NET_ADMIN`. No test.
- **Every `external_acl_type` FORMAT ends with `%DATA`.** Squid appends it when missing, the helper then sees one field too many, answers `ERR` to everything, and every connection falls through to `terminate`. Guard: `tests/test_squid_conf_regressions.py::test_sni_helper_field_count_matches_squid_conf_template` and `tests/test_squid_conf_regressions.py::test_authz_helper_field_count_matches_squid_conf_template`.
- **The SNI checks keep their large `queue-size`.** With no room for a check in the queue (20 by default), Squid 5.7 skips it, stops reading the `ssl_bump` rules and splices: 216 of 300 refused connections opened at once got through. Guard: `tests/test_squid_conf_regressions.py::test_a_burst_of_connections_waits_for_its_checks`.
- **`http_access allow CONNECT step2 marked_spliced` keeps its `CONNECT`.** `at_step` doesn't reset after a bump, so a bare `allow step2` admits the first decrypted request without `authz_allowed`, bypassing every domain, path and show rule. Guard: `tests/test_squid_conf_regressions.py::test_step_acls_in_http_access_are_qualified_with_connect`.
- **The ssl_bump catch-all stays `terminate` and the last http_access line stays `deny all`.** Rule 6 is the real deny for unauthorized splice domains under the default `block_page_mode`, and plain HTTP reaches the final `http_access` line with nothing else in front of it. Guard: `tests/test_squid_conf_regressions.py::test_ssl_bump_catchall_is_still_terminate_not_splice`, `tests/test_squid_conf_regressions.py::test_http_access_catchall_is_still_deny_not_allow`.
- **Proxy authentication can't come back.** An intercepted connection never answers a 407, so `auth_param`/`proxy_auth` would deny every request. Guard: `tests/test_squid_conf_regressions.py::test_no_proxy_auth_left_in_intercept_mode`.
- **The HTTPS listener stays `127.0.0.1:3140 intercept`.** Port 3130 belongs to sni-router, and `tproxy` made Squid CONNECT to its own listener. Guard: `tests/test_squid_conf_regressions.py::test_ports_are_intercept_mode_not_explicit_proxy`.
- **`ssl::bumped` is not a Squid ACL type.** It crash-looped the proxy in production; `reply_header_access Alt-Svc deny all` is unscoped on purpose. Guard: `tests/test_squid_conf_regressions.py::test_alt_svc_response_header_is_stripped`.
- **The template's `dns_nameservers` and `destination_check.LOOKUPS` change together.** Squid's forgery check and the plain-HTTP destination check must ask the server the devices' DNS uses. Guard: `tests/test_destination_check.py::test_squid_asks_what_the_check_asks`, `::test_the_check_asks_only_technitiums_box_listener`.
- **A host that SafeSearch rewrote for a device fails Squid's forgery check and the destination check.** Lookups from the box are unfiltered, so Squid and `destination_check` get the host's real address, while the device connected to the SafeSearch address. Over HTTPS this hits only bump and splice domains (409; `SECURITY ALERT: Host header forgery detected` in `cache.log`, `NONE_NONE/409` in `access.log`); plain HTTP is denied `address_mismatch`. The YouTube embed host is spared for devices that may play videos, because their bypass rule comes before SafeSearch. No test.
- **`proxy` doesn't depend on `technitium`.** Squid must start whatever state Technitium is in (devices bumped through it are already redirected), and rebuilding the proxy must not recreate Technitium. Guard: `tests/test_technitium_service.py::test_squid_starts_whatever_state_technitium_is_in`.
- **`host_verify_strict off` must stay before the ssl_bump rules, and its compensation is `authz_helper.py`'s destination check.** Removing either side reopens the Host-header trick or the CDN false blocks. Guard: `tests/test_squid_conf_regressions.py::test_host_verify_strict_is_off_for_intercept_mode`.
- **Removing either CA file mints a brand-new CA at the next start.** The entrypoint regenerates both files when one is missing, so every bump device must re-trust. Restore the `.bak.pem` copies or a backup instead. No test reads `proxy/entrypoint.sh`.
- **A template change needs a rebuild and recreate.** `squid -k reconfigure` only re-reads the rendered file, which the entrypoint overwrites from the image's template at every start.
- **A refused request must be denied by `http_access deny authz_refused`, not by `deny all`.** Squid picks a `deny_info` page by the last ACL of the line that denies. With only `allow authz_allowed` followed by `deny all`, a refused request got Squid's own "Access Denied" page and the redirect to `/blocked` never happened; seen with Squid 5.7. The line was `deny !authz_allowed` until internal #463, which asked the helper a second time for every refusal (`ttl=0`); `authz_refused` (`src all`) names the page without a lookup. Guard: `tests/test_squid_conf_regressions.py::test_a_refused_request_is_denied_by_a_line_that_names_the_block_page_acl`.
- **Don't add `concurrency=` to a helper line.** `squid_helper.run()` can't parse channel IDs; every answer would be wrong or `ERR`.
- **Helpers must not migrate the schema.** Squid starts helpers on demand; each running `init_db()` under `BEGIN IMMEDIATE` blocked on the write lock exactly when it had to answer. The entrypoint does it once.
- **A `common/*.py` change rebuilds this image too.** `docker compose up -d --build dashboard` after a `common/` edit can recreate `proxy` as well (it's a `depends_on` of the dashboard and its image content changed), briefly restarting Squid.
