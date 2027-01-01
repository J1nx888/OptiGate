# pp-arp-worker

Puts the box between the router and the devices it filters by answering
ARP, and puts the real addresses back when it stops. Driven by
`controller/`, with `CAP_NET_RAW` in its container (the interception
profile).

Two things to know before changing it:

- `github.com/mdlayher/arp` uses `netip.Addr`; the rest of this code uses
  `net.IP`. `internal/arpio/mdlayher_adapter.go` converts at that one
  boundary.
- That library's `WriteTo` copies the ARP payload's sender MAC into the
  Ethernet frame, so a corrective reply would also teach the *switch* that
  the router is on the worker's port. `internal/arpio`'s `Reply` builds each
  frame itself with the box's own MAC as the Ethernet source.

ARP poisoning works on a real network segment, a Docker bridge included. A
cloud network that ties addresses to machines silently prevents it.

How it fits the rest: [interception](../../docs/server/interception.md).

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
  MACs. It does **not** check `bypass_v4` (it's passed `nil`:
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
