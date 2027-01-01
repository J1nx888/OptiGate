# Interception layer (arp-worker and nftables-manager)

How OptiGate makes LAN devices route through the box without any proxy
setting on the device, and how the two privileged Go daemons split that
job. Read this before changing anything under `phase3/`, the baseline
nftables ruleset, or the controller/worker IPC protocol.

**Source:** `phase3/arp-worker/` (Go), `phase3/nftables-manager/` (Go),
the `arp-worker`/`nftables-manager` blocks of `docker-compose.yml`,
`controller/ipc_client.py`, `common/policy_class.py`.
**Related:** [controller.md](../backend/controller.md) ·
[g1-runbook.md](g1-runbook.md) · [proxy.md](proxy.md) ·
[sni-router.md](sni-router.md) · [technitium.md](technitium.md) ·
[host-services.md](host-services.md) ·
[../database/schema.md](../database/schema.md)

## At a glance

- **Two Go modules, one job each.** `phase3/arp-worker/` ARP-poisons so a
  device's traffic comes to this box; `phase3/nftables-manager/` installs
  the kernel rules that then redirect/forward/drop it. Both `go 1.25`,
  each its own module and multi-stage Dockerfile. What they (and
  tunnel-manager) share lives in `phase3/gocommon/`, which each `go.mod`
  points at with a `replace` directive; the images are built with
  `phase3/` as their context.
- **The controller (Python) is the brain.** It computes every decision
  and drives arp-worker over a Unix socket and nftables-manager through
  one shared SQLite column. Neither Go daemon reads policy on its own —
  see [controller.md](../backend/controller.md).
- **Both run `network_mode: host`, behind the `interception` compose
  profile.** `docker compose up` alone never starts them;
  `docker compose --profile interception up -d` does.
- **arp-worker needs `CAP_NET_RAW`; nftables-manager needs
  `CAP_NET_ADMIN`.** Both still run as root with Docker's default set plus
  that one capability (not yet narrowed).
- **arp-worker refuses to start without `-iface`/`-controller-uid`;
  nftables-manager starts regardless** and creates its baseline table.
- **arp-worker is pure in-memory scheduling.** It owns no DB, no policy;
  the controller hands it a target list, it poisons on a tick and restores
  on stop (fail-open).
- **nftables-manager owns one table, `inet optigate`.** It reconciles five
  policy sets from the controller-written `interception_runtime.desired_policy_json`,
  maintains the redirect ruleset, flushes conntrack, runs DNS-pin
  report-only detection, and writes its own health columns.
- **The devices' DNS goes to Technitium** on `DNS_PORT` (default 5356),
  through one flag, `-dns-redirect-port`. See
  [technitium.md](technitium.md#how-devices-reach-it).
- **Turning interception off from the dashboard stops nothing**.
  The controller sends arp-worker an empty target list (its corrective
  pass restores every device) and adds `"interception_off": true` to the
  desired policy, and nftables-manager removes its table until the flag
  is gone. See [Turned off from the dashboard](#turned-off-from-the-dashboard).
- **One SQLite file is the only link between nftables-manager and the
  controller.** No IPC protocol between them — "one shared database, live
  reads" (see [design-decisions.md](../architecture/design-decisions.md)).
- **`-race` is unavailable** (no C compiler in the sandbox);
  `go test ./... -count=10` is the flake-check substitute. `gofmt -l .`,
  `go vet ./...` and `go test ./...` are the CI gates.
- **Host kernel/sysctl tuning is a prerequisite, not part of these
  modules** — ICMP-redirect suppression and conntrack relaxation live in
  `conntrack-tuning/` and are documented in
  [host-services.md](host-services.md).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change the poisoning cadence / corrective repeat count | `worker.DefaultConfig` (`phase3/arp-worker/internal/worker/types.go`) | `worker_test.go`; note these are untuned placeholders |
| Add/relax a target safety check | `worker.ValidateTargets` (`internal/worker/safety.go`) | `safety_test.go`; `cmd/pp-arp-worker/main.go`'s `HandleReplaceTargets` |
| Add an IPC message type / field | `internal/ipc/protocol.go` + `dispatch.go` | `controller/ipc_client.py` (keep in lockstep); `dispatch_test.go`, `server_test.go`; `tests/test_controller_ipc_client.py` |
| Change the generation-switch / corrective logic | `worker.ApplyGeneration`/`Shutdown`/`sendCorrective` (`internal/worker/worker.go`) | `worker_test.go` |
| Change what ARP frames look like on the wire | `arpio.Client.Reply`/`Listen` (`internal/arpio/mdlayher_adapter.go`) | real-NIC verification only (no unit harness) |
| Add/change a baseline redirect or SNAT rule | `(*Manager).baselineRules`/`snatRule` (`internal/nft/knftables_adapter.go`) | `fault_test.go`, `snat_test.go`; `docs/server/g1-runbook.md`; firewall ports (`setup.sh` `lan_ports`, `tests/test_setup_script.py`) |
| Change forward-containment drops | `containRules` (`internal/nft/knftables_adapter.go`) | `fault_test.go` |
| Change the DNS-pin learner / pinned sets | `internal/dnspin/learner.go`, `internal/nft/pinned.go` | `learner_test.go`, `pinned_test.go`; the internal design notes |
| Change unseen-sender detection | `internal/nft/unseen.go` | `unseen_test.go` |
| Change what's read from / written to SQLite | `internal/dbsource/sqlite.go`, `pinning.go` | `sqlite_test.go`, `pinning_test.go`, `snat_settings_test.go`; [../database/schema.md](../database/schema.md) |
| Add a new policy class end to end | see [Adding a policy class](#adding-a-policy-class-end-to-end) | `common/policy_class.py`, controller, `internal/policy`, `internal/nft`, tests on both sides |
| Change the reconcile cadence / startup flags | `cmd/pp-nftables-manager/main.go`, `cmd/pp-arp-worker/main.go` | `docker-compose.yml` command lists; `.env.example` |

## The interception model

A device needs no proxy, DNS, or gateway setting. The box makes itself the
device's path to the gateway by **ARP-spoofing**: arp-worker repeatedly
tells the device "the gateway is at *my* MAC," so the device sends its
upstream packets to the box's NIC instead of the real router. The box then
forwards, redirects, or drops each packet per nftables-manager's rules and
relays the rest out the **same** single NIC to the real gateway (a
"bump-in-the-wire" hairpin — every intercepted packet crosses the LAN twice
and conntrack sees an unusual relay topology, which is why the host
conntrack sysctls in [host-services.md](host-services.md) matter).

"Intercepted" means only that a device's traffic reaches the box. What then
happens to it is a separate axis — **interception scope** (is this device
ARP-poisoned at all) and **policy scope** (which nftables set it lands in)
are deliberately independent. A device is poisoned iff it has an active
binding and is not `ignored`; its policy class is computed separately. This
is why `common/policy_class.py` and `controller/desired_state.py` are two
different computations.

### Division of labour

```
                  controller (Python, controller/)
                  computes everything, owns no kernel state
           ┌──────────────┴───────────────┐
   Unix socket IPC                   one SQLite column
   (ipc_client.py)              interception_runtime.desired_policy_json
           │                                │
     arp-worker (Go)                  nftables-manager (Go)
     CAP_NET_RAW                      CAP_NET_ADMIN
     sends/receives ARP               owns table `inet optigate`
     poison + corrective restore      redirects/forwards/drops,
     no DB, no policy                 conntrack flush, DNS-pin, health
```

- **controller** decides who to poison (`desired_state.py` →
  `replace_targets`) and what each device's policy is (`policy_state.py`
  → `desired_policy_json`). It never touches raw packets or nftables
  directly. See [controller.md](../backend/controller.md).
- **arp-worker** does exactly what it's told over IPC: poison this target
  list, heartbeat, shut down (restoring real ARP). It independently
  re-validates every target and the gateway as defense in depth.
- **nftables-manager** reconciles the kernel's `inet optigate` table
  against the DB-computed policy every few seconds, with no awareness of
  ARP or the worker.

---

## arp-worker

A privileged, in-memory ARP scheduler. All the genuinely tricky logic
(`internal/worker`, `internal/ipc`) is OS-independent and unit-tested with
a fake `ARPSender`; only `internal/arpio` touches a real socket.

### Package layout

| Package | Role |
|---|---|
| `cmd/pp-arp-worker` | `main.go`: flags, wiring, `controllerHandler` (the `ipc.Handler` glue), sd_notify/watchdog, SIGTERM→corrective-shutdown |
| `internal/worker` | `Worker` scheduler (`worker.go`), `LeaseMonitor` (`lease.go`), `ValidateTargets`/`ResolveGateway` (`safety.go`), `Target`/`Generation`/`Config`/interfaces (`types.go`) |
| `internal/ipc` | wire protocol (`protocol.go`), routing (`dispatch.go`), the Unix-socket server with `SO_PEERCRED` (`server.go`, `peercred_unix.go`) |
| `internal/arpio` | `mdlayher_adapter.go`: binds `github.com/mdlayher/arp` + a raw `packet.Conn` to the `worker.ARPSender`/`ARPRequestListener` interfaces (Linux-only build tag) |

### Startup flags and environment

`cmd/pp-arp-worker/main.go`:

| Flag | Default | Meaning |
|---|---|---|
| `-iface` | *(required)* | LAN interface to bind the raw sockets to (`ARP_WORKER_IFACE`) |
| `-socket` | `/run/optigate/arp-worker.sock` | controller IPC socket path |
| `-controller-uid` | `-1` (required) | UID accepted via `SO_PEERCRED`; `-1` sentinel so `0` (root) stays a valid, settable value |
| `-lease-missed-cycles` | `5` | missed heartbeat cycles before repair-only mode |

Startup fails loudly if `-iface` is empty or `-controller-uid < 0`. It then
resolves the interface, reads its own first IPv4 address/subnet **from the
OS** (`firstIPv4Addr`, never trusted from the controller), dials two raw
sockets (needs `CAP_NET_RAW`), starts the responder goroutine and the IPC
server, and sends `sd_notify` READY. Compose passes `-iface=${ARP_WORKER_IFACE}`,
`-controller-uid=${CONTROLLER_UID:-0}`.

### The IPC server

A single-connection-at-a-time Unix-domain-socket server
(`internal/ipc/server.go`). `ipc.Listen` removes any stale socket file,
listens, and on each accepted connection checks the peer UID via
`SO_PEERCRED` (`peercred_unix.go`); a mismatch is rejected by simply closing
— no error frame, so the socket's protocol isn't confirmed to an
unauthorized peer. Protocol is **versioned JSON, one newline-delimited frame
per message**, `ProtocolVersion = 1`. A frame with the wrong `v` gets an
`unsupported_version` fault and the connection closes.

#### Messages

Controller → worker:

| op | Fields | Reply |
|---|---|---|
| `replace_targets` | `generation` (uint64), `gateway{ip,mac}`, `targets[{ip,mac}]`, `full_duplex` (bool) | `generation_applied` or `fault` |
| `heartbeat` | `sequence` (uint64) | `heartbeat_ack` |
| `shutdown` | `reason` | *(none; connection terminates)* |

Worker → controller:

| op | Fields | When |
|---|---|---|
| `generation_applied` | `generation`, `target_count`, `resolution_failures[]` | a `replace_targets` was accepted (possibly with per-target drops) |
| `heartbeat_ack` | `sequence`, `sent_counters{ip→count}`, `consecutive_send_failures`, `unknown_requesters[{ip,mac}]` (devices on this network that asked for the gateway since the last one without being a target; at most 64, left out when empty) | reply to every heartbeat |
| `fault` | `reason`, `action` | a rejected generation, a malformed frame, or (unsolicited) lease expiry |

A full replacement, never an incremental add/remove — one `Generation`
snapshot wholly replaces the previous one.

#### Fault reasons

| reason | action | Meaning |
|---|---|---|
| `gateway_malformed` | `generation_rejected` | the wire gateway ip/mac didn't parse |
| `gateway_unverified` | `generation_rejected` | the live ARP re-check timed out |
| `gateway_changed` | `generation_rejected` | the live ARP re-check resolved a different MAC than the controller sent |
| `lease_expired` | `entering_repair_only_mode` | no heartbeat in time; worker restored ARP and went passive (unsolicited `Notify`) |
| `malformed_replace_targets` / `malformed_heartbeat` / `malformed_shutdown` | `connection_closed` | JSON body didn't unmarshal |
| `malformed_json` | `connection_closed` | the frame wasn't JSON at all |
| `unsupported_version` | `connection_closed` | `v` != 1 |
| `unknown_op` | `connection_closed` | unrecognized `op` |

A rejected generation is a **fault, not** a zero-target
`generation_applied`: the controller must not record the generation
as applied, or it never re-sends it and new devices stay un-intercepted
while Health reads "running". `controller/ipc_client.py`'s `_request()`
raises `WorkerError` on any `op=="fault"` reply.

`Server.Notify` (used only for the unsolicited lease-expiry fault) sends the
frame and then **closes the connection**: the fault rides the same
stream the request/reply loop reads, so leaving the connection open would
put every later reply one frame out of step. Closed, the controller
reconnects with its applied state reset and re-sends `replace_targets`.

### The worker scheduler

`worker.Worker` (`internal/worker/worker.go`) runs one generation at a
time, driven only by `ApplyGeneration` and `Shutdown`:

- **Poisoning tick** (`runGeneration`): every `Config.Interval`, for each
  target, send a gratuitous ARP reply claiming the gateway is at the
  worker's own MAC, addressed to the target. If `FullDuplex`, also tell the
  gateway the target is at the worker's MAC. A per-target `sentCounters`
  value increments each tick (relayed in `heartbeat_ack`;
  `controller/arp_stall_detector.py` watches it for a stall).
- **Generation switch** (`ApplyGeneration`): stops the old ticker, waits for
  it to actually stop, then sends a corrective pass **only to targets
  leaving scope** (`restorationSet`) — a target present in both the old and
  new generation stays continuously poisoned, avoiding a race between a
  stale corrective reply and the new generation's own ticks.
- **ARP responder** (`RunResponder`): a lifetime goroutine on a dedicated
  receive socket that answers an inbound "who-has" *immediately* for a
  relationship the active generation is poisoning, instead of waiting for
  the next tick. Without it a target's unicast probe went unanswered, it
  fell back to a broadcast the real gateway answered, and it briefly left
  interception. It matches the requester on IP **and**
  MAC and replies to the generation's known MAC, never the requester's
  claimed one, so a forged request can't aim the lie elsewhere. It
  answers nothing when no generation is active. A device that asks for the
  gateway and is no target gets no answer either; it is reported in the next
  `heartbeat_ack` (`strangers.go`) so the controller can look it up at once
  (`controller/newcomers.py`).

#### Safety rules (what it never poisons, and why)

`worker.ValidateTargets` (`safety.go`) runs on **every** `replace_targets`
(`HandleReplaceTargets`) and drops a candidate for any of:

| reason | Rejected because |
|---|---|
| `not_ipv4` | IPv6/garbage — the worker is IPv4-only |
| `is_gateway` | poisoning the gateway's own IP is nonsense and dangerous |
| `is_self` | the worker's own interface IP |
| `is_broadcast` | `255.255.255.255` or the subnet broadcast — would lie to the whole LAN |
| `is_multicast` | a multicast address |
| `is_network_address` | `0.0.0.0` or the subnet's network address |
| `outside_subnet` | not inside the bound interface's subnet |
| `mac_not_unicast` | broadcast/multicast/all-zero MAC — the reply's destination must be one real host |
| `mac_is_self` / `mac_is_gateway` | the reply must not be aimed at the box or the router |
| `bypass_v4` | *(not checked here — see below)* |

The gateway itself is **re-verified over a genuine ARP exchange on every
generation** (`Worker.ResolveGateway` → `safety.go`'s `ResolveGateway`),
never from the OS neighbor cache (which could already be poisoned). A
timeout (`gateway_unverified`) or a MAC mismatch (`gateway_changed`) rejects
the whole generation.
`selfIP`/`subnet`/gateway are all known to the worker independently; the
`bypass_v4` set is **not** passed (nil) because it isn't in the
`replace_targets` schema — the controller leaves `ignored` devices out of
the target list instead (a residual gap tracked as a follow-up). It also
leaves out a managed phone at home recently reporting its tunnel locked on or an emergency bypass (`controller/unintercepted_phones.py`):
the first one's traffic comes through the tunnel, and the announcements
only kept it awake; the second one's isn't to be filtered.

Rejected targets are listed in `generation_applied.resolution_failures`;
the rest of the generation still applies.

#### Ethernet-source gotcha, handled in arpio

`arpio.Client.Reply` builds the Ethernet frame by hand and always sets its
**source to the box's own MAC**, whatever MAC the ARP payload claims. It
deliberately does *not* use `(*arp.Client).WriteTo`, which copies the
payload's sender MAC into the Ethernet source — fine for ordinary poisoning
(the payload names the worker's MAC anyway) but wrong for a *corrective*
reply naming the real gateway/target MAC: sent that way, the upstream switch
would move that MAC's forwarding-table entry onto the box's port and break
connectivity. `arpio.Dial` also opens a second raw send
socket with a `dropAll` BPF filter so it never queues every ARP frame on the
box; `Resolve` drains stale queued frames and bounds the exchange
with a read deadline.

### Leases and fail-open

`LeaseMonitor` (`lease.go`): if no heartbeat arrives within
`interval × missedCyclesAllowed`, `onLeaseExpired` fires once — it calls
`Worker.Shutdown()` (one corrective round, drops the generation) and
`Notify`s the controller a `lease_expired` fault. A heartbeat received
**after** expiry is a deliberate no-op; only a fresh `replace_targets`
(`LeaseMonitor.Rearm`) resumes poisoning, so a stale generation never
auto-revives. `Shutdown` is the concrete fail-open mechanism — on SIGTERM,
IPC `shutdown`, or lease expiry it sends `CorrectiveRepeats` rounds of
real-MAC ARPs so every target's cache is restored; concurrent calls
serialize so the process can't exit mid-pass.

Individual `Reply` send failures don't tear down the generation — they're
counted (`ConsecutiveSendFailures`, reset on any success) and reported in
`heartbeat_ack`; the controller escalates to `fail_open` after
`ARP_SEND_FAILURE_THRESHOLD` (3) consecutive failures (the realistic cause
being the whole NIC going down).

`DefaultConfig`: `Interval` 2s, `CorrectiveRepeats` 5, `CorrectiveSpacing`
200ms — **untuned placeholders**, not soak-tested numbers.

---

## nftables-manager

A `CAP_NET_ADMIN` daemon that owns one nftables table and reconciles it
against the controller's DB-computed policy on a poll interval. Verified
against a real kernel in a `--cap-add=NET_ADMIN` container; the unit tests
use knftables' own in-memory `Fake`.

### Package layout

| Package | Role |
|---|---|
| `cmd/pp-nftables-manager` | `main.go`: flags, the reconcile loop, `-bootstrap-only`, sd_notify/watchdog, SIGTERM→teardown |
| `internal/dbsource` | reads `desired_policy_json`, SNAT & pinning settings; writes `nft_*` health and the DNS-pin report (`modernc.org/sqlite`, pure Go — no cgo) |
| `internal/policy` | pure logic: `DesiredPolicy`/`ActualPolicy` (`types.go`), `ResolveConflicts` (`conflict.go`), `Reconcile` (`reconcile.go`) — no nftables dependency |
| `internal/nft` | the `knftables`-backed `Manager` (`knftables_adapter.go`), conntrack flush (`conntrack.go`), unseen detection (`unseen.go`), DNS-pin rules (`pinned.go`) |
| `internal/dnspin` | the NFQUEUE DNS-reply reader (`learner.go`), the packets it reads (`packet.go`) and DNS over TCP (`tcpstream.go`) |

### Startup flags

`cmd/pp-nftables-manager/main.go`:

| Flag | Default | Meaning |
|---|---|---|
| `-db-path` | *(required unless `-bootstrap-only`)* | shared SQLite file |
| `-poll-interval` | `5s` | reconcile cadence (`NFTABLES_POLL_INTERVAL`) |
| `-bootstrap-only` | `false` | create the baseline table and exit, no loop |
| `-dns-redirect-port` | `5356` (`ports.Resolver`, `phase3/gocommon/ports`) | Technitium's DNS listener, where every redirected lookup goes; compose sets it from `DNS_PORT`, the variable Technitium listens on |
| `-dashboard-url` | *(empty)* | reused only to learn the box's own LAN IP (`boxaddr.FromDashboardURL`, `phase3/gocommon/boxaddr`) for the bump self-IP exception |
| `-gateway-ip` | *(empty)* | leaves the router out of unseen-sender detection |

Unlike arp-worker there is **no required-value guard**: it always
`EnsureBaseline`s and, unless `-bootstrap-only`, enters the loop.

### What it reads from SQLite

All reads open the file read-only with `_busy_timeout=5000` (matching the
Python side). See [../database/schema.md](../database/schema.md) for the
full table definitions.

| Read | Source | Function |
|---|---|---|
| desired policy and turned off from the dashboard | `interception_runtime.desired_policy_json` (singleton row) and its `interception_off` key, parsed once | `Store.ReadPolicy` |
| SNAT on/off + CIDRs | `settings` keys `snat_enabled`, `local_network` | `Store.ReadSNATSettings` |
| DNS-pin mode | `settings` key `dns_pinning_mode` (`off`/`report`) | `Store.ReadPinningMode` |

| Write | Target | Function |
|---|---|---|
| own health | `interception_runtime.nft_mode`/`nft_last_healthy_at`/`nft_fail_reason`/`nft_last_reported_at` | `Store.WriteHealth` |
| DNS-pin report | `dns_unpinned` table (replaced each snapshot) + `settings.dns_pinning_status` | `Store.WritePinningReport` |

Every read and write of a cycle goes through one `dbsource.Store` (one
connection), opened by `reconciler.run` and closed when the cycle ends
(it used to open about 7 handles a cycle and parse the policy
twice). An IPv4-mapped entry (`::ffff:192.168.1.10`) is written in dotted
form, since nft refuses it in an IPv4 set.

`ReadPolicy` returns a sentinel `ErrNoDesiredPolicy` when the row or
column is missing/NULL — distinct from a real controller-computed *empty*
policy. The loop treats the sentinel as "hold current kernel state, report
running", never as "wipe every set".

The desired blob's JSON keys are `authenticated`/`unauthenticated`/`bypass`/
`quarantine`/`bump`, plus `interception_off: true` only while interception
is turned off from the dashboard (matching `common/policy_class.py`'s `to_set_name()`
and the Go `desiredPolicyWire` tags — keep all three in step). Malformed
IPv4 entries are dropped per-set with a log line rather than failing the
whole transaction.

### The policy model (internal/policy)

Pure, nftables-free, so it unit-tests without `CAP_NET_ADMIN`.

- `types.go`: the four **mutually-exclusive** classes in priority order
  (`AllSetNames` = `bypass_v4`, `authenticated_v4`, `unauthenticated_v4`,
  `quarantine_v4`) plus `SetBump` (`bump_v4`), which is **orthogonal** — a
  device can be in `authenticated_v4` *and* `bump_v4` at once, so bump is
  deliberately excluded from `AllSetNames`.
- `conflict.go` (`ResolveConflicts`): if an IP is (wrongly) requested in
  more than one exclusive set, keep it only in the **most restrictive**
  (`quarantine > unauthenticated > authenticated > bypass`) and record a
  `Conflict`. Keeping the least restrictive once let a stale duplicate
  binding hand a kid's device bypass. `bump` is resolved
  separately: an IP flagged bump but not resolved into `authenticated` is
  dropped (with a `Conflict`), never trusted — the hard-deny invariant
  depends on bump only ever composing with a real authenticated device.
- `reconcile.go` (`Reconcile`): per-set add/remove diff against live kernel
  membership; only sets that actually changed appear in the output, so a
  re-run against unchanged state is a true no-op.

`common/policy_class.py`'s `classify_device()`/`bump_eligible()` are the
Python mirror of this model; the controller runs them in `policy_state.py`.

### The generated ruleset (table `inet optigate`)

`EnsureBaseline` (`knftables_adapter.go`) creates everything idempotently
(table/set/chain `Add` are "ensure exists"; chains are flushed before
re-adding rules, since knftables `Add` for a rule always appends). It
follows the skeleton in section 5 of the design record
the internal design notes; that record is historical and not
maintained, so this code is authoritative where the two differ.

#### Sets and maps

| Object | Type / flags | Purpose |
|---|---|---|
| `bypass_v4` | ipv4_addr, interval | never intercepted (`ignored` devices, the box, the gateway) |
| `authenticated_v4` | ipv4_addr, interval | DNS-tier: DNS/DoT redirected, traffic forwarded |
| `unauthenticated_v4` | ipv4_addr, interval | pre-login: DNS + captive portal only, everything else dropped |
| `quarantine_v4` | ipv4_addr, interval | the box's own tcp 80 and 443 and DNS only (the kids' pages); everything else dropped, nothing forwarded |
| `bump_v4` | ipv4_addr, interval | orthogonal SSL-Bump opt-in: 80/443 → Squid/sni-router, udp/443 dropped, HTTPS on other ports refused |
| `dns_enforce_v4` | ipv4_addr, interval | DNS-pinning blocking: authenticated devices whose connections to un-pinned addresses are refused (the policy's `pin_enforce`) |
| `dns_expected_v4` | ipv4_addr, interval | the allow-list's networks (the policy's `pin_expected`): never refused |
| `tunnel_pin_v4` | ipv4_addr, interval | tunnel addresses of authenticated devices protected away from home (the policy's `tunnel_pin`): their DNS answers are learned and their new forwarded connections checked like `authenticated_v4`'s |
| `lan_v4` | ipv4_addr, interval | the LAN CIDRs (= `local_network`), for unseen detection |
| `unseen_v4` | ipv4_addr, dynamic+timeout 2m, size 1024 | LAN senders in no policy set (changed-IP devices) |
| `dns_pinned_v4` | ipv4_addr . ipv4_addr, dynamic+timeout 24h, size 262144 | `(device . address)` DNS handed that device |
| `dns_unpinned_v4` | ipv4_addr . ipv4_addr . inet_proto . inet_service, dynamic+timeout 24h, size 16384 | every web connection to an un-pinned address, with counters (refused or not) |
| `dns_guard` (map) | inet_proto : verdict, timeout 30s | expiring gate into the DNS-pin check (fail-open) |

#### Chains

| Chain | Hook / priority | Holds |
|---|---|---|
| `prerouting` | nat / prerouting / dstnat | the redirect ruleset (below) |
| `postrouting` | nat / postrouting / srcnat | opt-in masquerade (empty unless `snat_enabled`) |
| `forward_contain` | filter / forward / filter | drops for unauthenticated/quarantine and for `unseen_v4` addresses whose connection has no mark (so it doesn't rest on Docker's FORWARD policy), the refusal of `bump_v4`'s HTTPS on 2053, 2083, 2087, 2096 and 8443 (TCP and UDP) + the DNS-pin guard rules (LAN and tunnel) |
| `dns_check` | regular (jump target) | DNS-pin recording, then refusing for `dns_enforce_v4` devices |
| `dns_learn` | filter / output / filter | NFQUEUE of Technitium's replies to `authenticated_v4` and `tunnel_pin_v4` (empty unless mode=report) |

#### `prerouting` rules, in evaluation order

(`:PORT` below is Technitium's DNS port, `-dns-redirect-port`, default
5356; `<self>` the box's LAN IP, present only when `-dashboard-url`
carries a plain IPv4 host.)

1. `ip saddr @bypass_v4 ct mark set 0x1 return` — bypass short-circuit
2. the unseen-detection `update @unseen_v4` rule (no verdict)
3–5. *(self-IP exception, only if `<self>` set)* `ip saddr @bump_v4 ip daddr <self> {tcp 80, tcp 443, udp 443} return`
6. `ip saddr @bump_v4 tcp dport 80 redirect to :3129` — Squid HTTP
7. `ip saddr @bump_v4 tcp dport 443 redirect to :3130` — sni-router
8. `ip saddr @bump_v4 udp dport 443 drop` — kill QUIC so it falls back to bumpable tcp/443
9–10. `ip saddr @authenticated_v4 {udp,tcp} dport 53 redirect to :PORT` — Technitium
11. `ip saddr @authenticated_v4 tcp dport 853 redirect to :PORT` — DoT (same plain-DNS port; the handshake fails, forcing plaintext fallback)
12. `ip saddr @authenticated_v4 ct mark set 0x1` — mark forwardable
13–14. `ip saddr @unauthenticated_v4 {udp dport 53, tcp dport 853} redirect to :PORT`
15. `ip saddr @unauthenticated_v4 tcp dport 80 redirect to :3131` — captive portal
16–17. *(only if `<self>` set)* `ip saddr @quarantine_v4 ip daddr <self> tcp dport {80, 443} return` — the Troubleshooting Page and the Kids Dashboard
18–19. *(only if `<self>` set)* `ip saddr @quarantine_v4 {udp,tcp} dport 53 redirect to :PORT` — Technitium, which answers every name with `<self>`
20. `ip saddr @quarantine_v4 counter drop` — always the last rule

**What a quarantined device reaches.** A pause, a lockout
schedule and a caught MAC copy all put a device in `quarantine_v4`. It
used to be dropped outright, DNS included, so a paused child's browser
showed "site can't be reached". It now reaches two things, both on the
box: tcp 80 and 443 at the box's own address, and Technitium for plain
DNS. It does not reach port 8787, any other port, or anything forwarded
(`forward_contain` is unchanged). The controller's DNS policy denies
every name for these clients with the block page
(`controller/dns_rules.py`, `HeldDeviceRules`), so every name is answered
with the box and nothing is looked up upstream for them: a lookup cannot
carry data out. `unauthenticated_v4` devices get the same, with an address of nobody's. Without `<self>` there is no page to
reach, the four rules are left out, and the chain ends with the drop as
before. Guards: `TestQuarantineRules_*` in `fault_test.go` pin the exact
rule list; the quarantine cases in `tests/test_controller_dns_rule_sources.py`.

`ct mark 0x1` (not `meta mark`) is set on bypass/authenticated traffic in
prerouting and read again at the forward hook by the DOCKER-USER rule, so it
must persist for the whole connection. A bump device is always also an
`authenticated_v4` member, so it needs no port-53/853 rule of its own.

#### The self-IP exception

bump's 80/443 redirects match on source IP + port only. Without a
destination carve-out, a bump device's request to `optigate.home` or to a
hard-denied domain the DNS server answered with the box's own IP would be swept into
Squid, whose Host-header-forgery check then kills it before any helper logs
it. `baselineRules` emits `ip daddr <self> ... return` for tcp 80, tcp 443
and udp 443 **before** the redirects (order matters — a redirect is
terminal). `<self>` comes from `boxaddr.FromDashboardURL(DASHBOARD_URL)`,
reusing the existing setting rather than inventing a second one; omitted
entirely when it isn't a plain IPv4 host.

#### SNAT (opt-in masquerade)

`postrouting` is created empty; `(*Manager).ApplySNAT` fills it each cycle
from `snat_enabled`/`local_network`. When on, one rule:
`ct mark 0x1 ip saddr { <CIDRs> } ip daddr != { <CIDRs> } counter masquerade`.
On the single-NIC hairpin the upstream router can short-circuit replies
around the box; masquerading makes every intercepted connection leave with
the box's address so replies return through it. `ct mark 0x1` keeps it to
already-forwardable traffic; enabled with no valid CIDR installs nothing.
Nothing is sent to the kernel when the rule text is unchanged (so the counter
isn't reset). A SNAT-only failure is surfaced as a warning on a *running*
card, not full `fail_open`.

#### The DOCKER-USER exception

With `network_mode: host`, Docker's `ip filter` FORWARD base chain still has
policy `drop`, which silently dropped every bypass/authenticated device's
forwarded traffic. `EnsureBaseline` keeps one rule
`ct mark 0x1 counter accept` (`dockerUserRule`, tagged with
`dockerUserComment`) in Docker's `DOCKER-USER` chain — the one chain Docker
guarantees it won't overwrite — through `phase3/gocommon/dockeruser`, which
tunnel-manager uses for its own rule too. An existing single copy is left
in place; duplicates are replaced by one.
Sets are table-scoped so the rule can't reference `@authenticated_v4`
directly; the `ct mark` bridges the two tables. A missing DOCKER-USER chain
(Docker's own iptables management disabled) is logged and skipped, not fatal.

### Reconcile loop, change detection, self-repair

Each `-poll-interval` tick (`main.go`):

0. `Store.ReadPolicy` + `standDown.step` — the one read of the policy;
   no policy yet counts as on. While interception is turned
   off from the dashboard, the table is removed once and the tick
   ends here, with health `stopped`. Nothing below runs, so nothing rebuilds
   it; turning back on falls through to step 1, which does.
1. `RepairBaseline` — re-runs `EnsureBaseline` only when `baselineIntact`
   reports the table/sets/chains/rule-counts/DOCKER-USER rule drifted
   (e.g. `systemctl restart nftables` wiped the table). A no-op when
   intact, so it doesn't flush-and-reapply (and briefly un-NAT) every tick.
   The check is three `nft` runs whatever the table holds: one
   listing of every object's name, one of every rule (counted per chain),
   and DOCKER-USER. It used to list each set's elements, pinned addresses
   included, only to see that the set existed.
2. `reconcileSNAT` — `ApplyLANNets` (keeps `lan_v4` = `local_network`) +
   `ApplySNAT`.
3. `nudgeUnseen` — read `unseen_v4`, nudge new addresses.
4. `applyPinning` — apply DNS-pin mode, snapshot the report once a minute.
   A state with no guard elements to refresh (off, or the learner down) is
   written once and skipped after, like `ApplySNAT`.
5. `reconcileOnce` — the sets read in step 0 → `ResolveConflicts` →
   `ReadActual` → `Reconcile` → `ApplyDiffs` (one atomic knftables
   transaction, every set's removals queued before any addition, because
   an interval set refuses an element that overlaps one still in it) → `FlushConntrackForReclassifiedDevices`.

A steady tick runs about 15 `nft` processes (about 25 before internal #360):
the 3 above, the live DNS redirect, `unseen_v4`, the guard refresh,
`dns_unpinned_v4`, and `ReadActual`'s eight sets (`allManagedSets`: the
four policy classes, `bump_v4`, `dns_enforce_v4`, `dns_expected_v4` and
`tunnel_pin_v4`).

Every step re-reads its own fresh state; a mid-cycle crash just self-corrects
next tick (knftables `Run` is atomic, so the kernel is never half-updated).
Health is written each cycle (`running`, or `fail_open` on a real reconcile
error; `ErrNoDesiredPolicy` stays `running`). On SIGTERM the loop tears the
table down (best-effort) so the box returns to plain pass-through.

### Conntrack flushing (conntrack.go)

`ct mark 0x1` persists for a connection's lifetime, so tightening a device's
class doesn't revoke an already-open connection — NAT rules only see the
first packet. `FlushConntrackForReclassifiedDevices` shells out to the
`conntrack` CLI (`conntrack -D -s <ip>`; a different kernel subsystem than
`nft`, which has no "delete a tracked connection" primitive) for each IP that
just got **stricter**: added to `unauthenticated_v4`/`quarantine_v4`/`bump_v4`,
or moved from `bypass_v4` to `authenticated_v4`. A device becoming
*less* restricted is never flushed. "0 flow entries deleted" (nonzero exit,
nothing matched) is treated as success; it's best-effort and non-fatal — the
rules already deny new connections regardless.

### DNS-pinned connections (report-only)

A report-only measurement feature (design in
the internal design notes): does a device connect to addresses
DNS never gave it? **Nothing is ever dropped.** Driven by `dns_pinning_mode`
(`off`/`report`).

- `dns_learn` (output hook) `queue num 134 bypass`es Technitium's replies to
  `authenticated_v4` devices, over UDP and TCP. `internal/dnspin.Learner`
  (`learner.go`) reads NFQUEUE 134, puts a TCP reply split over several
  segments back together (`tcpstream.go`), parses each reply's A records and HTTPS/SVCB `ipv4hint`s, and
  pins `(device . address)` into `dns_pinned_v4` **before** releasing the
  reply — so the device can't connect before the box knows the address.
  `bypass` + `FailOpen` mean DNS never breaks if the reader is down.
- `forward_contain`'s `pinGuardRule` sends a new connection from an
  `authenticated_v4` (non-bypass) device through the `dns_guard` vmap into
  `dns_check`. `dns_check` returns on non-public or non-web
  (tcp 80/443, udp 443) destinations, refreshes a pinned address on use, and
  records everything else in `dns_unpinned_v4` with counters. Then
  (internal #134 phase 2) it returns for a destination in `dns_expected_v4`, and
  refuses the connection from a device in `dns_enforce_v4`: a TCP reset, or
  `icmpx port-unreachable` for QUIC. Every other device is report-only.
  Both sets come from the desired policy like `bump_v4`; turning a switch on
  doesn't cut a connection that is already open.
- **Lifetime/refresh:** `PinFloor` is 24h (raised from 1h after
  Google/YouTube apps reused 2–3h-old answers). Re-adding an element doesn't
  reset its timeout on the box's nft, so `PinAddresses` adds-deletes-adds in
  one transaction to start a fresh 24h each answer.
- **Fail-open:** the `dns_guard` map elements expire 30s after the last
  refresh, and `ApplyPinning` only re-adds them while `learner.Alive()`. A
  dead reader switches the check off within `pinGuardTimeout`.
- `ReadUnpinned` reads per-element counters via `nft -j list set` (knftables'
  `ListElements` doesn't return counters); `WritePinningReport` replaces the
  `dns_unpinned` table and writes `dns_pinning_status` once a minute for the
  Health card.

### Unseen-sender detection (unseen.go)

A device that changed IP keeps being poisoned under its old address, its
new-address traffic dropped, and the box's kernel never resolves the new
address. The `prerouting` unseen rule (second, right after the
bypass return, `iifname != "lo"`, excluding the known gateway) records any
LAN sender (`@lan_v4`) in no policy set into `unseen_v4` with
`update @unseen_v4 { ip saddr }` — **no verdict, it never changes a packet's
fate**. Each cycle `nudgeUnseen` sends each such address one UDP datagram to
port 39999 (`NudgePort`, same as `controller/active_scan.py`), at most once a
minute and 32 per cycle (`UnseenNudger`), so the kernel ARP-resolves it and
the controller's rtnetlink listener records the new binding within seconds.
An empty `local_network` turns it off.

### Fault handling (fault_test.go)

knftables' `Run` is atomic, so the kernel can't be left partial; the real
risk is this *process* erroring between read and apply. `fault_test.go`
covers: `ReadActual` propagating a `ListElements` error; `ApplyDiffs`
propagating a transaction error; an empty diff never calling `Run`; and the
end-to-end baseline→apply, idempotent restart, teardown, legacy-table prune,
DOCKER-USER insert/idempotency, DoT/QUIC/ct-mark/self-IP rule presence and
ordering, and forward-containment — all against knftables' in-memory `Fake`
(a hand-rolled bare fake panics in `Transaction.validate`, so a real `Fake`
is wrapped to inject `Run` failures).

### Legacy table prune

`pruneLegacyTables` deletes any `inet parental_proxy` table (a pre-rename
name in `legacyTableNames`) before building `inet optigate`, so a stale table
left at the same prerouting/dstnat hook can't shadow live policy.

---

### Turned off from the dashboard

System → Health → **Turn off for a while** asks for the
admin password and a length (15 minutes, 1 hour, or until turned back on)
and stores the `interception_off` setting
([common-library.md](../backend/common-library.md)). Nothing is stopped,
because the dashboard has no Docker access:

- **arp-worker:** the controller's desired state has no targets, so the next
  generation switch sends every device it was intercepting a corrective
  pass, the same restore a device leaving interception gets. Within one
  controller cycle (5 s) every device talks to the router directly again.
- **nftables-manager:** sees `interception_off` in the desired policy and
  runs `Teardown`, the same removal a SIGTERM does, then reports `stopped`
  each tick and does nothing else. On the way back, `RepairBaseline`
  rebuilds the table and the reconcile refills the sets (the controller
  keeps writing them while off).
- **Fail-safe:** an off setting the controller can't read raises, so the
  cycle reports `fail_open` and keeps what it last applied; a policy
  nftables-manager can't read keeps whatever state it is in. A read error
  never flips interception either way.
- **A timed off ends by itself:** `interception_off.read()` treats an off
  past its end as on, and the controller clears the setting and logs the
  end in `system_events`. It needs a running controller to end, which is
  why a stale controller outranks "turned off" on System → Health.
- **Order:** turning off restores ARP first (the controller's cycle) and
  removes the table after (nftables-manager's next poll), so no device is
  left sending to a box without rules. Turning back on is the other way
  round: poisoning resumes on the controller's cycle and the table returns
  on nftables-manager's next poll, up to `-poll-interval` (5 s) later, so
  connections can stall for a few seconds then, as when the services are
  started with compose.
- What a device loses is the same as with `docker compose stop`: SSL-Bump,
  the proxy and DNS-pinned checks all stop; DNS filtering continues only
  for a device whose DNS points at this box another way.

## Build and test

Run from inside each module's directory.

```bash
cd phase3/arp-worker          # or phase3/nftables-manager, phase3/gocommon
gofmt -l .                    # CI fails if this prints anything
go vet ./...
go build ./...
go test ./...                 # internal/worker, internal/ipc, internal/policy,
                              # internal/dbsource, internal/dnspin, and the
                              # knftables-Fake-backed internal/nft tests all
                              # run with NO CAP_NET_ADMIN / NET_RAW / real kernel
go test ./... -count=10       # flake-check substitute for -race (no C compiler)
```

CI (`.github/workflows/tests.yml`, `go` job) runs `gofmt -l .`, `go vet`,
`go test` for both modules and `phase3/gocommon`, keyed off each module's
`go.mod`. Only a real kernel exercises `internal/nft` against actual
nftables — a `docker run --cap-add=NET_ADMIN ... -bootstrap-only` check, see
`phase3/nftables-manager/README.md`. `internal/arpio` has no unit harness at
all (it's the raw-socket boundary) and is only ever verified live.

`go.mod`/`go.sum` are committed; `GOTOOLCHAIN=auto` (the default) fetches a
newer toolchain if the local one predates the `go 1.25` directive.

---

## Adding a policy class end to end

The four exclusive classes are a closed set; adding a fifth touches both
languages. In order:

1. **`common/policy_class.py`** — add the `PolicyClass` enum value and its
   `_SET_NAMES` entry (the set name, minus `_v4`). Decide its precedence in
   `classify_device()`.
2. **`phase3/nftables-manager/internal/policy/types.go`** — add the
   `SetName` constant and, if it's mutually exclusive, insert it in
   `AllSetNames` at the right priority (first = most restrictive wins in
   `ResolveConflicts`); if orthogonal like bump, keep it out of `AllSetNames`
   and extend `ByName`, `appendIP`, and `allManagedSets`.
3. **`internal/dbsource/sqlite.go`** — add the JSON field to
   `desiredPolicyWire` and `Store.ReadPolicy` (tag must match the Python
   key).
4. **`controller/policy_state.py`** — populate the new key in
   `compute_desired_policy`.
5. **`internal/nft/knftables_adapter.go`** — add any `prerouting`/
   `forward_contain` rule the class needs in `baselineRules`/`containRules`,
   and (if it tightens access) its reclassification case in
   `FlushConntrackForReclassifiedDevices`.
6. **Tests on both sides** — `tests/test_policy_class.py` and
   `tests/test_controller_policy_state.py`; `conflict_test.go`,
   `reconcile_test.go`, `fault_test.go`; and
   [../database/schema.md](../database/schema.md) if the DB enum/keys change.

## Gotchas

- **A rejected generation must be a `fault`, never a zero-target
  `generation_applied`.** Why: the controller records any `generation_applied`
  as the applied state and only re-sends when desired state changes, so one
  lost gateway-check ARP reply would leave new devices un-intercepted
  indefinitely while Health read "running". Guard:
  `phase3/arp-worker/cmd/pp-arp-worker/main_test.go::TestHandleReplaceTargets_RejectsTheGenerationOnGatewayResolveFailure`,
  `...OnGatewayMACMismatch`, `...RejectsAMalformedGatewayWithAFault`.
- **The gateway MAC is re-verified by a real ARP exchange every generation,
  never from cache.** Why: the OS neighbor cache may already be poisoned (a
  prior ungraceful crash, or another LAN actor), so trusting it would treat
  existing poisoning as ground truth. Guard: same three tests above, plus
  `worker/safety.go`'s `ResolveGateway` doc.
- **The ARP responder/poisoner must never answer for a device it wasn't told
  to poison, and replies to the generation's known MAC, not the requester's
  claimed one.** Why: answering indiscriminately makes it a rogue
  general-purpose ARP responder, and trusting the requester's MAC lets a
  forged "who-has" aim the lie at an excluded device. Guard:
  `internal/worker/worker_test.go::TestRunResponder_IgnoresRequestFromOutOfScopeDevice`,
  `...IgnoresForgedRequesterMAC`.
- **Corrective ARP frames must carry the box's own Ethernet source MAC.**
  Why: `(*arp.Client).WriteTo` copies the ARP payload's sender MAC into the
  Ethernet header, so a corrective reply would make the upstream switch move
  the real gateway's/target's forwarding entry onto the box's port and drop
  connectivity. Fix lives in
  `arpio.Client.Reply` — no unit guard (raw-socket boundary), verified live.
- **A direct generation switch only corrects targets *leaving* scope.** Why:
  sending a real-MAC "corrective" to a target still in the new generation
  races its own poisoning ticks and can leave an in-scope device
  un-poisoned. Guard:
  `worker_test.go::TestApplyGeneration_OverlappingTargetStaysUninterrupted`,
  `...LeavingTargetGetsCorrective`.
- **`ErrNoDesiredPolicy` is not an empty policy.** Why: a missing row/column
  must mean "hold current kernel state", not "the policy is: nobody is in
  any set" — the latter would wipe every nftables set the moment the column
  went missing while real devices were enforced. Guard:
  `internal/dbsource/sqlite_test.go::TestReadDesiredPolicy_NoRowReturnsErrNoDesiredPolicy`,
  `...NullColumnReturnsErrNoDesiredPolicy`, `...RealEmptyPolicyIsNotAnError`.
- **The self-IP `return` rules must precede the bump redirects, and exist
  only when a plain-IPv4 `DASHBOARD_URL` is set.** Why: a redirect is a
  terminal verdict, so a later `return` can never fire; and without the
  carve-out, traffic to the box's own IP (`optigate.home`, rewritten
  block pages) is swept into Squid's Host-header-forgery check. Guard:
  `internal/nft/fault_test.go::TestBaselineRules_SelfIPExceptionComesBeforeTheRedirectItGuards`,
  `...OmitsSelfIPExceptionWhenNotConfigured`, `...QUICDropComesAfterSelfIPReturn`.
- **bump devices' udp/443 must be dropped, scoped to `bump_v4` only.** Why: a
  browser that switches to HTTP/3 over QUIC after its first TCP request would
  bypass every Squid per-domain/path/show rule and all logging; dropping it
  forces fallback to the bumpable tcp/443. A DNS-tier device's QUIC is fine.
  Guard: `fault_test.go::TestBaselineRules_DropsQUICForBumpDevices`.
- **bump devices are refused HTTPS on Cloudflare's other ports
  (`ports.AlternateHTTPS`), in `forward_contain`.** Why: only tcp/443 is
  redirected, so `https://<site>:8443/` reached the same site with no rule
  applied and nothing logged. Widening the redirect wouldn't do:
  Squid's `SSL_ports` and the relay's nft rules take 443 only. Refused with a
  reset, so a browser fails at once; the home's own addresses (`lan_v4`)
  stay reachable. A site answering on yet another port is an accepted gap.
  Guard: `fault_test.go::TestContainRules_RefuseDecryptedDevicesHTTPSOnOtherPorts`,
  tunnel-manager's `TestADecryptedPhoneIsRefusedHTTPSOnOtherPortsBeforeAnyForwardIsAccepted`.
- **`EnsureBaseline` must be idempotent — rules get flushed before re-add.**
  Why: knftables `Add` for a rule always appends (rules have no name/identity
  like tables/sets/chains), so a restart would duplicate every redirect.
  Guard: `fault_test.go::TestEnsureBaseline_IsIdempotentAcrossRepeatedCalls`,
  `...EnsureDockerUserException_IsIdempotentAcrossRepeatedCalls`.
- **DNS-pin and unseen rules are report-only / verdict-free and fail open.**
  Why: the DNS-pin guard map and NFQUEUE `bypass` are designed so a dead
  nftables-manager or reader can never cut off DNS or drop traffic; the
  unseen rule must never carry a verdict. Guard:
  `pinned_test.go::TestPinCheckRules_ReportOnlyNeverDrops`,
  `TestApplyPinning_NoGuardWhileTheLearnerIsDown`;
  `unseen_test.go::TestUnseenRule_OnlyRecordsLANSendersInNoPolicySet`.
- **A bump IP is dropped unless it's also authenticated.** Why: the hard-deny
  invariant requires bump-tier to compose only with a real authenticated
  device — an ignored/quarantined device forced through Squid would be a
  bypass. Guard: `conflict_test.go::TestResolveConflicts_BumpDroppedWithoutAuthenticated`;
  `tests/test_controller_policy_state.py::test_bump_enabled_but_unauthenticated_device_is_excluded_from_bump`.
- **A conntrack flush fires only when a device gets *stricter*.** Why: a
  device becoming less restricted needs no flush, and flushing it would force
  a pointless disruptive reconnect; the real target is an already-open
  DoT/bypass connection surviving a tightening. Guard:
  `conntrack_test.go::TestFlushConntrackForReclassifiedDevices_IgnoresBypassAndAuthenticatedAdditions`,
  `...FlushesBumpAdditionsAndBypassToAuthenticated`.
- **`-dns-redirect-port` must equal Technitium's listener.** Why: the
  redirect target and the listener are configured separately (the
  interception profile can't discover the port); compose feeds both from
  `DNS_PORT`, so only a hand edit of one side drifts. A mismatch silently
  black-holes DNS. Guard:
  `tests/test_technitium_service.py::test_every_dns_redirect_goes_to_the_port_technitium_listens_on`.
- **nftables-manager has no start-up value guard (arp-worker does).** Why:
  it only ever creates an inert baseline table until the controller writes a
  policy, so "start ARP-spoofing a real LAN" — the decision that needs a
  human — is gated on arp-worker/controller's required `.env` values, not on
  nftables-manager. Deliberate; see
  [design-decisions.md](../architecture/design-decisions.md).
