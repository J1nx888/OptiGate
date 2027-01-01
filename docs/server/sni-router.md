# SNI router (HAProxy)

The `sni-router` service: HAProxy on port 3130 that peeks at the TLS SNI of every HTTPS connection from a bump-enabled device and sends only configured bump/splice domains (and known ECH placeholders) on to Squid, relaying everything else directly. Read it before changing `sni-router/`, the controller's domain-list sync, or anything about how HTTPS reaches Squid.

**Source:** `sni-router/Dockerfile`, `sni-router/entrypoint.sh`, `sni-router/haproxy.cfg.template`, the `sni-router` service in `docker-compose.yml`, `common/haproxy_admin_client.py`, `controller/sni_router_sync.py`, the sni-router parts of `dashboard/services/health.py`.
**Related:** [proxy.md](proxy.md), [interception.md](interception.md), [../backend/controller.md](../backend/controller.md), [host-services.md](host-services.md), [overview.md](overview.md), [../security/overview.md](../security/overview.md)

## At a glance

- Container `optigate-sni-router`: Debian bookworm's `haproxy` package (2.6; not version-pinned) on `debian:bookworm-slim`, plus `iproute2` and `nftables`. HAProxy runs as root, master-worker mode (`-W`).
- `network_mode: host`, `cap_add: NET_ADMIN` (client-IP spoofing, `nft`, `ip rule`), `depends_on: proxy`. Base service, inert until nftables redirects into it.
- Ports: `:3130` (all interfaces, the target of nftables' `bump_v4 tcp dport 443` redirect) and the optional stats page on `${HAPROXY_STATS_BIND:-127.0.0.1}:8404`. `localnet_guard` also drops LAN packets to Technitium's API port (`TECHNITIUM_API_PORT` in its environment).
- Decision: SNI matches a regex in `bump_splice_domains.lst` or `ech_placeholders.lst` → `squid_backend`; anything else → `direct_backend`. HAProxy never decrypts.
- `squid_backend` connects to the real destination with the device's IP as source; an `nft` DNAT in the container's own table turns that into a connection to Squid's `127.0.0.1:3140`. Squid recovers the destination with `SO_ORIGINAL_DST`.
- The pattern files live on the `optigate_sni_router` volume (`/config/sni_router`); `controller/sni_router_sync.py` keeps them and HAProxy's live ACLs equal to the `domains` table every 30 s through the runtime admin socket `/run/sni-router/haproxy-admin.sock` (volume `optigate_sni_router_run`).
- Host prerequisite: `net.ipv4.conf.all.route_localnet=1` (set by the host's nic-tuning service). Without it every Squid-bound connection is dropped.
- HAProxy never writes the database: its health is reported by the controller (`interception_runtime.sni_router_*`), so the Health card only shows data while the `interception` profile runs.
- The stats page has its own password, made by the entrypoint at every start.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change which domains reach Squid | `_fetch_bump_or_splice_patterns()` in `controller/sni_router_sync.py` | `tests/test_controller_sni_router_sync.py`; [../backend/controller.md](../backend/controller.md); this doc |
| Add a known ECH placeholder | `KNOWN_ECH_PLACEHOLDER_PATTERNS` in `controller/sni_router_sync.py` | the bootstrap line in `sni-router/entrypoint.sh` (optional, first-boot only) |
| Change routing rules or rule order | `frontend sni_router_in` in `sni-router/haproxy.cfg.template` | `tests/test_haproxy_conf_regressions.py` |
| Change the port 3130 | `bind :3130 transparent` | `baselineRules()` in `phase3/nftables-manager/internal/nft/knftables_adapter.go`; `setup.sh` firewall list; `tests/test_haproxy_conf_regressions.py::test_frontend_binds_port_3130_transparent`; [interception.md](interception.md) |
| Change Squid's relay target | `SQUID_INTERCEPT_ADDR` in `sni-router/entrypoint.sh` | `https_port` in `proxy/squid.conf.template`; `tests/test_haproxy_conf_regressions.py::test_relay_redirects_only_spoofed_source_https_to_squid` |
| Change relay marks or table | `RELAY_CT_MARK`, `RELAY_REPLY_MARK`, `RELAY_REPLY_TABLE` in `sni-router/entrypoint.sh` | `RELAY_REPLY_MARK`/`RELAY_REPLY_TABLE` in `controller/sni_router_sync.py` (`tests/test_haproxy_conf_regressions.py::test_relay_mark_and_table_match_the_controller_health_check`); `RULE_PRESENT` in `tests/test_sni_router_relay_prerequisites.py` |
| Change the stats page | the heredoc that appends `frontend sni_router_stats` in `sni-router/entrypoint.sh` | `SNI_ROUTER_STATS_PORT` in `dashboard/services/health.py`; `tests/test_haproxy_conf_regressions.py::test_static_template_never_configures_the_stats_page_itself` |
| A new admin-socket command | `common/haproxy_admin_client.py` (`command()` or `command_ok()`) | escape arguments with `escape_cli_arg()`; the fake socket in `tests/test_controller_sni_router_sync.py` |
| Health-card fields | `_capture_backend_stats()` / `_record_relay_problem()` in the controller; `health.py` in the dashboard | [../database/schema.md](../database/schema.md) settings keys; [../frontend/pages.md](../frontend/pages.md) |
| Upgrade or pin HAProxy | `sni-router/Dockerfile` | keep a TPROXY-enabled build (`usesrc clientip`); [deployment.md](deployment.md) |

## Why it exists

nftables can only redirect a device's whole port 443, and Squid treats every intercepted TLS connection it receives with a mandatory Host-forgery check: it re-resolves the SNI and answers 409 when the device's destination isn't in its answer. Large CDNs rotate addresses per lookup, so sending a bump device's entire HTTPS through Squid broke ordinary browsing on domains nobody wanted to bump or check. sni-router narrows Squid's input to the domains that need it:

- `mode='bump'` and `mode='splice'` domains go to Squid. Splice is included because `sni_helper.py`'s splice check is a real per-device authorization at the SNI layer (a backstop against DNS-tier bypass).
- Unconfigured and `mode='trusted'` domains go directly to the real server.
- The list is deliberately not scoped by person or device: sni-router only answers "could this connection need Squid", and the helpers still decide who may use it.

## Connection flow

```text
bump_v4 device --tcp/443--> nftables (optigate table): redirect to :3130
                                  |
            frontend sni_router_in (bind :3130 transparent)
            wait for ClientHello; set-dst/set-dst-port = original destination
                                  |
         +------------------------+--------------------------+
         | SNI matches a pattern file                        | no match, no SNI, not TLS
         v                                                   v
  backend squid_backend                              backend direct_backend
  server 0.0.0.0:0, source = device IP               server 0.0.0.0:0, source = box IP
  (usesrc clientip)                                  -> the real server
         |
  nft optigate_sni_relay / relay_nat (output hook):
  non-local source, tcp dport 443 -> dnat 127.0.0.1:3140
         |
  Squid https_port 127.0.0.1:3140 intercept ssl-bump
  (SO_ORIGINAL_DST = real server:443, %>a = device IP) -> its own connection upstream

  Return path: Squid's replies are addressed to the spoofed device IP.
  relay_mark_out / relay_mark_in: reply packets of conntrack-marked (0xc14) connections
  get meta mark 0xc15 -> ip rule "fwmark 0xc15 lookup 3140" -> "local default dev lo"
  -> delivered locally to HAProxy's spoofing socket instead of out onto the LAN.
```

QUIC never arrives here: nftables drops `udp/443` for bump devices.

## haproxy.cfg.template

### Global and defaults

| Line | Purpose |
|---|---|
| `log stdout format raw local0` | per-connection log lines go to `docker logs optigate-sni-router` |
| `stats socket /run/sni-router/haproxy-admin.sock mode 600 level admin` | runtime admin API for the controller; AF_UNIX on its own volume, root only |
| `stats timeout 30s` | admin-socket idle timeout |
| `maxconn 10000` | connections in all; a home uses tens |
| `mode tcp`, `option tcplog` | layer-4 relay |
| `timeout connect 5s`, `timeout client 30s`, `timeout server 30s` | |
| `timeout tunnel 1h` | long-lived streams (video, persistent connections) aren't cut |

### Frontend `sni_router_in`, in order

| Line | Why |
|---|---|
| `bind :3130 transparent` | `transparent` makes `dst`/`dst_port` return the pre-redirect destination; without it they return the bind address |
| `tcp-request connection reject unless { dst_port 443 }` | only what the firewall redirected here: a device connecting to port 3130 itself was relayed back to that port, over and over |
| `stick-table`, `track-sc0 src`, `reject if { sc0_conn_cur gt 1000 }` | at most 1,000 connections from one address |
| `tcp-request inspect-delay 15s` | how long a complete ClientHello (1-4 KB for a real browser) may take to arrive; below `timeout client` |
| `tcp-request content set-dst dst`, `set-dst-port dst_port` | the destination both backends connect to |
| `set-var(sess.orig_dst)`, `set-var(sess.orig_dst_port)` | kept for the end-of-session log line |
| `acl is_bump_or_splice_domain req.ssl_sni,lower -m reg -f /config/sni_router/bump_splice_domains.lst` | configured domains |
| `acl is_ech_placeholder req.ssl_sni,lower -m reg -f /config/sni_router/ech_placeholders.lst`, then `set-var(sess.ech_hit)` `yes`/`no` | ECH safety net, logged per connection |
| `tcp-request content set-var(sess.sni) req.ssl_sni,lower` | snapshot the SNI: HAProxy refuses to start if `log-format` reads `req.ssl_sni` directly |
| `log-format "sni_router sni=... backend=%b ech_safety_net=... client=%ci:%cp orig_dst=..."` | one line per connection |
| `tcp-request content accept if { req.ssl_hello_type 1 }` | after every `set-dst`/`set-var` rule: `accept` ends content evaluation, so none of them would run after it |
| `tcp-request content reject if { req.len 0 } or { req.payload(0,1) -m bin 16 }` | reached only without a complete ClientHello: the site is unknown, so the connection is closed instead of relayed past every rule |
| `use_backend squid_backend if is_bump_or_splice_domain or is_ech_placeholder` | |
| `default_backend direct_backend` | |

Without a site name to match:

| The device sends | Result |
|---|---|
| a ClientHello without SNI, or one split over two TLS records | `direct_backend`, at once |
| a ClientHello that isn't complete within the 15 s inspect delay, or nothing | closed; a browser tries again |
| bytes that aren't TLS | `direct_backend`, at once |

### Backends

| Backend | Server line | Behavior |
|---|---|---|
| `squid_backend` | `server squid 0.0.0.0:0 source 0.0.0.0 usesrc clientip` | connects to the per-connection destination from the device's own IP; the relay `nft` rules hand it to Squid. The spoofed source keeps `%>a` identity working and is exactly what the DNAT rule matches. |
| `direct_backend` | `server passthrough 0.0.0.0:0` | connects to the per-connection destination from the box's own address; still end-to-end encrypted |

`0.0.0.0:0` is not a placeholder to fill in: it tells HAProxy to use the destination set by `set-dst`/`set-dst-port`. No server has health checks; if Squid is down, `squid_backend` connections simply fail.

## Pattern files and their sync

### Files on the `optigate_sni_router` volume

The volume is mounted at `/config/sni_router` in `sni-router` and `controller`. It is separate from `optigate_config` because HAProxy parses untrusted ClientHellos as root and must not reach the CA key or the database.

| File | Written by | Read by | Content |
|---|---|---|---|
| `bump_splice_domains.lst` | entrypoint (empty, first boot); `controller/sni_router_sync.py` | HAProxy at start (`-f`) | one PCRE per line, `(?i)` + `matching.domain_suffix_regex_body(domains.pattern)`, allowing for dots after the name, for every `mode IN ('bump','splice')` row, ordered by `id` |
| `ech_placeholders.lst` | entrypoint (`^cloudflare-ech\.com$`, first boot); controller | HAProxy at start | `KNOWN_ECH_PLACEHOLDER_PATTERNS` (`^cloudflare\-ech\.com$`) |

The folder is root's alone: HAProxy runs as root with `NET_ADMIN` on the host network, so it loads nothing a less trusted container can write. The files on disk only matter when HAProxy starts: at runtime the controller changes HAProxy's in-memory ACLs directly and rewrites the files so a restart begins from the current list instead of failing open.

### Controller sync cycle

`controller/sni_router_sync.py` `run_loop()` runs `sync_once()` every `--sni-router-interval` seconds (default 30) on its own thread and DB connection; `--no-sni-router-sync` turns it off. It runs only in the `controller` container, so only under the `interception` profile. One cycle:

1. Read `SELECT pattern FROM domains WHERE mode IN ('bump','splice') ORDER BY id`, leave out what `portable_regex.PortableRegex` doesn't accept (`_record_left_out()` names those on Health and in Events) and wrap each as `(?i)(?:^|\.)(?:PATTERN)\.*$`: the same anchoring Squid and the DNS policy use, plus the dots a device may put after a name (`youtube.com.`), which the others drop before comparing.
2. `_reconcile_acl_file()` for each file: write it atomically (`<file>.tmp` then `os.replace`), compare `show acl <file>` with the desired list, and only when they differ swap the whole list in one versioned transaction: `prepare acl <file>` (reply `New version created: N`), `add acl @N <file> <pattern>` per pattern, `commit acl @N <file>`.
3. When a list gains a pattern, `_cut_passthrough_connections()` then sends `shutdown sessions server direct_backend/passthrough`: connections opened before the pattern was listed were relayed straight out and HAProxy never looks at them again, so they are closed and each device reconnects through the new list (a tablet kept watching for four minutes after Crunchyroll was switched back on). The cut stays owed across cycles until HAProxy accepts it. Removing a pattern closes nothing.
3. `_capture_backend_stats()`: `show stat`, then the `BACKEND` rows' cumulative session totals (`stot`) are stored in the settings `sni_router_stat_squid_backend` and `sni_router_stat_direct_backend`. Best effort.
3. `_check_relay_prerequisites()`: `route_localnet` must be 1 and `ip rule show` must contain `fwmark 0xc15 lookup 3140`. A problem is stored in the setting `sni_router_relay_problem` (deleted when it clears) with an `sni_router_relay` event only when it appears, changes or clears.
4. Success calls `health.report_sni_router_healthy()`; any exception calls `report_sni_router_fail_open()` with the message and is re-raised so the `sni_router_sync` event source records it too.

Internals of the controller side: [../backend/controller.md](../backend/controller.md).

### Admin socket client

`common/haproxy_admin_client.py` `HAProxyAdminClient(socket_path, timeout=5.0)` opens one connection per command (the documented `echo "<cmd>" | socat` form) and reads until HAProxy closes it.

| Method / helper | Behavior |
|---|---|
| `command(line)` | returns HAProxy's reply text; a rejected command is reply text, not an exception |
| `command_ok(line)` | for commands whose success reply is empty (`add acl`, `commit acl`); a non-blank reply raises `HAProxyAdminError` |
| `escape_cli_arg(value)` | doubles backslashes and escapes `;` and spaces; HAProxy's CLI otherwise unescapes `x\.com` to `x.com`, turning every escaped dot into a wildcard |
| `HAProxyAdminConnectionError` | connect/send/recv failure, as opposed to a rejected command |
| `DEFAULT_ADMIN_SOCKET_PATH` | `/run/sni-router/haproxy-admin.sock` |

Commands in use: `show acl`, `prepare acl`, `add acl @<ver>`, `commit acl @<ver>`, `show stat`, `shutdown sessions server direct_backend/passthrough`. Besides sni-router itself, only the controller mounts the socket's volume (`optigate_sni_router_run`); the dashboard reads the stored `show stat` snapshot from settings instead of holding admin-level access.

## The Squid relay (nft and policy routing)

`apply_relay_nft()` loads table `ip optigate_sni_relay` in one `nft -f` transaction (`table` + `delete table` + full definition, so it's an atomic replace that also works on first boot). It lives in the host's network namespace.

| Chain | Hook, priority | Rule | Purpose |
|---|---|---|---|
| `relay_mark_out` | `type route hook output`, `mangle + 10` | `ct direction original fib saddr type != local tcp dport 443 ct mark set 0xc14` | tag the conntrack entry of every relay connection (HAProxy's spoofed-source socket is the only local sender with a non-local source) |
| | | `ct direction reply ct mark 0xc14 meta mark set 0xc15` | Squid's locally generated replies to the spoofed device get the routing mark |
| `relay_mark_in` | `type filter hook prerouting`, `mangle + 10` | `iif "lo" ct direction reply ct mark 0xc14 meta mark set 0xc15` | the same mark when those replies come back in on `lo` |
| `relay_nat` | `type nat hook output`, `-100` | `fib saddr type != local tcp dport 443 dnat to 127.0.0.1:3140` | hand the relay connection to Squid |
| `localnet_guard` | `type filter hook prerouting`, `-300` | `iif != "lo" ip daddr 127.0.0.0/8 counter drop` | restore the drop of LAN packets to 127.0.0.0/8 that `route_localnet=1` disables, so 127.0.0.1-only services (Squid 3128/3140, Technitium's API, the dashboard app, the stats page) stay off the LAN |
| | | `iif != "lo" fib daddr type local tcp dport ${TECHNITIUM_API_PORT} counter drop` | keep Technitium's API (`TECHNITIUM_API_PORT`, default 5380) OptiGate-only even if it ever listens beyond 127.0.0.1; forwarded traffic to that port on other hosts isn't matched ([technitium.md](technitium.md)) |

The mark chains run at `mangle + 10` so they act after any other connmark-restore rule on the host. The nat priority is numeric because bookworm's `nft` 1.0.6 rejects `dstnat` on an output hook.

Policy routing in the host's tables:

```bash
ip rule add fwmark 0xc15 lookup 3140                 # added only if missing
ip route replace local 0.0.0.0/0 dev lo table 3140   # "everything is local", for marked replies only
```

Constants: `RELAY_CT_MARK=0xc14`, `RELAY_REPLY_MARK=0xc15`, `RELAY_REPLY_TABLE=3140` (distinctive values; nftables-manager's DOCKER-USER rule already uses `ct mark 0x1`).

`net.ipv4.conf.all.route_localnet=1` is required: the DNAT'd packet (spoofed LAN source, destination 127.0.0.1) is otherwise dropped as martian. The container can't set it (`/proc/sys` is read-only there); `nic-tuning/optigate-nic-tuning.sh` sets it at boot ([host-services.md](host-services.md)). It must be the `all` scope; `lo` alone doesn't work.

## Entrypoint sequence

`sni-router/entrypoint.sh` runs as root under `set -eu`:

1. `mkdir -p /config/sni_router`, make it root's, and delete the `stats-auth.*` files an earlier version left there: they held a hash of the admin password.
2. Bootstrap missing pattern files: `bump_splice_domains.lst` empty (the safe default: no match means direct), `ech_placeholders.lst` with `^cloudflare-ech\.com$` so the safety net works before the first controller sync.
3. Remove the policy rule `fwmark 0x2 lookup 100` and the route `local 0.0.0.0/0 dev lo table 100` if present: leftovers of an earlier relay design on a host that hasn't rebooted. Only those exact entries are removed, never a flush of table 100.
4. Check `TECHNITIUM_API_PORT` (a number, default 5380; exit 1 otherwise).
5. `apply_relay_nft`, add the `fwmark 0xc15` rule if missing, `ip route replace` the table-3140 route.
6. Warn on stderr if `/proc/sys/net/ipv4/conf/all/route_localnet` isn't `1`.
7. Background loop (`set +e`): every 30 s `ensure_relay_routing()` re-applies the nft table if it's gone and re-adds the rule or route if missing, logging each repair. A `systemd-networkd` restart wipes policy rules and routes mid-uptime.
8. Make the stats page's password (32 random letters and digits) in `/etc/haproxy/stats-password`, mode 0600.
9. Render `/etc/haproxy/haproxy.cfg`, mode 0600: the template, `userlist sni_router_stats_users` with that password, and `frontend sni_router_stats` with `bind ${HAPROXY_STATS_BIND:-127.0.0.1}:8404`.
10. `exec haproxy -W -f /etc/haproxy/haproxy.cfg`.

## Stats page

| Item | Value |
|---|---|
| Frontend | `sni_router_stats`, `mode http`, appended at start (never in the template) |
| Address | `${HAPROXY_STATS_BIND:-127.0.0.1}:8404`; `0.0.0.0` exposes it to the LAN |
| URI | `/haproxy-stats`, `stats refresh 30s` |
| Auth | `acl sni_router_stats_authenticated http_auth(sni_router_stats_users)`, `http-request auth realm sni_router_stats unless sni_router_stats_authenticated` |
| Login | user `optigate`; `docker compose exec sni-router cat /etc/haproxy/stats-password` shows the password, new at every start |
| Dashboard link | `sni_router_stats_url()`: the host the browser used plus port 8404; works only when the page is bound to the LAN |

It's a deep-debugging escape hatch: the Health page already shows the routine numbers.

## Health reporting

| Signal | Written by | Shown as |
|---|---|---|
| `interception_runtime.sni_router_mode` (`stopped`/`running`/`fail_open`), `sni_router_last_healthy_at`, `sni_router_fail_reason`, `sni_router_last_reported_at` | `controller/health.py` `report_sni_router_healthy()`/`report_sni_router_fail_open()` from the sync loop | Health page "SNI routing (sni-router)" card; stale after `SNI_ROUTER_STALE_AFTER_SECONDS` (90) |
| setting `sni_router_left_out_rules` | `_record_left_out()` | "Some site rules aren't in use" line |
| setting `sni_router_relay_problem` | `_record_relay_problem()` | "Relay broken" line, only while the card is `running` and fresh |
| settings `sni_router_stat_squid_backend`, `sni_router_stat_direct_backend` | `_capture_backend_stats()` | connections per backend since HAProxy last started (`sni_router_live_stats()`) |
| events `sni_router_sync`, `sni_router_relay` | controller | Events page |
| per-connection log lines | HAProxy | `docker logs optigate-sni-router`; the last 100 MB are kept, as for `dashboard-tls` and `kids-tls` (`x-connection-log` in `docker-compose.yml`) |

The card's columns and the rest of the Health page: [../frontend/pages.md](../frontend/pages.md), [../dashboard/api.md](../dashboard/api.md).

## Failure behavior

| Situation | Effect | Visible in |
|---|---|---|
| HAProxy not running (container stopped, config won't parse) | every HTTPS connection from a bump device is refused: nftables still redirects to `:3130` | container logs; Health card goes stale |
| Controller not running | lists stay as last written (persisted on the volume, reloaded at HAProxy start) | Health card "never reported" or stale |
| A sync cycle fails (socket unreachable, pattern rejected) | HAProxy keeps its last live list: a newly added bump/splice domain is relayed directly (DNS-tier rules still apply), a removed one still goes to Squid | Health card `fail_open` with the reason; `sni_router_sync` events |
| `route_localnet` is 0, or the 0xc15 rule or table-3140 route is missing | Squid-bound connections (bump/splice domains, ECH placeholders) fail; everything else works. sni-router re-adds the rule and route within 30 s; `route_localnet` needs the host | "Relay broken" line; `sni_router_relay` events; entrypoint warning |
| Squid down | bump/splice domains fail for bump devices; other HTTPS is unaffected | [proxy.md](proxy.md) |
| An ECH connection (outer SNI `cloudflare-ech.com`) | sent to Squid, which can't see the real name. To `sni_helper.py` the placeholder is an unconfigured domain (its splice rule would let it through); Squid's own forgery check kills the connection before any helper runs, so a regression of the DNS-side ECH strip shows up as blocked connections rather than a silent bypass | log line `ech_safety_net=yes` |

## Operations

```bash
docker logs -f optigate-sni-router          # one line per connection, plus relay repairs
docker compose up -d sni-router              # re-render after changing HAPROXY_STATS_BIND
docker compose exec sni-router cat /etc/haproxy/stats-password   # the stats page's password, user optigate
sudo nft list table ip optigate_sni_relay    # the relay rules (host network namespace)
ip rule show | grep 0xc15
ip route show table 3140
sysctl net.ipv4.conf.all.route_localnet
```

The live ACL can only be read through the controller, the one container that mounts the admin socket (the sni-router image has no `socat`):

```bash
docker exec optigate-controller python3 -c "import haproxy_admin_client as h; print(h.HAProxyAdminClient(h.DEFAULT_ADMIN_SOCKET_PATH).command('show acl /config/sni_router/bump_splice_domains.lst'))"
```

A log line looks like:

```text
sni_router sni=www.example.com backend=direct_backend ech_safety_net=no client=192.0.2.23:51514 orig_dst=203.0.113.80:443
```

## Gotchas

- **`tcp-request content accept` must stay the last content rule.** `accept` ends content evaluation, so a `set-dst` or `set-var` placed after it silently never runs; the ACL-based backend choice still works, which hides the breakage. The tests check the line exists, not its position.
- **`squid_backend` keeps `0.0.0.0:0` with `usesrc clientip`: no fixed Squid address, no PROXY protocol.** A fixed `127.0.0.1:3140` made Squid CONNECT to its own listener. Guard: `tests/test_haproxy_conf_regressions.py::test_squid_backend_uses_dynamic_destination_not_a_fixed_address`, `tests/test_haproxy_conf_regressions.py::test_squid_backend_spoofs_the_client_ip`.
- **`direct_backend` must never spoof.** The relay DNATs every locally generated tcp/443 packet with a non-local source into Squid, which would recreate the forgery-check failures this service exists to avoid. Guard: `tests/test_haproxy_conf_regressions.py::test_direct_backend_does_not_spoof`.
- **The relay matches `fib saddr type != local`, never a mark or a source-port range.** A mark isn't visible to a nat-hook chain for locally generated traffic, and HAProxy 2.6 ignores a port range with `usesrc clientip`. Guard: `tests/test_haproxy_conf_regressions.py::test_relay_redirects_only_spoofed_source_https_to_squid`.
- **The reply mark is set only on reply packets of marked relay connections.** Marking forward packets made the real internet destination route as local (`Network unreachable`). Guard: `tests/test_haproxy_conf_regressions.py::test_reply_mark_is_only_set_on_reply_packets_of_relay_connections`.
- **The only `local` route lives in table 3140.** A local route for the LAN range makes every LAN address look like the box and breaks its traffic to the router. Guard: `tests/test_haproxy_conf_regressions.py::test_no_local_route_outside_the_relay_policy_table`.
- **The relay routing must be re-asserted for the container's lifetime.** A networkd restart wipes the rule and route. Guard: `tests/test_haproxy_conf_regressions.py::test_relay_routing_is_reasserted_for_the_containers_lifetime`.
- **The nft heredoc is unquoted.** A backtick or `$(` inside it runs as a shell command, and `priority dstnat` on an output hook is fatal under `set -eu`. Guard: `tests/test_haproxy_conf_regressions.py::test_nft_heredoc_has_no_shell_substitutions_besides_variables`, `tests/test_haproxy_conf_regressions.py::test_relay_redirects_only_spoofed_source_https_to_squid`.
- **Mark and table numbers exist twice.** The controller's prerequisite check has its own copies. Guard: `tests/test_haproxy_conf_regressions.py::test_relay_mark_and_table_match_the_controller_health_check`, plus `tests/test_sni_router_relay_prerequisites.py`.
- **`localnet_guard` is what keeps 127.0.0.1-only services off the LAN once `route_localnet=1`.** If the table vanishes, those services are LAN-reachable until the 30 s re-assert. Guard: `tests/test_haproxy_conf_regressions.py::test_entrypoint_drops_lan_packets_addressed_to_loopback`.
- **Every ACL pattern is escaped for HAProxy's CLI.** Unescaped, `\.` arrives as `.`, a wildcard. Guard: `tests/test_controller_sni_router_sync.py::test_sync_once_wraps_patterns_in_suffix_anchor_and_case_insensitive_flag`.
- **Never `clear acl` and re-add.** That leaves a window where bump/splice domains match nothing and bypass Squid; use `prepare`/`add @ver`/`commit`. Guard: `tests/test_controller_sni_router_sync.py::test_sync_once_replaces_the_live_acl_in_one_versioned_commit_never_a_clear`; a rejected pattern must fail the cycle: `tests/test_controller_sni_router_sync.py::test_sync_once_raises_when_haproxy_rejects_a_pattern`.
- **The list covers bump and splice, not only bump.** `sni_helper.py`'s splice check must keep seeing splice domains. Guard: `tests/test_controller_sni_router_sync.py::test_sync_once_pushes_bump_and_splice_domains_not_trusted`.
- **The admin socket stays AF_UNIX, mode 600, on its own volume.** Its `level admin` commands must not be reachable by other host-networked containers or by root HAProxy's neighbours on `optigate_run`. Guard: `tests/test_haproxy_conf_regressions.py::test_admin_socket_is_unix_not_tcp_and_restricted_to_root`.
- **Every ECH connection from a bump device goes to Squid, not only those for bump domains.** The placeholder SNI says nothing about the real site, so an ECH connection to any site is sent to Squid and killed by its forgery check (Squid logs `NONE_NONE/409 CONNECT cloudflare-ech.com:443` and a "Host header forgery detected" alert). The DNS App withholds every name's HTTPS record from bump devices (`EchStripRules`), so this only shows when a device keeps an HTTPS record it fetched earlier or resolves outside the box's DNS. No test of the connection itself.
- **The bootstrap ECH pattern differs textually from the controller's (`-` vs `\-`).** Harmless: the controller's first sync replaces it.
- **HAProxy isn't pinned.** It floats with bookworm's package; `usesrc clientip` needs a build with Linux TPROXY support (`haproxy -vv` shows `+LINUX_TPROXY`), which the Debian package has.
