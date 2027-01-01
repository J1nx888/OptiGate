# Dashboard TLS front

The `dashboard-tls` service: HAProxy on port 8787 that serves the dashboard over HTTPS, redirects plain HTTP, and forwards to the Flask app on 127.0.0.1:8788. Also covers the certificate the dashboard issues for it (`dashboard/dashboard_tls.py`) and the `DASHBOARD_BIND` setting; read it before changing how the dashboard is reached.

**Source:** `dashboard-tls/Dockerfile`, `dashboard-tls/entrypoint.sh`, `dashboard-tls/haproxy.cfg`, `dashboard/dashboard_tls.py`, `_waitress_options()` and `main()` in `dashboard/dashboard.py`, the `dashboard-tls` service and the dashboard's `DASHBOARD_HOST`/`DASHBOARD_PORT` in `docker-compose.yml`.
**Related:** [../dashboard/overview.md](../dashboard/overview.md), [../dashboard/side-services.md](../dashboard/side-services.md), [proxy.md](proxy.md), [../security/overview.md](../security/overview.md), [deployment.md](deployment.md), [overview.md](overview.md)

## At a glance

- Container `optigate-dashboard-tls`: Debian bookworm's `haproxy` (2.6) on `debian:bookworm-slim`, the same base and package as sni-router.
- Runs as `proxy` (uid 13) with `cap_drop: ALL`, `no-new-privileges`, a read-only root filesystem and a tmpfs `/tmp`. `network_mode: host`, `depends_on: dashboard`.
- Owns the dashboard's only public port: `${DASHBOARD_BIND:-127.0.0.1}:8787`. TLS and plain HTTP arrive on the same port; the first bytes of a connection decide which path it takes.
- TLS is terminated here with `/tls/dashboard.pem`. Plain HTTP gets a 302 to `https://` on the same host and port, except `/ca-cert`.
- Requests go to waitress on `127.0.0.1:8788` with `X-Forwarded-For` (the real client) and `X-Forwarded-Proto`. The app trusts exactly those two headers, for one hop from 127.0.0.1.
- The certificate is issued and renewed by the dashboard process, signed by the OptiGate CA: ECDSA P-256, 397 days, names = `DASHBOARD_URL`'s host, `<prefix>.home`, `localhost`, `127.0.0.1`.
- Its only volume is `optigate_dashboard_tls`, read-only at `/tls`. It never sees the CA key or the database.
- HAProxy reloads gracefully within 60 s of the certificate file changing.
- `DASHBOARD_BIND`: `127.0.0.1` (default; reach it with an SSH port-forward) or `0.0.0.0` (LAN). Devices need LAN access for the block page, the Watch page and the CA download.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Names the certificate covers | `desired_names()` in `dashboard/dashboard_tls.py` | `tests/test_dashboard_tls.py` |
| Key type, lifetime, renewal window, check interval | `issue()`, `VALIDITY_DAYS`, `RENEW_BEFORE_DAYS`, `DEFAULT_INTERVAL_SECONDS` | `ssl-default-bind-ciphers` in `dashboard-tls/haproxy.cfg` must still fit the key type; `tests/test_dashboard_tls.py` |
| TLS versions or ciphers | `global` section of `dashboard-tls/haproxy.cfg` | `tests/test_dashboard_tls_front.py::test_tls_is_at_least_1_2` |
| Paths that stay on plain HTTP | `http-request redirect ... unless { path /ca-cert }` in `frontend dashboard_http` | `tests/test_dashboard_tls_front.py::test_plain_http_is_redirected_to_https_except_the_ca_download` |
| Headers passed to the app | `frontend dashboard_https` and `frontend dashboard_http` | `_waitress_options()` in `dashboard/dashboard.py`; `tests/test_dashboard_tls_front.py::test_https_frontend_sets_forwarded_headers_from_the_real_connection`, `tests/test_dashboard_tls_front.py::test_dashboard_trusts_forwarded_headers_only_from_the_local_front` |
| Request body limits | `txn.body_cap` lines in `frontend dashboard_https`; the flat caps in `frontend dashboard_http` and `kids.cfg` | the matching constants (`dashboard.py` `ADMIN_MAX_BODY_BYTES`, `KidsFront.MAX_BODY_BYTES`, `RESTORE_REQUEST_MAX_BYTES`, `UPLOAD_LIMIT_BYTES`); `tests/test_request_body_limits.py` |
| The app's internal port | `DASHBOARD_PORT=8788` in the `dashboard` service | `server app 127.0.0.1:8788` in `haproxy.cfg`; `tests/test_dashboard_tls_front.py::test_both_frontends_reach_the_dashboard_on_its_internal_port`, `tests/test_dashboard_tls_front.py::test_compose_keeps_the_ca_key_out_of_dashboard_tls` |
| The public port 8787 | `bind "${DASHBOARD_BIND}:8787"` | `setup.sh` (block-page URL, firewall list, final check); `.env.example`; `tests/test_dashboard_tls_front.py::test_one_public_port_routes_tls_and_plain_http_by_their_first_bytes`; [deployment.md](deployment.md) |
| Certificate path or reload trigger | `dashboard-tls/entrypoint.sh` | `DEFAULT_TLS_PATH` (`OG_DASHBOARD_TLS_PATH`) in `dashboard/dashboard_tls.py`; `tests/test_dashboard_tls_front.py::test_entrypoint_waits_for_the_certificate_and_reloads_on_change` |
| Volumes, user or privileges | `dashboard-tls` service in `docker-compose.yml`, `dashboard-tls/Dockerfile` | `tests/test_dashboard_tls_front.py::test_compose_keeps_the_ca_key_out_of_dashboard_tls`; [../security/overview.md](../security/overview.md) |

## Request path

```text
browser --> ${DASHBOARD_BIND}:8787   frontend dashboard_in (mode tcp, inspect up to 5 s)
                 |                                         |
       TLS ClientHello                          plain HTTP request line
                 v                                         v
       backend to_https                          backend to_http
       unix /tmp/dashboard-https.sock            unix /tmp/dashboard-http.sock
       send-proxy-v2 (client address)            send-proxy-v2 (client address)
                 v                                         v
       frontend dashboard_https (mode http)      frontend dashboard_http (mode http)
       TLS with /tls/dashboard.pem, ALPN h1.1    302 -> https://<same host:port><path>
       XFF = client, Proto = https               unless the path is /ca-cert
                 |                               XFF = client, Proto = http
                 +---------------> backend dashboard <----------+
                           127.0.0.1:8788 (waitress + Flask)
```

The two internal hops are Unix sockets in the container's private `/tmp`, carrying the client's real address in a PROXY v2 header. They are not abstract (`abns@`) sockets: with `network_mode: host`, abstract sockets are shared by every process on the box, any of which could then forge a client address.

## haproxy.cfg

### Global and defaults

| Line | Meaning |
|---|---|
| `log stdout format raw local0` | logs go to `docker compose logs dashboard-tls` |
| `ssl-default-bind-options ssl-min-ver TLSv1.2 no-tls-tickets` | TLS 1.2 minimum, no session tickets |
| `ssl-default-bind-ciphers ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305` | TLS 1.2 suites, ECDSA only (the key is ECDSA P-256); TLS 1.3 suites are HAProxy's defaults |
| `timeout connect 5s`, `timeout client 60s`, `timeout server 300s`, `timeout http-request 15s` | `http-request` bounds how long a client may take to send its headers |

### Sections

| Section | Contents |
|---|---|
| `frontend dashboard_in` | `mode tcp`, `option tcplog`, `bind "${DASHBOARD_BIND}:8787"`, `tcp-request inspect-delay 5s`, `tcp-request content accept if { req.ssl_hello_type 1 }`, `tcp-request content accept if HTTP` (plain HTTP is accepted as soon as its request line is visible, so it never waits out the delay), `use_backend to_https if { req.ssl_hello_type 1 }`, `default_backend to_http` |
| `backend to_https` | `server https /tmp/dashboard-https.sock send-proxy-v2` |
| `backend to_http` | `server http /tmp/dashboard-http.sock send-proxy-v2` |
| `frontend dashboard_https` | `mode http`, `option httplog`, `bind /tmp/dashboard-https.sock accept-proxy ssl crt /tls/dashboard.pem alpn http/1.1`, `http-request del-header X-Forwarded-For`, `http-request set-header X-Forwarded-For %[src]`, `http-request set-header X-Forwarded-Proto https`, then the body limits (below) |
| `frontend dashboard_http` | `mode http`, `option httplog`, `bind /tmp/dashboard-http.sock accept-proxy`, `http-request redirect scheme https code 302 unless { path /ca-cert }`, no chunked body and none over 1 MiB, the same two X-Forwarded-For lines, `X-Forwarded-Proto http` |
| `backend dashboard` | `mode http`, `compression algo gzip`, `compression type text/javascript application/javascript text/css`, `server app 127.0.0.1:8788` |
| `backend dashboard_uploads` | bodies over 8 MiB: `timeout queue 15s`, a JSON 503 (`request.upload_busy`), `server app 127.0.0.1:8788 maxconn 1` |

**Compression:** both fronts gzip the SPA's JS and CSS (about a quarter of their size), and nothing else. A compressed answer that mixes a secret (a session, a CSRF token) with text a client can steer leaks the secret through its length (BREACH), so pages and API answers go out as they are. HAProxy also leaves an HTTP/1.0 answer alone; waitress answers HTTP/1.1. Guard: `tests/test_dashboard_tls_front.py::test_only_javascript_and_css_are_compressed`.

**Body limits:** waitress stores a whole request body before Flask sees it, so the front refuses an oversized one first. A chunked body is refused (400): no client of the box sends one, and its size isn't known up front. Otherwise `txn.body_cap` is the largest body the path takes, and a larger `Content-Length` gets 413:

| Paths | Cap | Matches |
|---|---|---|
| everything else | 8 MiB | `dashboard.py` `ADMIN_MAX_BODY_BYTES` |
| the kids' paths (`acl kid_path`, the same list as `kids.cfg`) | 1 MiB | `KidsFront.MAX_BODY_BYTES` |
| `/api/v1/settings/backup/restore` and `.../restore/preview`, with an `og_session` cookie | 50 MB + 1 MiB | `services/settings_backup.RESTORE_REQUEST_MAX_BYTES` |
| `/api/v1/away-from-home/app`, with an `og_session` cookie | 201 MiB | `services/managed_app.UPLOAD_LIMIT_BYTES` |

The cookie is only checked for being there, so it can be made up, and the dashboard can check the session only once the body is stored. A body over 8 MiB, which only the two uploads may send, therefore goes through `backend dashboard_uploads`, one at a time: the next waits unread for 15 s, then gets 503 `request.upload_busy`. A device that holds that one place keeps a parent's own large upload waiting, but nothing else. Guard: `tests/test_request_body_limits.py`.

`%[src]` in the inner frontends is the address from the PROXY header, the real client. The redirect keeps the request's Host header and path, so `http://192.0.2.10:8787/blocked` becomes `https://192.0.2.10:8787/blocked`. It's a 302, not a 301, so browsers don't cache it forever. There's no HSTS header.

Why both protocols on one port: some phone browsers upgrade every typed address to `https://`, and a plain-HTTP-only listener left them waiting until they gave up (`ERR_TIMED_OUT`), while bookmarks and the setup instructions use plain HTTP. Redirecting the plain side also keeps the admin password off the network in clear text.

## The kids' front (kids-tls)

A second service, `kids-tls`, runs the same image with `dashboard-tls/kids.cfg` (design in the internal design notes). It owns port 443 for `https://optigate.home`, the kids' origin: the landing page, the Watch page and (when built) the Kids Dashboard. It is a service of its own so that a problem on port 443 never takes the admin port down.

| Piece | Detail |
|---|---|
| Bind | `0.0.0.0:443 ssl crt /tls/dashboard.pem strict-sni`: a handshake for any name the certificate does not carry, or with no name, is refused before a certificate is shown. Every DNS-blocked domain resolves to this box, so this is what keeps a blocked HTTPS site a plain connection failure |
| Refused paths | any path containing `..`, `//` or `%` gets 400 before the list is read (`path_beg` compares the path as sent) |
| Refused bodies | a chunked body (400) and any `Content-Length` over 1 MiB (413), the dashboard's own `KidsFront.MAX_BODY_BYTES`. The OptiGate app's largest request is a 256 KB part of a photo or video |
| Passed to the app (`127.0.0.1:8788`) | `/kids`, `/watch`, `/kids/manifest.webmanifest`, `/kids/push-worker.js`, `/blocked`, `/blocked/request-approval`, `/ca-cert`, and the prefixes `/kids/api/v1/`, `/watch/api/v1/`, `/watch/yt/`, `/app/assets/`, `/static/icons/`, `/managed/api/v1/`; each marked `X-OptiGate-Front: kids` |
| Compression | JS and CSS only, as on the admin port ([above](#sections)) |
| Everything else | the landing page server on `127.0.0.1:8789` (`block_page_server.start_behind_front()`) |
| Headers | a client's `X-Forwarded-For` and `X-OptiGate-Front` are replaced, as on the admin port (which sets `X-OptiGate-Front: admin`) |
| Second check | `dashboard/kids_front.py` `KidsFront.guard()`: the app answers 404 to any request marked `kids` outside the same list, so an admin route stays unreachable even if `kids.cfg` is edited badly |
| Privileges | `cap_drop: ALL` + `cap_add: NET_BIND_SERVICE`, no `no-new-privileges`: binding 443 as `proxy` needs the file capability on `/usr/local/sbin/haproxy-lowport`, a copy of the binary that only this service runs (`HAPROXY_BIN`, `HAPROXY_CFG`) |

The list exists three times on purpose, in `kids.cfg`, in `haproxy.cfg`'s body limits and in `KidsFront`; `tests/test_kids_front.py::test_the_fronts_path_list_is_the_dashboards_own` and `tests/test_request_body_limits.py::test_the_admin_ports_path_lists_are_the_dashboards_own` keep them equal. To add a kids' path, change all three.

The box's own address is not served on 443: browsers send no name for an address, and `strict-sni` refuses it.

## Image and container

| Item | Value |
|---|---|
| Base | `debian:bookworm-slim`, apt sources switched to HTTPS after copying the CA bundle from `python:3.12-slim` (bookworm-slim ships none) |
| Package | `haproxy` |
| Files | `/etc/haproxy/haproxy.cfg` (static, no template), `/entrypoint.sh`, `/tls` (pre-created, owned by `proxy`) |
| User | `USER proxy` (uid 13, the dashboard's uid, so it can read the mode-0600 certificate); 8787 isn't a privileged port |
| Compose | `read_only: true`, `tmpfs: /tmp`, `cap_drop: ALL`, `security_opt: no-new-privileges:true`, `depends_on: dashboard`, `restart: unless-stopped` |
| Volume | `optigate_dashboard_tls:/tls:ro`; the dashboard mounts the same volume read-write at `/tls` |
| Environment | `DASHBOARD_BIND=${DASHBOARD_BIND:-127.0.0.1}` |

## Entrypoint

`dashboard-tls/entrypoint.sh` (`set -eu`):

1. `CERT=/tls/dashboard.pem`; `export DASHBOARD_BIND="${DASHBOARD_BIND:-127.0.0.1}"` for the `bind` line (HAProxy expands environment variables inside double quotes).
2. Wait, checking every 2 s, until the certificate exists and is non-empty, logging "waiting for the dashboard to issue /tls/dashboard.pem" every 30 s. On a fresh install this container can start before the dashboard has issued it.
3. Background watcher (`set +e`): every 60 s compare `cksum` of the certificate; when it changes, log "certificate changed -- reloading" and send `SIGUSR2` to `$$`, the shell's PID, which the `exec` below hands to the HAProxy master. In master-worker mode that's a graceful reload: a new worker loads the new certificate, the old one finishes its connections.
4. `exec haproxy -W -db -f /etc/haproxy/haproxy.cfg` (master-worker, foreground).

## Certificate issuance and renewal

`dashboard/dashboard_tls.py` runs inside the dashboard because that process already holds the CA key (it can replace the CA from Settings); the TLS front only ever gets this one leaf certificate and its key.

- `dashboard.main()` calls `dashboard_tls.start(CA_CERT_PATH, CA_KEY_PATH)`. The paths come from `OG_CA_CERT_PATH` (compose: `/config/ssl_cert/ca_cert.pem`) and `OG_CA_KEY_PATH` (default: `ca_key.pem` next to it), the CA the proxy container creates ([proxy.md](proxy.md)).
- `start()` runs `ensure()` immediately and then every 300 s (`DEFAULT_INTERVAL_SECONDS`) on the daemon thread `dashboard-tls-cert`, with its own DB connection, reading `DASHBOARD_URL` from the environment each cycle.
- A cycle that fails is logged and retried; the existing certificate keeps being served. A missing CA raises `DashboardTlsError` ("the OptiGate CA isn't there yet").

Names (`desired_names(dashboard_url, hostname)`):

| Source | Goes into |
|---|---|
| always | DNS `localhost`, IP `127.0.0.1` (SSH port-forwarded access) |
| `db.optigate_hostname(conn)`: `<optigate_hostname_prefix>.home`, default `optigate.home` | DNS name, lower-cased |
| the host in `DASHBOARD_URL` | IP when it parses as an address, otherwise a lower-cased DNS name |

Example: `DASHBOARD_URL=http://192.0.2.10:8787` with the default prefix gives `DNS:localhost, DNS:optigate.home, IP:127.0.0.1, IP:192.0.2.10`.

`reissue_reason()` checks, in order, and the first hit triggers `issue()`:

| Reason (logged) | Test |
|---|---|
| `no certificate yet` | file missing or empty |
| `not issued by the current CA` | `openssl verify -CAfile <ca_cert> <pem>` fails (an admin replaced the CA, or the file is garbage) |
| `expires within 30 days` | `openssl x509 -checkend` for `RENEW_BEFORE_DAYS` (30) |
| `the names it covers changed` | the SAN list differs from `desired_names()` (a new `DASHBOARD_URL` host or hostname prefix) |

What `issue()` writes:

| Property | Value |
|---|---|
| Key | new ECDSA P-256 (`prime256v1`) key on every issue |
| Subject | `CN=` the first DNS name that isn't `localhost` (the `.home` name or the URL's host), else `OptiGate dashboard` |
| Issuer | the OptiGate CA; random 128-bit serial; SHA-256 |
| Validity | 397 days (`VALIDITY_DAYS`), under the 398-day maximum Apple and Chrome accept |
| Extensions | `basicConstraints=critical,CA:FALSE`, `keyUsage=critical,digitalSignature`, `extendedKeyUsage=serverAuth`, `subjectAltName`, `subjectKeyIdentifier=hash`, `authorityKeyIdentifier=keyid,issuer` |
| File | `/tls/dashboard.pem` (`OG_DASHBOARD_TLS_PATH`): certificate then key (the layout HAProxy's `crt` expects), written to `dashboard.pem.tmp` with mode 0600, then renamed into place |

All of it shells out to the `openssl` CLI the dashboard image already has. From a change (CA replaced, `DASHBOARD_URL` edited, prefix renamed) to the new certificate being served takes at most about six minutes: up to 300 s for the dashboard's next check plus up to 60 s for the watcher. A `DASHBOARD_URL` change needs a dashboard restart anyway (it's an environment variable), and `start()` checks immediately at startup.

Devices that don't trust the OptiGate CA see a certificate warning. Installing the CA (downloaded from `/ca-cert`, which stays on plain HTTP for exactly this reason) removes it; every bump-enabled device trusts that CA already.

## Headers and client identity

waitress in the dashboard is configured by `_waitress_options(host, port)`:

| Option | Value |
|---|---|
| `host`, `port` | `DASHBOARD_HOST`, `DASHBOARD_PORT` (compose: `127.0.0.1`, `8788`) |
| `threads` | 8 |
| `trusted_proxy` | `127.0.0.1` |
| `trusted_proxy_count` | 1 |
| `trusted_proxy_headers` | `x-forwarded-for`, `x-forwarded-proto` |
| `clear_untrusted_proxy_headers` | `True` |

As a result, `request.remote_addr` is the real client and `request.scheme`/`request.is_secure` reflect the browser's scheme. That address is load-bearing:

- the admin login rate limiter (`/api/v1/auth/login`) keys on it;
- `/blocked` shows the requesting device's own latest denial and `/blocked/request-approval` checks it;
- the Watch page (`/watch`, `/watch/api/v1`) identifies the child's device by it ([../dashboard/watch-backend.md](../dashboard/watch-backend.md));
- the whole-house pause uses it to keep the admin's own device online.

The SPA session cookie gets the `Secure` flag from `request.is_secure`, which is true whenever the browser came in over HTTPS through this front. Any process on the box can also connect to `127.0.0.1:8788` directly and set these headers; local code is already trusted with much more.

## DASHBOARD_BIND and LAN exposure

| Value | Effect |
|---|---|
| `127.0.0.1` (default) | only this machine reaches the dashboard; remote admin uses `ssh -L 8787:127.0.0.1:8787 <user>@<box>` and `https://127.0.0.1:8787/` |
| `0.0.0.0` | every LAN device reaches `https://<box>:8787/` |

`DASHBOARD_BIND` sets where this container listens; the app itself always listens on `127.0.0.1:8788` in Docker. LAN devices need the front when:

- a parent administers OptiGate from another computer or a phone.


Nothing a child's device needs is on this port: the block page Squid redirects to is `https://<optigate hostname>/blocked`, the certificate is at `http://<optigate hostname>/ca-cert` (port 80) and on port 443, and the Watch page and the Kids Dashboard are on port 443. `/blocked` on this port redirects there; `/ca-cert` still answers here, for the setup instructions and the admin's own download buttons.

`setup.sh` therefore asks again when a block-page URL is configured with a loopback bind, and adds 8787 to the firewall ports it checks when the bind isn't loopback. The dashboard's other listeners, the port-80 block page and the port-3131 captive portal, are separate servers in the dashboard process and don't pass through this front ([../dashboard/side-services.md](../dashboard/side-services.md)).

Outside Docker (`python dashboard/dashboard.py`, `dashboard/dev_server.py`), `DASHBOARD_PORT` defaults to 8787 and there is no TLS front.

## Operations

```bash
docker compose logs -f dashboard-tls                           # access log, "certificate changed -- reloading"
docker compose logs dashboard | grep "dashboard HTTPS certificate"   # issue reasons and failures
curl -sk -o /dev/null -w '%{http_code}\n' https://127.0.0.1:8787/
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://127.0.0.1:8787/
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8787/ca-cert   # 200, not a redirect
openssl s_client -connect 127.0.0.1:8787 -servername optigate.home </dev/null 2>/dev/null \
  | openssl x509 -noout -subject -issuer -enddate -ext subjectAltName
docker compose up -d dashboard-tls                              # after changing DASHBOARD_BIND
```

To force a new certificate, delete it from the dashboard container and restart the dashboard, which issues one at startup; the front reloads within a minute:

```bash
docker compose exec dashboard rm /tls/dashboard.pem
docker compose restart dashboard
```

If the dashboard can't issue a certificate on a fresh install (the CA doesn't exist yet because `proxy` never started), dashboard-tls waits and the dashboard port answers nothing; check `docker compose logs proxy` first.

## Gotchas

- **No admin route may become reachable on port 443.** `kids.cfg` passes a fixed list and the app checks the same list again. Guards: `tests/test_kids_front.py::test_nothing_but_a_kids_path_answers_a_request_from_the_kids_front`, `::test_a_path_that_could_climb_out_of_the_list_is_refused_before_the_list_is_read`.
- **`kids-tls` must run the `haproxy-lowport` copy and `dashboard-tls` the plain binary.** The file capability does nothing under `no-new-privileges`, which the admin front keeps. Guard: `tests/test_kids_front.py::test_the_admin_front_keeps_no_new_privileges_and_the_plain_binary`.

- **TLS and plain HTTP must keep sharing port 8787.** Upgrading browsers send TLS; bookmarks and setup instructions send plain HTTP. Guard: `tests/test_dashboard_tls_front.py::test_one_public_port_routes_tls_and_plain_http_by_their_first_bytes`.
- **`/ca-cert` must stay reachable over plain HTTP.** A new device can't validate this front's certificate until it has installed the CA. Guard: `tests/test_dashboard_tls_front.py::test_plain_http_is_redirected_to_https_except_the_ca_download`.
- **`X-Forwarded-For` is replaced, never passed through.** The app trusts it from 127.0.0.1; a client-supplied value would let a device choose its own address for login rate limiting, `/blocked` correlation and Watch page identity. Guard: `tests/test_dashboard_tls_front.py::test_https_frontend_sets_forwarded_headers_from_the_real_connection`, `tests/test_dashboard_tls_front.py::test_dashboard_trusts_forwarded_headers_only_from_the_local_front`.
- **The internal hops stay filesystem sockets in the container's own `/tmp`.** Abstract sockets are shared across the host network namespace and would accept forged PROXY headers from any process. Guard: `tests/test_dashboard_tls_front.py::test_internal_hops_use_private_unix_sockets_with_the_client_address`.
- **dashboard-tls must never mount `optigate_config`.** The CA key there can mint a trusted certificate for any site; this container gets only the leaf, read-only. Guard: `tests/test_dashboard_tls_front.py::test_compose_keeps_the_ca_key_out_of_dashboard_tls`.
- **The TLS 1.2 cipher list is ECDSA-only.** Switching `issue()` to an RSA key without changing `ssl-default-bind-ciphers` leaves TLS 1.2 clients with no shared cipher; TLS 1.3 clients would still connect, which hides the problem. No test.
- **Validity stays at or under 397 days.** Apple and Chrome reject server certificates valid for more than 398 days. Renewal starts 30 days before expiry. Guard: `tests/test_dashboard_tls.py::test_ensure_reissues_a_certificate_close_to_expiry`.
- **A replaced CA re-signs the dashboard certificate automatically, but not Squid's.** The front follows within about six minutes; Squid needs `docker compose restart proxy`. Guard: `tests/test_dashboard_tls.py::test_ensure_reissues_after_the_ca_is_replaced`.
- **A renamed `.home` prefix or a new `DASHBOARD_URL` host reissues the certificate.** Guard: `tests/test_dashboard_tls.py::test_ensure_reissues_when_the_hostname_prefix_changes`, `tests/test_dashboard_tls.py::test_ensure_reissues_when_the_dashboard_address_changes`.
- **Fresh-install ordering is proxy (CA), then dashboard (leaf), then dashboard-tls.** `depends_on` only orders container starts; the real waits are the issuer's retry loop and the front's wait for the file. Guard: `tests/test_dashboard_tls.py::test_start_issues_immediately_and_survives_a_failing_cycle`, `tests/test_dashboard_tls_front.py::test_entrypoint_waits_for_the_certificate_and_reloads_on_change`.
- **The certificate file is written owner-only and replaced atomically.** HAProxy may reload at any moment and must never read half a file; the 0600 mode is why both containers run as uid 13. Guard: `tests/test_dashboard_tls.py::test_issued_file_is_owner_readable_only`, `tests/test_dashboard_tls.py::test_ensure_issues_a_server_certificate_signed_by_the_ca`.
- **`DASHBOARD_URL` keeps an `http://` scheme.** The block-page IP and nftables' self-IP exception parse it, and Squid's `deny_info` falls back to it; the front upgrades the browser to HTTPS on its own.
