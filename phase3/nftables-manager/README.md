# pp-nftables-manager (Milestones 5 & 7)

Status: **builds, vets, passes its unit tests, AND verified against a
real kernel nftables instance multiple times** — the strongest
verification any Phase 3 component has gotten, since this is the one
piece testable without any special hardware: a plain Docker container
with `--cap-add=NET_ADMIN` (no host root, no sudo) gets its own
nftables state in its own network namespace, so the actual kernel
behavior can be exercised safely.

See the internal design notes
section 5 for the design this implements, and
`../../the internal development log` for how Milestones 5/7 fit the
overall plan.

## Layout

```
internal/policy/  Pure logic, no nftables dependency at all:
                   DesiredPolicy/ActualPolicy types, ResolveConflicts
                   (an IP requested in more than one of the four policy
                   sets keeps only its most restrictive one --
                   quarantine > unauthenticated > authenticated >
                   bypass, internal #46), and Reconcile (per-set add/remove
                   diff, only sets that actually changed appear in the
                   output). Fully unit tested.
internal/nft/     Adapter wiring sigs.k8s.io/knftables to internal/policy
                   -- the one piece that needs CAP_NET_ADMIN.
                   EnsureBaseline creates the table/sets/chain from the
                   design skeleton (idempotent across repeated calls,
                   e.g. a systemd restart -- see its own doc comment);
                   ReadActual reads live set membership; ApplyDiffs
                   applies every set's changes in ONE atomic knftables
                   transaction. Fault-injection tests use knftables' own
                   Fake test double, not a hand-rolled one -- see
                   fault_test.go's comments for why a bare fake panics.
internal/dbsource/  Reads the DesiredPolicy JSON blob
                   controller/policy_state.py (Python) computes and
                   writes into the shared SQLite database's
                   interception_runtime table -- pure Go, no cgo
                   (modernc.org/sqlite), since the sandboxed test
                   accounts this was verified on have no C compiler.
                   Also writes this process's own nft_mode/
                   nft_last_healthy_at/nft_fail_reason health columns.
cmd/pp-nftables-manager/  Real reconciliation loop: read desired policy
                   from the DB -> ResolveConflicts -> ReadActual ->
                   Reconcile -> ApplyDiffs, on an interval, with
                   sd_notify/watchdog. `-bootstrap-only` skips the loop
                   for just creating the baseline table/sets/chain.
```

## Verifying it yourself

```bash
cd phase3/nftables-manager
go build ./... && go vet ./... && go test ./...   # no CAP_NET_ADMIN needed for any of this

# Real functional check against actual nftables, no host root required:
go build -o /tmp/pp-nftables-manager ./cmd/pp-nftables-manager
docker run --rm --cap-add=NET_ADMIN \
  -v /tmp/pp-nftables-manager:/pp-nftables-manager:ro ubuntu:24.04 \
  bash -c 'apt-get update -qq && apt-get install -y -qq nftables >/dev/null 2>&1 &&
           /pp-nftables-manager -bootstrap-only=true && nft list table inet optigate'
```

What's actually been verified this way, on 2026-08-29 (Ubuntu 24.04
container, real `nft` binary, no mocking):
- Bootstrap produces the exact skeleton ruleset: four sets at the time
  (now five, with `bump_v4`), the
  `bypass_v4` short-circuit `return`, every redirect rule with the
  right ports.
- `ApplyDiffs`/`ReadActual` end to end: adding elements, an idempotent
  re-reconcile against unchanged desired state producing a genuinely
  empty diff, and an incremental add+remove in one atomic transaction.
- Running `-bootstrap-only` twice in a row (simulating a process
  restart) leaves exactly the baseline rule count in the chain, not
  double — the `EnsureBaseline` idempotency fix, verified live.
- The full Milestone 7 loop, end to end: a real DB with three devices
  in three policy states, the real binary running in a background
  `--cap-add=NET_ADMIN` container, then — **without restarting the
  container** (confirmed via `docker inspect StartedAt` staying
  constant) — toggling one device's `is_authenticated` from the host
  and watching the same running process move that device's IP between
  `authenticated_v4`/`unauthenticated_v4` in the real kernel ruleset on
  its next poll cycle.

## What it manages today

- **Table `inet optigate`**: five IPv4 sets (`bypass_v4`,
  `authenticated_v4`, `unauthenticated_v4`, `quarantine_v4`, `bump_v4`)
  reconciled from the controller's `DesiredPolicy`; the `prerouting` NAT
  chain (bypass short-circuit, bump redirects to :3129/:3130, DNS/DoT
  redirects to AdGuard, captive-portal redirect, quarantine drop); the
  `forward_contain` filter chain dropping forwarded traffic from
  unauthenticated and quarantined devices (internal #59); and an opt-in
  `postrouting` masquerade (`snat_enabled` setting, reconciled each
  cycle by `reconcileSNAT`).
- **Unseen-sender detection** (`internal/nft/unseen.go`, internal #131): a
  `prerouting` rule (second, right after the bypass return) adds the
  source of any new connection from the LAN (`lan_v4`, kept equal to the
  dashboard's `local_network`) that is in no policy set to `unseen_v4`
  (dynamic, 2 min timeout, max 1024). It never changes a packet's fate.
  Each cycle `nudgeUnseen` sends each such address one UDP datagram
  (port 39999, like `controller/active_scan.py`), at most once a minute
  and 32 per cycle, so the kernel resolves it and the controller's
  rtnetlink listener records the binding. This is what lets a device
  that changed IP -- still redirected to the box under its old address,
  its traffic dropped -- recover in seconds instead of waiting for the
  next network sweep. Empty `local_network` turns it off. The router
  (`-gateway-ip`, from `.env`'s `GATEWAY_IP`) is left out, since it talks
  to the box directly and is in no set by design.
- **DNS-pinned connections** (`internal/nft/pinned.go`,
  `internal/dnspin/`, internal #134, design in
  the internal design notes): report-only for now. With
  the dashboard's `dns_pinning_mode` = `report`, the `dns_learn` output
  chain queues AdGuard's replies to `authenticated_v4` devices
  (NFQUEUE 134, `bypass`); `dnspin.Learner` pins every A record and
  HTTPS `ipv4hint` as `device . address` in `dns_pinned_v4` (24 h,
  restarted by every new answer and on use) before releasing the reply. `forward_contain` sends
  new connections through the `dns_guard` verdict map into `dns_check`,
  which records web connections (TCP 80/443, UDP 443) to public
  addresses that aren't pinned in `dns_unpinned_v4` (per-element
  counters, 24 h). `applyPinning` refreshes the guard's elements
  (30 s timeout) every cycle only while the learner is alive -- so if
  this process dies the check switches itself off -- and once a minute
  copies `dns_unpinned_v4` (read with `nft -j`) to the `dns_unpinned`
  table plus a `dns_pinning_status` setting for the Health page.
- **`DOCKER-USER`** (Docker's `ip filter` table): one rule accepting
  forwarded connections carrying `ct mark 0x1`, set in `prerouting` for
  bypass and authenticated devices, so Docker's FORWARD policy doesn't
  drop them.
- **Conntrack flush** (`internal/nft/conntrack.go`): when a device moves
  to a more restrictive set, its already-open connections are flushed
  so the new policy applies to them too.
- **Self-repair**: `RepairBaseline` re-creates missing pieces of the
  baseline each cycle; health is written to `interception_runtime`'s
  `nft_*` columns.
- Built from `phase3/nftables-manager/Dockerfile` and run as the
  `nftables-manager` service in the `interception` compose profile (no
  systemd unit). The poll interval is a CLI flag whose default hasn't
  been tuned by a soak test.
