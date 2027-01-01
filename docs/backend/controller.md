# Controller

The Python control plane of the `interception` compose profile: its startup, main loop, background tasks, what each one reads and writes, how it drives arp-worker, the DNS policy, Technitium and sni-router, and how failures surface. Read it before changing anything under `controller/`, or the discovery, DNS-rule and health behavior the interception layer depends on.

**Source:** `controller/` (all 42 modules), `controller/Dockerfile`, `controller/requirements.txt`, the `controller` service in `docker-compose.yml`; the controller-facing parts of `common/identity.py`, `common/system_events.py`, `common/sdnotify.py`, `common/haproxy_admin_client.py`, `common/optigate_rewrite.py`, `common/category_fetch.py`, `common/technitium_client.py`, `common/dns_resolver.py`

**Related:** [Interception daemons](../server/interception.md) · [Backend overview](overview.md) · [Common library](common-library.md) · [Technitium](../server/technitium.md) · [sni-router](../server/sni-router.md) · [Database schema](../database/schema.md)

## At a glance

- One Python process, `controller/main.py` in container `optigate-controller`, started only by `docker compose --profile interception up -d`. Host networking; runs as root with every capability dropped except `CHOWN` and `DAC_OVERRIDE`.
- It decides, the Go daemons act: it tells `arp-worker` which devices to ARP-poison over a Unix socket (`/run/optigate/arp-worker.sock`) and publishes nftables set membership as JSON in `interception_runtime.desired_policy_json`, which `nftables-manager` polls. It never sends a raw packet and never touches nftables itself.
- Main thread: a reconcile cycle every 5 s (`worker_link.ReconcileCycle`): ARP targets to arp-worker, DesiredPolicy to the DB, pipeline health to the DB. A heartbeat thread every 2 s keeps arp-worker's 10 s lease alive.
- Up to 20 more background threads (`PeriodicTask`), plus the integration folders' jobs, each with its own SQLite connection: four discovery sources, MAC-spoof move verification, sni-router ACL sync, Technitium settings sync, the DNS policy writer, filter-list updates, Technitium versions, category subscription fetch, YouTube catalogue sync, gateway keepalive, mDNS hostnames, ARP-stall detection.
- The DNS tier is driven through one file: `dns_policy.py` writes `policy.json` (the rules from `dns_rules.py`, categories, filter lists, SafeSearch, local names, protections) for the OptiGate DNS App, only when its version changes.
- All input comes from the shared SQLite file (`/config/optigate.db`). The dashboard asks for one-off work (Run now, Sync now) by writing a timestamp setting that a loop polls.
- Health lands in `interception_runtime` (`mode`: `running` / `fail_open` / `repair_only`; `sni_router_mode`) for the dashboard Health page; every loop's failures and recoveries land in `system_events` for the Events page.
- Refuses to start without `GATEWAY_IP`/`GATEWAY_MAC`, and exits if arp-worker's socket doesn't answer within 30 s; Docker's `restart: unless-stopped` retries.
- Third-party Python dependencies: `pyroute2` (rtnetlink listener), `tzdata` and `cryptography` (stored secrets and the tunnel key), pinned by hash.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Which devices arp-worker poisons | `controller/desired_state.py` `db_backed_desired_state()`; `controller/unintercepted_phones.py` for managed phones | `tests/test_controller_desired_state.py`, `tests/test_controller_unintercepted_phones.py`; the stall detector calls the same function; [interception](../server/interception.md) |
| Which nftables set an IP lands in (classes, pause, lockout, spoof quarantine, bump) | `controller/policy_state.py` `compute_desired_policy()`; `common/policy_class.py` | `tests/test_controller_policy_state.py`; the Go reader `phase3/nftables-manager/internal/dbsource/sqlite.go` if a JSON key changes; [devices and identity](../features/devices-and-identity.md) |
| A new or changed DNS rule source | a class in `controller/dns_rules.py`, added to `dns_policy.PolicyCompiler._rules()` | `tests/test_controller_dns_rules.py`, `tests/test_controller_dns_rule_sources.py`; regenerate `tests/dns_contract/`; [DNS filtering](../features/dns-filtering.md); [Adding a DNS rule source](#adding-a-dns-rule-source) |
| Embedded-player DNS rules (YouTube) | `dns_rules.EmbeddedPlayerRules` and `CategoryScopeBypassRules`, the registry's `Embed` facts (`common/integration_registry.py`), `common/integration_categories.py` | `tests/test_embedded_player_dns.py` (the contract every player integration meets), `tests/test_controller_yt_dns_rules.py`, `tests/test_controller_dns_rules.py`; [YouTube](../features/youtube.md) |
| Site integration DNS rules | `dns_rules.SiteRules`, the registry's `Site` facts | `tests/test_site_dns.py` |
| YouTube catalogue sync, pruning, quota warnings | `controller/yt_sync.py` | `yt_policy.INT_SETTINGS` for admin-tunable numbers; `tests/test_controller_yt_sync.py`; [YouTube](../features/youtube.md) |
| YouTube live check (streams on air) | `controller/yt_live.py` `LiveCheck` | `tests/test_controller_yt_live.py`; [YouTube](../features/youtube.md#live-streams) |
| Technitium settings OptiGate enforces, the API bind check | `controller/technitium_sync.py`; the resolver choice in `common/dns_resolver.py` | `tests/test_controller_technitium_sync.py`, `tests/test_dns_resolver.py`; [Technitium](../server/technitium.md) |
| sni-router pattern lists or relay checks | `controller/sni_router_sync.py` | `sni-router/haproxy.cfg.template` and `sni-router/entrypoint.sh` (list file names, `RELAY_REPLY_MARK`/`RELAY_REPLY_TABLE`); `tests/test_controller_sni_router_sync.py`, `tests/test_sni_router_relay_prerequisites.py`, `tests/test_haproxy_conf_regressions.py`; [sni-router](../server/sni-router.md) |
| The controller↔arp-worker wire protocol | `controller/ipc_client.py` | `phase3/arp-worker/internal/ipc/protocol.go` and `dispatch.go` in the same change (same `PROTOCOL_VERSION`); `tests/test_controller_ipc_client.py`; the Go `ipc` tests |
| Main-loop behavior (reconnect, fail-open threshold, cycle order) | `controller/main.py` `ControlLoop`; `controller/worker_link.py` `WorkerLink`, `ReconcileCycle`, `ArpSendHealth` | `tests/test_controller_run_cycle.py`, `tests/test_controller_worker_link.py`, `tests/test_controller_run_integration.py` |
| Health semantics or a new health column | `controller/health.py` | `common/db.py` `SCHEMA` + `_migrate()`; `dashboard/services/health.py`; `tests/test_controller_health.py`; [schema](../database/schema.md) |
| A new CLI flag or `.env` variable | `controller/controller_arguments.py` (the flag), `controller/controller_startup.py` (what it turns on), `controller/controller_options.py` | `docker-compose.yml` `controller.command`; `.env.example`; [deployment](../server/deployment.md) |
| A new periodic task | new `controller/<name>.py` with a `run_loop()`; wire it in `background_tasks.ControllerTasks` and `controller_startup.ControllerStartup` | new `tests/test_controller_<name>.py`, `tests/test_controller_background_tasks.py`, `tests/test_controller_startup.py`; the task table below; [Adding a periodic task](#adding-a-periodic-task) |
| A new discovery source | new module writing through `common/identity.py` | `device_bindings.source` CHECK in `common/db.py`; [Adding a discovery source](#adding-a-discovery-source) |
| Binding conflicts, auto-created devices, held moves | `common/identity.py` `record_binding()`; `controller/move_verifier.py` | `tests/test_identity_bindings.py`, `tests/test_mac_spoof_guard.py` |
| How soon a new device is looked up | `controller/newcomers.py`; `phase3/arp-worker/internal/worker/strangers.go` (what is reported) | `tests/test_controller_newcomers.py`, `strangers_test.go` |
| Network sweep cadence or limits | `controller/network_sweep.py` | `dashboard/services/settings_cards.py` (writes its settings); `tests/test_controller_network_sweep.py` |
| ARP-stall detection | `controller/arp_stall_detector.py` | `dashboard/services/health.py` `recent_arp_stall_incidents()`; `tests/test_controller_arp_stall_detector.py` |
| Off-LAN junk cleanup at startup | `controller/offlan_purge.py` `OffLanJunkPurge` | `tests/test_controller_offlan_purge.py` |

## Role and placement

| Service | Language | Owns | Talks to |
|---|---|---|---|
| `controller` | Python | Who is intercepted (ARP targets); which nftables set each IP belongs in (DesiredPolicy); device discovery; the DNS policy file; sni-router sync; Technitium's settings; health and event reporting | arp-worker (IPC socket), the `optigate_dns` volume, Technitium (HTTP API on loopback), sni-router (HAProxy admin socket), YouTube Data API, category list URLs, the DB |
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
| Network | `network_mode: host` | Technitium's API is loopback-bound; the neighbour table, `route_localnet` and policy rules read must be the host's |
| User and capabilities | root; `cap_drop: ALL`, `cap_add: CHOWN, DAC_OVERRIDE`; `no-new-privileges` | uid 0 is what arp-worker's `-controller-uid` (`CONTROLLER_UID`, default 0) accepts; `DAC_OVERRIDE` writes the DB and sni-router's list files (owned by the dashboard's uid 13); `CHOWN` lets SQLite give the `-wal`/`-shm` files it creates to uid 13; every probe is plain UDP, so no `NET_RAW` |
| Volumes | `optigate_config:/config` (DB); `optigate_sni_router:/config/sni_router` (ACL files); `optigate_run:/run/optigate` (arp-worker socket, shared with arp-worker only); `optigate_sni_router_run:/run/sni-router` (HAProxy admin socket, shared with sni-router only); `optigate_secrets:/secrets` (the stored-secrets key); `optigate_technitium_auth:/auth:ro` (Technitium's API token, written by Technitium's entrypoint); `optigate_dns:/config/dns` (`policy.json` for the OptiGate DNS App) | |
| `depends_on` | `proxy`, `arp-worker`, `sni-router` (never `technitium`: a Technitium that won't start must not hold the controller up) | start order only; readiness is waited for in-process |
| Restart | `unless-stopped` | the fallback for a failed start |

## Configuration

### Environment variables

The process reads no OptiGate variable itself: compose interpolates `.env` into `command:` flags. Technitium's API token is not a variable at all: the controller reads it from `/auth/api-token` (`--technitium-token-file`), never from its environment. (`common/sdnotify.py` reads `NOTIFY_SOCKET`/`WATCHDOG_USEC`; `common/db.py` reads `OG_DB_PATH`, which `--db-path` overrides.)

| `.env` variable | Becomes | Meaning | Compose default | When empty |
|---|---|---|---|---|
| `GATEWAY_IP` | `--gateway-ip` | the LAN router's IPv4 address | none | `ControllerArguments.parse()` exits: "--db-path requires --gateway-ip and --gateway-mac" |
| `GATEWAY_MAC` | `--gateway-mac` | the router's MAC | none | same |
| `ARP_WORKER_IFACE` | `--lan-iface` | the LAN interface; discovery ignores neighbours on any other interface (Docker bridges) | none | no interface filter; arp-worker itself refuses to start, so the controller exits after its 30 s socket wait |
| `DASHBOARD_URL` | `--dashboard-url` | its host, when a literal IPv4, is the block-page IP | none | deny rules carry no `$dnsrewrite`; no `<prefix>.home` rewrite |
| `TECHNITIUM_API_PORT` | `--technitium-url=http://127.0.0.1:<port>` | Technitium's API | `5380` | — |
| `DNS_PORT` | `--dns-port` | Technitium's DNS port | `5356` | — |
| `CONTROLLER_UID` | arp-worker's `-controller-uid` | the only uid arp-worker accepts | `0` | — |

The full `.env` reference is in [deployment](../server/deployment.md).

### Command-line flags

Compose passes `--socket`, `--db-path=/config/optigate.db`, `--gateway-ip`, `--gateway-mac`, `--lan-iface`, `--full-duplex`, `--dashboard-url`, `--dns-dir`, `--technitium-url`, `--dns-port` and `--technitium-versions-dir`; everything else runs at its default.

| Flag | Default | Effect |
|---|---|---|
| `--socket` | `/run/optigate/arp-worker.sock` | arp-worker IPC socket |
| `--heartbeat-interval` | `2.0` | seconds between heartbeats |
| `--poll-interval` | `5.0` | seconds between reconcile cycles |
| `--worker-ready-timeout` | `30.0` | startup wait for the socket (`readiness.wait_for_worker`) |
| `--db-path` | none | real desired-state source, health and policy writes, and every background loop; needs both gateway flags. Without it `controller_startup.placeholder_desired_state()` raises every cycle |
| `--gateway-ip`, `--gateway-mac` | none | the gateway `Target`; `--gateway-ip` also starts the gateway keepalive |
| `--full-duplex` | off (compose sets it) | also poison the gateway's view of each device |
| `--lan-iface` | `""` | neighbour-discovery interface filter |
| `--discovery-interval` / `--no-discovery` | `30.0` | `ip neigh` snapshot loop |
| `--no-rtnetlink` | — | turn off the live netlink listener |
| `--sni-router-interval` / `--no-sni-router-sync` | `30.0` | sni-router sync |
| `--dns-dir` | `/config/dns` | where policy.json is written (the optigate_dns volume) |
| `--dns-policy-interval` / `--no-dns-policy-sync` | `10.0` | DNS policy compile; the file is rewritten only on change |
| `--filter-list-interval` / `--no-filter-list-fetch` | `86400.0` | filter-list updates (also at start and after Update now) |
| `--technitium-versions-dir` / `--no-technitium-versions` | `/opt/technitium/versions` | Technitium versions; runs only when that directory exists, `--db-path` is set and the Technitium settings sync is on (its client reads the API token file) |
| `--active-scan-interval` / `--no-active-scan` | `60.0` | active scan; also switches the move verifier |
| `--active-scan-stale-after` | `300.0` | binding age before it is nudged |
| `--active-scan-limit` | `5` | nudges per cycle |
| `--category-fetch-interval` / `--no-category-fetch` | `86400.0` | category subscription refresh |
| `--no-network-sweep` | — | process-level off switch; cadence is a setting |
| `--no-youtube-sync` | — | process-level off switch; cadence is a setting |
| `--no-integration-tasks` | — | don't start the integration folders' jobs ([integration folders](../architecture/integration-folders.md)) |
| `--mdns-lookup-interval` / `--no-mdns-lookup` | `120.0` | mDNS hostname lookup |
| `--mdns-lookup-limit` | `5` | devices probed per cycle |
| `--arp-stall-check-interval` / `--no-arp-stall-detector` | `10.0` | stall checks |
| `--arp-stall-threshold-seconds` | `60.0` | unchanged-counter time before an incident opens |
| `--dashboard-url` | none | block-page IP source (`optigate_rewrite.parse_block_page_ip()`) |
| `--technitium-url` | `http://127.0.0.1:5380` | Technitium's API; must be `http://127.0.0.1:<port>`; its port is the enforced `webServiceHttpPort` |
| `--technitium-token-file` | `/auth/api-token` | Technitium's API token, read on first use and again after Technitium refuses it |
| `--technitium-interval` / `--no-technitium-sync` | `60.0` | Technitium settings sync |
| `--dns-port` | `5356` | the DNS listener port the sync enforces (`0.0.0.0:<port>`) |

### Refusing to start and degraded starts

- `--db-path` without both gateway flags: argparse error, exit status 2. No default exists on purpose: starting to ARP-spoof a LAN must be a human decision.
- arp-worker's socket not answering within `--worker-ready-timeout`: `readiness.wait_for_worker()` re-raises the last `OSError` (`FileNotFoundError`, `ConnectionRefusedError`), the process exits, Docker restarts it.
- `--technitium-url` other than `http://127.0.0.1:<port>`, or `--dns-port` outside 1–65535: argparse error, exit status 2.
- No Technitium token file yet (a new install where the controller starts first): the Technitium sync starts anyway; each cycle fails closed, sending nothing, with a `technitium_sync` error event naming the file, and recovers once Technitium has written it.

## Startup sequence

1. `ControllerArguments.parse()` parses the flags and validates the combinations above; `main()` then configures logging.
2. `ControllerStartup.plan()` sets `db.DB_PATH`, opens the main-thread connection, runs the full `db.init_db()` (schema and migrations), and builds the gateway `Target` and the desired-state closure.
3. `OffLanJunkPurge` deletes device rows whose every binding is outside `local_network` and that carry no admin intent (no label, user, group, ignore, quarantine, bypass-login, completed login, bump or device grant). No-op while `local_network` is empty.
4. It encrypts stored secrets still in plain text, decides which loops to start (see [Background tasks](#background-tasks)) into a `ControllerOptions`.
5. `ControlLoop.run()` calls `readiness.wait_for_worker()` (retry every 0.5 s, 5 s connect timeout), registers SIGTERM/SIGINT handlers, starts the heartbeat pacer, then `ControllerTasks.start()` starts each enabled task in this order: discovery, rtnetlink, sni_router_sync, technitium_sync, dns_policy, filter_lists_sync, technitium_versions, tunnel_key_file, tunnel_policy, tunnel_status, ddns_sync, home_address, newcomers, move_verifier, active_scan, category_fetch, network_sweep, yt_sync, yt_live, the integration folders' jobs, gateway_keepalive, mdns_lookup, arp_stall_detector.
6. `sdnotify.ready()`, then the main loop. Under Docker there is no `NOTIFY_SOCKET`, so `ready()` and the per-heartbeat `watchdog()` are no-ops; they exist for a systemd `Type=notify` unit, which the repo doesn't ship for the controller.

Each background task opens its own connection on its own thread and calls `db.init_db_once()`, which skips the migration pass when this process already ran it on the same file and `PRAGMA schema_version` is unchanged; a dozen concurrent migration passes used to time out on the write lock at every start (`tests/test_db_init_once.py`). `common/category_fetch.py`'s `run_loop()` still calls the full `db.init_db()`.

## The main loop

```text
 main thread, every --poll-interval (5 s)               heartbeat-pacer thread, every 2 s
 ----------------------------------------               ---------------------------------
 link.found_dead()? -> link.reconnect()                 heartbeat(seq) ---------------> arp-worker
 else ReconcileCycle.run():                             <- heartbeat_ack: sent_counters,
   desired = db_backed_desired_state(conn, gw)              consecutive_send_failures
   gen = reconcile(applied, desired)                    (ArpSendHealth), unknown_requesters (Newcomers)
   gen? replace_targets ------------------------------>  sdnotify.watchdog()
        <- generation_applied                           on WorkerConnectionError:
   write_desired_policy(compute_desired_policy())  ->DB      mark the link dead
   report_healthy / report_fail_open (send failures) ->DB  on fault entering_repair_only_mode:
 link.report_repair_only()                        ->DB       queue the reason for the main thread
                                                        any failure: controller_heartbeat event
 nftables-manager polls interception_runtime.desired_policy_json (NFTABLES_POLL_INTERVAL, 5 s)
```

`ReconcileCycle.run()` in order:

1. `desired_state_provider()` builds a `DesiredState(gateway, targets, full_duplex)`.
2. `compute_desired_policy(conn, exclude_ips={gateway IP})` and `write_desired_policy()`, every cycle, changed or not. A failure here is kept and raised after step 4, so arp-worker still gets its device list.
3. `reconcile(applied, desired)` returns the next generation number, or `None` when nothing changed.
4. For a new generation, `client.replace_targets(...)`. `resolution_failures` (IPs arp-worker refused: the gateway, itself, broadcast, multicast, off-subnet, non-unicast MACs) are logged; `applied` becomes the new `AppliedState`.
5. `report_fail_open(..., applied_generation=...)` when the last heartbeat reported `consecutive_send_failures >= ARP_SEND_FAILURE_THRESHOLD` (3), else `report_healthy(applied generation or 0)`.

Errors inside a cycle:

| Raised | Handling |
|---|---|
| `WorkerConnectionError` | propagates to `ControlLoop`, whose `WorkerLink.reconnect()` closes the client, tries one `WorkerClient.connect()` and writes `fail_open` ("worker connection lost: ..."); on success `applied = None`, so the next cycle re-sends from generation 1 to what may be a brand-new worker process. A failed attempt is retried on the next loop iteration |
| `WorkerError` with `action == "entering_repair_only_mode"` | `report_repair_only()` (amber badge: the worker already restored ARP itself) |
| any other `WorkerError` (e.g. `generation_rejected`) | `report_fail_open(reason)`; `applied` is left unchanged, so the same generation is re-sent next cycle |
| anything else (a DB error, a bug) | `report_fail_open(str(exc))` |

Each `fail_open` also stores whether devices are still intercepted, in `still_intercepting`; the Health page words the failure from it (`tests/test_controller_fail_open_meaning.py`):

| `still_intercepting` | When | Why |
|---|---|---|
| 0 | the reconnect failed; 3 or more ARP send failures in a row; the cycle failed and the generation applied before it had no targets | nothing is intercepted |
| 1 | the cycle failed, but a generation with targets was applied on this connection | the heartbeat has its own thread, so it keeps the worker's lease, and the worker keeps its last targets |
| NULL | the cycle failed before anything was applied on this connection; the reconnect succeeded | the worker may be a new one with no targets, or the old one with its last ones |

`repair_only` stores NULL: the worker has already restored the devices, but the next heartbeat (2 s) finds its connection closed, and the loop reconnects and sends the targets again, so it lasts about one cycle.

The steps after the failing one are skipped for that cycle. The DesiredPolicy write comes before arp-worker, so a pause or bedtime applies even while arp-worker refuses the device list. Only the main thread writes `mode`/`fail_open_reason`: the heartbeat thread only marks the `WorkerLink` dead (a `threading.Event`) or keeps a repair-only reason, and the loop performs the write.

### Heartbeat and lease

`lease.HeartbeatPacer` (a `PeriodicTask` named `heartbeat-pacer`) sends `heartbeat` every 2 s. arp-worker's lease is its poison interval (2 s) times `-lease-missed-cycles` (5): after 10 s without a heartbeat it sends one corrective ARP round, stops poisoning, sends an unsolicited `lease_expired` fault and closes the connection. It resumes only on a fresh `replace_targets`, which the controller sends after reconnecting with `applied` reset. Each heartbeat ack also carries the per-target `sent_counters` the stall detector reads.

With an unchanged desired state `ReconcileCycle` never talks to the worker, so the heartbeat is the only thing that notices a dead worker. A heartbeat can race `WorkerLink.reconnect()` and hit the client being replaced; that raises, is logged, and the next heartbeat uses the new client.

### Shutdown

SIGTERM or SIGINT sets a flag; the loop exits after its current sleep. The `finally` block stops the heartbeat pacer first, then every task in start order (`BackgroundTasks.stop_all()`; `stop()` joins for up to `interval × 5 + 1` s, so an in-flight cycle finishes), then sends `shutdown` with reason `controller_requested` (no reply awaited; arp-worker sends a corrective ARP round and stops poisoning) and closes the socket. Docker's default 10 s stop grace can kill the process before `shutdown` is sent when a task is mid-cycle; arp-worker's lease then restores ARP 10 s after the last heartbeat.

## Background tasks

Every task is started by `background_tasks.ControllerTasks` only when `--db-path` is set (the gateway keepalive needs only `--gateway-ip`). Each gets `on_error`/`on_success` from `LoopEvents.callbacks(source, message)`: a log warning plus `system_events.failure_recovery_callbacks(source)`.

| Task (thread) | Module · entry | Extra start condition | Cadence | Reads | Writes | Events source |
|---|---|---|---|---|---|---|
| Neighbour snapshot (`discovery-snapshot`) | `discovery.run_loop` → `snapshot_once()` | not `--no-discovery` | 30 s | `ip -4 neigh show` | `device_bindings`, `devices`, `network_events` (via `identity.record_binding`, source `snapshot`) | `discovery` |
| Netlink listener (`rtnetlink-listener`) | `rtnetlink_listener.run_loop` → `RtnetlinkListener` | not `--no-rtnetlink` | continuous; 1 s poll, 5 s retry after a failure | kernel `RTM_NEWNEIGH` | same, source `rtnetlink` | `rtnetlink_listener` (errors only) |
| sni-router sync (`sni-router-sync`) | `sni_router_sync.run_loop` → `sync_once()` | not `--no-sni-router-sync` | 30 s | `domains`, HAProxy, host `route_localnet` and `ip rule` | HAProxy ACLs, `/config/sni_router/*.lst`, `interception_runtime.sni_router_*`, settings `sni_router_*` | `sni_router_sync`, `sni_router_relay` |
| Technitium sync (`technitium-sync`) | `technitium_sync.run_loop` → `DnsServerWatch.check()`, then `TechnitiumSettingsSync.sync_once()` | not `--no-technitium-sync` | 60 s | `/auth/api-token`, Technitium `/api/dnsClient/healthCheck` and `/api/settings/get`, `/config/dns/status.json`, `policy.json`'s modification time, setting `dns_policy_version`, settings `dns_upstream_mode`, `dns_forwarders`, `dns_forwarder_protocol`, `dns_dnssec_validation` | Technitium `/api/settings/set` (only differing keys; web-service keys last) | `technitium_sync`, `dns_server` |
| DNS policy (`dns-policy-sync`) | `dns_policy.run_loop` → `DnsPolicySync.run_once()` | not `--no-dns-policy-sync` | 10 s | policy tables, the stored desired policy (quarantine), `access_log` (native frees), settings | `/config/dns/policy.json` (only when its version changes), `/config/dns/sets/category-<id>.hset`, setting `dns_policy_version` | `dns_policy` |
| Filter lists (`filter-list-fetch`) | `filter_lists_sync.run_loop` → `FilterListSync.run_once()`, then `service_catalog_sync.ServiceCatalogSync.run_once()` (download the blocked-services list, then refresh the turned-on services' categories, even after a failed download), when `SyncSchedule` says | not `--no-filter-list-fetch` | checks every 60 s; runs at start, daily, after Update now on the Filter lists or Services card | `filter_lists`, setting `filter_lists_run_now_requested_at`; the service list over HTTP | `/config/dns/sets/filterlist-<id>.hset` and `.rules`; `filter_lists` counts (with skips by reason), versions and errors; `service_catalog`, settings `service_catalog_updated_at` / `_error`; a service category's `category_domains` and `domains_version` | `filter_list_fetch` |
| Technitium versions (`technitium-versions`) | `technitium_versions.run_loop` → `technitium_switch.VersionSwitcher.tick()` | not `--no-technitium-versions`; the versions volume mounted; the Technitium settings sync on | 5 s; the tag check daily (retried hourly) and on Check for versions | GitHub's tags (DnsServer, TechnitiumLibrary), settings `technitium_version_requested`, `technitium_versions_check_requested_at`, the volume's `status/` and `state/`, Technitium's API, `/config/dns/status.json` | `requests/build.json`, `requests/switch.json`; settings `technitium_versions`, `technitium_versions_checked_at`, `technitium_versions_error`, `technitium_version_status`, `technitium_version_hashes` | `dns_version` |
| Tunnel key file (`tunnel-key-file`) | `tunnel_key_file.BoxKeyFile.run_loop` → `sync()` | the `optigate_tunnel` volume mounted (`--tunnel-key-path`; only with `phase3/tunnel-manager/compose.yml`) | 10 s | `tunnel_enabled`, `tunnel_box_key` (a stored secret) | `/tunnel/box.key` (0600) while away from home is on; removes it when off | `tunnel_key` |
| Tunnel policy (`tunnel-policy`) | `tunnel_policy.TunnelPolicy.run_loop` → `sync()` | same | 10 s | `tunnel_peers`, each peer's device classified as at home (`policy_state.DeviceClassifier`), interception off | `tunnel_peers.policy` (`allowed`, `bump`, `blocked`), which tunnel-manager reads | `tunnel_policy` |
| Tunnel status (`tunnel-status`) | `tunnel_status.TunnelStatus.run_loop` → `sync()` | same | 30 s | tunnel-manager's heartbeats in `tunnel_peers`, `device_bindings` (at home), the not-seen and asleep times | `tunnel_peers.status`, `status_changed_at`, `alerted_at`; ntfy alerts to the parents (`common/ntfy_sender.py`) | `tunnel_status`, `tunnel_alerts` |
| Dynamic DNS (`ddns-sync`) | `ddns_sync.DynamicDns.run_loop` → `sync()` | same | 60 s; the public address at most every 5 min, the record only when it or the name changed, or daily | `tunnel_endpoint` (the name), `ddns_token` (a stored secret), deSEC's check service | deSEC's record; setting `ddns_status` | `ddns` |
| Home address (`home-address`) | `home_address.HomeAddress.run_loop` → `sync()` | same | 60 s; the public address at most every 5 min | `tunnel_endpoint` (an IPv4 address), deSEC's check service | `tunnel_endpoint` once a new address is seen twice; setting `home_address_status`; an ntfy alert to the parents (`parent_alert.py`) | `home_address` |
| Move verifier (`move-verifier`) | `move_verifier.run_loop` → `check_once()` | the active scan is on | 10 s (fixed) | `binding_move_checks`, `device_bindings` | `binding_move_checks`, `spoof_quarantine`, bindings | `move_verifier`, `mac_spoof` |
| New devices (`newcomers`) | `Newcomers.run_loop` → `check()` | the active scan is on | 2 s (fixed) | heartbeat `unknown_requesters`, `local_network`, active bindings | nothing (UDP nudges) | `newcomers` |
| Active scan (`active-scan`) | `active_scan.run_loop` → `StaleScan.run()` | not `--no-active-scan` | 60 s | stale active bindings | nothing (UDP nudges) | `active_scan` |
| Category fetch (`category-fetch`) | `category_fetch.run_loop` (common) → `sync_categories()` when `FetchSchedule` says | not `--no-category-fetch` | checks every 60 s; every list at start, daily and after each restore; failed lists again after 15 min, doubling up to a day | `categories.subscription_url` over HTTP, setting `category_fetch_run_now_requested_at` | `category_domains`, `categories.last_synced_at`, `.last_subscription_hash`, setting `category_fetch_run_now_answered` | `category_fetch` |
| Network sweep (`network-sweep`) | `network_sweep.run_loop` | not `--no-network-sweep` | checks every 30 s; sweeps every `network_sweep_interval_minutes` (60) or on Run now | `local_network`, sweep settings | settings `network_sweep_last_run_at`, `network_sweep_last_host_count` | `network_sweep` |
| YouTube sync (`yt-sync`) | `yt_sync.run_loop` | not `--no-youtube-sync` | checks every 300 s; syncs every `yt_sync_interval_hours` (3) or on Sync now | `yt_*` tables, YouTube Data API | `yt_videos`, `yt_channels`, `yt_api_calls`, YouTube settings; prunes | `yt_sync`, `yt_quota` |
| YouTube live check (`yt-live`) | `LiveCheck.run_loop` | same as `yt-sync` | checks every 60 s; runs every 15 min, or after 5 min when the Watch page asks | streaming channels with live streams on for someone, and streams approved one by one | `yt_videos` (`live_state`), `yt_channel_live`, `yt_live_checked_at` | `yt_live` |
| Integration folders' jobs | each folder's `controller.py` `TASKS`, via `BackgroundTasks.start_integration_folders()` ([integration folders](../architecture/integration-folders.md)) | not `--no-integration-tasks` | the job's own | the job's own | the job's own | each `FolderTask.source` |
| Gateway keepalive (`gateway-keepalive`) | `gateway_keepalive.run_loop` | `--gateway-ip` given | 20 s | — | nothing (a UDP nudge to the gateway) | `gateway_keepalive` |
| Router watch (`router-watch`) | `router_watch.RouterWatch.run_loop` → `check()` | `--gateway-ip` given | 30 s (fixed) | `interception_runtime` | nothing; an ntfy alert to the parents once a changed router is seen twice in a row | `router_change` |
| mDNS lookup (`mdns-lookup`) | `mdns_lookup.run_loop` → `lookup_once()` | not `--no-mdns-lookup` | 120 s, 5 devices | devices awaiting login | `device_bindings.hostname` | `mdns_lookup` |
| ARP-stall detector (`arp-stall-detector`) | `arp_stall_detector.run_loop` → `check_once()` | not `--no-arp-stall-detector` | 10 s | heartbeat `sent_counters`, desired targets, `arp_stall_detector_enabled` | `arp_stall_incidents` | `arp_stall_detector`, `arp_stall` |

### The PeriodicTask contract

`common/periodic.py` `PeriodicTask(interval, task, on_error=None, on_success=None, on_stop=None, *, thread_name, stop_event=None, first_cycle_always=False)` is the shared thread primitive (`HeartbeatPacer` is a thin subclass). It is in `common/` so the dashboard's loops use it too:

- Runs `task()` immediately on `start()`, then every `interval`, so a 24 h task still runs at startup. A `stop()` before the first cycle skips it, unless `first_cycle_always`.
- `stop_event` is the caller's own `threading.Event`; setting it stops the task as `stop()` does.
- A raising `task` is reported to `on_error` and the loop keeps ticking; `on_success` fires after every non-raising cycle (`failure_recovery_callbacks()` turns that into one `recovery` row after a failure streak).
- `on_error`, `on_success` and `on_stop` are each wrapped by `_safe_report()`: a callback that raises (typically "database is locked" while writing an event) is logged and swallowed, never killing the thread.
- `on_stop` runs exactly once on the task's own thread at exit, the place to close a thread-affine connection (`RtnetlinkListener._close_conn()`).
- `stop_requested` lets a task with its own inner loop (the netlink listener) cooperate with shutdown.
- **A loop's own connection**: `PeriodicTask.with_connection(interval, sync, *, thread_name, ...)` calls `sync(conn)` every cycle with a connection opened on the loop's thread at its first cycle (`ThreadConnection`: a sqlite3 connection only works on the thread that opened it). `PeriodicTask.with_built(interval, build, step, ...)` is for a loop that keeps objects across cycles: `build(conn)` makes them on the first cycle, and again after a build that raised, on the same connection; then every cycle calls `step(built)` (`dns_policy`, `technitium_sync`, `technitium_versions`). Every loop but `yt_sync`, which keeps more state between cycles, uses one of the two.
- **A dashboard loop**: `PeriodicTask.in_background(interval, step, *, thread_name, failure, stop_event=None)` is `with_connection()` whose only failure handling is `log.exception("<thread_name>: <failure>")`; it always runs the first round (the dashboard's tests set the stop first to get exactly one) and returns the thread. `CarriedState(check)` is a step that hands `check(conn, state)`'s result to the next cycle (`ipv6_watch`, `schedule_coverage`).
- **A run-now button**: `RunNowRequest.seen_at_start(setting)` reads the setting's value on the caller's thread before the loop starts, so that value counts as seen; `consume(conn)` is True once for each new value (`network_sweep`, `yt_sync`). `RunNowRequest.stored(setting)` is the same first read for a loop whose own schedule tracks requests (`filter_lists_sync.SyncSchedule`, `category_fetch.FetchSchedule`).
- The interval is fixed at construction. Loops whose cadence is an admin setting (`network_sweep`, `yt_sync`) tick on a short fixed interval and decide inside `task()` whether work is due, so a settings change applies without a restart.

## Policy computation

### ARP targets

`desired_state.db_backed_desired_state(conn, gateway, full_duplex)`:

- Every active `device_bindings` row, LEFT JOINed to `devices` and `groups`, minus rows whose device or group has `ignored = 1`. `is_authenticated` plays no part: interception scope and policy are separate axes.
- One target per MAC, its most recently seen active binding.
- Minus managed phones at home whose tunnel is locked on or that are in an emergency bypass (`controller/unintercepted_phones.py` `UninterceptedPhones`): a `managed_devices` heartbeat less than `HEARTBEAT_FRESH_SECONDS` (45 minutes) old saying `always_on` and `lockdown`, or carrying `bypass_since_ms`, with no removal requested, and its `tunnel_peers.last_endpoint` at home (`tunnel.HomeNetwork`, so a phone away on mobile data doesn't exempt its MAC on the LAN). A locked-on phone's traffic reaches the box through the tunnel, and the 2-second announcements kept it awake all night; a bypassed one's isn't to be filtered. Only the `wifi_address` in its heartbeat is left out, when the phone's own device holds it or an unassigned device with a randomized MAC does, which is the phone itself on one; its MAC at any other address stays a target. A locked-on phone at its own device's address must also have been heard (check-in or tunnel handshake) within `TUNNEL_ALIVE_SECONDS` (20 minutes); interception then costs it battery, not its internet. A bypassed phone without a reported address (an older app) is known by its MAC. A heartbeat saying neither, silence, a tunnel from elsewhere or a removal request makes the phone a target again at the next cycle.
- Orphaned bindings (device deleted, `device_id` NULL via `ON DELETE SET NULL`) stay targets.
- Plus every `spoof_quarantine` IP not already a target, so the quarantine has traffic to drop.
- None at all while interception is turned off from the dashboard (`interception_off.read()`): the generation switch then sends every device arp-worker was intercepting a corrective pass. An off setting that can't be read raises, so the cycle reports `fail_open` and nothing new is applied.
- The gateway's own binding is not filtered here. arp-worker's `ValidateTargets` refuses it (reason `is_gateway`) along with self, broadcast, multicast and off-subnet addresses, and lists it in `resolution_failures`.

### Generations

`reconcile.reconcile(applied, desired)` returns `1` when nothing has been applied on this connection, `None` when the gateway, the order-insensitive set of `(ip, mac)` pairs (`DesiredState.target_key()`) and `full_duplex` all match the last applied state, and `applied.generation + 1` otherwise. A needless generation switch would interrupt arp-worker's corrective-restore bookkeeping.

### DesiredPolicy for nftables-manager

`policy_state.compute_desired_policy(conn, now=None, exclude_ips=frozenset())` returns sorted IPv4 lists under the keys `authenticated`, `unauthenticated`, `bypass`, `quarantine` (the four mutually exclusive classes, `policy_class.to_set_name()`) and `bump` (orthogonal), plus `pin_enforce` (authenticated devices whose own `dns_pin_enforce` or their person's is on) and `pin_expected` (the `dns_pin_expected` allow-list's networks). `write_desired_policy()` upserts it as JSON into `interception_runtime.desired_policy_json` (singleton row 1, created on first write), adding `"interception_off": true` while interception is turned off from the dashboard; nftables-manager then removes its table. `ReconcileCycle` calls `interception_off.end_if_due()` first, which clears a timed off that has ended and logs it. nftables-manager reads it once a cycle (`Store.ReadPolicy()` in `phase3/nftables-manager/internal/dbsource/sqlite.go`); a NULL column means "not computed yet", which it does not treat as an empty policy.

Per active binding (LEFT JOIN `devices`, `groups`, `users`):

| Step | Rule | Set |
|---|---|---|
| Base class | `classify_device(row, group_ignored)`: device or group `ignored` → BYPASS; `quarantined_at` → QUARANTINE; `is_authenticated`, or `bypass_login` on the device or its group (skip-login) → AUTHENTICATED; else PREAUTH | `bypass` / `quarantine` / `authenticated` / `unauthenticated` |
| Pause and lockout overlay | unless BYPASS: a whole-house pause (`household_paused_at` set, except the device id in `household_pause_exempt_device_id`), the person's `users.paused_at`, or an active `lockout_all` schedule targeting the device (`schedule_eval.is_full_lockout_active()`, override- and fallback-aware) → QUARANTINE | `quarantine` |
| Bump | final class AUTHENTICATED and `bump_eligible()` (`bump_enabled` and AUTHENTICATED) | also `bump` |
| Gateway | IPs in `exclude_ips` (the gateway, from `ReconcileCycle`) | none |
| MAC spoofing, borrowed addresses | IPs in `spoof_quarantine` are removed from every set | `quarantine` only |

The overlay never writes `devices.quarantined_at`: a manual quarantine and a pause or bedtime lockout stay independent, and the overlay vanishes the moment its cause does. An orphaned binding classifies as PREAUTH. The nft side of these sets is in [interception](../server/interception.md); the person-level view is [devices and identity](../features/devices-and-identity.md).

## IPC to arp-worker

`controller/ipc_client.py` mirrors `phase3/arp-worker/internal/ipc/protocol.go`: one JSON object per line over an `AF_UNIX` stream socket, every message carrying `"v": 1` (`PROTOCOL_VERSION`). The server side (one connection at a time, `SO_PEERCRED` uid check, dispatch, `Notify()`) is in [interception](../server/interception.md).

| Direction | `op` | Fields | Controller side |
|---|---|---|---|
| controller → worker | `replace_targets` | `generation`, `gateway {ip, mac}`, `targets [{ip, mac}]`, `full_duplex` | `WorkerClient.replace_targets()`; expects `generation_applied` |
| worker → controller | `generation_applied` | `generation`, `target_count`, `resolution_failures` (IP strings) | `GenerationApplied` |
| controller → worker | `heartbeat` | `sequence` | `WorkerClient.heartbeat()`; expects `heartbeat_ack` |
| worker → controller | `heartbeat_ack` | `sequence`, `sent_counters {ip: count}`, `consecutive_send_failures`, `unknown_requesters [{ip, mac}]` (left out when empty) | `HeartbeatAck` |
| controller → worker | `shutdown` | `reason` | `WorkerClient.shutdown()`; sends without waiting for a reply |
| worker → controller | `fault` | `reason`, `action` | raised as `WorkerError(reason=..., action=...)` |

| Fault `reason` | `action` | When | Controller reaction |
|---|---|---|---|
| `lease_expired` | `entering_repair_only_mode` | unsolicited, after 10 s without a heartbeat; the worker then closes the connection | `repair_only`, then reconnect and re-send |
| `gateway_malformed`, `gateway_unverified`, `gateway_changed` | `generation_rejected` | a `replace_targets` whose gateway can't be parsed, doesn't answer a live ARP exchange, or answers it with another MAC (`gateway_changed`: `common/router_change.py`; `router_watch.py` tells the parents) | `fail_open` with the reason; the generation is not recorded and is re-sent next cycle |
| `malformed_json`, `unsupported_version`, `malformed_replace_targets`, `malformed_heartbeat`, `malformed_shutdown`, `unknown_op` | `connection_closed` | protocol error; the worker closes the connection | `fail_open`, then a connection error and reconnect |

- **Errors.** `WorkerConnectionError` (a subclass of `WorkerError`) means the socket itself failed: a send or recv `OSError`, a timeout, or EOF before a full frame. `ControlLoop` reconnects. A plain `WorkerError` means a healthy connection carried a fault, a wrong `v` or an unexpected `op`.
- **Timeouts.** `WorkerClient.connect(path, timeout=5.0)` sets a 5 s socket timeout that applies to every later send and recv.
- **Concurrency.** Each request holds `WorkerClient._lock` for its whole send-then-read, so the heartbeat thread and the main thread never interleave frames; `close()` takes the same lock so a socket is never closed under a blocked `recv()`.
- **Versioning.** A version change means changing both files and `PROTOCOL_VERSION` together; the worker refuses any other version with `unsupported_version`.

## Discovery

| Source | Module | Detects | Writes | Cadence | Limits |
|---|---|---|---|---|---|
| Live neighbour events | `rtnetlink_listener.py` | `RTM_NEWNEIGH`, `AF_INET`, a trusted NUD state, on the `--lan-iface` ifindex | `record_binding(source="rtnetlink")`; confirmed when REACHABLE, NOARP or PERMANENT | as events arrive | ignores `RTM_DELNEIGH`, `AF_BRIDGE` FDB noise and IPv6; the ifindex is re-resolved per socket |
| Neighbour snapshot | `discovery.py` | `ip -4 neigh show` lines with an `lladdr` and a trusted state (`_TRUSTED_STATES`) on `--lan-iface` | `record_binding(source="snapshot")`; STALE, DELAY and PROBE are unconfirmed | 30 s | IPv4 only |
| Active scan | `active_scan.py` | nothing itself: one empty UDP datagram to port 39999 of each active binding older than 300 s makes the kernel ARP it; those nudged longest ago go first, then the oldest | nothing; the two sources above record the result | 60 s | 5 per cycle |
| New devices | `newcomers.py` | nothing itself: the same nudge to an address arp-worker heard asking for the router and has no target for | nothing; the kernel's ARP exchange is recorded as above, never the request, which can be forged | 2 s; again after 10 s, 3 times at most | 64 waiting, 16 per cycle; only on arp-worker's own network and in `local_network` when that is set, and not one already bound there |
| Network sweep | `network_sweep.py` | nothing itself: the same nudge to every host address in `local_network` | sweep status settings | `network_sweep_interval_minutes` (default 60), Run now | 4096 addresses max; unparseable CIDRs skipped; nothing while `local_network` is empty |
| mDNS hostnames | `mdns_lookup.py` | a reverse-PTR answer from the device itself (query to `224.0.0.251:5353` with the QU bit, so the reply is unicast) | `device_bindings.hostname`, display only | 120 s | 5 devices per cycle, 1 s each; replies from any other source IP ignored; compression-pointer loops capped (`_MAX_NAME_JUMPS`) |
| Gateway keepalive | `gateway_keepalive.py` | keeps the kernel's own neighbour entry for the gateway resolved, which forwarding for every intercepted device depends on | nothing | 20 s | — |
| Move verifier | `move_verifier.py` | whether a held move's old IP still answers, and for an ordinary device which address answers ICMP and whether the new IP is another device's | binding move, `spoof_quarantine`, or nothing | 10 s | 60 s settle, 10 s answer window |

nftables-manager adds one more nudge source: LAN senders that are in no set (typically a device that just changed IP) are nudged so the netlink listener records the move within seconds. See [interception](../server/interception.md).

### How bindings are written

Every binding-creating source funnels through `common/identity.py` `record_binding(conn, mac, ip, source, confirmed=..., allow_held_move=...)`, one `BEGIN IMMEDIATE` transaction:

- An IP outside `local_network` is dropped (no check while the setting is empty).
- A repeated `(mac, ip)` only refreshes `last_seen_at` (and `last_confirmed_at` when confirmed); an orphaned binding re-links to the device with its MAC.
- An unconfirmed sighting never takes an IP or a MAC away from another active binding.
- An IP now seen with a new MAC, or a MAC seen at a new IP, deactivates the old row and logs `network_events` `ip_reassigned` / `ip_changed`; a move also writes a `device_discovery` info event.
- A confirmed move of an Ignore or Bypass device's MAC (the device's or its group's `ignored`/`bypass_login`) while it still holds another IP is held in `binding_move_checks` instead. So is any device's confirmed move back to an address it held before.
- A MAC never seen before gets an auto-created PREAUTH `devices` row (`is_authenticated = 0`) and a "New device discovered" `device_discovery` event.

The model behind this (bindings, auto-creation, enrollment) is in [devices and identity](../features/devices-and-identity.md).

### Held moves and spoof quarantine

`move_verifier.check_once()` advances each `binding_move_checks` row:

1. `SETTLE_SECONDS` (60 s) after detection it nudges both IPs and stamps `nudged_at` (an old entry that is REACHABLE at that moment is recorded as a sighting: the nudge sends no ARP for it, and it can expire before step 2); the kernel keeps a moved device's old entry REACHABLE for up to ~45 s.
2. `ANSWER_SECONDS` (10 s) later the old address counts as answering if the binding's `last_confirmed_at` is no older than the nudge, or the kernel holds it confirmed now (`AddressProbe.confirmed_now()`: a nudge sends no ARP for a REACHABLE entry). If it isn't answering, the move is applied with `record_binding(..., source="active_scan", allow_held_move=True)`.
3. If it is answering, an Ignore or Bypass device has two machines on one MAC: the new IP goes into `spoof_quarantine` and a `mac_spoof` error event is logged (the admin clears it on the Devices page).
4. For any other device, the move is applied only if no other device is bound to the new IP, the new IP answers an ICMP echo and the old one doesn't (`AddressProbe.answers_echo()`, an unprivileged datagram socket, so it needs `net.ipv4.ping_group_range` to include root). Otherwise the binding stays and a `move_dismissed` network event is recorded. If the socket isn't allowed, nothing answers and the binding stays.
5. When the binding stays, `BorrowedAddress` decides whether the new IP is taken from another device: one is bound there, hasn't been confirmed since the move was held, and the kernel still has the IP at this MAC after the nudge (`AddressProbe.still_known()`). Left alone, the address would keep that device's policy, even while this one is paused. It goes into `spoof_quarantine` with one `mac_spoof` error event, and the other device's binding ends until it is confirmed there again, which also lifts the quarantine. Every pass nudges a quarantined address its own device was only heard from at (`_confirm_returned_owners()`): the box sends such an address nothing, so the kernel wouldn't check it by itself. Each later sighting is checked again without an event; if the device's own address has stopped answering, the move is applied and the quarantine lifted.

With the 10 s loop, a genuine held move takes 70–90 s, during which the new IP is not intercepted. A copy of the MAC used while the real device is offline can't be detected; see [security](../security/overview.md).

## sni-router sync

`sni_router_sync.sync_once()` every 30 s:

| Step | What | Notes |
|---|---|---|
| 1 | `bump_splice_domains.lst` ← every `domains.pattern` with mode `bump` or `splice`, wrapped as `(?i)` + `domain_suffix_regex_body()` | unscoped: sni-router only decides "may this need Squid"; the per-device decision stays in Squid's helpers; `trusted` domains are excluded |
| 2 | `ech_placeholders.lst` ← `KNOWN_ECH_PLACEHOLDER_PATTERNS` (`^cloudflare\-ech\.com$`) | always pushed, even with no domains, so an ECH connection fails closed into Squid |
| 3 | `_capture_backend_stats()`: `show stat` → settings `sni_router_stat_squid_backend`, `sni_router_stat_direct_backend` | best effort; read by the Health page, which has no admin-socket access of its own |
| 4 | `_check_relay_prerequisites()` | host `net.ipv4.conf.all.route_localnet` is `1`, and `ip rule show` contains `fwmark 0xc15 lookup 3140`; unreadable inputs are skipped |

Each list goes through `_reconcile_acl_file()`: an atomic on-disk rewrite under `/config/sni_router/` (`.tmp` then `os.replace`, so HAProxy restarts from a complete file), then `show acl <file>`; when the live list differs, one versioned swap: `prepare acl <file>` → `add acl @<ver> <file> <pattern>` per pattern → `commit acl @<ver> <file>`. A `clear acl` followed by re-adds once left bump and splice domains matching nothing and relayed straight out. Every pattern is escaped with `haproxy_admin_client.escape_cli_arg()` because HAProxy's CLI eats backslashes, and every reply is checked with `command_ok()`. When a list gains a pattern, `_cut_passthrough_connections()` then sends `shutdown sessions server direct_backend/passthrough`: connections opened before the pattern was listed were relayed straight out and HAProxy never looks at them again, so they are closed and each device reconnects through the new list (a tablet kept watching for four minutes after Crunchyroll was switched back on). The cut stays owed across cycles until HAProxy accepts it. Removing a pattern closes nothing.

A pattern `portable_regex.PortableRegex` doesn't accept is left out of the list (HAProxy refuses the whole list over one it can't read), named in the `sni_router_left_out_rules` setting and in one `sni_router_rules` event.

The admin socket is `/run/sni-router/haproxy-admin.sock` (`DEFAULT_ADMIN_SOCKET_PATH`): one command per connection, 5 s timeout. Health is written by `run_loop`'s task: `health.report_sni_router_healthy()` after a clean cycle, `report_sni_router_fail_open(str(exc))` and a re-raise otherwise. A relay prerequisite problem does not fail the cycle: it is stored in the `sni_router_relay_problem` setting (deleted when fixed), with a `sni_router_relay` error or recovery event only when it appears, changes or clears. The HAProxy side is in [sni-router](../server/sni-router.md).

## Technitium sync

Every 60 s, first `technitium_sync.DnsServerWatch.check()`, then `technitium_sync.TechnitiumSettingsSync.sync_once()`:

0. `DnsServerWatch.check()`: `common/dns_status.py`'s judgement of the DNS server (Technitium answering its health check, the DNS App's status.json fresh, the newest policy in force); a `dns_server` error event when a problem appears or changes and a recovery when it clears (see [Technitium](../server/technitium.md#health-and-statistics)). Policy problems wait out the first minute after the controller starts. It runs first so a stopped Technitium is recorded although step 2 then fails; an exception in it is logged and never stops steps 1–4.
1. `DesiredTechnitiumSettings(ResolverSettings.load(conn), TechnitiumPorts(dns_port, api_port)).params()`: the fixed settings, the listeners `0.0.0.0:<dns_port>` and `127.0.0.153:53` (the box's own, `dns_layout.BOX_RESOLVER`), the API on `127.0.0.1:<api_port>`, and the resolver choice.
2. `client.get_settings()`, then `SettingsDiff`. It raises when Technitium doesn't report a desired key, before any write. Values compare in `settings/set`'s text form; listener lists compare in any order; `null` reads as `false`.
3. `ApiBindWatch.check(webServiceLocalAddresses, api_port)`, which records it with `tcp_listen_addresses(api_port)`: a `dns_server` error event when the API is set to, or actually listening on (`/proc/net/tcp*`, the host's namespace), anything but `127.0.0.1` (once per distinct finding), and a recovery when it is back. A failure to record the event is logged and never stops step 4.
4. One `set_settings()` call with the differing keys, then one more with the differing web-service keys (`webServiceLocalAddresses`, `webServiceHttpPort`, `webServiceEnableTls`), which restart the web service. `forwarders` and `forwarderProtocol` are always sent together.

The client reads the token from `/auth/api-token` on its first call and again after an `invalid-token` reply (a rotated token), retrying once when the file changed. A missing or malformed file raises before any request. Any failure raises, and `LoopEvents` turns it into a `technitium_sync` event. Settings and reasons: [Technitium](../server/technitium.md#settings-optigate-enforces).

## DNS policy

`dns_policy.run_loop()` (thread `dns-policy-sync`, every `--dns-policy-interval`, 10 s) runs `DnsPolicySync.run_once()`:

1. `PolicyCompiler(conn, block_page_ip, sets, filter_lists).compile(now)` (one compiler per sync): `dns_rules.EligibleDevices.load()` once, then the rule sources in order (quarantine, bump denies, splice denies, native frees, embedded players, anti-DoH, ECH strip, Always Allow) as JSON; `categories` from `dns_rules.CategoryRules`, each named category's set file exported first (`dns_sets.CategorySetExporter`, below); `filter_lists` from `_filter_lists()`, the enabled lists whose two files carry one version, each with `own` (below); `rewrite_scope` (`filter_lists.RewriteScope`) and `client_refs` (`client_refs.ClientRefAddresses`, from the same `EligibleDevices` rows); `safesearch` from `_safesearch()` (the household switch, `users.safesearch` and the enabled engines' rewrites); `local_names` from `_local_names()` (OptiGate's hostname first, then the admin's names); `protections` from `_protections()` (the three settings, `common/dns_protections.py`); `version` is the SHA-256 of the body without `version` and `generated_at`.
2. `PolicyFileWriter.write()`: `<--dns-dir>/policy.json` is replaced (`common/atomic_file.AtomicFile`, mode 0644) only when its `version` differs from the file's, so `generated_at` keeps the time the content first appeared. The file is parsed again only when its size or modification time changes. A write logs `dns policy <first 12 hex> written: N rules, M devices`.
3. The `dns_policy_version` setting is set to that version when it differs, after the file.
4. `CategorySetExporter.remove_unreferenced()` deletes the set files of categories the policy no longer names.

A failed cycle (no `/config/dns`, a database error, a rule that fails its checks) raises: a `dns_policy` error event, and the last file stays in force. The loop needs no Technitium settings. The rule sources and the file's schema are in [DNS filtering](../features/dns-filtering.md#the-policy-file).

### Category sets

`dns_sets.CategorySetExporter` lives as long as the loop. For each category the policy names it compares `categories.domains_version` with the header of `/config/dns/sets/category-<id>.hset` and rewrites the file (`common/hashed_set.py`, temp file and rename, mode 0644) only when they differ, logging `category <id> set written: <n> names, version <v>, <s> s`. It remembers each category's regex entries by version, so an unchanged category costs one query and one header read; the first cycle after a start, and each new version, reads every row of the category once (a 950,000-entry list: seconds of CPU and about 45 MB of memory while it runs). The version changes only through `db.bump_category_domains_version()`, which every writer of `category_domains` or `category_overrides` calls.

Category sizes (for the 5,000-entry line between small and big) come from `dns_rules.CategorySizes`, which also lives as long as the loop: each compile reads them once for both `CategoryCoverage` and `CategoryRules`, and a category is counted again only when its `domains_version` changed, so unchanged lists cost no counting however large they grow. A chunked sync keeps its old count until its last chunk renews the version, the same moment the plugin's copy changes.

The scale that matters most is not the list sizes but `NativeFreeRules`: up to 2,000 hosts, each asked of `CategoryCoverage` against every small category's keys (about 8,800 in a real household), once per compile. `covering_keys()` therefore looks a plain key up through the host's own suffixes; only a key that needs a regex is tried one by one. A cycle's time is added to its interval (`PeriodicTask` waits after the work), so a slow compile also delays how soon a policy change reaches the DNS App.

### Filter lists

`controller/filter_lists_sync.py` keeps the household's filter lists compiled ([Filter lists](../features/filter-lists.md)). Each enabled `filter_lists` row is fetched with `category_fetch._fetch()` (public-only redirects, 20 s for each wait and 300 s in all, 64 MiB) or read from `rules_text` for a local list, parsed by `common/filterlist_parser.py`, and compiled into set entries and `.rules` lines (a rule with DNS options is an `S` or `E` line with its keys, a plain `$badfilter` a set entry with the badfilter flag); each update loads `client_refs.ClientDirectory` once first, so every list of the update resolves `$client` names against the same household; regex constructs .NET's non-backtracking engine refuses are counted as skipped instead. Before parsing, each list goes through `filterlist_preprocess.ListPreprocessor`, built with the same fetch: its `!#include` files are read in place (the list's directory only, 3 deep, 64 MiB in all, none started after 600 s) and its `!#if` blocks applied for uBlock Origin on desktop Chromium. A failed include, a path outside the directory, a cycle or a list over a limit fails that list's update like a failed fetch. The row also gets `skipped_by` (reason → count) and `excluded_count`, on every update. A list with includes logs `filter list '<name>' includes <n> files`. The digest is over the compiled form, so a list whose comments change keeps its version. A list whose digest changed, or whose files don't carry `rules_version` (missing, damaged, another list's after a restore), gets a new random version: the set, then the `.rules` file, then the row, logging `filter list '<name>' compiled: <n> names, <m> other rules, version <v>`. A fetch failure, or an unexpected error in reading one list, stays on its row (`last_error`) and leaves the last files in force; so does an answer that compiles to no rules for a list that had some (an error page served as 200, a cut-off download). Files of lists no longer enabled are deleted at the end of a run once `policy.json` no longer names them, temp files included; a `sets/` replaced by a link is refused. A run that raises (a database or disk error) is retried after 15 minutes (`RETRY_SECONDS`), or at the next Update now, not every minute. The schedule runs at start, `--filter-list-interval` seconds after the last update, and after each new `filter_lists_run_now_requested_at` value (the value present at start counts as seen). The policy names a list only when both its files carry one version (`PolicyCompiler._filter_lists()`). Next to them it keeps the list's text, includes in place, with the lines each set entry came from (at most 10) and each `.rules` line's line, in `sets/filterlist-<id>.source.gz` under the same version (`common/filter_lists.ListSource`), for Check a name. A list compiled before this was kept gets its text on its next cycle without a new version; a text over 16 MiB keeps none, and a write that fails is a warning in the log, never a failed update.

## YouTube catalogue sync

`yt_sync.run_loop()` ticks every `CHECK_INTERVAL_SECONDS` (300 s): `prune()` at most once an hour (`PRUNE_INTERVAL_SECONDS`, a `periodic.Throttle`), `check_quota_alerts()`, then `sync_once()` when due. The end-to-end feature is in [YouTube](../features/youtube.md).

- **When.** On the first tick after start; then every `yt_sync_interval_hours` (default 3, clamped 1–24), but no more often than every `SLOW_INTERVAL_HOURS` (6) once today's non-search units pass 90 %; and on request. The dashboard requests a sync by writing `yt_sync_run_now_requested_at` (Sync now, switching the integration on, approving a channel); each new value is consumed once, and the value present at startup counts as already consumed.
- **Guards.** Nothing is fetched unless `yt_enabled` is `1`, `yt_api_key` is set and today's quota isn't marked exhausted.
- **Channels.** `sync_channel()` per `yt_channels` row, least recently synced first, for each `PlaylistKind` (the `UULF<id>` regular and `UUSH<id>` Shorts playlists, and the `UULV<id>` live-stream playlist while the channel's `include_live` is on; 50 ids a page, newest first). Live streams keep their place in `yt_channel_live` instead of `yt_channel_backfill` and have their own limit; the frequent check between syncs is `controller/yt_live.py` ([YouTube](../features/youtube.md#live-streams)):
  - **New uploads** (`_sync_front()`): pages from the newest until a page reaches an already-cached video. Skipped for a kind whose loading hasn't started, because the first back-catalogue page is the newest one anyway.
  - **Back catalogue** (`_backfill()`): up to `BACKFILL_PAGES_PER_RUN` (10) older pages per kind per run, resuming from the `yt_channel_backfill` row's `page_token` and saving it after every page, so a restart carries on where it stopped. A kind stops when the playlist ends (`done = 1`) or when its cached count reaches `yt_channel_video_limit` (default 5,000; 200–20,000); new uploads still arrive past the limit. Once today's non-search units pass `BACKFILL_MAX_PERCENT` (50 %), loading older pages waits for the next quota day, except a new channel's first `FIRST_SYNC_PAGES` (4) pages, so a new approval is never left empty. A page token YouTube rejects (HTTP 400) deletes the row and the kind restarts from the newest page.
  - Each page's unknown ids are fetched with `videos.list` and stored by `store_page()` / `yt_api.upsert_video()`, which also teaches `is_short` to cached rows where it was unknown, and whether a video is a stream from the playlist that listed it. Then `yt_channels.last_synced_at` is stamped and `sync_error` cleared. A failing channel gets `sync_error` and the rest continue; `QuotaExceeded` stops the channel loop.
- **Refresh.** `refresh_stale()` re-fetches up to `REFRESH_VIDEOS_PER_RUN` (1,000) catalogue or approved videos last synced more than 25 days ago (YouTube allows storing API data 30 days); videos YouTube no longer returns are marked `embeddable = 0`.
- **Result.** `yt_last_sync_at` is set; on any failure `yt_last_sync_error` is set and the run raises (a `yt_sync` error event), otherwise the error setting is deleted. A requested run logs a `yt_sync` info event with its counts.
- **Pruning.** `yt_search_items` older than `yt_search_retention_days` (default 5), `yt_search_cache` older than 24 h, `yt_watch_events`, `yt_searches`, `yt_api_calls` and decided `yt_requests` older than 30 days, and unapproved non-catalogue `yt_videos` older than 30 days. Approved content is never pruned.
- **Quota.** Every API request goes through `common/yt_api.py` `call()`, which writes a `yt_api_calls` row and refuses without a key or once Google reported the quota exhausted for the Pacific-time day (`yt_quota_exhausted_day`). `check_quota_alerts()` logs one `yt_quota` info event per quota day each when the search allowance is spent and when units pass 90 % (flags in `yt_quota_alert_level`).

## Category subscription fetch

`common/category_fetch.py` lives in `common/` because the dashboard's per-category Sync now calls it too. Each cycle, `sync_categories()` fetches every `subscription_url` (20 s for each wait and 300 s in all, 64 MiB cap, redirects to private addresses refused, `include:` lines resolved), stores the `re.escape()`d domains as `source='subscription'` rows in one transaction, and skips the rewrite when the content hash matches and the rows exist. An error in one category, expected or not (only a database error ends the pass), is recorded and the others continue; once every list was tried, a pass with failures raises one `CategoryFetchError` naming them, so the Events page has a `category_fetch` error row, and `on_success` (the recovery row) runs only after a pass with none, never on a check where nothing was due. `FetchSchedule` runs every list at start, `--category-fetch-interval` seconds after the last full pass, and after each new `category_fetch_run_now_requested_at` (a backup restore writes it: the restore empties every downloaded list); the value present at start counts as seen. Lists that failed are tried again on their own after `RETRY_SECONDS` (15 minutes), doubling after each failed retry up to the interval. A full pass then records the request it read in `category_fetch_run_now_answered`, which Health reads. Details are in [DNS filtering](../features/dns-filtering.md).

## Technitium versions

`controller/technitium_switch.py` relays the admin's choice of Technitium release (`controller/technitium_versions.py` lists the releases and runs the loop); the whole flow is in [Technitium → Technitium versions](../server/technitium.md#technitium-versions). One job at a time: `queued` → `building` (not for the bundled release; quick when the builder still holds an unchanged build) → `switching` → `verifying` → `done`. A failed step ends in `failed`; a failed start ends in `rolled_back`, and so does a failed check after `switching_back`. Limits: the builder takes the request within 120 s and finishes within 45 min; the entrypoint takes the switch within 90 s and ends it within 6 min (a result that arrives later is still taken and checked); the check after it passes within 120 s and needs a DNS App status written since that start. The job lives in the setting `technitium_version_status`, so a controller restart picks it up where it was. A `needs_build` from the entrypoint (after an OptiGate update) starts a rebuild job of its own. `VersionSwitcher` runs the job through its parts: `JobIntake` starts one, `BuildStage` and `SwitchStage` move it, `JobPhases` times its phases, `SwitchMemory` keeps the job and the handled ids in `technitium_version_status` (saved even when a step raises, so the next tick retries a taken request), and `StraySwitchReports` reports switches no job asked for.

## Health reporting

`controller/health.py` writes `interception_runtime` (singleton row 1, created by the first upsert). Every write goes through `_safe_write()`, which also stamps the subsystem's `*_last_reported_at` and swallows and logs any exception, so a failed status write ("database is locked") never escapes the `except` block it is usually called from.

| Column | Written by | Values |
|---|---|---|
| `mode` | `report_healthy()`, `report_fail_open()`, `report_repair_only()`, from the main thread only | `running`, `fail_open`, `repair_only` (`stopped` is the schema default and is never written) |
| `applied_generation` | `report_healthy()`; `report_fail_open()` when given a generation | the last generation arp-worker confirmed; left as is when the cycle itself failed |
| `last_healthy_at` | `report_healthy()` | UTC timestamp |
| `fail_open_reason` | `report_fail_open()`, `report_repair_only()`; NULL after a healthy cycle | text |
| `still_intercepting` | `report_fail_open()`; the other two set NULL | 1, 0 or NULL ([above](#the-main-loop)) |
| `last_reported_at` | every controller report | staleness clock |
| `desired_policy_json` | `policy_state.write_desired_policy()` | the DesiredPolicy JSON |
| `sni_router_mode`, `sni_router_last_healthy_at`, `sni_router_fail_reason`, `sni_router_last_reported_at` | `report_sni_router_healthy()`, `report_sni_router_fail_open()` | `running`, `fail_open` |
| `nft_mode`, `nft_last_healthy_at`, `nft_fail_reason`, `nft_last_reported_at` | nftables-manager, never the controller | |

Readers are in `dashboard/services/health.py` ([dashboard services](../dashboard/services.md)): `get_runtime_row()`, `interception_down()` (sidebar badge), `subsystem_stale()` (a subsystem is stale 30 s after its last report, `HEALTH_STALE_AFTER_SECONDS`; sni-router after 90 s, `SNI_ROUTER_STALE_AFTER_SECONDS`), `interception_controller_is_up()` (used by the Settings page's Run now message), `sni_router_live_stats()` and `recent_arp_stall_incidents()`. No row at all means the interception profile isn't running, which is not an alarm.

## System events the controller emits

| `source` | Severity | When | Written by |
|---|---|---|---|
| `discovery`, `rtnetlink_listener`, `sni_router_sync`, `technitium_sync`, `dns_version`, `dns_policy`, `filter_list_fetch`, `newcomers`, `move_verifier`, `active_scan`, `category_fetch`, `network_sweep`, `yt_sync`, `gateway_keepalive`, `mdns_lookup`, `arp_stall_detector` | `error` ("`<source>` failed: ..."), `recovery` ("`<source>` recovered") | a cycle raised; the first clean cycle after failures (`rtnetlink_listener` has no recovery rows) | `system_events.failure_recovery_callbacks()` via `background_tasks.LoopEvents` |
| `controller_heartbeat` | `error` | every failed heartbeat | `WorkerLink.heartbeat_failed()` |
| `device_discovery` | `info` | a never-seen MAC was recorded; a device moved to a new IP | `common/identity.py` `record_binding()` |
| `mac_spoof` | `error` | a held move found the old and new IP both answering: a copied MAC, or an address borrowed from another device | `move_verifier._quarantine()` |
| `arp_stall` | `error` / `recovery` | a target's send counter stalled / resumed | `arp_stall_detector._open_incident()` / `_close_incident()` |
| `sni_router_relay` | `error` / `recovery` | a relay prerequisite problem appeared or changed / cleared | `sni_router_sync._record_relay_problem()` |
| `sni_router_rules` | `error` / `recovery` | site rules were left out of sni-router's list / none are any more | `sni_router_sync._record_left_out()` |
| `dns_server` | `error` / `recovery` | Technitium's API is set to, or listening on, anything but `127.0.0.1` / is back on it | `technitium_sync.ApiBindWatch.record()` |
| `dns_server` | `error` / `recovery` | the DNS server stops filtering as the controller intends (Technitium not answering, status.json missing or stale, a refused policy, no policy, the newest policy not applied a minute after it was written) / all clear again | `technitium_sync.DnsServerWatch.check()` |
| `dns_version` | `info` / `error` | a version switch was requested, built, kept; a build or switch failed, a release was switched back, or Technitium's container rolled back on its own | `technitium_switch.VersionEvents` |
| `network_sweep` | `info` | a Run now sweep completed | `network_sweep.run_loop()` |
| `interception` | `recovery` | a timed off from the dashboard ended ("Interception turned back on: the off ... ended.") | `interception_off.end_if_due()` from `ReconcileCycle` |
| `yt_sync` | `info` | a requested YouTube sync completed | `yt_sync.run_loop()` |
| `yt_quota` | `info` | search allowance spent; units past 90 % (each once per quota day) | `yt_sync.check_quota_alerts()` |
| `yt_quota` | `error` | Google refused a request for quota (once per day) | `yt_api.mark_exhausted()` |

`system_events.log_event()` skips an `error` identical (same source and message) to one logged in the last 10 minutes and caps the table at 5000 rows. Controller messages are English text that the SPA shows verbatim; they are not in `spa/src/i18n/diagnosticPatterns.json`.

## Settings keys

| Key | Access | Used by | Meaning |
|---|---|---|---|
| `local_network` | read | `identity.record_binding()` (off-LAN guard), `network_sweep`, `OffLanJunkPurge` | space-separated LAN CIDRs (default `192.168.1.0/24` from `LOCAL_NETWORK`); empty turns the LAN check off |
| `household_paused_at`, `household_pause_exempt_device_id` | read | `policy_state` | whole-house pause and the device kept online |
| `interception_off` | read; cleared when a timed off ends | `desired_state`, `ReconcileCycle` via `common/interception_off.py` | interception turned off from the dashboard |
| `safesearch_enabled` | read | `dns_policy.PolicyCompiler._safesearch()` | the household SafeSearch switch |
| `safesearch_engines` | read | `dns_policy.PolicyCompiler._safesearch()` via `safesearch_table.SafeSearchTable` | engines SafeSearch covers (unset = all) |
| `optigate_hostname_prefix` | read | `optigate_rewrite` via `db.optigate_hostname()` | the `<prefix>` of `<prefix>.home` |
| `network_sweep_enabled`, `network_sweep_interval_minutes` | read every 30 s | `network_sweep` | default `1` and `60` |
| `network_sweep_run_now_requested_at` | read | `network_sweep` | Run now timestamp |
| `network_sweep_last_run_at`, `network_sweep_last_host_count` | write | `network_sweep.sweep_once()` | shown on Settings |
| `arp_stall_detector_enabled` | read every check | `arp_stall_detector.check_once()` | default `1` |
| `sni_router_relay_problem` | read/write | `sni_router_sync` | present only while a relay prerequisite is missing |
| `sni_router_left_out_rules` | read/write | `sni_router_sync` | present only while a site rule is left out of the list |
| `dns_policy_version` | write | `dns_policy.DnsPolicySync` | version of the policy.json last written; Health compares it with the DNS App's status.json |
| `dns_upstream_mode`, `dns_forwarders`, `dns_forwarder_protocol`, `dns_dnssec_validation` | read every 60 s | `technitium_sync` via `dns_resolver.ResolverSettings.load()` | the upstream resolver choice; defaults to Quad9 over DNS-over-HTTPS with DNSSEC on |
| `sni_router_stat_squid_backend`, `sni_router_stat_direct_backend` | write | `sni_router_sync._capture_backend_stats()` | HAProxy backend session totals |
| `yt_enabled` | read | `dns_rules`, `yt_sync` | YouTube household switch |
| `yt_api_key`, `yt_quota_daily_limit`, `yt_search_quota_daily`, `yt_sync_interval_hours`, `yt_search_retention_days`, `yt_sync_run_now_requested_at` | read | `yt_sync`, `yt_api` | key, quota sizes, cadence, retention, Sync now |
| `yt_quota_exhausted_day`, `yt_search_exhausted_day` | read/write | `yt_api` | quota-day markers |
| `yt_quota_alert_level`, `yt_last_sync_at`, `yt_last_sync_error` | read/write | `yt_sync` | alert flags, last run, last error |
| `technitium_version_requested` | read | `technitium_switch.JobIntake` | the dashboard's switch request (`common/dns_versions.VersionRequest`) |
| `technitium_versions_check_requested_at` | read | `technitium_versions.CatalogSchedule` | Check for versions was pressed |
| `technitium_versions`, `technitium_versions_checked_at`, `technitium_versions_error` | write | `technitium_versions.VersionCatalog` | the release list, when it was read, why the last check failed |
| `technitium_version_status`, `technitium_version_hashes` | read and write | `technitium_switch.SwitchMemory`, `BuildStage` | the job and what the volume reports, mirrored for the dashboard; checksums recorded at first downloads |

Every key, with defaults and owners, is in [schema](../database/schema.md).

## Failure modes and recovery

| Failure | What happens | Where it shows |
|---|---|---|
| arp-worker not up at start | retried for 30 s, then the process exits and Docker restarts it | container restarts, logs |
| arp-worker dies or the socket breaks | the heartbeat or a cycle raises `WorkerConnectionError`; `WorkerLink.reconnect()` once per loop iteration; on success `applied` is reset and targets re-sent | `mode=fail_open` "worker connection lost: ..."; `controller_heartbeat` events |
| No heartbeat reaches the worker for 10 s | the worker restores ARP, stops poisoning, sends `lease_expired` and closes | `repair_only` (amber), then reconnect and `running` |
| Gateway fails live verification | every generation rejected; the worker keeps its previous generation; DesiredPolicy is still written | `fail_open` "... gateway_unverified ..." |
| Gateway answers with another MAC (a replaced router, or a device posing as it) | the same; the new address is never trusted by itself: empty `GATEWAY_MAC` in `.env` and run `setup.sh` again | `fail_open` "... gateway_changed ...", shown on Health as `router_changed`; `router_change` event and a push alert |
| LAN interface down or renamed | ARP sends fail; at 3 consecutive failures the cycle reports `fail_open`; a missing `--lan-iface` makes the netlink listener retry every 5 s | `fail_open` "arp-worker: N consecutive ARP send failures ..."; `rtnetlink_listener` events |
| One target stops being poisoned | a stall incident opens after 60 s | Health page ARP-stall list; `arp_stall` events |
| Technitium unreachable, rejecting the token, or no token file | the cycle raises before any write; the next cycle retries | `technitium_sync` events |
| HAProxy admin socket unreachable or rejecting | the cycle fails after rewriting the on-disk lists | `sni_router_mode=fail_open`; `sni_router_sync` events |
| Relay prerequisites missing | the domain sync continues | `sni_router_relay_problem` on Health; `sni_router_relay` events |
| SQLite locked | `busy_timeout` waits 5 s; health and event writes swallow their own errors; a raising task cycle is retried next interval | `fail_open` with the SQLite error when the provider fails; task events |
| Controller dead or hung | nothing reports | Health shows the pipeline stale after 30 s, sni-router after 90 s |
| YouTube quota spent | `QuotaExceeded`; syncs wait for the Pacific-time reset | `yt_quota` events; `yt_last_sync_error` |

## Test map

`tests/conftest.py` puts `controller/` on `sys.path` (flat imports, like the image), and gives each test a fresh SQLite file (`conn`). Files that need `AF_UNIX` (ipc, readiness, run cycle, run integration, sni-router sync) skip on Windows; `test_snapshot_once_against_the_real_ip_neigh_command` needs a real `ip`.

| Test file | Covers |
|---|---|
| `tests/test_controller_active_scan.py` | stale-binding selection, limits, taking turns; nudges never write bindings; loop errors |
| `tests/test_controller_arp_stall_detector.py` | stall open/close, set removal, disabled setting, stale snapshots, prune, restart cleanup, the thread-affinity regression |
| `tests/test_controller_background_tasks.py` | which loops start for which options, their order and arguments, each loop's events source, stopping them in start order, integration folders' jobs |
| `tests/test_controller_block_page_ip.py` | `parse_block_page_ip()` |
| `tests/test_controller_control_loop.py` | `ControlLoop` with a fake worker, pacer and clock: reconnect after a dead cycle or heartbeat, generation 1 again, the repair-only reason, the heartbeat's send failures |
| `tests/test_controller_db_lock_fault.py` | a health write waits out a transient lock |
| `tests/test_controller_desired_state.py` | target selection: ignored devices and groups, freshest binding per MAC, orphaned bindings, `full_duplex` |
| `tests/test_controller_unintercepted_phones.py` | locked-down and bypassed managed phones left out of the targets, on a randomized MAC by the address they report, which frees no other device; lockdown or always-on off, a stale, missing or unreadable heartbeat, a tunnel from away or none, or a removal request keeps them in; a copy of the phone's MAC at another address, or at its own once the phone is silent, stays a target |
| `tests/test_controller_discovery.py` | `ip neigh` parsing, trusted and confirmed states, interface and IPv4 filters, loop errors |
| `tests/test_controller_dns_sets.py` | set export: plain and regex entries, unchanged versions read no rows, rewrites, overrides, removal |
| `tests/test_category_domains_version.py` | every writer renews the version; the migration, restore and seed |
| `tests/test_hashed_set.py` | the .hset format and its golden hashes |
| `tests/test_controller_technitium_versions.py` | the release list from the tags, the schedule, a switch end to end on a fake volume, every timeout and rollback, rebuilds after an update, a controller restart mid-job, the check after a switch, `main()`'s flags |
| `tests/test_controller_filter_lists_sync.py` | compiling a list into its two files, regexes the plugin can't build counted as skipped, versions kept for unchanged rules and renewed for changed ones or lost files, fetch failures, local and exception lists, files of disabled lists removed, the schedule, `run_loop` |
| `tests/test_controller_dns_policy.py` | schema-1 keys and the sections later sections fill, category sets exported and removed, quarantine first then rule order, version hashing, the writer, the version setting, `run_loop`, `main()`'s flags |
| `tests/test_controller_dns_rules.py` | `Match`, `PolicyRule`, every rule source on the contract household (quarantine included), eligible devices, category coverage, native frees |
| `tests/test_controller_dns_rule_sources.py` | the rule sources case by case, on the PolicyRule JSON: bump and splice denies, ECH strip, Always Allow, native frees |
| `tests/test_controller_gateway_keepalive.py` | immediate and repeated nudges, stop, errors |
| `tests/test_controller_health.py` | the upserts, generation handling, writes that never raise |
| `tests/test_controller_ipc_client.py` | wire round trips, faults vs. connection errors, versions, thread safety, `close()` under an in-flight request |
| `tests/test_controller_lease.py` | `HeartbeatPacer` timing, stop, error reporting |
| `tests/test_controller_mdns_lookup.py` | DNS wire encode/decode, pointer loops, source-IP check, pending-device selection, writes |
| `tests/test_controller_newcomers.py` | which reported addresses are looked up, retries, limits, the heartbeat passing them on |
| `tests/test_controller_network_sweep.py` | host expansion and cap, status settings, live enable/interval, Run now (consumed once, bypasses the schedule, startup baseline) |
| `tests/test_controller_offlan_purge.py` | `OffLanJunkPurge` deletes only intent-free off-LAN rows, never a device with a tunnel |
| `tests/test_controller_periodic.py` | immediate first run, callbacks, raising callbacks, `on_stop`, `stop_requested` |
| `tests/test_controller_policy_state.py` | set membership, bump, orphans, lockout overlay, pauses, skip-login groups, gateway exclusion |
| `tests/test_controller_readiness.py` | worker socket wait (retry, give up) |
| `tests/test_controller_reconcile.py` | generation numbering and idempotence |
| `tests/test_controller_rtnetlink_listener.py` | message filtering, DELNEIGH ignored, retries, interface filter (fake `pyroute2`) |
| `tests/test_controller_run_cycle.py` | `ReconcileCycle`: healthy, repair-only, rejected generation, unchanged state, send-failure threshold, no-DB mode |
| `tests/test_controller_run_integration.py` | `ControlLoop.run()` end to end: reconnects (cycle- and heartbeat-detected), discovery and netlink threads, send-failure fail-open |
| `tests/test_controller_sni_router_sync.py` | list contents and escaping, versioned commit, drift repair, rejection, ECH check, stats, health columns, relay status |
| `tests/test_controller_startup.py` | the `ControllerOptions` for a set of flags: no database, every loop on, each `--no-*` switch, mounted volumes, the loopback API URL |
| `tests/test_controller_technitium_sync.py` | desired settings, the comparison, only differing keys sent, web-service keys last, the `dns_server` bind event, the `dns_server` watch of the DNS server, `run_loop`, a cycle without a token file, `main()`'s flags and token file |
| `tests/test_controller_worker_link.py` | `ArpSendHealth`, heartbeat sequence and ack, a dead socket found once, the repair-only reason reported on the main thread, reconnect, shutdown |
| `tests/test_controller_yt_dns_rules.py` | YouTube stage rules, the embed-domain bump exemption, safe-search exemption, blocks by category, schedule or domain |
| `tests/test_controller_yt_sync.py` | channel sync and paging, refresh, prune, quota alerts, slow-down, failure reporting, Sync now |
| `tests/test_mac_spoof_guard.py` | held moves, move verifier, spoof quarantine in both state builders |
| `tests/test_sni_router_relay_prerequisites.py` | `_check_relay_prerequisites()` and its transition-only events |
| `tests/test_identity_bindings.py` | `record_binding()` conflicts, auto-creation, off-LAN guard, unconfirmed sightings, `touch_binding_by_ip()` |
| `tests/test_system_events.py` | `log_event()`, the cap, repeat suppression, `failure_recovery_callbacks()` |
| `tests/test_category_fetch.py` | `common/category_fetch.py` fetch, parse, hash skip, transaction, includes; the schedule, retries of failed lists, and failures raised for Events |
| `tests/test_db_init_once.py` | `db.init_db_once()` |

Commands and conventions are in [testing](../testing/overview.md).

## Extending the controller

### Adding a periodic task

1. Create `controller/<name>.py` with a `run_loop(interval, ..., on_error=None, on_success=None) -> PeriodicTask`. Start it with `PeriodicTask.with_connection()`, or `with_built()` when it keeps objects across cycles, which open the loop's connection on its own thread; never accept a connection from the caller. Give the thread a distinct `thread_name`.
2. Keep one cycle short and raising on failure; let `PeriodicTask` report it. If the cadence is an admin setting, tick on a short fixed interval and read the setting inside `task()`; for a dashboard-triggered run, poll a timestamp setting and snapshot its value before the thread starts (`network_sweep.run_loop()`).
3. Add a field to `ControllerOptions`; start the task in `ControllerTasks` with `self._tasks.start("<source>", "<message>: %s", starter)` (`BackgroundTasks` stops it on the way out). Add the flags (`--<name>-interval`, `--no-<name>`) to `ControllerArguments` and set the field in `ControllerStartup._loops()`.
4. Don't pick a module name that exists in `common/` (both are flat-copied into `/app`). `controller/Dockerfile` copies `controller/*.py` by glob, so no Dockerfile change is needed.
5. Add `tests/test_controller_<name>.py` (cycle logic against `conn`; `run_loop` with `wait_until`, a prompt stop, errors via `on_error`), and add the task to the tables in this doc and to [schema](../database/schema.md) for any new setting or table.

### Adding a DNS rule source

1. Add a class to `controller/dns_rules.py` taking its collaborators (`conn`, `EligibleDevices`, …) in the constructor, with `rules() -> list[PolicyRule]`; never include BYPASS devices; return `[]` for "nothing to do".
2. Add it to `dns_policy.PolicyCompiler._rules()` in its place in the order (the first matching deny names Activity reason; quarantine stays first).
4. Extend the household and `CASES` in `tests/dns_contract/build_fixture.py`, then run `python tests/dns_contract/build_fixture.py --write`.
5. Test the class in `tests/test_controller_dns_rules.py`; describe the household effect in [DNS filtering](../features/dns-filtering.md).

### Adding a discovery source

1. A source that sees a MAC and an IP calls `identity.record_binding(conn, mac, ip, source=..., confirmed=...)`; pass `confirmed=False` for anything the kernel hasn't verified. A source that sees only an IP may only refresh an existing binding (`identity.touch_binding_by_ip()`).
2. `device_bindings.source` has a CHECK constraint (`rtnetlink`, `snapshot`, `adguard`, `bettercap`, `active_scan`); a new value means rebuilding the table in `common/db.py` `_migrate()`, so reuse an existing value when it fits.
3. Filter to the LAN interface and IPv4 before recording. A probe-only source (like `active_scan.nudge()`) needs no write path at all; the snapshot and netlink sources record whatever answers.
4. Run it as a periodic task (above) and add tests next to `tests/test_controller_discovery.py`.

## Gotchas

- **Every writer of `category_domains` or `category_overrides` calls `db.bump_category_domains_version()` in its transaction** (a chunked writer in `common/category_list_store.py`: once its last chunk is in). `dns_sets.CategorySetExporter` re-exports a list only when that version changes, so a writer that doesn't leaves the DNS plugin enforcing the old list. Guard: `tests/test_category_domains_version.py::test_every_function_that_writes_category_entries_gives_the_category_a_new_version`.
- **A SQLite connection belongs to the thread that opened it.** Every loop opens its own on its own thread; the stall detector gets a factory taking its own connection (`desired_state_factory(conn)`), never `main`'s provider closure, which belongs to the main thread. Guard: `tests/test_controller_arp_stall_detector.py::test_run_loop_with_a_real_db_backed_factory_never_hits_the_thread_affinity_bug`.
- **Only the main thread writes the pipeline's `mode`.** The heartbeat thread only marks the `WorkerLink` dead or keeps a repair-only reason; two writers would race on the same row. Guard: `tests/test_controller_run_cycle.py::test_lease_expired_fault_reports_repair_only_not_fail_open`.
- **Only the heartbeat notices a dead worker when nothing changes.** `reconcile()` returns `None` for an unchanged state, so `ReconcileCycle` never touches the socket; heartbeat failures must trigger the reconnect. Guard: `tests/test_controller_run_integration.py::test_run_reconnects_when_only_the_heartbeat_notices_a_dead_worker`.
- **A rejected generation must not be recorded as applied.** `reconcile()` re-sends only on a change, so recording it would leave new devices unintercepted indefinitely. Guard: `tests/test_controller_run_cycle.py::test_a_rejected_generation_is_not_recorded_as_applied_and_is_resent_next_cycle`.
- **A healthy socket doesn't mean ARP is being sent.** Three consecutive send failures reported in heartbeats turn `running` into `fail_open`, typically a downed interface. Guard: `tests/test_controller_run_cycle.py::test_sustained_arp_send_failures_report_fail_open_even_though_the_socket_is_fine`.
- **The DesiredPolicy write comes before the worker call.** After it, a worker fault would hold back every pause, bedtime and sign-in for as long as the gateway can't be verified. Guard: `tests/test_controller_fail_open_meaning.py::test_a_refused_device_list_does_not_hold_back_the_policy`.
- **Bump eligibility is derived, never the raw `bump_enabled` column.** A bump-enabled device that isn't AUTHENTICATED (or is under a lockout) has no Squid redirect, so resolving a bump domain for it is an unfiltered bypass. Guards: `tests/test_controller_dns_rule_sources.py::test_a_bump_device_not_yet_signed_in_is_still_denied`, `tests/test_controller_policy_state.py::test_bump_enabled_device_under_an_active_lockout_is_excluded_from_bump`.
- **The YouTube embed domain stays out of the bump hard-deny.** It is a bump domain only for the Curated check; denying it for non-bump devices breaks embedded videos on every website. Guard: `tests/test_controller_yt_dns_rules.py::test_the_embed_domain_never_gets_a_bump_hard_deny_but_other_bump_domains_still_do`.
- **Always Allow never lifts a deny on a site with its own Domains-page row.** That row's grants decide on both tiers; `dns_rules`' bump and splice denies don't take the Always Allow list at all. Guards: `tests/test_controller_dns_rule_sources.py::test_always_allow_never_lifts_a_curated_splice_site`, `::test_always_allow_never_lifts_the_bump_deny_for_a_device_without_ssl_bump`.
- **The category allow side frees exact hosts only, and only for assigned categories.** A suffix-wide bypass cancelled SafeSearch, anti-DoH and large filter lists for whole domain trees. It also depends on the dashboard's `dns_report_sync` logging `dns_native_filter_deny` rows. Guards: `tests/test_controller_dns_rule_sources.py::test_an_unassigned_category_frees_nothing`, `::test_safesearch_and_doh_hosts_are_never_freed`.
- **sni-router lists are swapped in one versioned transaction and every pattern is CLI-escaped.** `clear acl` plus re-adds left a bypass window; an unescaped `\.` reaches HAProxy as `.`. Guards: `tests/test_controller_sni_router_sync.py::test_sync_once_replaces_the_live_acl_in_one_versioned_commit_never_a_clear`, `::test_sync_once_wraps_patterns_in_suffix_anchor_and_case_insensitive_flag`.
- **`RELAY_REPLY_MARK`/`RELAY_REPLY_TABLE` must equal sni-router's own values.** The relay check would otherwise report a healthy relay as broken, or the reverse. Guard: `tests/test_haproxy_conf_regressions.py::test_relay_mark_and_table_match_the_controller_health_check`.
- **A Run now or Sync now request already in the DB at startup counts as consumed.** Otherwise an old click is re-run and logged as manual after every restart. The automatic startup run still happens, but with the network sweep switched off, a sweep queued while the controller was down never runs. Guard: `tests/test_controller_network_sweep.py::test_run_loop_ignores_a_pre_existing_run_now_request_from_before_startup`.
- **The move verifier runs only with the active scan.** `--no-active-scan` leaves held moves of Ignore/Bypass devices unresolved, so their new IP is never intercepted. Guard: none.
- **Nudges record nothing.** The active scan, new-device lookup, sweep, keepalive and move verifier only make the kernel ARP; without the snapshot or netlink source nothing is recorded. Guards: `tests/test_controller_active_scan.py::test_a_scan_never_writes_device_bindings`, `tests/test_controller_network_sweep.py::test_sweep_once_never_writes_device_bindings`.
- **Discovery trusts only the LAN interface, IPv4, and kernel-verified states for moves.** Docker-bridge neighbours became devices, IPv6 neighbours landed in `ipv4_address`, and STALE entries (made from any received ARP request) handed one device's IP to another. Guards: `tests/test_controller_discovery.py::test_parse_with_lan_iface_skips_other_interfaces`, `::test_parse_ignores_ipv6_neighbours`, `::test_snapshot_records_stale_entries_as_unconfirmed`.
- **The gateway is in no nftables set but is still sent as an ARP target.** Discovery records it like any neighbour; arp-worker refuses it (`is_gateway`), and unless the router's device row is set to Ignore, its send counter never moves for the stall detector either. Guard: `tests/test_controller_policy_state.py::test_excluded_ip_such_as_the_gateway_is_in_no_set`.
- **`PeriodicTask` runs its task immediately.** Waiting one interval first would delay a 24 h task by a day. Guard: `tests/test_controller_periodic.py::test_task_runs_immediately_not_after_waiting_a_full_interval`.
- **Health writes must never raise.** They're usually called from an `except` block; a second exception would crash the loop that would have retried. Guards: `tests/test_controller_health.py::test_report_healthy_never_raises_even_if_the_write_fails`, `tests/test_controller_db_lock_fault.py::test_report_healthy_waits_out_a_transient_lock_instead_of_failing`.
- **A file name shared by `common/` and `controller/` silently collides in the image.** Both are flat-copied into `/app`; a module both images need goes in `common/`. Guard: none.
- **Regex matching off the main thread runs in a helper process.** `matching._search_with_timeout()` can't use SIGALRM outside the main thread, so the DNS policy's YouTube block checks (`matching.find_domain()`'s non-literal `domains` rows) and custom-regex category patterns go through a long-lived `python -I` worker process inside the controller, one round trip per match. Guard: none.
- **`pyroute2` is imported lazily inside the listener.** It is Linux-only, and every controller module must import on a Windows dev machine. Guard: `tests/test_controller_rtnetlink_listener.py::test_run_loop_records_a_real_binding` (with a fake module).
