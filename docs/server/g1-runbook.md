# G1 runbook: turning interception on for a real LAN

The operational procedure for bringing the `interception` compose profile
up against a real household network: what to have ready, how to pick and
validate the three required `.env` values, the bring-up command, the
verification checks, the kill switch, and the known failure signatures.
Read this with someone physically at the box — enabling interception
changes how the whole LAN is routed.

**Source:** the `arp-worker`/`nftables-manager`/`controller` blocks of
`docker-compose.yml`, `.env.example`, `setup.sh`, `conntrack-tuning/`,
`phase3/arp-worker/`, `phase3/nftables-manager/`.
**Related:** [interception.md](interception.md) ·
[controller.md](../backend/controller.md) ·
[host-services.md](host-services.md) · [deployment.md](deployment.md) ·
[adguard.md](adguard.md)

## At a glance

- **This is a deliberate, human-gated step.** A plain `docker compose up`
  never starts interception; `docker compose --profile interception up -d`
  does. `arp-worker` and `controller` refuse to start without
  `ARP_WORKER_IFACE`/`GATEWAY_IP`/`GATEWAY_MAC` (no defaults, on purpose).
- **It is reversible in seconds.** Stopping the three containers makes
  arp-worker send corrective ARPs that restore every device's cache; the
  box is only a bystander, never the real router, so unplugging it also
  restores normal routing.
- **Three containers come up:** `arp-worker` (`CAP_NET_RAW`),
  `nftables-manager` (`CAP_NET_ADMIN`), `controller` (DB + both). All run
  `network_mode: host`. See [interception.md](interception.md) for what
  each does.
- **The base stack must already be healthy** (`proxy`, `sni-router`,
  `adguard`, `dashboard`, `dashboard-tls`) and the **host tuning
  installed** (`conntrack-tuning/` sysctls, NIC tuning) — a single-NIC
  ARP relay misbehaves without them (see [host-services.md](host-services.md)).
- **Production runs full-duplex** (`controller` is launched with
  `--full-duplex`): without it the real gateway answers a device directly
  and connections stick at `SYN_SENT`.
- **Verification is layered:** dashboard Health page → `nft list ruleset`
  → a client's ARP table → AdGuard query log → Squid/sni-router logs.
- **The kill switch is `docker compose stop controller arp-worker
  nftables-manager`** — name the three services; `--profile interception
  stop` with no names also stops the base `proxy`/`adguard`/`dashboard`.
- **Rehearse the kill switch against a throwaway target first**, before
  pointing interception at anything that matters.
- **Examples below are generic.** Use your own LAN's real interface,
  gateway IP and MAC from the detection commands in step 2.

## Where to change things

| Operational task | Do it here | Then |
|---|---|---|
| Set/fix the LAN interface or gateway | `.env`: `ARP_WORKER_IFACE` / `GATEWAY_IP` / `GATEWAY_MAC` | `docker compose --profile interception up -d` (recreates the containers) |
| Change the DNS redirect port | `.env`: `ADGUARD_DNS_PORT` | must stay equal across `adguard` and `nftables-manager` (`-dns-redirect-port`); restart both |
| Change the reconcile cadence | `.env`: `NFTABLES_POLL_INTERVAL` | recreate `nftables-manager` |
| Turn the masquerade (SNAT) on/off | dashboard Settings → Network (`snat_enabled`) | applied within one poll cycle, no restart |
| Pause/resume interception | `docker compose stop …` / `up -d …` (the three services) | corrective ARPs on stop restore every cache |
| Check live health | dashboard Health page, or `interception_runtime` in the DB | see [controller.md](../backend/controller.md), [../database/schema.md](../database/schema.md) |
| Re-apply drifted host tuning | `sudo systemctl restart optigate-nic-tuning.service`; re-apply `conntrack-tuning/*.conf` | [host-services.md](host-services.md) |

---

## Step 1 — Prerequisites

Before the first packet goes on the wire:

- [ ] A **Linux host** with Docker; the base stack already built and
      running (`docker compose ps` shows `proxy`, `sni-router`, `adguard`,
      `dashboard`, `dashboard-tls` all `running`), the dashboard reachable,
      and a fresh `pytest` green.
- [ ] **Host pieces installed** (what `setup.sh` offers on Linux): the
      conntrack sysctl drop-ins and `nf_conntrack` module-load, NIC tuning,
      and the diagnostic poller. Confirm the dashboard Health page's **Host
      tuning** card is green — a single-NIC ARP relay hits conntrack
      `invalid`-drop and ICMP-redirect problems without these (see
      [host-services.md](host-services.md)).
- [ ] **Host firewall** allows the LAN ports devices are redirected to and
      the dashboard from your LAN CIDR (`setup.sh` offers the UFW/firewalld
      rules): tcp `80,443,3129,3130,3131,<ADGUARD_DNS_PORT>` (+ `8787` if the
      dashboard is LAN-exposed) and udp `<ADGUARD_DNS_PORT>`.
- [ ] **AdGuard is configured and reachable** with a real admin password in
      `.env`/Settings — otherwise the controller skips its AdGuard sync
      loops and devices get redirected to a DNS tier with none of OptiGate's
      rules applied (see [adguard.md](adguard.md)).
- [ ] A **low-value test device** you don't mind losing connectivity on for
      a few minutes (a spare phone/laptop, not someone's work machine).
- [ ] **Someone physically at the box** for the whole window, and the kill
      switch (step 6) **rehearsed** against a throwaway target first.

## Step 2 — Choose and validate the three required values

These have no defaults; `setup.sh` prefills them from the box's own routing
table, and `arp-worker`/`controller` refuse to start if they're blank. On
the box:

```bash
# ARP_WORKER_IFACE — the single LAN-facing interface (after "dev"):
ip route get 1.1.1.1

# GATEWAY_IP — the router's address (after "via"):
ip route show default

# GATEWAY_MAC — the router's hardware address (after "lladdr");
# ping once first so the kernel has a fresh neighbour entry:
ping -c1 <GATEWAY_IP>
ip neigh show <GATEWAY_IP>
```

Validate before saving: `ARP_WORKER_IFACE` is the one interface that
carries LAN traffic (not a Docker bridge); `GATEWAY_IP` is a plain IPv4
address; `GATEWAY_MAC` is six colon-separated octets. Put them in `.env`
(single-quoted), e.g.:

```bash
ARP_WORKER_IFACE='eth0'
GATEWAY_IP='192.168.1.1'
GATEWAY_MAC='aa:bb:cc:dd:ee:ff'
```

A wrong `GATEWAY_MAC` is caught, not trusted: arp-worker re-verifies it over
a live ARP exchange each generation and rejects the whole generation
(`gateway_unverified`) on a mismatch — so a typo here shows up as a
`fail_open` controller card, not as silent mis-poisoning.

## Step 3 — Bring the profile up

```bash
docker compose --profile interception up -d
```

This starts `arp-worker`, `nftables-manager`, and `controller` (the base
five keep running). Confirm all three came up and stayed up:

```bash
docker compose ps
docker compose logs -f controller        # watch for "applied generation N (M targets)"
```

`arp-worker` logs `sd_notify READY` and begins poisoning on its 2 s tick;
`nftables-manager` logs "baseline table/sets/chain created"; `controller`
connects to the worker socket (retrying up to 30 s), computes the target
list and the `desired_policy_json`, and starts its heartbeat.

## Step 4 — Verify, in layers

Work outward from the box to a real device:

1. **Dashboard Health page.** The three interception cards should read
   **running** (green): *Device tracking & blocking* (controller &
   arp-worker, with an "Applied ARP-worker generation" line), *Traffic
   redirection* (nftables-manager), and *SNI routing*. The Host tuning card
   stays green. A red card is `fail_open`; an amber controller card is
   `repair_only` (lease expired). (Health reads
   `interception_runtime`; see [controller.md](../backend/controller.md).)
2. **The kernel ruleset** on the box:
   ```bash
   sudo nft list table inet optigate
   ```
   Expect the table `inet optigate` with the five policy sets
   (`bypass_v4`, `authenticated_v4`, `unauthenticated_v4`, `quarantine_v4`,
   `bump_v4`), the `prerouting` chain's bypass-`return` + DNS/DoT/portal
   redirects, and the `forward_contain` drops. A test device's IP should be
   in the set matching its dashboard state.
3. **The test client's ARP table.** On the client, `arp -a` (or
   `ip neigh`) should show the **box's** MAC for the gateway IP, not the
   router's — that is "poisoned".
4. **AdGuard query log.** The client's lookups now appear in AdGuard's
   query log (its DNS is redirected to the box). A blocked category/domain
   is refused there.
5. **Squid / sni-router logs**, for a device you've marked SSL-Bump
   (`bump_v4`): `docker compose logs sni-router proxy` should show its
   tcp/443 arriving and being spliced/bumped per the domain config. The
   Health *SNI routing* card's live counters move.

Then exercise the real paths that matter on your LAN: a plain browse, an
HTTPS site, a bump-mode site, and a DHCP-renewal (confirm the device
recovers within seconds — unseen-sender detection nudges a changed IP).

## Step 5 — What "working" looks like per policy class

| Device state | Set | Expected |
|---|---|---|
| Ignored / admin's own | `bypass_v4` | untouched — not poisoned, `return`s before any redirect |
| Authenticated (DNS tier) | `authenticated_v4` | DNS/DoT → AdGuard; other traffic forwarded out the box |
| Authenticated + SSL-Bump | `authenticated_v4` + `bump_v4` | as above, plus tcp 80/443 → Squid/sni-router, udp/443 dropped (QUIC falls back) |
| Not yet logged in | `unauthenticated_v4` | DNS + the captive portal (tcp/80 → :3131) only; everything else dropped |
| Paused / quarantined | `quarantine_v4` | all traffic dropped |

## Step 6 — Kill switch and rollback

Two independent ways to stop everything:

1. **Software stop** (preferred):
   ```bash
   docker compose --profile interception stop arp-worker nftables-manager controller
   ```
   Name the three services. This sends arp-worker a `shutdown` IPC, which
   makes it send `CorrectiveRepeats` rounds of real-MAC ARP replies so every
   poisoned device's cache points back at the real gateway, and
   nftables-manager tears its table down on SIGTERM so the box returns to
   plain pass-through. **Do not** run `docker compose --profile interception
   stop` with no service names — that also stops the base
   `proxy`/`adguard`/`dashboard`, taking DNS and the dashboard down too.
2. **Physical fallback**, if the software path is unresponsive: unplug the
   box's Ethernet or power it off. The LAN never depends on this box for
   routing — it's a bystander doing ARP spoofing, not the gateway — so
   removing it restores normal operation. Connectivity self-heals within
   about one packet's time as the real gateway's next frame re-teaches the
   switch (and clients re-ARP).

Rehearse path 1 against a throwaway/low-value target first and confirm what
"back to normal" looks like on that device (its ARP cache and its actual
connectivity) before pointing interception at anything that matters.

## Step 7 — Known failure signatures and fixes

| Signature | Likely cause | Fix |
|---|---|---|
| `arp-worker`/`controller` exit immediately; logs `-iface and -controller-uid are both required` or `--db-path requires --gateway-ip and --gateway-mac` | `ARP_WORKER_IFACE`/`GATEWAY_IP`/`GATEWAY_MAC` blank | set them in `.env` (step 2), re-`up` the profile |
| Controller card `fail_open`, reason `gateway_unverified` | `GATEWAY_MAC` wrong, or the router isn't answering ARP | re-derive the MAC (`ip neigh show <gw>` after a ping); fix `.env` |
| Controller card **amber** `repair_only` | the lease expired — controller stopped heartbeating (crash/restart); the worker already restored ARP and went passive | it self-corrects when the controller reconnects and re-sends targets; check `docker compose logs controller` |
| Controller card `fail_open`, reason mentions consecutive ARP send failures | the bound interface went down | check the NIC / `ARP_WORKER_IFACE` |
| A device briefly loses connectivity right after a stop/switch | switch MAC-table transient | self-heals in ~1 packet; the arpio Ethernet-source fix already prevents the worst of it |
| Mid-download / mid-game stalls, one connection retried with backoff while others work; `conntrack -S` `invalid` climbing | conntrack strict-window / checksum heuristic on the hairpin relay | ensure `conntrack-tuning/*.conf` applied and `nf_conntrack` loaded (Host tuning card green); see [host-services.md](host-services.md) |
| Upstream replies routed around the box (e.g. game disconnects) | the router short-circuits the single-NIC hairpin | enable the masquerade: Settings → Network → `snat_enabled` |
| Per-connection, timing-dependent failures; connections stuck at `SYN_SENT` | `--full-duplex` not in effect, so the gateway answers the device directly and the box never sees the reply direction | confirm the `controller` service's command includes `--full-duplex` (compose default) |
| AdGuard crash-loops "address already in use"; no DNS redirect | `ADGUARD_DNS_PORT` collides (e.g. avahi on 5353) or `-dns-redirect-port` ≠ `ADGUARD_DNS_PORT` | pick a free port, set it on **both** and restart |
| `bypass_v4`/`authenticated_v4` devices can't reach the internet at all | Docker's FORWARD `drop` policy, DOCKER-USER accept rule missing | nftables-manager inserts it automatically; if Docker's own iptables management is disabled there's no drop to work around |
| A satellite-attached wireless client's traffic bypasses the box though its ARP cache shows the box's MAC | the mesh switches that client's unicast path off a route that never reaches the box — the **G1 no-go condition** | stop; this is a design conversation about the interception mechanism for that router, not a tuning tweak |

## Gotchas

- **Never run `docker compose --profile interception stop` without naming
  the three services.** Why: with no service names it also stops the base
  `proxy`/`adguard`/`dashboard`, taking DNS and the dashboard offline — the
  opposite of a safe interception kill switch. Always name
  `arp-worker nftables-manager controller`. Guarded by
  `tests/test_diagnostic_poller.py::test_runbook_kill_switch_names_only_the_interception_services`,
  which reads this file.
- **`-dns-redirect-port` and `ADGUARD_DNS_PORT` must agree.** Why: the
  nftables redirect target and AdGuard's actual listener are configured
  separately and the profile can't discover the port; a mismatch
  black-holes every device's DNS. Default 5354 (not 5353, which avahi
  squats). Set both or neither.
- **Interception depends on the host sysctls being applied *this boot*.**
  Why: `nf_conntrack` must load before the sysctl drop-ins, or
  `nf_conntrack_tcp_be_liberal`/`checksum` silently stay at their unsafe
  defaults and downloads stall — a real boot once ran for hours that way.
  The Host tuning Health card and `conntrack-tuning/modules-load/` cover
  this; see [host-services.md](host-services.md).
- **A `fail_open` card means traffic is passing *unrestricted*, not
  blocked.** Why: the whole interception layer is fail-open by design — a
  broken controller/worker leaves devices with open internet rather than
  cutting them off. Treat a persistent red card as "enforcement is off
  right now", and use the kill switch if you need a clean, known state.
- **The base stack (`proxy`/`sni-router`/`adguard`) is inert until
  interception redirects traffic into it, but must be healthy first.** Why:
  bringing interception up points real device traffic at Squid, the SNI
  router and AdGuard — if any of those is unhealthy, devices hit the
  failure through the redirect. Verify the base stack (and an AdGuard
  password) before step 3.
