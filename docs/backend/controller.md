# Controller

The Python control plane of the `interception` compose profile: its startup, main loop, background tasks, what each one reads and writes, how it drives arp-worker, AdGuard Home and sni-router, and how failures surface. Read it before changing anything under `controller/`, or the discovery, DNS-rule and health behavior the interception layer depends on.

**Source:** `controller/` (all 22 modules), `controller/Dockerfile`, `controller/requirements.txt`, the `controller` service in `docker-compose.yml`; the controller-facing parts of `common/identity.py`, `common/system_events.py`, `common/sdnotify.py`, `common/adguard_client.py`, `common/haproxy_admin_client.py`, `common/optigate_rewrite.py`, `common/category_fetch.py`

**Related:** [Interception daemons](../server/interception.md) · [Backend overview](overview.md) · [Common library](common-library.md) · [AdGuard container](../server/adguard.md) · [sni-router](../server/sni-router.md) · [Database schema](../database/schema.md)

## At a glance

- One Python process, `controller/main.py` in container `optigate-controller`, started only by `docker compose --profile interception up -d`. Host networking; runs as root with every capability dropped except `CHOWN` and `DAC_OVERRIDE`.
- It decides, the Go daemons act: it tells `arp-worker` which devices to ARP-poison over a Unix socket (`/run/optigate/arp-worker.sock`) and publishes nftables set membership as JSON in `interception_runtime.desired_policy_json`, which `nftables-manager` polls. It never sends a raw packet and never touches nftables itself.
- Main thread: a reconcile cycle every 5 s (`run_cycle()`): ARP targets to arp-worker, DesiredPolicy to the DB, pipeline health to the DB. A heartbeat thread every 2 s keeps arp-worker's 10 s lease alive.
- Up to 13 more background threads (`PeriodicTask`), each with its own SQLite connection: five discovery sources, MAC-spoof move verification, AdGuard rule sync, sni-router ACL sync, category subscription fetch, YouTube catalogue sync, gateway keepalive, mDNS hostnames, ARP-stall detection.
- AdGuard is driven through one managed block of custom filtering rules between two `! === ... ===` marker lines, plus native filter subscriptions, the SafeSearch master toggle and the `<prefix>.home` DNS rewrite. Custom rules are written only when they change.
- All input comes from the shared SQLite file (`/config/optigate.db`). The dashboard asks for one-off work (Run now, Sync now) by writing a timestamp setting that a loop polls.
- Health lands in `interception_runtime` (`mode`: `running` / `fail_open` / `repair_only`; `sni_router_mode`) for the dashboard Health page; every loop's failures and recoveries land in `system_events` for the Events page.
- Refuses to start without `GATEWAY_IP`/`GATEWAY_MAC`, and exits if arp-worker's socket doesn't answer within 30 s; Docker's `restart: unless-stopped` retries.
- Third-party Python dependencies: `pyroute2` (rtnetlink listener) and `tzdata` only.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Which devices arp-worker poisons | `controller/desired_state.py` `db_backed_desired_state()` | `tests/test_controller_desired_state.py`; the stall detector calls the same function; [interception](../server/interception.md) |
| Which nftables set an IP lands in (classes, pause, lockout, spoof quarantine, bump) | `controller/policy_state.py` `compute_desired_policy()`; `common/policy_class.py` | `tests/test_controller_policy_state.py`; the Go reader `phase3/nftables-manager/internal/dbsource/sqlite.go` if a JSON key changes; [devices and identity](../features/devices-and-identity.md) |
| A new or changed AdGuard rule family | `controller/adguard_sync.py` (a `build_*` function wired into `_sync_custom_rules()`) | `tests/test_controller_adguard_sync.py`; [DNS filtering](../features/dns-filtering.md); [Adding an AdGuard rule family](#adding-an-adguard-rule-family) |
| YouTube DNS rules | `adguard_sync.build_youtube_stage_rules()`, `common/yt_policy.py` `dns_deny_hosts()`, `common/yt_block.py` | `tests/test_controller_yt_dns_rules.py`; [YouTube](../features/youtube.md) |
| YouTube catalogue sync, pruning, quota warnings | `controller/yt_sync.py` | `yt_policy.INT_SETTINGS` for admin-tunable numbers; `tests/test_controller_yt_sync.py`; [YouTube](../features/youtube.md) |
| YouTube live check (streams on air) | `controller/yt_live.py` `LiveCheck` | `tests/test_controller_yt_live.py`; [YouTube](../features/youtube.md#live-streams-gh-171) |
| sni-router pattern lists or relay checks | `controller/sni_router_sync.py` | `sni-router/haproxy.cfg.template` and `sni-router/entrypoint.sh` (list file names, `RELAY_REPLY_MARK`/`RELAY_REPLY_TABLE`); `tests/test_controller_sni_router_sync.py`, `tests/test_sni_router_relay_prerequisites.py`, `tests/test_haproxy_conf_regressions.py`; [sni-router](../server/sni-router.md) |
| The controller↔arp-worker wire protocol | `controller/ipc_client.py` | `phase3/arp-worker/internal/ipc/protocol.go` and `dispatch.go` in the same change (same `PROTOCOL_VERSION`); `tests/test_controller_ipc_client.py`; the Go `ipc` tests |
| Main-loop behavior (reconnect, fail-open threshold, cycle order) | `controller/main.py` `run()`, `run_cycle()` | `tests/test_controller_run_cycle.py`, `tests/test_controller_run_integration.py` |
| Health semantics or a new health column | `controller/health.py` | `common/db.py` `SCHEMA` + `_migrate()`; `dashboard/services/health.py`; `tests/test_controller_health.py`; [schema](../database/schema.md) |
| A new CLI flag or `.env` variable | `controller/main.py` `main()` | `docker-compose.yml` `controller.command`; `.env.example`; [deployment](../server/deployment.md) |
| A new periodic task | new `controller/<name>.py` with a `run_loop()`; wire it in `main.run()` and `main.main()` | new `tests/test_controller_<name>.py`; the task table below; [Adding a periodic task](#adding-a-periodic-task) |
| A new discovery source | new module writing through `common/identity.py` | `device_bindings.source` CHECK in `common/db.py`; [Adding a discovery source](#adding-a-discovery-source) |
| Binding conflicts, auto-created devices, held moves | `common/identity.py` `record_binding()`; `controller/move_verifier.py` | `tests/test_identity_bindings.py`, `tests/test_mac_spoof_guard.py` |
| AdGuard address or credential resolution | `main._resolve_adguard_url()`, `_resolve_adguard_credentials()`, `_current_adguard_credentials()` | `tests/test_controller_adguard_credentials.py` |
| Network sweep cadence or limits | `controller/network_sweep.py` | `dashboard/services/settings.py` (writes its settings); `tests/test_controller_network_sweep.py` |
| ARP-stall detection | `controller/arp_stall_detector.py` | `dashboard/services/health.py` `recent_arp_stall_incidents()`; `tests/test_controller_arp_stall_detector.py` |
| Off-LAN junk cleanup at startup | `main._purge_offlan_discovery_junk()` | `tests/test_controller_offlan_purge.py` |

## Role and placement

| Service | Language | Owns | Talks to |
|---|---|---|---|
| `controller` | Python | Who is intercepted (ARP targets); which nftables set each IP belongs in (DesiredPolicy); device discovery; every AdGuard and sni-router sync; health and event reporting | arp-worker (IPC socket), AdGuard (HTTP admin API), sni-router (HAProxy admin socket), YouTube Data API, category list URLs, the DB |
| `arp-worker` | Go | Forged and answered ARP; live gateway verification; target safety checks; corrective restore; the lease | One controller connection at a time, peer uid checked with `SO_PEERCRED` |
| `nftables-manager` | Go | The `optigate` nft table and its sets, built from `desired_policy_json`; unseen-sender nudges; DNS-pinning data | The DB only |

The Go side is documented in [interception](../server/interception.md); enabling the profile on a real LAN is the [G1 runbook](../server/g1-runbook.md).

### Container

| Aspect | Value | Why |
|---|---|---|
| Build | `controller/Dockerfile`, context = repo root; `python:3.12-slim` plus `iproute2` | `discovery.py` runs `ip -4 neigh show`; `sni_router_sync.py` runs `ip rule show` |
| Python packages | `pyroute2>=0.7`, `tzdata>=2024.1` | netlink message parsing; zoneinfo data for schedule evaluation (`common/schedule_eval.py`) |
| Layout | `common/*.py` and `controller/*.py` flat-copied into `/app` | bare imports (`import db`); `main.py` adds `../common` to `sys.path` only in a repo checkout |
| Entrypoint | `python3 main.py` plus the compose `command:` flags | |
| Network | `network_mode: host` | AdGuard's API is loopback-bound; the neighbour table, `route_localnet` and policy rules read must be the host's |
| User and capabilities | root; `cap_drop: ALL`, `cap_add: CHOWN, DAC_OVERRIDE`; `no-new-privileges` | uid 0 is what arp-worker's `-controller-uid` (`CONTROLLER_UID`, default 0) accepts; `DAC_OVERRIDE` writes the DB and sni-router's list files (owned by the dashboard's uid 13); `CHOWN` lets SQLite give the `-wal`/`-shm` files it creates to uid 13; every probe is plain UDP, so no `NET_RAW` (internal #83) |
| Volumes | `optigate_config:/config` (DB); `optigate_sni_router:/config/sni_router` (ACL files); `optigate_run:/run/optigate` (arp-worker socket, shared with arp-worker only, internal #92); `optigate_sni_router_run:/run/sni-router` (HAProxy admin socket, shared with sni-router only) | |
| `depends_on` | `proxy`, `adguard`, `arp-worker`, `sni-router` | start order only; readiness is waited for in-process |
| Restart | `unless-stopped` | the fallback for a failed start |

## Configuration

### Environment variables

The process reads no OptiGate variable itself: compose interpolates `.env` into `command:` flags. (`common/sdnotify.py` reads `NOTIFY_SOCKET`/`WATCHDOG_USEC`; `common/db.py` reads `OG_DB_PATH`, which `--db-path` overrides.)

| `.env` variable | Becomes | Meaning | Compose default | When empty |
|---|---|---|---|---|
| `GATEWAY_IP` | `--gateway-ip` | the LAN router's IPv4 address | none | `main()` exits: "--db-path requires --gateway-ip and --gateway-mac" |
| `GATEWAY_MAC` | `--gateway-mac` | the router's MAC | none | same |
| `ARP_WORKER_IFACE` | `--lan-iface` | the LAN interface; discovery ignores neighbours on any other interface (Docker bridges) | none | no interface filter; arp-worker itself refuses to start, so the controller exits after its 30 s socket wait |
| `ADGUARD_URL` | `--adguard-url` | AdGuard control API | `http://127.0.0.1:3000` | — (the `adguard_url` setting wins when set) |
| `DASHBOARD_URL` | `--dashboard-url` | its host, when a literal IPv4, is the block-page IP | none | deny rules carry no `$dnsrewrite`; no `<prefix>.home` rewrite |
| `CONTROLLER_UID` | arp-worker's `-controller-uid` | the only uid arp-worker accepts | `0` | — |

The full `.env` reference is in [deployment](../server/deployment.md).

### Command-line flags

Compose passes `--socket`, `--db-path=/config/optigate.db`, `--gateway-ip`, `--gateway-mac`, `--lan-iface`, `--full-duplex`, `--adguard-url` and `--dashboard-url`; everything else runs at its default.

| Flag | Default | Effect |
|---|---|---|
| `--socket` | `/run/optigate/arp-worker.sock` | arp-worker IPC socket |
| `--heartbeat-interval` | `2.0` | seconds between heartbeats |
| `--poll-interval` | `5.0` | seconds between reconcile cycles |
| `--worker-ready-timeout` | `30.0` | startup wait for the socket (`readiness.wait_for_worker`) |
| `--adguard-ready-timeout` | `30.0` | best-effort startup wait for AdGuard |
| `--db-path` | none | real desired-state source, health and policy writes, and every background loop; needs both gateway flags. Without it `placeholder_desired_state()` raises every cycle |
| `--gateway-ip`, `--gateway-mac` | none | the gateway `Target`; `--gateway-ip` also starts the gateway keepalive |
| `--full-duplex` | off (compose sets it) | also poison the gateway's view of each device |
| `--lan-iface` | `""` | neighbour-discovery interface filter |
| `--discovery-interval` / `--no-discovery` | `30.0` | `ip neigh` snapshot loop |
| `--no-rtnetlink` | — | turn off the live netlink listener |
| `--adguard-url` | none | enables the AdGuard loops (a password is also needed) |
| `--adguard-username`, `--adguard-password` | none | overrides for tests and manual runs; required only without `--db-path` |
| `--adguard-interval` | `30.0` | AdGuard sync |
| `--adguard-discovery-interval` / `--no-adguard-discovery` | `60.0` | query-log correlation |
| `--sni-router-interval` / `--no-sni-router-sync` | `30.0` | sni-router sync |
| `--active-scan-interval` / `--no-active-scan` | `60.0` | active scan; also switches the move verifier |
| `--active-scan-stale-after` | `300.0` | binding age before it is nudged |
| `--active-scan-limit` | `5` | nudges per cycle |
| `--category-fetch-interval` / `--no-category-fetch` | `86400.0` | category subscription refresh |
| `--no-network-sweep` | — | process-level off switch; cadence is a setting |
| `--no-youtube-sync` | — | process-level off switch; cadence is a setting |
| `--mdns-lookup-interval` / `--no-mdns-lookup` | `120.0` | mDNS hostname lookup |
| `--mdns-lookup-limit` | `5` | devices probed per cycle |
| `--arp-stall-check-interval` / `--no-arp-stall-detector` | `10.0` | stall checks |
| `--arp-stall-threshold-seconds` | `60.0` | unchanged-counter time before an incident opens |
| `--dashboard-url` | none | block-page IP source (`optigate_rewrite.parse_block_page_ip()`) |

### Refusing to start and degraded starts

- `--db-path` without both gateway flags: argparse error, exit status 2. No default exists on purpose: starting to ARP-spoof a LAN must be a human decision.
- `--adguard-url` without `--db-path` and without both credential flags: argparse error.
- arp-worker's socket not answering within `--worker-ready-timeout`: `readiness.wait_for_worker()` re-raises the last `OSError` (`FileNotFoundError`, `ConnectionRefusedError`), the process exits, Docker restarts it.
- No AdGuard password (no flag and an empty `adguard_password` setting): every AdGuard loop is skipped, including sni-router's ECH check; a warning is logged and an `adguard_sync` error event says why. Set the password in Settings, then restart the controller.
- AdGuard unreachable at start: waits up to 30 s, then starts the loops anyway; they retry on their own schedule.

## Startup sequence

1. `main()` parses flags, configures logging and validates the combinations above.
2. `_build_db_backed_provider()` sets `db.DB_PATH`, opens the main-thread connection, runs the full `db.init_db()` (schema and migrations), and builds the gateway `Target` and the desired-state closure.
3. `_purge_offlan_discovery_junk()` deletes device rows whose every binding is outside `local_network` and that carry no admin intent (no label, user, group, ignore, quarantine, bypass-login, completed login, bump or device grant). No-op while `local_network` is empty.
4. It decides which loops to start (see [Background tasks](#background-tasks)), resolves the AdGuard URL (the `adguard_url` setting wins over the flag, internal #87) and credentials (flags win, else the `adguard_username`/`adguard_password` settings), and installs `adguard_client.set_credential_source(_current_adguard_credentials)` so every AdGuard call re-reads the DB credential (internal #81).
5. `run()` calls `readiness.wait_for_worker()` (retry every 0.5 s, 5 s connect timeout), registers SIGTERM/SIGINT handlers, starts the heartbeat pacer, then each enabled task in this order: discovery, rtnetlink, `readiness.wait_for_adguard()` (polls `GET /control/filtering/status` every 1 s up to 30 s, never raises) then adguard_sync, adguard_discovery, sni_router_sync, move_verifier, active_scan, category_fetch, network_sweep, yt_sync, gateway_keepalive, mdns_lookup, arp_stall_detector.
6. `sdnotify.ready()`, then the main loop. Under Docker there is no `NOTIFY_SOCKET`, so `ready()` and the per-heartbeat `watchdog()` are no-ops; they exist for a systemd `Type=notify` unit, which the repo doesn't ship for the controller.

Each background task opens its own connection on its own thread and calls `db.init_db_once()`, which skips the migration pass when this process already ran it on the same file and `PRAGMA schema_version` is unchanged; a dozen concurrent migration passes used to time out on the write lock at every start (`tests/test_db_init_once.py`). `common/category_fetch.py`'s `run_loop()` still calls the full `db.init_db()`.

## The main loop

```text
 main thread, every --poll-interval (5 s)               heartbeat-pacer thread, every 2 s
 ----------------------------------------               ---------------------------------
 heartbeat_worker_dead set? -> _reconnect()             heartbeat(seq) ---------------> arp-worker
 else run_cycle():                                      <- heartbeat_ack: sent_counters,
   desired = db_backed_desired_state(conn, gw)              consecutive_send_failures
   gen = reconcile(applied, desired)                    store both in arp_send_health
   gen? replace_targets ------------------------------>  sdnotify.watchdog()
        <- generation_applied                           on WorkerConnectionError:
   write_desired_policy(compute_desired_policy())  ->DB      set heartbeat_worker_dead
   report_healthy / report_fail_open (send failures) ->DB  on fault entering_repair_only_mode:
 queued repair_only reason? report_repair_only()  ->DB       queue the reason for the main thread
                                                        any failure: controller_heartbeat event
 nftables-manager polls interception_runtime.desired_policy_json (NFTABLES_POLL_INTERVAL, 5 s)
```

`run_cycle()` in order:

1. `desired_state_provider()` builds a `DesiredState(gateway, targets, full_duplex)`.
2. `reconcile(applied, desired)` returns the next generation number, or `None` when nothing changed.
3. For a new generation, `client.replace_targets(...)`. `resolution_failures` (IPs arp-worker refused: the gateway, itself, broadcast, multicast, off-subnet, non-unicast MACs) are logged; `applied` becomes the new `AppliedState`.
4. `compute_desired_policy(conn, exclude_ips={gateway IP})` and `write_desired_policy()`, every cycle, changed or not.
5. `report_fail_open(..., applied_generation=...)` when the last heartbeat reported `consecutive_send_failures >= ARP_SEND_FAILURE_THRESHOLD` (3), else `report_healthy(applied generation or 0)`.

Errors inside a cycle:

| Raised | Handling |
|---|---|
| `WorkerConnectionError` | propagates to `run()`, whose `_reconnect()` writes `fail_open` ("worker connection lost: ..."), closes the client and tries one `WorkerClient.connect()`; on success `applied = None`, so the next cycle re-sends from generation 1 to what may be a brand-new worker process. A failed attempt is retried on the next loop iteration |
| `WorkerError` with `action == "entering_repair_only_mode"` | `report_repair_only()` (amber badge: the worker already restored ARP itself) |
| any other `WorkerError` (e.g. `generation_rejected`) | `report_fail_open(reason)`; `applied` is left unchanged, so the same generation is re-sent next cycle (internal #36) |
| anything else (a DB error, a bug) | `report_fail_open(str(exc))` |

The steps after the failing one are skipped for that cycle, the DesiredPolicy write included. Only the main thread writes `mode`/`fail_open_reason`: the heartbeat thread signals through `heartbeat_worker_dead` (a `threading.Event`) and `heartbeat_repair_only` (a dict), and the loop performs the write.

### Heartbeat and lease

`lease.HeartbeatPacer` (a `PeriodicTask` named `heartbeat-pacer`) sends `heartbeat` every 2 s. arp-worker's lease is its poison interval (2 s) times `-lease-missed-cycles` (5): after 10 s without a heartbeat it sends one corrective ARP round, stops poisoning, sends an unsolicited `lease_expired` fault and closes the connection (internal #47). It resumes only on a fresh `replace_targets`, which the controller sends after reconnecting with `applied` reset. Each heartbeat ack also carries the per-target `sent_counters` the stall detector reads.

With an unchanged desired state `run_cycle()` never talks to the worker, so the heartbeat is the only thing that notices a dead worker. A heartbeat can race `_reconnect()` and hit the client being replaced; that raises, is logged, and the next heartbeat uses the new client.

### Shutdown

SIGTERM or SIGINT sets a flag; the loop exits after its current sleep. The `finally` block stops the heartbeat pacer first, then every task (`stop()` joins for up to `interval × 5 + 1` s, so an in-flight cycle finishes), then sends `shutdown` with reason `controller_requested` (no reply awaited; arp-worker sends a corrective ARP round and stops poisoning) and closes the socket. Docker's default 10 s stop grace can kill the process before `shutdown` is sent when a task is mid-cycle; arp-worker's lease then restores ARP 10 s after the last heartbeat.

## Background tasks

Every task is started from `main.run()` only when `--db-path` is set (the gateway keepalive needs only `--gateway-ip`). Each gets `on_error`/`on_success` from `run()._events(source, message)`: a log warning plus `system_events.failure_recovery_callbacks(source)`.

| Task (thread) | Module · entry | Extra start condition | Cadence | Reads | Writes | Events source |
|---|---|---|---|---|---|---|
| Neighbour snapshot (`discovery-snapshot`) | `discovery.run_loop` → `snapshot_once()` | not `--no-discovery` | 30 s | `ip -4 neigh show` | `device_bindings`, `devices`, `network_events` (via `identity.record_binding`, source `snapshot`) | `discovery` |
| Netlink listener (`rtnetlink-listener`) | `rtnetlink_listener.run_loop` → `RtnetlinkListener` | not `--no-rtnetlink` | continuous; 1 s poll, 5 s retry after a failure | kernel `RTM_NEWNEIGH` | same, source `rtnetlink` | `rtnetlink_listener` (errors only) |
| AdGuard sync (`adguard-sync`) | `adguard_sync.run_loop` → `sync_once()` | `--adguard-url` and a password | 30 s | policy tables, `access_log`, settings | AdGuard custom rules, filters, SafeSearch, rewrites; setting `optigate_rewrite_managed` | `adguard_sync` |
| Query-log correlation (`adguard-discovery`) | `adguard_discovery.run_loop` → `correlate_once()` | same, not `--no-adguard-discovery` | 60 s | AdGuard `/control/querylog?limit=100` | `device_bindings.last_seen_at`, `.source` | `adguard_discovery` |
| sni-router sync (`sni-router-sync`) | `sni_router_sync.run_loop` → `sync_once()` | not `--no-sni-router-sync` | 30 s | `domains`, HAProxy, host `route_localnet` and `ip rule`, AdGuard rules | HAProxy ACLs, `/config/sni_router/*.lst`, `interception_runtime.sni_router_*`, settings `sni_router_*` | `sni_router_sync`, `sni_router_ech_check`, `sni_router_relay` |
| Move verifier (`move-verifier`) | `move_verifier.run_loop` → `check_once()` | the active scan is on | 10 s (fixed) | `binding_move_checks`, `device_bindings` | `binding_move_checks`, `spoof_quarantine`, bindings | `move_verifier`, `mac_spoof` |
| Active scan (`active-scan`) | `active_scan.run_loop` → `scan_once()` | not `--no-active-scan` | 60 s | stale active bindings | nothing (UDP nudges) | `active_scan` |
| Category fetch (`category-fetch`) | `category_fetch.run_loop` (common) → `sync_all_categories()` | not `--no-category-fetch` | 24 h | `categories.subscription_url` over HTTP | `category_domains`, `categories.last_synced_at`, `.last_subscription_hash` | `category_fetch` |
| Network sweep (`network-sweep`) | `network_sweep.run_loop` | not `--no-network-sweep` | checks every 30 s; sweeps every `network_sweep_interval_minutes` (60) or on Run now | `local_network`, sweep settings | settings `network_sweep_last_run_at`, `network_sweep_last_host_count` | `network_sweep` |
| YouTube sync (`yt-sync`) | `yt_sync.run_loop` | not `--no-youtube-sync` | checks every 300 s; syncs every `yt_sync_interval_hours` (3) or on Sync now | `yt_*` tables, YouTube Data API | `yt_videos`, `yt_channels`, `yt_api_calls`, YouTube settings; prunes | `yt_sync`, `yt_quota` |
| YouTube live check (`yt-live`) | `LiveCheck.run_loop` | same as `yt-sync` | checks every 60 s; runs every 15 min, or after 5 min when the Watch page asks | streaming channels with live streams on | `yt_videos` (`live_state`), `yt_channel_live`, `yt_live_checked_at` | `yt_live` |
| Gateway keepalive (`gateway-keepalive`) | `gateway_keepalive.run_loop` | `--gateway-ip` given | 20 s | — | nothing (a UDP nudge to the gateway) | `gateway_keepalive` |
| mDNS lookup (`mdns-lookup`) | `mdns_lookup.run_loop` → `lookup_once()` | not `--no-mdns-lookup` | 120 s, 5 devices | devices awaiting login | `device_bindings.hostname` | `mdns_lookup` |
| ARP-stall detector (`arp-stall-detector`) | `arp_stall_detector.run_loop` → `check_once()` | not `--no-arp-stall-detector` | 10 s | heartbeat `sent_counters`, desired targets, `arp_stall_detector_enabled` | `arp_stall_incidents` | `arp_stall_detector`, `arp_stall` |

### The PeriodicTask contract

`controller/periodic.py` `PeriodicTask(interval, task, on_error=None, on_success=None, on_stop=None, *, thread_name)` is the shared thread primitive (`HeartbeatPacer` is a thin subclass):

- Runs `task()` immediately on `start()`, then every `interval`, so a 24 h task still runs at startup.
- A raising `task` is reported to `on_error` and the loop keeps ticking; `on_success` fires after every non-raising cycle (`failure_recovery_callbacks()` turns that into one `recovery` row after a failure streak).
- `on_error`, `on_success` and `on_stop` are each wrapped by `_safe_report()`: a callback that raises (typically "database is locked" while writing an event) is logged and swallowed, never killing the thread.
- `on_stop` runs exactly once on the task's own thread at exit, the place to close a thread-affine connection (`RtnetlinkListener._close_conn()`).
- `stop_requested` lets a task with its own inner loop (the netlink listener) cooperate with shutdown.
- The interval is fixed at construction. Loops whose cadence is an admin setting (`network_sweep`, `yt_sync`) tick on a short fixed interval and decide inside `task()` whether work is due, so a settings change applies without a restart.

## Policy computation

### ARP targets

`desired_state.db_backed_desired_state(conn, gateway, full_duplex)`:

- Every active `device_bindings` row, LEFT JOINed to `devices` and `groups`, minus rows whose device or group has `ignored = 1`. `is_authenticated` plays no part: interception scope and policy are separate axes.
- One target per MAC, its most recently seen active binding.
- Orphaned bindings (device deleted, `device_id` NULL via `ON DELETE SET NULL`) stay targets.
- Plus every `spoof_quarantine` IP not already a target, so the quarantine has traffic to drop.
- The gateway's own binding is not filtered here. arp-worker's `ValidateTargets` refuses it (reason `is_gateway`) along with self, broadcast, multicast and off-subnet addresses, and lists it in `resolution_failures`.

### Generations

`reconcile.reconcile(applied, desired)` returns `1` when nothing has been applied on this connection, `None` when the gateway, the order-insensitive set of `(ip, mac)` pairs (`DesiredState.target_key()`) and `full_duplex` all match the last applied state, and `applied.generation + 1` otherwise. A needless generation switch would interrupt arp-worker's corrective-restore bookkeeping.

### DesiredPolicy for nftables-manager

`policy_state.compute_desired_policy(conn, now=None, exclude_ips=frozenset())` returns sorted IPv4 lists under the keys `authenticated`, `unauthenticated`, `bypass`, `quarantine` (the four mutually exclusive classes, `policy_class.to_set_name()`) and `bump` (orthogonal). `write_desired_policy()` upserts it as JSON into `interception_runtime.desired_policy_json` (singleton row 1, created on first write). nftables-manager reads it read-only (`ReadDesiredPolicy()` in `phase3/nftables-manager/internal/dbsource/sqlite.go`); a NULL column means "not computed yet", which it does not treat as an empty policy.

Per active binding (LEFT JOIN `devices`, `groups`, `users`):

| Step | Rule | Set |
|---|---|---|
| Base class | `classify_device(row, group_ignored)`: device or group `ignored` → BYPASS; `quarantined_at` → QUARANTINE; `is_authenticated`, or `bypass_login` on the device or its group (skip-login) → AUTHENTICATED; else PREAUTH | `bypass` / `quarantine` / `authenticated` / `unauthenticated` |
| Pause and lockout overlay | unless BYPASS: a whole-house pause (`household_paused_at` set, except the device id in `household_pause_exempt_device_id`), the person's `users.paused_at`, or an active `lockout_all` schedule targeting the device (`schedule_eval.is_full_lockout_active()`, override- and fallback-aware) → QUARANTINE | `quarantine` |
| Bump | final class AUTHENTICATED and `bump_eligible()` (`bump_enabled` and AUTHENTICATED) | also `bump` |
| Gateway | IPs in `exclude_ips` (the gateway, from `run_cycle()`) | none |
| MAC spoofing | IPs in `spoof_quarantine` are removed from every set | `quarantine` only |

The overlay never writes `devices.quarantined_at`: a manual quarantine and a pause or bedtime lockout stay independent, and the overlay vanishes the moment its cause does. An orphaned binding classifies as PREAUTH. The nft side of these sets is in [interception](../server/interception.md); the person-level view is [devices and identity](../features/devices-and-identity.md).

## IPC to arp-worker

`controller/ipc_client.py` mirrors `phase3/arp-worker/internal/ipc/protocol.go`: one JSON object per line over an `AF_UNIX` stream socket, every message carrying `"v": 1` (`PROTOCOL_VERSION`). The server side (one connection at a time, `SO_PEERCRED` uid check, dispatch, `Notify()`) is in [interception](../server/interception.md).

| Direction | `op` | Fields | Controller side |
|---|---|---|---|
| controller → worker | `replace_targets` | `generation`, `gateway {ip, mac}`, `targets [{ip, mac}]`, `full_duplex` | `WorkerClient.replace_targets()`; expects `generation_applied` |
| worker → controller | `generation_applied` | `generation`, `target_count`, `resolution_failures` (IP strings) | `GenerationApplied` |
| controller → worker | `heartbeat` | `sequence` | `WorkerClient.heartbeat()`; expects `heartbeat_ack` |
| worker → controller | `heartbeat_ack` | `sequence`, `sent_counters {ip: count}`, `consecutive_send_failures` | `HeartbeatAck` |
| controller → worker | `shutdown` | `reason` | `WorkerClient.shutdown()`; sends without waiting for a reply |
| worker → controller | `fault` | `reason`, `action` | raised as `WorkerError(reason=..., action=...)` |

| Fault `reason` | `action` | When | Controller reaction |
|---|---|---|---|
| `lease_expired` | `entering_repair_only_mode` | unsolicited, after 10 s without a heartbeat; the worker then closes the connection | `repair_only`, then reconnect and re-send |
| `gateway_malformed`, `gateway_unverified` | `generation_rejected` | a `replace_targets` whose gateway can't be parsed, or doesn't match a live ARP exchange | `fail_open` with the reason; the generation is not recorded and is re-sent next cycle |
| `malformed_json`, `unsupported_version`, `malformed_replace_targets`, `malformed_heartbeat`, `malformed_shutdown`, `unknown_op` | `connection_closed` | protocol error; the worker closes the connection | `fail_open`, then a connection error and reconnect |

- **Errors.** `WorkerConnectionError` (a subclass of `WorkerError`) means the socket itself failed: a send or recv `OSError`, a timeout, or EOF before a full frame. `run()` reconnects. A plain `WorkerError` means a healthy connection carried a fault, a wrong `v` or an unexpected `op`.
- **Timeouts.** `WorkerClient.connect(path, timeout=5.0)` sets a 5 s socket timeout that applies to every later send and recv.
- **Concurrency.** Each request holds `WorkerClient._lock` for its whole send-then-read, so the heartbeat thread and the main thread never interleave frames; `close()` takes the same lock so a socket is never closed under a blocked `recv()`.
- **Versioning.** A version change means changing both files and `PROTOCOL_VERSION` together; the worker refuses any other version with `unsupported_version`.

## Discovery

| Source | Module | Detects | Writes | Cadence | Limits |
|---|---|---|---|---|---|
| Live neighbour events | `rtnetlink_listener.py` | `RTM_NEWNEIGH`, `AF_INET`, a trusted NUD state, on the `--lan-iface` ifindex | `record_binding(source="rtnetlink")`; confirmed when REACHABLE, NOARP or PERMANENT | as events arrive | ignores `RTM_DELNEIGH`, `AF_BRIDGE` FDB noise and IPv6; the ifindex is re-resolved per socket |
| Neighbour snapshot | `discovery.py` | `ip -4 neigh show` lines with an `lladdr` and a trusted state (`_TRUSTED_STATES`) on `--lan-iface` | `record_binding(source="snapshot")`; STALE, DELAY and PROBE are unconfirmed (internal #61) | 30 s | IPv4 only (internal #96) |
| Query-log correlation | `adguard_discovery.py` | IPs that made DNS queries | `identity.touch_binding_by_ip()`: newer `last_seen_at` and `source='adguard'` on an existing active binding; never creates one (DNS carries no MAC) | 60 s | 100 newest entries; never moves `last_seen_at` backward |
| Active scan | `active_scan.py` | nothing itself: one empty UDP datagram to port 39999 of each active binding older than 300 s, oldest first, makes the kernel ARP it | nothing; the two sources above record the result | 60 s | 5 per cycle |
| Network sweep | `network_sweep.py` | nothing itself: the same nudge to every host address in `local_network` | sweep status settings | `network_sweep_interval_minutes` (default 60), Run now | 4096 addresses max; unparseable CIDRs skipped; nothing while `local_network` is empty |
| mDNS hostnames | `mdns_lookup.py` | a reverse-PTR answer from the device itself (query to `224.0.0.251:5353` with the QU bit, so the reply is unicast) | `device_bindings.hostname`, display only | 120 s | 5 devices per cycle, 1 s each; replies from any other source IP ignored; compression-pointer loops capped (`_MAX_NAME_JUMPS`) |
| Gateway keepalive | `gateway_keepalive.py` | keeps the kernel's own neighbour entry for the gateway resolved, which forwarding for every intercepted device depends on | nothing | 20 s | — |
| Move verifier | `move_verifier.py` | whether a held Ignore/Bypass device's old IP still answers | binding move or `spoof_quarantine` | 10 s | 60 s settle, 10 s answer window |

nftables-manager adds one more nudge source (internal #131): LAN senders that are in no set (typically a device that just changed IP) are nudged so the netlink listener records the move within seconds. See [interception](../server/interception.md).

### How bindings are written

Every binding-creating source funnels through `common/identity.py` `record_binding(conn, mac, ip, source, confirmed=..., allow_held_move=...)`, one `BEGIN IMMEDIATE` transaction:

- An IP outside `local_network` is dropped (no check while the setting is empty).
- A repeated `(mac, ip)` only refreshes `last_seen_at` (and `last_confirmed_at` when confirmed); an orphaned binding re-links to the device with its MAC.
- An unconfirmed sighting never takes an IP or a MAC away from another active binding.
- An IP now seen with a new MAC, or a MAC seen at a new IP, deactivates the old row and logs `network_events` `ip_reassigned` / `ip_changed`; a move also writes a `device_discovery` info event.
- A confirmed move of an Ignore or Bypass device's MAC (the device's or its group's `ignored`/`bypass_login`) while it still holds another IP is held in `binding_move_checks` instead (internal #39).
- A MAC never seen before gets an auto-created PREAUTH `devices` row (`is_authenticated = 0`) and a "New device discovered" `device_discovery` event.

The model behind this (bindings, auto-creation, enrollment) is in [devices and identity](../features/devices-and-identity.md).

### Held moves and spoof quarantine

`move_verifier.check_once()` advances each `binding_move_checks` row:

1. `SETTLE_SECONDS` (60 s) after detection it nudges the old IP and stamps `nudged_at`; the kernel keeps a moved device's old entry REACHABLE for up to ~45 s.
2. `ANSWER_SECONDS` (10 s) later: if the old binding's `last_confirmed_at` is newer than the nudge, both addresses answer with one MAC, so the new IP goes into `spoof_quarantine` and a `mac_spoof` error event is logged (the admin clears it on the Devices page). Otherwise the move is applied with `record_binding(..., source="active_scan", allow_held_move=True)`.

With the 10 s loop, a genuine move of such a device takes 70–90 s, during which the new IP is not intercepted. A copy of the MAC used while the real device is offline can't be detected; see [security](../security/overview.md).

## AdGuard sync

### One sync cycle

`adguard_sync.sync_once()` runs four independent steps; each runs even if an earlier one failed, and the first error is re-raised at the end so the loop records the cycle as failed (internal #51):

1. `_sync_custom_rules()`: the managed custom-rule block.
2. `sync_category_subscriptions()`: AdGuard native filter lists for large categories.
3. `sync_safesearch()`: the SafeSearch master toggle.
4. `sync_optigate_rewrite()` (`common/optigate_rewrite.py`): the `<prefix>.home` DNS rewrite. The dashboard pushes it directly too, so it works without the interception profile.

The AdGuard container and its own config are in [AdGuard](../server/adguard.md); what each rule means for a household is in [DNS filtering](../features/dns-filtering.md).

### The managed block

```text
...rules an admin added in AdGuard's own UI, kept as they are...
! === optigate managed rules -- do not edit below this line, see docs/security/overview.md ===
<merged managed rules>
! === end optigate managed rules ===
```

`_sync_custom_rules()`:

1. `_fetch_eligible_devices()` once: every active binding's device (LEFT JOIN, orphans included) that `classify_device()` doesn't put in BYPASS, ordered by IP, with `user_youtube_stage`. A device with no active binding has no IP and is covered by no `$client=` rule.
2. `_load_allowlist_by_pattern()` once: `adguard_allowlist` keyed by `matching.normalize_domain_pattern()`.
3. Concatenate the builders below, then `_merge_duplicate_domain_rules()`.
4. Read AdGuard's current list (`adguard_client.get_custom_rules()`), remove the previous block (`_strip_managed_block()`; a begin marker with no end marker drops everything after it) and append the new block.
5. Write it (`set_custom_rules()`, a full replace) only when it differs from what AdGuard holds.

### Rule families

| Builder | Source rows | Applies to | Notes |
|---|---|---|---|
| `build_rules()`: bump hard-deny | `domains.mode='bump'`, except `yt_policy.EMBED_DOMAIN_PATTERN` | eligible devices that are not both `bump_eligible()` and granted the domain (`matching.device_domain_reason()`: `is_global`, user, group or device grant) | a bump domain may resolve only where tcp/443 goes through Squid (internal #41) |
| `build_splice_deny_rules()` | `domains.mode='splice'` | eligible devices without a grant | `trusted` domains and domains with no row get nothing (default allow) |
| `build_category_deny_rules()`, deny side | categories with 1–5000 `category_domains` rows (`matching.MAX_SCOPED_CATEGORY_DOMAINS`), minus `category_overrides` | devices the category applies to now: assigned (`category_applies_to_device()`) or through an active non-`lockout_all` schedule (`schedule_eval.schedule_is_active_for_device()` + `matching.schedule_applies_to_device()`), minus excepted devices | excepted = granted the pattern's own `domains` row when it has one (internal #45), else a matching `adguard_allowlist` entry; unscoped rule when the set is every eligible device |
| `_native_block_allow_rules()`, category allow side | hosts logged with reason `dns_native_filter_deny` in `access_log` in the last 30 days (at most 2000), under a pattern of an assigned category without a `domains` row | devices that no active category covering the host denies | exact-host `@@` rules; never SafeSearch engines, YouTube or DoH hosts (`_NEVER_AUTO_ALLOW`) (internal #38) |
| `build_youtube_stage_rules()` | only while `yt_enabled` is `1`; devices whose person has `users.youtube_stage='curated'` | grouped by `yt_policy.dns_deny_hosts()`: YouTube's three site names, plus the embed host when the device isn't bump-eligible or `yt_block.youtube_blocked_now()` | plus `_embed_safesearch_exempt_rule()` for devices allowed to play; never a YouTube Kids host |
| `build_anti_doh_rules()` | fixed `_DOH_CANARY_DOMAINS` and `_DOH_PROVIDER_DOMAINS` | everyone | unscoped deny, no `$dnsrewrite`; always present, so a healthy block is never empty |
| `build_ech_strip_rules()` | every `mode='bump'` domain | bump-eligible devices granted the domain | withholds only the HTTPS/SVCB record, so Encrypted Client Hello can't hide the SNI from Squid |
| `build_adguard_allow_rules()` | `adguard_allowlist` rows whose pattern has no `domains` row | devices `matching.device_allowlist_reason()` authorizes | the one way past AdGuard's own native lists; unscoped when every eligible device qualifies |

Rule shapes (`P` = a stored pattern, `B` = the block-page IP, `IPS` = `$client=` IPs joined with `|`):

```text
/(?i)(?:^|\.)(?:P)$/$client=IPS                            deny, scoped
/(?i)(?:^|\.)(?:P)$/$client=IPS,dnsrewrite=NOERROR;A;B     deny, scoped, answer points at the block page
/(?i)(?:^|\.)(?:P)$/  or  .../$dnsrewrite=NOERROR;A;B      deny, every eligible device
/(?i)(?:^|\.)(?:P)$/$client=IPS,dnstype=HTTPS              ECH strip
@@/(?i)(?:^|\.)(?:P)$/[$client=IPS]                        Always Allow entry
@@/(?i)^host\.example$/[$client=IPS]                       exact-host allow (category allow side)
/(?i)^(?:youtube\.com|www\.youtube\.com|...)$/$client=IPS[,dnsrewrite=NOERROR;A;B]   YouTube stage deny (exact hosts)
@@/(?i)^www\.youtube\-nocookie\.com$/$client=IPS,dnstype=A|AAAA   embed host skips safe search
```

The body is `matching.domain_suffix_regex_body()`, the same anchoring Squid's helpers and sni-router use, prefixed with RE2's `(?i)`. `B` comes from `optigate_rewrite.parse_block_page_ip(--dashboard-url)` (a literal IPv4 host only) and is served by `dashboard/block_page_server.py` on port 80 ([side services](../dashboard/side-services.md)).

`_merge_duplicate_domain_rules()` groups rules by `(is_allow, body, trailing modifier)` and unions their `$client=` lists in first-seen order; an unscoped member wins the group. AdGuard applies neither of two custom rules that share one regex body, so a bump domain that is also in a category list would otherwise be enforced for nobody. A deny and an ECH strip, or an allow and a deny, for the same body stay separate. `_split_rule()`/`_rebuild_rule()` parse rule strings for this, which assumes no `/` inside the body and `$client=` as the first modifier.

### What is not an AdGuard rule

- Pause (person or whole house), `lockout_all` schedules and manual quarantine are enforced by nftables dropping traffic (the QUARANTINE overlay in `policy_state.py`), not at DNS; `lockout_all` schedules never gate categories here.
- Global Allow groups (`common/allowlist_groups.py`) need no controller code: a group's scope is written through to each member's per-entry rows, which is what `device_allowlist_reason()` reads.
- Schedule overrides and fallback schedules apply through `schedule_eval.schedule_is_active_for_device()`: an active override makes only its own schedule active for that target, and a fallback schedule is active only while none of the target's regular schedules is.

### Native filter subscriptions

`sync_category_subscriptions()` handles categories with a `subscription_url` and more than 5000 domains as AdGuard native filter lists, since `$client=`-scoping lists that large is unworkable in AdGuard. A list is enabled when `categories.is_global` is set, or while an `is_global`, non-`lockout_all` schedule that gates it is inside a window (the bare `schedule_is_active()` clock check: no single device to evaluate overrides against). A missing list is added (`add_filter_url()`, then disabled if it shouldn't be on); a list whose `enabled` disagrees is toggled (`set_filter_url_enabled()`); none is ever removed. The dashboard keeps such categories `is_global`-only, because per-person scoping can't be enforced here.

### SafeSearch and the optigate.home rewrite

- `sync_safesearch()` reads AdGuard's SafeSearch config, and when its `enabled` differs from the `safesearch_enabled` setting (default `0`) writes it back with only that field changed; the per-engine booleans an admin set in AdGuard's UI are kept.
- `sync_optigate_rewrite()` runs only with a block-page IP. It keeps exactly one rewrite `<optigate_hostname_prefix>.home → B`, deleting only an entry for that hostname that points elsewhere or the pair it added last time (setting `optigate_rewrite_managed`, internal #60); an admin's other `.home` rewrites are untouched.

### Failure handling

- AdGuard unreachable, rejecting the credential (HTTP 401), or answering malformed: `AdGuardError`, an `adguard_sync` error event, and the rules already in AdGuard stay in force. This is not fully fail-closed: rules name devices by IP, so a device that changes IP or logs in while syncs fail is covered by no rule until one succeeds.
- A fresh AdGuard reports `user_rules: null`; that one shape counts as an empty list. A missing key or a non-object response raises rather than risk a full replace that would discard an admin's rules.
- Responses over 16 MiB (`adguard_client.MAX_RESPONSE_BYTES`) are refused rather than parsed truncated.
- AdGuard recompiles its whole rule engine on every `set_rules`, and a query inside that window can resolve a denied domain that the client then caches; that is why an unchanged block is never written.

## sni-router sync

`sni_router_sync.sync_once()` every 30 s:

| Step | What | Notes |
|---|---|---|
| 1 | `bump_splice_domains.lst` ← every `domains.pattern` with mode `bump` or `splice`, wrapped as `(?i)` + `domain_suffix_regex_body()` | unscoped: sni-router only decides "may this need Squid"; the per-device decision stays in Squid's helpers; `trusted` domains are excluded |
| 2 | `ech_placeholders.lst` ← `KNOWN_ECH_PLACEHOLDER_PATTERNS` (`^cloudflare\-ech\.com$`) | always pushed, even with no domains, so an ECH connection fails closed into Squid |
| 3 | `_capture_backend_stats()`: `show stat` → settings `sni_router_stat_squid_backend`, `sni_router_stat_direct_backend` | best effort; read by the Health page, which has no admin-socket access of its own |
| 4 | `_check_ech_strip_divergence()`, only with AdGuard credentials | every rule `adguard_sync.build_ech_strip_rules()` expects must be in AdGuard's live rules, else a `sni_router_ech_check` error event listing the missing ones |
| 5 | `_check_relay_prerequisites()` | host `net.ipv4.conf.all.route_localnet` is `1`, and `ip rule show` contains `fwmark 0xc15 lookup 3140`; unreadable inputs are skipped |

Each list goes through `_reconcile_acl_file()`: an atomic on-disk rewrite under `/config/sni_router/` (`.tmp` then `os.replace`, so HAProxy restarts from a complete file), then `show acl <file>`; when the live list differs, one versioned swap: `prepare acl <file>` → `add acl @<ver> <file> <pattern>` per pattern → `commit acl @<ver> <file>`. A `clear acl` followed by re-adds once left bump and splice domains matching nothing and relayed straight out (internal #37). Every pattern is escaped with `haproxy_admin_client.escape_cli_arg()` because HAProxy's CLI eats backslashes, and every reply is checked with `command_ok()` (internal #50). When a list gains a pattern, `_cut_passthrough_connections()` then sends `shutdown sessions server direct_backend/passthrough`: connections opened before the pattern was listed were relayed straight out and HAProxy never looks at them again, so they are closed and each device reconnects through the new list (internal #172; a tablet kept watching for four minutes after Crunchyroll was switched back on). The cut stays owed across cycles until HAProxy accepts it. Removing a pattern closes nothing.

The admin socket is `/run/sni-router/haproxy-admin.sock` (`DEFAULT_ADMIN_SOCKET_PATH`): one command per connection, 5 s timeout. Health is written by `run_loop`'s task: `health.report_sni_router_healthy()` after a clean cycle, `report_sni_router_fail_open(str(exc))` and a re-raise otherwise. A relay prerequisite problem does not fail the cycle: it is stored in the `sni_router_relay_problem` setting (deleted when fixed), with a `sni_router_relay` error or recovery event only when it appears, changes or clears. The HAProxy side is in [sni-router](../server/sni-router.md).

## YouTube catalogue sync

`yt_sync.run_loop()` ticks every `CHECK_INTERVAL_SECONDS` (300 s): `prune()` at most once an hour (`PRUNE_INTERVAL_SECONDS`, a `periodic.Throttle`), `check_quota_alerts()`, then `sync_once()` when due. The end-to-end feature is in [YouTube](../features/youtube.md).

- **When.** On the first tick after start; then every `yt_sync_interval_hours` (default 3, clamped 1–24), but no more often than every `SLOW_INTERVAL_HOURS` (6) once today's non-search units pass 90 %; and on request. The dashboard requests a sync by writing `yt_sync_run_now_requested_at` (Sync now, switching the integration on, approving a channel); each new value is consumed once, and the value present at startup counts as already consumed.
- **Guards.** Nothing is fetched unless `yt_enabled` is `1`, `yt_api_key` is set and today's quota isn't marked exhausted.
- **Channels.** `sync_channel()` per `yt_channels` row, least recently synced first, for each `PlaylistKind` (the `UULF<id>` regular and `UUSH<id>` Shorts playlists, and the `UULV<id>` live-stream playlist while the channel's `include_live` is on; 50 ids a page, newest first). Live streams keep their place in `yt_channel_live` instead of `yt_channel_backfill` and have their own limit; the frequent check between syncs is `controller/yt_live.py` ([YouTube](../features/youtube.md#live-streams-gh-171)):
  - **New uploads** (`_sync_front()`): pages from the newest until a page reaches an already-cached video. Skipped for a kind whose loading hasn't started, because the first back-catalogue page is the newest one anyway.
  - **Back catalogue** (`_backfill()`, internal #158): up to `BACKFILL_PAGES_PER_RUN` (10) older pages per kind per run, resuming from the `yt_channel_backfill` row's `page_token` and saving it after every page, so a restart carries on where it stopped. A kind stops when the playlist ends (`done = 1`) or when its cached count reaches `yt_channel_video_limit` (default 5,000; 200–20,000); new uploads still arrive past the limit. Once today's non-search units pass `BACKFILL_MAX_PERCENT` (50 %), loading older pages waits for the next quota day, except a new channel's first `FIRST_SYNC_PAGES` (4) pages, so a new approval is never left empty. A page token YouTube rejects (HTTP 400) deletes the row and the kind restarts from the newest page.
  - Each page's unknown ids are fetched with `videos.list` and stored by `store_page()` / `yt_api.upsert_video()`, which also teaches `is_short` to cached rows where it was unknown, and whether a video is a stream from the playlist that listed it. Then `yt_channels.last_synced_at` is stamped and `sync_error` cleared. A failing channel gets `sync_error` and the rest continue; `QuotaExceeded` stops the channel loop.
- **Refresh.** `refresh_stale()` re-fetches up to `REFRESH_VIDEOS_PER_RUN` (1,000) catalogue or approved videos last synced more than 25 days ago (YouTube allows storing API data 30 days); videos YouTube no longer returns are marked `embeddable = 0`.
- **Result.** `yt_last_sync_at` is set; on any failure `yt_last_sync_error` is set and the run raises (a `yt_sync` error event), otherwise the error setting is deleted. A requested run logs a `yt_sync` info event with its counts.
- **Pruning.** `yt_search_items` older than `yt_search_retention_days` (default 5), `yt_search_cache` older than 24 h, `yt_watch_events`, `yt_searches`, `yt_api_calls` and decided `yt_requests` older than 30 days, and unapproved non-catalogue `yt_videos` older than 30 days. Approved content is never pruned.
- **Quota.** Every API request goes through `common/yt_api.py` `call()`, which writes a `yt_api_calls` row and refuses without a key or once Google reported the quota exhausted for the Pacific-time day (`yt_quota_exhausted_day`). `check_quota_alerts()` logs one `yt_quota` info event per quota day each when the search allowance is spent and when units pass 90 % (flags in `yt_quota_alert_level`).

## Category subscription fetch

`common/category_fetch.py` lives in `common/` because the dashboard's per-category Sync now calls it too; its `run_loop()` imports `periodic` lazily because the dashboard image has no `controller/periodic.py`. Each cycle, `sync_all_categories()` fetches every `subscription_url` (20 s timeout, 64 MiB cap, redirects to private addresses refused, `include:` lines resolved), stores the `re.escape()`d domains as `source='subscription'` rows in one transaction, and skips the rewrite when the content hash matches and the rows exist (internal #52). A `CategoryFetchError` for one category is logged and the others continue. Details are in [DNS filtering](../features/dns-filtering.md).

## Health reporting

`controller/health.py` writes `interception_runtime` (singleton row 1, created by the first upsert). Every write goes through `_safe_write()`, which also stamps the subsystem's `*_last_reported_at` and swallows and logs any exception, so a failed status write ("database is locked") never escapes the `except` block it is usually called from.

| Column | Written by | Values |
|---|---|---|
| `mode` | `report_healthy()`, `report_fail_open()`, `report_repair_only()`, from the main thread only | `running`, `fail_open`, `repair_only` (`stopped` is the schema default and is never written) |
| `applied_generation` | `report_healthy()`; `report_fail_open()` when given a generation | the last generation arp-worker confirmed; left as is when the cycle itself failed |
| `last_healthy_at` | `report_healthy()` | UTC timestamp |
| `fail_open_reason` | `report_fail_open()`, `report_repair_only()`; NULL after a healthy cycle | text |
| `last_reported_at` | every controller report | staleness clock (internal #119) |
| `desired_policy_json` | `policy_state.write_desired_policy()` | the DesiredPolicy JSON |
| `sni_router_mode`, `sni_router_last_healthy_at`, `sni_router_fail_reason`, `sni_router_last_reported_at` | `report_sni_router_healthy()`, `report_sni_router_fail_open()` | `running`, `fail_open` |
| `nft_mode`, `nft_last_healthy_at`, `nft_fail_reason`, `nft_last_reported_at` | nftables-manager, never the controller | |
| `desired_generation` | nothing | stays 0 |

Readers are in `dashboard/services/health.py` ([dashboard services](../dashboard/services.md)): `get_runtime_row()`, `interception_down()` (sidebar badge), `subsystem_stale()` (a subsystem is stale 30 s after its last report, `HEALTH_STALE_AFTER_SECONDS`; sni-router after 90 s, `SNI_ROUTER_STALE_AFTER_SECONDS`), `interception_controller_is_up()` (used by the Settings page's Run now message), `sni_router_live_stats()` and `recent_arp_stall_incidents()`. No row at all means the interception profile isn't running, which is not an alarm.

## System events the controller emits

| `source` | Severity | When | Written by |
|---|---|---|---|
| `discovery`, `rtnetlink_listener`, `adguard_sync`, `adguard_discovery`, `sni_router_sync`, `move_verifier`, `active_scan`, `category_fetch`, `network_sweep`, `yt_sync`, `gateway_keepalive`, `mdns_lookup`, `arp_stall_detector` | `error` ("`<source>` failed: ..."), `recovery` ("`<source>` recovered") | a cycle raised; the first clean cycle after failures (`rtnetlink_listener` has no recovery rows) | `system_events.failure_recovery_callbacks()` via `run()._events()` |
| `controller_heartbeat` | `error` | every failed heartbeat | `run()._on_heartbeat_error()` |
| `adguard_sync` | `error` | at start, when no AdGuard password is configured | `main()` |
| `device_discovery` | `info` | a never-seen MAC was recorded; a device moved to a new IP | `common/identity.py` `record_binding()` |
| `mac_spoof` | `error` | a held move found the old and new IP both answering | `move_verifier._quarantine()` |
| `arp_stall` | `error` / `recovery` | a target's send counter stalled / resumed | `arp_stall_detector._open_incident()` / `_close_incident()` |
| `sni_router_ech_check` | `error` | expected ECH-strip rules are missing from AdGuard (the `detail` column lists them) | `sni_router_sync._check_ech_strip_divergence()` |
| `sni_router_relay` | `error` / `recovery` | a relay prerequisite problem appeared or changed / cleared | `sni_router_sync._record_relay_problem()` |
| `network_sweep` | `info` | a Run now sweep completed | `network_sweep.run_loop()` |
| `yt_sync` | `info` | a requested YouTube sync completed | `yt_sync.run_loop()` |
| `yt_quota` | `info` | search allowance spent; units past 90 % (each once per quota day) | `yt_sync.check_quota_alerts()` |
| `yt_quota` | `error` | Google refused a request for quota (once per day) | `yt_api.mark_exhausted()` |

`system_events.log_event()` skips an `error` identical (same source and message) to one logged in the last 10 minutes (internal #97) and caps the table at 5000 rows. Controller messages are English text that the SPA shows verbatim; they are not in `spa/src/i18n/diagnosticPatterns.json`.

## Settings keys

| Key | Access | Used by | Meaning |
|---|---|---|---|
| `local_network` | read | `identity.record_binding()` (off-LAN guard), `network_sweep`, `_purge_offlan_discovery_junk()` | space-separated LAN CIDRs (default `192.168.1.0/24` from `LOCAL_NETWORK`); empty turns the LAN check off |
| `adguard_url` | read at start | `main._resolve_adguard_url()` | overrides `--adguard-url` |
| `adguard_username`, `adguard_password` | read on every AdGuard call | `main._current_adguard_credentials()` | Basic Auth for AdGuard's API, owned by the dashboard |
| `household_paused_at`, `household_pause_exempt_device_id` | read | `policy_state` | whole-house pause and the device kept online |
| `safesearch_enabled` | read | `adguard_sync.sync_safesearch()` | `1` forces SafeSearch / Restricted Mode |
| `optigate_hostname_prefix` | read | `optigate_rewrite` via `db.optigate_hostname()` | the `<prefix>` of `<prefix>.home` |
| `optigate_rewrite_managed` | read/write | `optigate_rewrite.sync_optigate_rewrite()` | the rewrite pair this code added last |
| `network_sweep_enabled`, `network_sweep_interval_minutes` | read every 30 s | `network_sweep` | default `1` and `60` |
| `network_sweep_run_now_requested_at` | read | `network_sweep` | Run now timestamp |
| `network_sweep_last_run_at`, `network_sweep_last_host_count` | write | `network_sweep.sweep_once()` | shown on Settings |
| `arp_stall_detector_enabled` | read every check | `arp_stall_detector.check_once()` | default `1` |
| `sni_router_relay_problem` | read/write | `sni_router_sync` | present only while a relay prerequisite is missing |
| `sni_router_stat_squid_backend`, `sni_router_stat_direct_backend` | write | `sni_router_sync._capture_backend_stats()` | HAProxy backend session totals |
| `yt_enabled` | read | `adguard_sync`, `yt_sync` | YouTube household switch |
| `yt_api_key`, `yt_quota_daily_limit`, `yt_search_quota_daily`, `yt_sync_interval_hours`, `yt_search_retention_days`, `yt_sync_run_now_requested_at` | read | `yt_sync`, `yt_api` | key, quota sizes, cadence, retention, Sync now |
| `yt_quota_exhausted_day`, `yt_search_exhausted_day` | read/write | `yt_api` | quota-day markers |
| `yt_quota_alert_level`, `yt_last_sync_at`, `yt_last_sync_error` | read/write | `yt_sync` | alert flags, last run, last error |

Every key, with defaults and owners, is in [schema](../database/schema.md).

## Failure modes and recovery

| Failure | What happens | Where it shows |
|---|---|---|
| arp-worker not up at start | retried for 30 s, then the process exits and Docker restarts it | container restarts, logs |
| arp-worker dies or the socket breaks | the heartbeat or a cycle raises `WorkerConnectionError`; `_reconnect()` once per loop iteration; on success `applied` is reset and targets re-sent | `mode=fail_open` "worker connection lost: ..."; `controller_heartbeat` events |
| No heartbeat reaches the worker for 10 s | the worker restores ARP, stops poisoning, sends `lease_expired` and closes | `repair_only` (amber), then reconnect and `running` |
| Gateway fails live verification | every generation rejected; the worker keeps its previous generation; DesiredPolicy isn't rewritten while it lasts | `fail_open` "... gateway_unverified ..." |
| LAN interface down or renamed | ARP sends fail; at 3 consecutive failures the cycle reports `fail_open`; a missing `--lan-iface` makes the netlink listener retry every 5 s | `fail_open` "arp-worker: N consecutive ARP send failures ..."; `rtnetlink_listener` events |
| One target stops being poisoned | a stall incident opens after 60 s | Health page ARP-stall list; `arp_stall` events |
| AdGuard down or rejecting the credential | each sync raises; the last pushed rules stay | `adguard_sync` events |
| No AdGuard password | the AdGuard loops never start | one `adguard_sync` event at start |
| HAProxy admin socket unreachable or rejecting | the cycle fails after rewriting the on-disk lists | `sni_router_mode=fail_open`; `sni_router_sync` events |
| Relay prerequisites missing | the domain sync continues | `sni_router_relay_problem` on Health; `sni_router_relay` events |
| SQLite locked | `busy_timeout` waits 5 s; health and event writes swallow their own errors; a raising task cycle is retried next interval | `fail_open` with the SQLite error when the provider fails; task events |
| Controller dead or hung | nothing reports | Health shows the pipeline stale after 30 s, sni-router after 90 s |
| YouTube quota spent | `QuotaExceeded`; syncs wait for the Pacific-time reset | `yt_quota` events; `yt_last_sync_error` |

## Test map

`tests/conftest.py` puts `controller/` on `sys.path` (flat imports, like the image), gives each test a fresh SQLite file (`conn`), and resets the process-wide AdGuard credential source `main()` installs (`reset_adguard_credential_source`). Files that need `AF_UNIX` (ipc, readiness, run cycle, run integration, sni-router sync) skip on Windows; `test_snapshot_once_against_the_real_ip_neigh_command` needs a real `ip`.

| Test file | Covers |
|---|---|
| `tests/test_controller_active_scan.py` | stale-binding selection, limits, oldest-first; nudges never write bindings; loop errors |
| `tests/test_controller_adguard_credentials.py` | credential precedence (flags, DB settings, `admin` default); CLI creds required without a DB; the `adguard_url` setting wins |
| `tests/test_controller_adguard_discovery.py` | query-log correlation refreshes only existing active bindings, never backward; malformed entries skipped |
| `tests/test_controller_adguard_sync.py` | every rule builder, rule shapes, merge rules, managed-block strip and preserve, skip-unchanged write, independent steps, anti-DoH, ECH strip, categories (scoping, overrides, schedules, allowlist, native-block allows), subscriptions, SafeSearch, rewrite |
| `tests/test_controller_arp_stall_detector.py` | stall open/close, set removal, disabled setting, stale snapshots, prune, restart cleanup, the thread-affinity regression |
| `tests/test_controller_block_page_ip.py` | `parse_block_page_ip()` |
| `tests/test_controller_db_lock_fault.py` | a health write waits out a transient lock |
| `tests/test_controller_desired_state.py` | target selection: ignored devices and groups, freshest binding per MAC, orphaned bindings, `full_duplex` |
| `tests/test_controller_discovery.py` | `ip neigh` parsing, trusted and confirmed states, interface and IPv4 filters, loop errors |
| `tests/test_controller_gateway_keepalive.py` | immediate and repeated nudges, stop, errors |
| `tests/test_controller_health.py` | the upserts, generation handling, writes that never raise |
| `tests/test_controller_ipc_client.py` | wire round trips, faults vs. connection errors, versions, thread safety, `close()` under an in-flight request |
| `tests/test_controller_lease.py` | `HeartbeatPacer` timing, stop, error reporting |
| `tests/test_controller_mdns_lookup.py` | DNS wire encode/decode, pointer loops, source-IP check, pending-device selection, writes |
| `tests/test_controller_network_sweep.py` | host expansion and cap, status settings, live enable/interval, Run now (consumed once, bypasses the schedule, startup baseline) |
| `tests/test_controller_offlan_purge.py` | `_purge_offlan_discovery_junk()` deletes only intent-free off-LAN rows |
| `tests/test_controller_periodic.py` | immediate first run, callbacks, raising callbacks, `on_stop`, `stop_requested` |
| `tests/test_controller_policy_state.py` | set membership, bump, orphans, lockout overlay, pauses, skip-login groups, gateway exclusion |
| `tests/test_controller_readiness.py` | worker socket wait (retry, give up), AdGuard wait (never raises) |
| `tests/test_controller_reconcile.py` | generation numbering and idempotence |
| `tests/test_controller_rtnetlink_listener.py` | message filtering, DELNEIGH ignored, retries, interface filter (fake `pyroute2`) |
| `tests/test_controller_run_cycle.py` | `run_cycle()`: healthy, repair-only, rejected generation, unchanged state, send-failure threshold, no-DB mode |
| `tests/test_controller_run_integration.py` | `run()` end to end: reconnects (cycle- and heartbeat-detected), discovery and netlink threads, send-failure fail-open |
| `tests/test_controller_sni_router_sync.py` | list contents and escaping, versioned commit, drift repair, rejection, ECH check, stats, health columns, relay status |
| `tests/test_controller_yt_dns_rules.py` | YouTube stage rules, the embed-domain bump exemption, safe-search exemption, blocks by category, schedule or domain |
| `tests/test_controller_yt_sync.py` | channel sync and paging, refresh, prune, quota alerts, slow-down, failure reporting, Sync now |
| `tests/test_mac_spoof_guard.py` | held moves, move verifier, spoof quarantine in both state builders |
| `tests/test_sni_router_relay_prerequisites.py` | `_check_relay_prerequisites()` and its transition-only events |
| `tests/test_identity_bindings.py` | `record_binding()` conflicts, auto-creation, off-LAN guard, unconfirmed sightings, `touch_binding_by_ip()` |
| `tests/test_system_events.py` | `log_event()`, the cap, repeat suppression, `failure_recovery_callbacks()` |
| `tests/test_category_fetch.py` | `common/category_fetch.py` fetch, parse, hash skip, transaction, includes |
| `tests/test_db_init_once.py` | `db.init_db_once()` |

Commands and conventions are in [testing](../testing/overview.md).

## Extending the controller

### Adding a periodic task

1. Create `controller/<name>.py` with a `run_loop(interval, ..., on_error=None, on_success=None) -> PeriodicTask`. Open the connection lazily inside `task()` (`db.get_conn()` then `db.init_db_once()`) and keep it in a closure dict; never accept a connection from the caller. Give the thread a distinct `thread_name`.
2. Keep one cycle short and raising on failure; let `PeriodicTask` report it. If the cadence is an admin setting, tick on a short fixed interval and read the setting inside `task()`; for a dashboard-triggered run, poll a timestamp setting and snapshot its value before the thread starts (`network_sweep.run_loop()`).
3. In `main.run()`, add a parameter, start the task with `_events("<source>", "<message>: %s")` callbacks, and stop it in the `finally` block. In `main.main()`, add the flags (`--<name>-interval`, `--no-<name>`) inside the `if args.db_path:` branch and pass the value to `run()`.
4. Don't pick a module name that exists in `common/` (both are flat-copied into `/app`). `controller/Dockerfile` copies `controller/*.py` by glob, so no Dockerfile change is needed.
5. Add `tests/test_controller_<name>.py` (cycle logic against `conn`; `run_loop` with `wait_until`, a prompt stop, errors via `on_error`), and add the task to the tables in this doc and to [schema](../database/schema.md) for any new setting or table.

### Adding an AdGuard rule family

1. Write a `build_<family>_rules(conn, ..., eligible_devices=None)` in `controller/adguard_sync.py`. Take `eligible_devices` from the caller instead of re-querying; never include BYPASS devices; return `[]` for "nothing to do".
2. Produce rule strings `_split_rule()` can parse: `/(?i)<body>/`, optional `@@` prefix, `$client=` first among modifiers, no `/` inside the body. Build the body with `matching.domain_suffix_regex_body()` so DNS, Squid and sni-router agree on matching.
3. Add it to the concatenation in `_sync_custom_rules()`, before `_merge_duplicate_domain_rules()`. Check the merge result when your rules can share a body with another family's: same body and same modifier merge, anything else stays separate.
4. A setting that isn't a custom rule (like SafeSearch) becomes its own step in `sync_once()`'s list, so its failure doesn't block the rest.
5. Test in `tests/test_controller_adguard_sync.py` (builder output, and `sync_once` with a faked `adguard_client`); describe the household effect in [DNS filtering](../features/dns-filtering.md).

### Adding a discovery source

1. A source that sees a MAC and an IP calls `identity.record_binding(conn, mac, ip, source=..., confirmed=...)`; pass `confirmed=False` for anything the kernel hasn't verified. A source that sees only an IP may only refresh an existing binding (`identity.touch_binding_by_ip()`).
2. `device_bindings.source` has a CHECK constraint (`rtnetlink`, `snapshot`, `adguard`, `bettercap`, `active_scan`); a new value means rebuilding the table in `common/db.py` `_migrate()`, so reuse an existing value when it fits.
3. Filter to the LAN interface and IPv4 before recording. A probe-only source (like `active_scan.nudge()`) needs no write path at all; the snapshot and netlink sources record whatever answers.
4. Run it as a periodic task (above) and add tests next to `tests/test_controller_discovery.py`.

## Gotchas

- **A SQLite connection belongs to the thread that opened it.** Every loop opens its own on its own thread; the stall detector gets a factory taking its own connection (`desired_state_factory(conn)`), never `main`'s provider closure, which belongs to the main thread. Guard: `tests/test_controller_arp_stall_detector.py::test_run_loop_with_a_real_db_backed_factory_never_hits_the_thread_affinity_bug`.
- **Only the main thread writes the pipeline's `mode`.** The heartbeat thread only sets `heartbeat_worker_dead` or queues a repair-only reason; two writers would race on the same row. Guard: `tests/test_controller_run_cycle.py::test_lease_expired_fault_reports_repair_only_not_fail_open`.
- **Only the heartbeat notices a dead worker when nothing changes.** `reconcile()` returns `None` for an unchanged state, so `run_cycle()` never touches the socket; heartbeat failures must trigger the reconnect. Guard: `tests/test_controller_run_integration.py::test_run_reconnects_when_only_the_heartbeat_notices_a_dead_worker`.
- **A rejected generation must not be recorded as applied.** `reconcile()` re-sends only on a change, so recording it would leave new devices unintercepted indefinitely (internal #36). Guard: `tests/test_controller_run_cycle.py::test_a_rejected_generation_is_not_recorded_as_applied_and_is_resent_next_cycle`.
- **A healthy socket doesn't mean ARP is being sent.** Three consecutive send failures reported in heartbeats turn `running` into `fail_open`, typically a downed interface. Guard: `tests/test_controller_run_cycle.py::test_sustained_arp_send_failures_report_fail_open_even_though_the_socket_is_fine`.
- **The DesiredPolicy write shares the cycle with the worker call.** A worker fault in step 3 skips step 4, so while the gateway can't be verified, nftables sets aren't recomputed either. Guard: none.
- **Bump eligibility is derived, never the raw `bump_enabled` column.** A bump-enabled device that isn't AUTHENTICATED (or is under a lockout) has no Squid redirect, so resolving a bump domain for it is an unfiltered bypass. Guards: `tests/test_controller_adguard_sync.py::test_build_rules_still_denies_a_bump_enabled_device_that_is_not_yet_authenticated`, `tests/test_controller_policy_state.py::test_bump_enabled_device_under_an_active_lockout_is_excluded_from_bump`.
- **Two AdGuard rules with the same regex body cancel each other.** Every family must pass through `_merge_duplicate_domain_rules()` and parse with `_split_rule()`. Guards: `tests/test_controller_adguard_sync.py::test_merge_unions_client_lists_for_same_body_and_same_action`, `tests/test_controller_yt_dns_rules.py::test_stage_rules_survive_the_managed_block_merge`.
- **Never write AdGuard's rules when nothing changed.** Each write recompiles AdGuard's engine and opens a window where denied names resolve and get cached by clients. Guard: `tests/test_controller_adguard_sync.py::test_sync_once_skips_the_write_when_nothing_changed`.
- **Only the marked block belongs to OptiGate.** Rules outside the markers are an admin's and must survive every sync. Guards: `tests/test_controller_adguard_sync.py::test_sync_once_preserves_admin_rules_and_replaces_the_managed_block`, `::test_strip_managed_block_handles_a_dangling_begin_marker`.
- **The YouTube embed domain stays out of the bump hard-deny.** It is a bump domain only for the Curated check; denying it for non-bump devices breaks embedded videos on every website. Guard: `tests/test_controller_yt_dns_rules.py::test_the_embed_domain_never_gets_a_bump_hard_deny_but_other_bump_domains_still_do`.
- **Always Allow never lifts a deny on a site with its own Domains-page row.** That row's grants decide on both tiers (internal #45); `_build_domain_deny_rules()` accepts `allowlist_by_pattern` but no longer uses it. Guards: `tests/test_controller_adguard_sync.py::test_build_splice_deny_rules_ignores_always_allow_for_a_curated_site`, `::test_build_rules_allowlist_never_lifts_the_bump_deny_for_a_non_bump_device`.
- **The category allow side frees exact hosts only, and only for assigned categories.** A suffix-wide `@@` cancelled SafeSearch, anti-DoH and large native lists for whole domain trees (internal #38). It also depends on the dashboard's `adguard_report_sync` logging `dns_native_filter_deny` rows. Guards: `tests/test_controller_adguard_sync.py::test_build_category_deny_rules_unassigned_category_frees_nothing`, `::test_safesearch_and_doh_hosts_are_never_freed`.
- **sni-router lists are swapped in one versioned transaction and every pattern is CLI-escaped.** `clear acl` plus re-adds left a bypass window (internal #37); an unescaped `\.` reaches HAProxy as `.` (internal #50). Guards: `tests/test_controller_sni_router_sync.py::test_sync_once_replaces_the_live_acl_in_one_versioned_commit_never_a_clear`, `::test_sync_once_wraps_patterns_in_suffix_anchor_and_case_insensitive_flag`.
- **`RELAY_REPLY_MARK`/`RELAY_REPLY_TABLE` must equal sni-router's own values.** The relay check would otherwise report a healthy relay as broken, or the reverse. Guard: `tests/test_haproxy_conf_regressions.py::test_relay_mark_and_table_match_the_controller_health_check`.
- **A Run now or Sync now request already in the DB at startup counts as consumed.** Otherwise an old click is re-run and logged as manual after every restart. The automatic startup run still happens, but with the network sweep switched off, a sweep queued while the controller was down never runs. Guard: `tests/test_controller_network_sweep.py::test_run_loop_ignores_a_pre_existing_run_now_request_from_before_startup`.
- **The move verifier runs only with the active scan.** `--no-active-scan` leaves held moves of Ignore/Bypass devices unresolved, so their new IP is never intercepted. Guard: none.
- **Nudges record nothing.** The active scan, sweep, keepalive and move verifier only make the kernel ARP; without the snapshot or netlink source nothing is recorded. Guards: `tests/test_controller_active_scan.py::test_scan_once_never_writes_device_bindings`, `tests/test_controller_network_sweep.py::test_sweep_once_never_writes_device_bindings`.
- **Discovery trusts only the LAN interface, IPv4, and kernel-verified states for moves.** Docker-bridge neighbours became devices, IPv6 neighbours landed in `ipv4_address`, and STALE entries (made from any received ARP request) handed one device's IP to another. Guards: `tests/test_controller_discovery.py::test_parse_with_lan_iface_skips_other_interfaces`, `::test_parse_ignores_ipv6_neighbours`, `::test_snapshot_records_stale_entries_as_unconfirmed`.
- **The gateway is in no nftables set but is still sent as an ARP target.** Discovery records it like any neighbour; arp-worker refuses it (`is_gateway`), and unless the router's device row is set to Ignore, its send counter never moves for the stall detector either. Guard: `tests/test_controller_policy_state.py::test_excluded_ip_such_as_the_gateway_is_in_no_set`.
- **The AdGuard address is read once, the credential on every call.** Restart the controller after changing `adguard_url`; a credential change applies live (internal #81, #87). Guard: `tests/test_controller_adguard_credentials.py::test_the_settings_adguard_url_wins_over_the_command_line`.
- **`PeriodicTask` runs its task immediately.** Waiting one interval first would delay a 24 h task by a day. Guard: `tests/test_controller_periodic.py::test_task_runs_immediately_not_after_waiting_a_full_interval`.
- **Health writes must never raise.** They're usually called from an `except` block; a second exception would crash the loop that would have retried. Guards: `tests/test_controller_health.py::test_report_healthy_never_raises_even_if_the_write_fails`, `tests/test_controller_db_lock_fault.py::test_report_healthy_waits_out_a_transient_lock_instead_of_failing`.
- **A file name shared by `common/` and `controller/` silently collides in the image.** Both are flat-copied into `/app`; a module both images need goes in `common/`. Guard: none.
- **Regex matching off the main thread runs in a helper process.** `matching._search_with_timeout()` can't use SIGALRM outside the main thread, so the AdGuard sync's YouTube block checks (`matching.find_domain()` over every `domains` row) and custom-regex category patterns go through a long-lived `python -I` worker process inside the controller, one round trip per match. Guard: none.
- **`pyroute2` is imported lazily inside the listener.** It is Linux-only, and every controller module must import on a Windows dev machine. Guard: `tests/test_controller_rtnetlink_listener.py::test_run_loop_records_a_real_binding` (with a fake module).
