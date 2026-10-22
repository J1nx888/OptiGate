# pp-arp-worker (Milestone 2 scaffold)

Status: **builds, vets, and passes its full test suite** on the
smoke-test VM as of 2026-08-29 (Ubuntu 24.04, Go 1.26.7 auto-toolchain,
`go build ./...`, `go vet ./...`, `go test ./... -count=10` all clean —
`-race` isn't available there, no C compiler on that sandboxed account).
One real API mismatch was found and fixed during that first build:
`github.com/mdlayher/arp`'s current version uses `netip.Addr`, not
`net.IP`, in `Client.Resolve` and `arp.NewPacket` — `internal/arpio/mdlayher_adapter.go`
now converts at that one boundary; the rest of the codebase still uses
`net.IP` throughout, matching the stdlib conventions the rest of this
project already follows. `peercred_unix.go`'s `SO_PEERCRED` handling
built and vetted clean on the first try.

**Update 2026-08-30 — the core mechanism verified for real**: ran
`internal/worker` + `internal/arpio` (via a small scratch program, not
checked in) against real containers on a Docker bridge network — a
genuine Linux L2 segment, unlike a cloud VNet, which enforces
anti-ARP-spoofing IP/MAC binding at the SDN layer and would silently
prevent this from working at all. Confirmed real: poisoning a victim's
ARP cache, and corrective restoration on shutdown putting the real
MAC back in that cache. Also found a genuine, previously-unknown gap
while doing this: `mdlayher/arp`'s `WriteTo` sets the Ethernet frame's
own source address to the ARP payload's claimed sender, so corrective
ARP replies also mislead the *switch's* own MAC-forwarding table (not
just the victim's ARP cache) into pointing the real gateway's MAC at
the worker's port — confirmed by inspecting the bridge's FDB directly.
Also confirmed the real-world fix is basically free: the moment the
real gateway sends any frame of its own, the switch relearns instantly
and connectivity recovers — a real router's constant traffic means
this self-heals in about one packet's worth of time. See the internal development log's
fail-open section for the full writeup. Since fixed in code:
`internal/arpio`'s `Reply` builds each frame itself with the box's own
MAC as the Ethernet source, whatever MAC the ARP payload names
(2026-09-26).

The worker runs in production, driven by `controller/`, with
`CAP_NET_RAW` in its container (the interception profile, live since
the G1 decision on 2026-09-02).

See the internal design notes
for the design this implements, and
`../../the internal development log` for how Milestone 2 fits the
overall plan.

## Layout

```
internal/worker/   Core scheduling logic: generations, corrective ARP
                    restoration, the lease/heartbeat state machine,
                    startup safety checks. No OS dependency at all --
                    ARPSender is an interface, satisfied in tests by a
                    fake that just records calls. This is where the
                    actually-tricky logic lives and where the unit
                    tests (worker_test.go, lease_test.go, safety_test.go)
                    already exist.
internal/ipc/      The controller<->worker wire protocol: message
                    structs (protocol.go), routing (dispatch.go, has
                    its own unit tests with no socket needed), and the
                    real Unix-socket server with SO_PEERCRED enforcement
                    (server.go + peercred_unix.go, Linux-only).
internal/arpio/    Thin adapter wiring github.com/mdlayher/arp to
                    worker.ARPSender. The one file most likely to need
                    hand-fixing against the real package API.
cmd/pp-arp-worker/ main.go: flag parsing, wiring everything together,
                    systemd sd_notify/watchdog integration, signal
                    handling for graceful (corrective-ARP-sending)
                    shutdown.
```

## Building it yourself

```bash
cd phase3/arp-worker
go build ./...
go vet ./...
go test ./...    # internal/worker and internal/ipc tests need no root/NIC/CAP_NET_RAW
```

`go.mod`/`go.sum` are already resolved and committed, so `go mod tidy`
isn't needed unless you're changing dependencies. If your local Go
toolchain is older than the `go` directive in `go.mod` requires,
`GOTOOLCHAIN=auto` (the default) will fetch a newer one automatically.

## Current state and known gaps

- `worker.ValidateTargets` runs on every `replace_targets` in
  `cmd/pp-arp-worker/main.go`'s `HandleReplaceTargets`. It rejects the
  gateway, the worker's own IP, broadcast/multicast/network addresses,
  IPs outside the interface's subnet, and non-unicast, self or gateway
  MACs (internal #95). It does **not** check `bypass_v4` (it's passed `nil`:
  that set isn't in the `replace_targets` schema); the controller
  already leaves Ignore devices out of the target list.
- Send failures are logged per call (`Config.OnSendError`) and counted;
  the count goes to the controller in every `heartbeat_ack`, and the
  controller reports `fail_open` on the Health page after
  `ARP_SEND_FAILURE_THRESHOLD` consecutive failures.
- `DefaultConfig()`'s values (2 s interval, 5 corrective repeats 200 ms
  apart) are what production runs; they haven't been tuned by a soak
  test.
- The container runs as root with Docker's default capability set plus
  `NET_RAW`; it has not been narrowed to `NET_RAW` alone.
