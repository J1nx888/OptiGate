# Dashboard side services

The auxiliary servers, background jobs and credential hand-offs that live in the dashboard process next to the Flask app: what each one does, how it starts, what it reads and writes, how it fails, and where its output shows up. Read it before changing any of these modules or the Health, Report or Schedules data they feed.

**Source:** `dashboard/block_page_server.py`, `dashboard/captive_portal_server.py`, `dashboard/dashboard_tls.py`, `dashboard/adguard_config_sync.py`, `dashboard/adguard_report_sync.py`, `dashboard/sni_router_config_sync.py`, `dashboard/device_performance.py`, `dashboard/host_tuning_status.py`, `dashboard/diagnostic_poller_status.py`, `dashboard/ipv6_watch.py`, `dashboard/schedule_coverage.py`, `main()` in `dashboard/dashboard.py`

**Related:** [overview.md](overview.md), [services.md](services.md), [../server/dashboard-tls.md](../server/dashboard-tls.md), [../server/adguard.md](../server/adguard.md), [../server/sni-router.md](../server/sni-router.md), [../server/host-services.md](../server/host-services.md)

## At a glance

- Three stdlib `ThreadingHTTPServer`s: the block-page server on `0.0.0.0:80` and the landing page for `kids-tls` on `127.0.0.1:8789` (both only when `DASHBOARD_URL` is set), and the captive portal on `0.0.0.0:3131` (unless `CAPTIVE_PORTAL_DISABLED` is set). Neither uses Flask, neither has a login, both cut idle connections after 15 s.
- Seven background daemon threads, all started from `main()`: the AdGuard query-log back-fill (15 s), the dashboard HTTPS certificate maintainer (5 min), four host watchers (60 s each) and the schedule-coverage check (10 min). The category catalog refresh also runs here but belongs to `common/` ([../backend/common-library.md](../backend/common-library.md)).
- Two modules write credential hand-off files on demand, never on a timer: `adguard_config_sync.py` (AdGuard's admin login) and `sni_router_config_sync.py` (sni-router's stats-page login). Neither container is restarted by the dashboard; each applies the file itself.
- Each thread owns its SQLite connection (opened lazily on that thread), catches everything, logs and retries next cycle. A `stop_event` parameter exists for tests; production never stops them.
- The host watchers only read files the host's diagnostic poller and IPv6 watch write into `/var/lib/optigate/diagnostics`, mounted read-only at `/diagnostics`. The dashboard has no host access of its own.
- Watchers record one `system_events` row per transition (problem appears, problem clears), never one per check. The first check after a dashboard start reports a problem that already exists.
- Outputs: `access_log` rows for the Report, `system_events` rows for Events, Health-page cards (API `GET /api/v1/health`, the SPA's sidebar counts via `GET /api/v1/meta`), coverage gaps on the Schedules and person pages, and three files on shared volumes (the HTTPS certificate and the two credential hand-offs).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change the block page | `_PAGE_TEMPLATE`, `_BlockPageHandler._respond()` in `dashboard/block_page_server.py` | `tests/test_block_page_server.py` |
| Change the block page's link to the Kids Dashboard (internal #210) | `_KIDS_LINK`, `_BlockPageHandler._kids_link()`; the address itself is `KidsDashboardLink` in `dashboard/services/kid_home.py` | `tests/test_block_page_server.py`, `tests/test_kid_home.py` |
| Change the `optigate.home` Troubleshooting Page (internal #153, internal #174) | `LandingPage` in `dashboard/landing_page.py` (one page for http and https); `start_behind_front()` in `block_page_server.py` for the https side, behind `kids-tls` | `tests/test_landing_page.py`, `tests/test_block_page_server.py` |
| Change which block-page hits become Report rows | `_BlockPageHandler._log_block()`; `_is_managed_hard_deny()` in `dashboard/adguard_report_sync.py` | `tests/test_block_page_server.py::test_a_host_optigate_does_not_block_is_not_logged`; [../database/schema.md](../database/schema.md) reason table |
| Change the captive-portal login | `_CaptivePortalHandler._handle_login()` in `dashboard/captive_portal_server.py` | `tests/test_captive_portal_server.py`; [../features/devices-and-identity.md](../features/devices-and-identity.md); [../security/overview.md](../security/overview.md) |
| Change portal brute-force limits | `_LOGIN_LIMITER`, `_ACCOUNT_LIMITER` in `dashboard/captive_portal_server.py` | `tests/test_captive_portal_server.py::test_rate_limit_blocks_further_attempts_after_the_max`, `::test_an_account_is_rate_limited_across_source_ips`; [../security/overview.md](../security/overview.md) |
| Change the HTTPS certificate's names, key or lifetime | `desired_names()`, `issue()`, `VALIDITY_DAYS`, `RENEW_BEFORE_DAYS` in `dashboard/dashboard_tls.py` | `tests/test_dashboard_tls.py`; [../server/dashboard-tls.md](../server/dashboard-tls.md) |
| Change how AdGuard's login is handed over | `sync_adguard_credentials()` in `dashboard/adguard_config_sync.py` and `_apply_pending_login()` in `adguard/entrypoint.sh`, together (`PENDING_LOGIN_NAME` must equal `PENDING`) | `tests/test_adguard_config_sync.py`; [../server/adguard.md](../server/adguard.md) |
| Change what the query-log back-fill writes | `correlate_once()`, `native_block_source()`, the reason constants in `dashboard/adguard_report_sync.py` | `tests/test_adguard_report_sync.py`; the Report filters in `dashboard/services/report.py`; [../database/schema.md](../database/schema.md) "Access-log reason values" |
| Change how DNS lookups are counted for the Report's traffic figures (internal #145) | The `count(...)` calls in `correlate_once()`; `dashboard/traffic_counts.py` (`Tally`, the kinds, `prune()`) | `tests/test_traffic_counts.py`; [../database/schema.md](../database/schema.md) `traffic_counts` |
| Change `access_log` / `network_events` retention | `prune_allowed_rows()`, `prune_old_rows()` and the `_*_RETENTION_DAYS` constants | `tests/test_adguard_report_sync.py::test_prune_old_rows_ages_out_blocks_and_network_events_but_keeps_pending_requests`; [../database/schema.md](../database/schema.md) |
| Change the sni-router stats-page login file | `sync_sni_router_credentials()` in `dashboard/sni_router_config_sync.py` and the watcher in `sni-router/entrypoint.sh`, together | `tests/test_sni_router_config_sync.py`; [../server/sni-router.md](../server/sni-router.md) |
| Change a host watcher's thresholds or wording | `warnings()` / `rows()` / `CRITICAL` / `findings()` in the watcher module | `spa/src/i18n/diagnosticPatterns.json` and `spa/src/i18n/locales/en/health.json` (the SPA translates these English messages; `tests/test_diagnostic_patterns.py`); the watcher's own test file |
| Change a host report's file format | the host script in `diagnostic-poller/` and the parser in the watcher, together | `tests/test_diagnostic_poller.py`, `tests/test_device_performance.py`, `tests/test_host_tuning_status.py`, `tests/test_ipv6_watch.py`; [../server/host-services.md](../server/host-services.md) |
| Change how coverage gaps are found or shown | `coverage()`, `with_gaps()`, `describe()` in `dashboard/schedule_coverage.py`; `schedule_eval.uncovered_spans()` | `tests/test_schedule_fallback.py`; `coverage_json()` in `dashboard/services/schedules.py` for the API shape |
| Add a new background job | a module with `start(interval=..., stop_event=None) -> threading.Thread` following [The shape of a background job](#the-shape-of-a-background-job); call it from `main()` | the `COPY` line in `dashboard/Dockerfile` (`tests/test_dashboard_dockerfile.py`); the process table in [overview.md](overview.md#processes-and-threads); this file |

## The shape of a background job

Every thread module here follows the same pattern, so a new one should too:

```text
start(path=None, interval=DEFAULT_INTERVAL_SECONDS, stop_event=None) -> threading.Thread
  daemon thread "<name>":
    conn = None
    loop:
      try:  conn = conn or db.get_conn();  state = check_once(conn, state, ...)
      except Exception: log.exception(...)            # never fatal
      if stop.wait(interval): break                    # first check runs immediately
    finally: conn.close()
  thread.stop_event = stop
```

- `check_once(conn, previous, ...)` takes the previous state and returns the next one; events are written only when the state changes. State lives in the thread, so a dashboard restart forgets it: an existing problem is reported once more after every start.
- `status()` (watchers) is a pure read used by both the background check and the Health views, so the card and the event can't disagree.
- `adguard_report_sync.start()` differs: its loop is `while not stop.wait(interval)`, so the first poll runs one interval (15 s) after start, and it catches `AdGuardError` separately (logged at INFO).

## Block-page server (`block_page_server.py`)

**Purpose.** When `controller/adguard_sync.py` hard-denies a domain, AdGuard answers its DNS query with this box's IP (a `$dnsrewrite` rule using `DASHBOARD_URL`'s host). A browser then connects here: port 80 gets a friendly page; on port 443 the TLS handshake is refused before any certificate is shown, because no certificate the device trusts could be presented for an arbitrary domain. The same server answers the "memorable troubleshooting address" (`optigate.home` by default), which only resolves through OptiGate's own AdGuard rewrite.

**Start.** `main()` calls `block_page_server.start(host="0.0.0.0", port=80)` only when `DASHBOARD_URL` is non-empty, then pushes the `optigate.home` rewrite once (`services/settings.sync_optigate_rewrite_now()`, best effort). Binding port 80 as the non-root `proxy` user needs both `cap_add: NET_BIND_SERVICE` in compose and the `setcap` on the Python binary in the Dockerfile. `main()` also calls `block_page_server.start_behind_front()` (`127.0.0.1:8789`, `LANDING_FRONT_PORT`): the same landing page for `https://optigate.home`, which `kids-tls` owns on port 443 and passes on for every path that is not one of the kids' app paths (internal #174, [../server/dashboard-tls.md](../server/dashboard-tls.md#the-kids-front-kids-tls)). It answers every request with the landing page and never logs a block; the device is the one `kids-tls` names in `X-Forwarded-For`, since the connection itself always comes from the box. Over plain http, `/kids` and `/watch` at OptiGate's own name answer 302 to their `https://` address (`KidsFront.PAGES`).

**Requests.** Every path, `GET`, `HEAD` (headers only) and `POST`:

| `Host` header (port stripped) | Response | Writes |
|---|---|---|
| equals `db.optigate_hostname(conn)`, case-insensitive | `200` the OptiGate Troubleshooting Page (`LandingPage`, internal #174): "Hi, <person>" and the device's name; for a recognized device a card linking to the Kids Dashboard at `https://<host>/kids`; a "This device" table (Assigned to: person, group or Unassigned; Status: Filtered, Ignored (never filtered), Paused by a parent or Waiting for sign-in; IP; MAC); "Show this page to a parent"; over plain http, certificate help with a link to `http://<host>:8787/ca-cert`; and "Parents: open the dashboard". Only the IP for an unknown device. What it says about the device comes from `services/kid_home.py` `KidDevice`, as the Kids Dashboard's does ([../frontend/kids-app.md](../frontend/kids-app.md)). No script; `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'` | nothing |
| equals the host name above, or is an IP address, and the path is exactly `/ca-cert` (checked first) | `200` the CA certificate as `optigate-ca.crt` (`CaDownload`, internal #209), or a plain-text `404` before the proxy has generated it. A blocked site's own `/ca-cert` is not answered this way | nothing |
| anything else | `403` "This site isn't approved." with the escaped host | an `access_log` row with reason `dns_tier_denied`, but only when `adguard_report_sync._is_managed_hard_deny(conn, host)` (a `bump` or `splice` domain, or a domain in any category) |

**Inputs and outputs.** Identity comes from the socket's address through `device_identity.resolve_device()` / `resolve_user_for_device()` / `log_identity_fields()`, and `ip_address` is stored on the row. Rows go through `logging_util.log_access()` (5-minute dedupe). No "Request approval" button: that flow is Squid's `/blocked` page ([routes.md](routes.md#public-routes)).

**Failure handling.** A database error while logging or resolving identity is logged as a warning and the page is still served; a failed hostname lookup falls back to the ordinary block page. No `system_events` rows. TLS failures on port 443 (a handshake refused for another name, a scanner, a device that rejects the certificate) are `kids-tls`'s and appear in its own log, not the dashboard's.

**Shown on.** The Report (rows with reason `dns_tier_denied`, approvable). The port-80 page itself is what a blocked device sees.

**Tests.** `tests/test_block_page_server.py` starts the real server on an ephemeral port and makes HTTP requests: `test_returns_403_with_html_body`, `test_writes_access_log_row_for_a_known_device`, `test_page_still_renders_even_if_logging_is_unreachable`, `test_optigate_hostname_shows_a_known_devices_info`, `test_optigate_hostname_respects_custom_prefix_setting`, `test_a_host_optigate_does_not_block_is_not_logged`. The plain-http redirects: `test_plain_http_addresses_of_the_kids_app_lead_to_https`, `test_a_blocked_domains_kids_path_is_never_redirected`. The server behind `kids-tls`: `tests/test_landing_page.py::test_behind_the_kids_front_the_device_is_the_one_the_front_names`, `::test_behind_the_kids_front_every_path_is_the_landing_page_never_a_block_page`.

## Captive portal (`captive_portal_server.py`)

**Purpose.** nftables-manager redirects plain-HTTP traffic from PREAUTH devices (`unauthenticated_v4`) here. Every OS's captive-portal probe gets a non-matching answer, so the OS opens its "sign in to network" sheet, which lands back here whatever URL it opens. A person signs in with their own OptiGate username and password; the device is then authenticated, and the controller moves it to `authenticated_v4` within one poll interval. HTTPS is never intercepted for the portal.

**Start.** `captive_portal_server.start(host="0.0.0.0", port=3131)` from `main()`, unless `CAPTIVE_PORTAL_DISABLED` is non-empty.

**Requests.**

| Method | Response |
|---|---|
| `GET` (any path, any host) | `200` login page with `Cache-Control: no-store`; shows the device's IP and MAC so a parent can find it in the dashboard; asks for a device name when the resolved device has no label |
| `HEAD` | `200`, headers only |
| `POST` (any path) | the login attempt; bodies over 16 KiB (`_MAX_BODY_BYTES`) get `413`, a negative or unparseable `Content-Length` gets `400` |

**Login logic** (`_handle_login()`), in order:

1. Rate limits: per source IP (`_LOGIN_LIMITER`, 5 failures per 60 s) or per lowercased username across all IPs (`_ACCOUNT_LIMITER`, 10 per 300 s). Limited → the page with "Too many attempts".
2. The source IP must resolve to a device (`device_identity.resolve_device`), else an explanatory error.
3. A blank username or password (an OS assistant auto-posting the form) just re-renders; not logged, not counted.
4. Username matched case-insensitively; an unknown username is verified against `_DUMMY_PASSWORD_HASH`, so timing doesn't reveal which usernames exist. Failure → both limiters record it and a `system_events` row (source `captive_portal_login`, severity `error`, username truncated to 100 characters, `detail` = the device's MAC).
5. Correct credentials but the device has no label and none was sent → asks for a name; not counted.
6. The person is paused (`users.paused_at`) or the whole house is paused (`db.household_paused()`) → refused with a message (internal #42).
7. Success: `UPDATE devices SET is_authenticated = 1`, `user_id` only when the device has no group and isn't ignored (and only if it has none yet), `label` only if it had none. Never sets `bump_enabled`. An `info` event `captive_portal_login` is written; the success page adds a note when the same person has another bump-enabled device. A success never clears the per-IP limiter.

**Shown on.** Devices page "Devices awaiting login" (the Login attempts column counts this MAC's failed rows through `services/devices.failed_login_attempts()`); Events. There is no admin action on the portal (internal #43); parents act from the Devices page.

**Tests.** `tests/test_captive_portal_server.py`: `test_any_path_or_host_gets_the_same_login_page`, `test_successful_login_authenticates_the_device_and_shows_success`, `test_login_is_refused_for_a_paused_kid`, `test_login_never_sets_bump_enabled`, `test_failed_login_records_the_attempting_devices_mac`, `test_rate_limit_blocks_further_attempts_after_the_max`, `test_an_account_is_rate_limited_across_source_ips`, `test_admin_check_hashes_even_for_a_wrong_username`, `test_an_oversized_or_negative_body_is_refused_without_reading_it`, `test_portal_and_block_page_handlers_time_out_idle_connections`, `test_a_group_assigned_device_logging_in_does_not_crash`, `test_login_page_never_asks_for_the_admin_password`.

## Dashboard HTTPS certificate (`dashboard_tls.py`)

**Purpose.** The `dashboard-tls` HAProxy front owns port 8787 and serves HTTPS with a leaf certificate this module issues from the OptiGate CA. The dashboard already holds the CA key, so the front only ever sees the leaf certificate and its key. Any device that trusts the OptiGate CA gets no warning.

**Start.** `dashboard_tls.start(CA_CERT_PATH, CA_KEY_PATH)` from `main()`: `ensure()` immediately, then every `DEFAULT_INTERVAL_SECONDS` (300).

**What `ensure()` does.**

| Step | Detail |
|---|---|
| Names | `desired_names(DASHBOARD_URL, db.optigate_hostname(conn))`: DNS `localhost` and the lowercased `optigate.home`-style name; IP `127.0.0.1`; plus `DASHBOARD_URL`'s host, as an IP SAN when it parses as an IP, else as a DNS name |
| Reissue when | the file is missing or empty; `openssl verify` against the current CA fails (an admin replaced the CA); it expires within `RENEW_BEFORE_DAYS` (30); its SAN list differs from the desired names |
| Issue | new ECDSA P-256 key, CSR, signed with the CA key for `VALIDITY_DAYS` (397, under the 398-day browser limit), `serverAuth`, random serial; all through the `openssl` CLI |
| Write | certificate then key in one PEM (HAProxy's `crt` layout) at `DEFAULT_TLS_PATH` (`OG_DASHBOARD_TLS_PATH`, default `/tls/dashboard.pem`), mode `0600`, via a `.tmp` file and `os.replace` |

The `/tls` directory is the `optigate_dashboard_tls` volume; `dashboard-tls` mounts it read-only, checks the file every 60 s and reloads HAProxy (`SIGUSR2`) when it changes ([../server/dashboard-tls.md](../server/dashboard-tls.md)).

**Failure handling.** `DashboardTlsError` (the CA doesn't exist yet, or an `openssl` step failed) is a warning, anything else a logged exception; both retry next cycle while the previous certificate keeps being served. No `system_events` row and no page shows this module's state; look in `docker compose logs dashboard`.

**Tests.** `tests/test_dashboard_tls.py`: `test_desired_names_cover_the_dashboard_url_ip_the_hostname_and_loopback`, `test_ensure_issues_a_server_certificate_signed_by_the_ca`, `test_ensure_leaves_a_current_certificate_alone`, `test_ensure_reissues_after_the_ca_is_replaced`, `test_ensure_reissues_when_the_hostname_prefix_changes`, `test_ensure_reissues_a_certificate_close_to_expiry`, `test_ensure_raises_when_the_ca_does_not_exist_yet`, `test_start_issues_immediately_and_survives_a_failing_cycle`, `test_issued_file_is_owner_readable_only` (POSIX only). Front-side wiring: `tests/test_dashboard_tls_front.py`.

## AdGuard credential hand-off (`adguard_config_sync.py`)

**Purpose.** AdGuard Home's REST API cannot change its own password; the login lives as a bcrypt hash in `AdGuardHome.yaml`, read only at startup. Editing that file under a running AdGuard doesn't stick (its next config save writes the old hash back, internal #55), so the dashboard leaves the new login in a hand-off file and `adguard/entrypoint.sh` applies it while AdGuard is stopped.

**Entry.** `sync_adguard_credentials(username, password, conf_path=DEFAULT_CONF_PATH)`; synchronous, no thread. Callers, all in `dashboard/services/settings.py`:

| Caller | When |
|---|---|
| `ensure_separate_adguard_account()` | at every dashboard start (`_switch_adguard_account_at_startup()`) and after a backup restore: if the stored `adguard_password` still verifies against the admin password hash, OptiGate switches its AdGuard API login to a generated `ADGUARD_API_USERNAME` (`optigate-api`) account (internal #81) and logs an `info` event, source `adguard_account` |
| `sync_adguard_api_credentials()` | a backup restore that changed `adguard_username` / `adguard_password` |

The dashboard admin password itself never goes to AdGuard.

**What it writes.** `<conf dir>/optigate-pending-login` (`PENDING_LOGIN_NAME`, next to `/opt/adguardhome/conf/AdGuardHome.yaml` on the `optigate_adguard_conf` volume): line 1 the username as a JSON string, line 2 a fresh bcrypt hash (cost 10). The file is truncated and rewritten in place, because the conf directory belongs to AdGuard's user; `adguard/entrypoint.sh` pre-creates it writable by group 13. Its repair loop (every 5 s) stops AdGuard, writes the login into `users[0]` of `AdGuardHome.yaml`, empties the hand-off file and starts AdGuard again. Only the first AdGuard user is ever touched.

**Failure handling.** Raises `AdGuardConfigSyncError` when the password is over 72 bytes (bcrypt's limit), `AdGuardHome.yaml` doesn't exist yet, the hand-off file is missing (an older adguard container), or the write fails. A `PermissionError` (AdGuard's permission reset racing the repair loop) is retried 3 times, 2 s apart. Callers never let it fail the save: `ensure_separate_adguard_account()` returns without switching (the next start tries again) and `sync_adguard_api_credentials()` returns a warning notice.

**Tests.** `tests/test_adguard_config_sync.py`: `test_sync_writes_username_and_a_verifiable_hash_to_the_handoff_file`, `test_sync_raises_when_the_handoff_file_is_missing`, `test_sync_rejects_a_password_bcrypt_cannot_hash`, `test_sync_retries_a_transient_permission_error`, plus the entrypoint tests `test_entrypoint_applies_a_login_written_by_the_dashboard` and `test_entrypoint_ignores_and_clears_a_malformed_pending_login`. Account switch: `tests/test_api_settings.py::test_restore_switches_an_adguard_password_equal_to_the_admin_password`, `::test_restore_pushes_changed_adguard_credentials_only_to_adguard`, `::test_the_account_switch_changes_nothing_if_adguard_cant_take_it`.

## AdGuard query-log back-fill (`adguard_report_sync.py`)

**Purpose.** Squid only sees SSL-Bump devices, and a DNS-tier block over HTTPS never reaches any logging call. This poller reads AdGuard Home's own query log and writes the missing Report rows: OptiGate's own hard-denies, blocks from AdGuard's filter lists, and a sample of ordinary allowed lookups. It runs in the dashboard because the `controller` only runs under the `interception` profile, while AdGuard's rules keep blocking regardless.

**Start.** `adguard_report_sync.start()` from `main()`, always. Every `DEFAULT_INTERVAL_SECONDS` (15), first poll 15 s after start. Each cycle re-reads `adguard_url`, `adguard_username`, `adguard_password` from the database (a Settings change needs no restart) and the block-page IP from `DASHBOARD_URL` (`optigate_rewrite.parse_block_page_ip()`, a plain IPv4 or None). A cycle without a URL or password does nothing.

**`correlate_once()`.** Fetches up to `_QUERYLOG_LIMIT` (200) entries per page, paging back at most `_QUERYLOG_MAX_PAGES` (5) pages until it reaches the watermark (setting `adguard_report_sync_watermark`, the newest query-log time already scanned), and the filter list once per cycle (`adguard_client.get_filters_status()`). Then, for each entry newer than the watermark, the first matching rule wins:

| Entry | Row written (`access_log`) |
|---|---|
| An `A` answer equal to the block-page IP, host is `_is_managed_hard_deny()` | blocked, reason `dns_hard_deny` (`_REASON`) |
| An `A` answer equal to the block-page IP, host not managed by OptiGate | nothing (an admin's own AdGuard rewrite to the same IP) |
| A native block (`FilteredBlackList`, `FilteredSafeBrowsing`, `FilteredParental`, `FilteredInvalid`, `FilteredBlockedService`) from filter id 0 (AdGuard's custom rules, which hold OptiGate's anti-DoH and ECH rules) | nothing (internal #54) |
| A native block whose filter URL equals a household category's `subscription_url` | blocked, reason `dns_category_deny`, `block_source` = the category name |
| Any other native block | blocked, reason `dns_native_filter_deny`, `block_source` = the filter's name (or `AdGuard`) |
| A resolved answer from an IP that resolves to a known device (a `FilteredSafeSearch` rewrite counts here, not as a block) | allowed, reason `dns_tier_allowed`, `domain` = the last two labels of the host (`_dedupe_site_key()`) |
| Anything else (NXDOMAIN or an empty answer, or an IP with no known device) | nothing |

Rows carry the device and person resolved from the querying IP (`device_identity.resolve_device`), the IP itself, and the query-log time as `ts`; `logging_util.log_access()` dedupes within 5 minutes.

**Retention.** At most once per `_PRUNE_INTERVAL_SECONDS` (1 h), after a successful poll: `prune_allowed_rows()` deletes `dns_tier_allowed` rows older than 30 days; `prune_old_rows()` deletes `dns_native_filter_deny` rows after 30 days, every other `access_log` row after 365 days (rows with a pending approval request are kept), and `network_events` after 90 days.

**Failure handling.** `AdGuardError` (AdGuard down, wrong login) → INFO log, skip the cycle; anything else → logged exception, continue. A malformed query-log entry is skipped. No `system_events` rows.

**Shown on.** The Report, API `GET /api/v1/report`. `dns_tier_allowed` rows are hidden unless `show_routine=1`, `dns_native_filter_deny` rows unless `show_native_blocks=1` (`ReportFilters.where()` in `dashboard/services/report.py`); the SPA says how many rows each switch is hiding (`hidden_counts()`). `block_page_server.py` reuses `_is_managed_hard_deny()`.

**Tests.** `tests/test_adguard_report_sync.py`: `test_writes_a_blocked_row_for_a_bump_domain_hard_deny`, `test_ignores_a_domain_this_project_does_not_manage`, `test_native_block_traced_to_a_household_category_is_labeled_and_visible`, `test_native_block_detection_works_without_a_block_page_ip_configured`, `test_repeated_lookups_of_different_subdomains_collapse_into_one_allowed_row`, `test_only_new_entries_past_the_watermark_are_processed`, `test_own_custom_rule_blocks_are_not_logged_as_approvable_or_allowed`, `test_a_safesearch_rewrite_is_not_logged_as_a_block`, `test_prune_old_rows_ages_out_blocks_and_network_events_but_keeps_pending_requests`, `test_back_fill_pages_back_and_keeps_each_rows_real_time`, `test_start_survives_an_adguard_error_without_dying`.

## sni-router stats-page login (`sni_router_config_sync.py`)

**Purpose.** sni-router's optional HAProxy stats page uses the dashboard admin login. HAProxy has no API to change credentials, so the dashboard writes a separate config file that sni-router's own watcher validates and applies.

**Entry.** Synchronous, no thread. `services/settings.sync_sni_router_stats_login()` calls `sync_sni_router_credentials(username, password)` and then `wait_for_apply(sha256)`; `services/settings.update_admin()` calls it only when a new password was submitted (API `PUT /api/v1/settings/admin`), after committing the admin save.

**Files** (on the `optigate_sni_router` volume, mounted at `/config/sni_router`):

| File | Written by | Content |
|---|---|---|
| `stats-auth.cfg` (`DEFAULT_STATS_AUTH_PATH`) | `sync_sni_router_credentials()` | `userlist sni_router_stats_users` with `user '<name>' password '<bcrypt hash>'`, single-quoted so HAProxy does no `$` expansion (internal #56); mode `0600`; `.tmp` then `os.replace`; returns the content's SHA-256 |
| `stats-auth.status` (`DEFAULT_STATUS_PATH`) | sni-router's watcher (`sni-router/entrypoint.sh`, every 2 s) | `<applied\|rejected> <sha256> <UTC time> [detail]`, parsed by `read_status()` |

`wait_for_apply()` polls the status file every 0.25 s for up to 6 s and returns `applied`, `rejected` or `pending` (immediately `pending` when the volume isn't mounted). The admin's flash says which.

**Failure handling.** `SniRouterConfigSyncError` for a username containing `'` or a newline, a password over 72 bytes, or a failed write; the caller turns it into a warning notice and the admin save stands. HAProxy rejecting the file keeps the previous login in force.

**Shown on.** The Settings flash after saving; the Health page's SNI routing card ("Stats-page login not applied", from `services/health.sni_router_login_problem()`, which compares the file's SHA-256 with the status line after a 30 s grace).

**Tests.** `tests/test_sni_router_config_sync.py`: `test_sync_writes_a_single_quoted_bcrypt_hash`, `test_a_dollar_sign_in_the_password_is_safe`, `test_sync_rejects_a_single_quote_in_the_username`, `test_the_credentials_file_is_written_owner_only`, `test_wait_for_apply_returns_the_outcome_for_this_file`, `test_wait_for_apply_ignores_an_outcome_for_an_older_file`, `test_wait_for_apply_does_not_wait_without_an_sni_router_volume`. Login check: `tests/test_health_views.py`.

## Host reports read from /diagnostics

Four watchers read files written on the host by the systemd services in `diagnostic-poller/` ([../server/host-services.md](../server/host-services.md)). Each file starts with a header line `<epoch seconds> <ISO time> ...`; a report older than 60 s is stale, a missing file is `not_installed`, an unreadable or garbled one is stale.

| File (in `OG_DIAGNOSTICS_DIR`, default `/diagnostics`) | Written by | Read by | Event source | States |
|---|---|---|---|---|
| `heartbeat`: `<epoch> <ISO> <interface>` | `optigate-diagnostic-poller.sh`, every 10 s | `diagnostic_poller_status.py` | `diagnostic_poller` | `running`, `stale`, `not_installed` |
| `tuning`: one `<name> <expected> <actual> ok\|BAD` line per setting | the same poller, every 10 s | `host_tuning_status.py` | `host_tuning` | `ok`, `drift`, `stale`, `not_installed` |
| `device`: tab-separated `uptime`, `load`, `cpu`, `mem`, `temp`, `disk`, `nic`, `throttle`, `edac`, `nvme` lines | the same poller, every 10 s | `device_performance.py` | `device_health` | `ok`, `warning`, `stale`, `not_installed` |
| `ipv6`: `solicit`, `router`, `prefix`, `route`, `dns` lines | `optigate-ipv6-watch.py` | `ipv6_watch.py` | `ipv6_watch` | `clear`, `notice`, `exposed`, `stale`, `not_installed` |

All four are shown on the Health page (`GET /api/v1/health` through `services/health.health_view()`), count toward the SPA sidebar's red/amber numbers (`health_counts()` in `GET /api/v1/meta`), and write to Events. Their English messages are translated in the SPA by pattern (`spa/src/i18n/diagnosticPatterns.json`), so a wording change must update that table (`tests/test_diagnostic_patterns.py`).

### Diagnostic poller watch (`diagnostic_poller_status.py`)

- **Start.** `diagnostic_poller_status.start()`; check every 60 s.
- **`status()`.** Age of the heartbeat → `running` (≤ `STALE_AFTER_SECONDS`, 60) or `stale`; also returns `last_heartbeat` and `interface`. `describe_age()` formats the outage ("12 minutes").
- **Events.** `error` "Diagnostic poller stopped: no heartbeat for …" on entering `stale`, `recovery` on returning to `running`. A poller that was already down when the dashboard started is reported. `not_installed` never logs.
- **Shown on.** Health "Diagnostic poller" card (with the `systemctl` and install commands).
- **Tests.** `tests/test_diagnostic_poller.py`: `test_status_running_with_a_fresh_heartbeat`, `test_a_garbled_heartbeat_counts_as_stale_not_missing`, `test_one_event_when_it_stops_and_one_when_it_recovers`, `test_a_poller_already_down_when_the_dashboard_starts_is_reported`, `test_not_installed_never_logs_events`, `test_start_checks_immediately_and_stops_cleanly`, `test_dashboard_reads_the_heartbeat_read_only`.

### Host tuning watch (`host_tuning_status.py`)

- **Start.** `host_tuning_status.start()`; check every 60 s.
- **`status()`.** Parses the checks; `CRITICAL` marks `net.netfilter.nf_conntrack_tcp_be_liberal` and `net.netfilter.nf_conntrack_checksum` with the effect of drift (downloads stall). State `drift` when any check is `BAD`.
- **Events.** One `error` per incident naming every drifted setting and the fix (`sudo systemctl restart optigate-nic-tuning.service`, "urgent" when a conntrack setting is involved); one `recovery` when everything matches again. Stale or not-installed in the middle of an incident keeps it open.
- **Shown on.** Health "Host tuning" card (with the `sysctl` one-liner for the conntrack pair).
- **Tests.** `tests/test_host_tuning_status.py`: `test_status_drift_names_the_wrong_settings_and_marks_the_conntrack_pair_critical`, `test_one_event_when_it_drifts_and_one_when_it_recovers`, `test_drift_already_present_when_the_dashboard_starts_is_reported`, `test_a_stale_report_keeps_an_open_incident_open`, `test_not_installed_never_logs_events`.

### Device performance watch (`device_performance.py`)

- **Start.** `device_performance.start()`; check every 60 s.
- **`status()` and `warnings()`.** A temperature within `TEMP_WARN_MARGIN_C` (10 °C) of the sensor's own limit (max, else crit; placeholder limits above 150 °C ignored) or a sensor alarm; a disk at `DISK_WARN_PERCENT` (90 %) full (critical at 98 %); available memory under 10 %; swap at 50 % used; the NIC link down, half duplex or at 100 Mb/s or less; EDAC corrected or uncorrected memory errors; an NVMe drive not `live`. Each warning has a stable `key`, so it fires once per incident.
- **`rows()`.** The Health card's table: CPU, memory, one temperature per chip (`_hottest_per_chip()`), disks, network, drives, heat throttling, memory errors, uptime.
- **Events.** For each warning: `error` (critical) or `info` when it appears, `recovery` "Cleared: …" when it goes; an `info` row when the CPU throttle count rises (not at start). Stale or missing reports keep open warnings open. SMART wear data is never read (needs root).
- **Shown on.** Health "Device performance" card.
- **Tests.** `tests/test_device_performance.py`: `test_sensor_limits_use_max_then_crit_and_ignore_placeholders`, `test_each_problem_is_a_warning`, `test_stale_missing_and_garbled_reports`, `test_one_event_when_a_warning_starts_and_one_when_it_clears`, `test_a_stale_report_keeps_a_warning_open`, `test_throttling_is_reported_when_it_goes_up_not_at_start`.

### IPv6 watch (`ipv6_watch.py`)

- **Why.** OptiGate filters IPv4 only, so a LAN that hands out IPv6 is a way around every rule.
- **Start.** `ipv6_watch.start()`; check every 60 s.
- **`classify()` / `findings()`.** Per router announcing on the LAN: **internet** (critical) when it offers a route (default route or an internet route) and a public prefix devices may self-assign from, or DHCPv6-managed addresses; **dns** (critical) when it announces an IPv6 DNS server; otherwise **local** (a notice, e.g. a Thread/Matter border router). State `exposed`, `notice` or `clear`.
- **Events.** For each finding: `error` (critical) or `info` when it appears, `recovery` "No longer seen: …" when it goes.
- **Shown on.** Health "IPv6 on the network" card, with how to turn IPv6 off at the router.
- **Tests.** `tests/test_ipv6_watch.py`: `test_a_router_handing_out_public_addresses_is_exposed`, `test_dhcpv6_managed_addresses_count_as_internet_access`, `test_an_ipv6_dns_server_is_exposed_even_without_internet`, `test_a_smart_home_hub_with_local_addresses_is_only_a_notice`, `test_status_stale_missing_and_garbled`, `test_check_once_logs_each_finding_once_and_its_clearing`.

## Schedule coverage (`schedule_coverage.py`)

**Purpose.** A category attached only to schedules is open whenever none of a person's schedules is active. This module finds those spans so an edit that opens a gap (one schedule ending at 20:00 while the next starts at 20:30) doesn't go unnoticed. Time covered by a fallback schedule is not a gap.

**Start.** `schedule_coverage.start()`; check immediately, then every `DEFAULT_INTERVAL_SECONDS` (600).

**How gaps are found.**

| Function | Does |
|---|---|
| `_targets(conn)` | every person, every group, and every device that has a schedule of its own (`schedule_devices`); a device target also gets its person's or group's schedules, as enforcement does |
| `week_start(time_zone)` | Monday 00:00 of the current calendar week in the household zone, so gaps are a weekly pattern that doesn't drift |
| `coverage(conn, time_zone)` | for each target with at least one schedule (`matching.schedule_applies_to_target`), `schedule_eval.uncovered_spans()` over `HORIZON` (7 days), exact to the minute, fallbacks counted |
| `describe(gaps, time_zone)` | labels such as `Tue 20:00-20:30`, `Mon 23:00-24:00`, `Mon 23:00-Tue 01:00` |
| `with_gaps(conn, time_zone, schedule_id=None, user_id=None)` | the targets that have gaps, optionally only those a schedule reaches or one person |
| `check_once(conn, previous)` | reads `household_time_zone` (default `UTC`); one `error` event per target when its gaps appear or change, one `recovery` "… has a schedule active all week again" when they close |

**Shown on.** Classic `/schedules` ("Gaps in schedule coverage"), `/schedules/<id>` (gaps of its targets) and `/users/<id>`; API `GET /api/v1/schedules` (`coverage_gaps`), `GET /api/v1/schedules/<id>` and `GET /api/v1/users/<id>` (`schedule_gaps`), shaped by `coverage_json()` in `dashboard/services/schedules.py`; Events (source `schedule_coverage`). The page views compute gaps on every request; only the events come from the thread.

**Tests.** `tests/test_schedule_fallback.py`: `test_an_edit_that_opens_a_gap_is_found`, `test_a_fallback_covers_the_gap`, `test_people_without_schedules_are_not_flagged`, `test_gaps_are_the_same_all_week_long`, `test_filtering_by_schedule_and_person`, `test_describe_names_both_days_across_midnight`, `test_events_when_a_gap_appears_and_when_it_is_closed`; pages: `tests/test_api_schedules.py::test_list_rows_overrides_and_gaps`, `::test_a_fallback_clears_a_persons_gap`.

## Event sources written by the dashboard process

All rows go through `system_events.log_event()` into `system_events` (shown on Events; schema in [../database/schema.md](../database/schema.md)).

| Source | Writer | Severities |
|---|---|---|
| `dashboard_admin_login` | `_log_failed_admin_login()` in `dashboard/dashboard.py` (the API sign-in) | `error` |
| `captive_portal_login` | `captive_portal_server.py` (`detail` = MAC on failures) | `error`, `info` |
| `adguard_account` | `services/settings.ensure_separate_adguard_account()` | `info` |
| `diagnostic_poller` | `diagnostic_poller_status.check_once()` | `error`, `recovery` |
| `host_tuning` | `host_tuning_status.check_once()` | `error`, `recovery` |
| `device_health` | `device_performance.check_once()` | `error`, `info`, `recovery` |
| `ipv6_watch` | `ipv6_watch.check_once()` | `error`, `info`, `recovery` |
| `schedule_coverage` | `schedule_coverage.check_once()` | `error`, `recovery` |

Request-driven writers in `dashboard/services/` (for example the spoof-quarantine clear) are covered in [services.md](services.md).

## Gotchas

- **Retention pruning only runs when the AdGuard poll succeeds.** `prune_allowed_rows()` and `prune_old_rows()` sit inside the back-fill loop after the credential check and `correlate_once()`; while AdGuard is unconfigured or unreachable, `access_log` and `network_events` are never aged out. Guarded only for the pruning itself: `tests/test_adguard_report_sync.py::test_prune_old_rows_ages_out_blocks_and_network_events_but_keeps_pending_requests`.
- **AdGuard's custom-rules hits must never become Report rows.** Filter id 0 holds OptiGate's anti-DoH and ECH rules; an approvable row for one re-opened DoH or ECH for that person (internal #54). Guarded by `tests/test_adguard_report_sync.py::test_own_custom_rule_blocks_are_not_logged_as_approvable_or_allowed`.
- **SafeSearch rewrites are allowed lookups, not blocks.** `FilteredSafeSearch` is deliberately missing from `NATIVE_BLOCK_REASONS`; approving one disabled SafeSearch for that person (internal #54). Guarded by `tests/test_adguard_report_sync.py::test_a_safesearch_rewrite_is_not_logged_as_a_block`.
- **Only managed hosts become block-page rows.** Before internal #121 anything reaching port 80 (a parent typing the box's address, scanners, arbitrary `Host` headers) became an approvable row. Guarded by `tests/test_block_page_server.py::test_a_host_optigate_does_not_block_is_not_logged`.
- **The `Host` header is attacker-controlled.** It is HTML-escaped on both pages and only compared, never used to build a URL; keep it that way.
- **The block page can never serve HTTPS.** No certificate a non-bump device trusts can be presented for an arbitrary domain, so `kids-tls` refuses the handshake on port 443 for every name but OptiGate's own (`strict-sni`), and the query-log back-fill is what records those blocks. Guarded by `tests/test_kids_front.py::test_port_443_refuses_every_name_but_the_certificates_own`.
- **The portal counts only real guesses.** Blank auto-posts and a missing device name don't spend the limiter budget, a success never clears it, and an unknown username still costs a PBKDF2 check. Guarded by `tests/test_captive_portal_server.py::test_blank_form_post_is_not_logged_and_does_not_spend_the_rate_limit_budget`, `::test_missing_device_name_does_not_spend_the_rate_limit_budget`, `::test_admin_check_hashes_even_for_a_wrong_username`.
- **A portal login must not assign a person to a grouped or ignored device.** `devices` has a CHECK forbidding both `user_id` and `group_id`; the update keeps `user_id` unchanged in that case (internal #121). Guarded by `tests/test_captive_portal_server.py::test_a_group_assigned_device_logging_in_does_not_crash`.
- **Both stdlib servers need their 15 s timeouts.** Any LAN device can hold a connection open; without `timeout` an idle connection held a thread forever and enough of them exhausted the process (internal #80). Guarded by `tests/test_captive_portal_server.py::test_portal_and_block_page_handlers_time_out_idle_connections`.
- **`CAPTIVE_PORTAL_DISABLED` isn't passed by `docker-compose.yml`.** Setting it in `.env` alone has no effect; add it to the `dashboard` service's `environment` block.
- **The block-page server only starts with `DASHBOARD_URL` set.** The `optigate.home` name also needs that URL's host to be a plain IPv4 address (`parse_block_page_ip()`): with a hostname the AdGuard rewrite is never pushed, and only the Settings page's household section says why.
- **The `optigate.home` page doesn't show the device's own network name.** `device_bindings.hostname` (mDNS) exists and the Devices page shows it, but `LandingPage` doesn't read it.
- **The HTTPS certificate thread has no visible status.** A missing CA or an `openssl` failure only appears in the dashboard's log; dashboard-tls keeps serving the last good certificate and picks a new one up within 60 s of it being written.
- **`PENDING_LOGIN_NAME` and `adguard/entrypoint.sh`'s `PENDING` must match.** The dashboard can't create the file itself (the directory is AdGuard's), so the entrypoint pre-creates it; a missing file raises instead of writing. Guarded by `tests/test_adguard_config_sync.py::test_sync_raises_when_the_handoff_file_is_missing` and `::test_entrypoint_applies_a_login_written_by_the_dashboard`.
- **Don't hold a database transaction while waiting on sni-router.** `wait_for_apply()` can block a request thread for 6 s, during which an open write would hold SQLite's lock against every other process; `update_admin()` commits first. No test guards this ordering.
- **Host watchers report an existing problem again after every dashboard restart.** Their transition state is in memory by design; the first check counts what it finds as new. Guarded by `tests/test_diagnostic_poller.py::test_a_poller_already_down_when_the_dashboard_starts_is_reported` and `tests/test_host_tuning_status.py::test_drift_already_present_when_the_dashboard_starts_is_reported`.
- **Watcher message wording is a contract with the SPA.** The SPA's Events and Health pages translate these English strings by regex; a reworded message shows untranslated until `spa/src/i18n/diagnosticPatterns.json` is updated. Guarded by `tests/test_diagnostic_patterns.py::test_every_dashboard_side_message_is_recognised_by_the_right_entry`.
- **A new side module must be in the Dockerfile's COPY line.** Guarded by `tests/test_dashboard_dockerfile.py::test_every_local_dashboard_module_that_is_imported_is_copied_into_the_image`; see [overview.md](overview.md#gotchas).
