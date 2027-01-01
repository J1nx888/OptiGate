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
[technitium.md](technitium.md)

## At a glance

- **This is a deliberate, human-gated step.** A plain `docker compose up`
  never starts interception; `docker compose --profile interception up -d`
  does. `arp-worker` and `controller` refuse to start without
  `ARP_WORKER_IFACE`/`GATEWAY_IP`/`GATEWAY_MAC` (no defaults, on purpose).
- **It is reversible in seconds.** Stopping the three containers makes
  arp-worker send corrective ARPs that restore every device's cache; the
  box is only a bystander, never the real router, so unplugging it also
  restores normal routing.
- **Four containers come up:** `arp-worker` (`CAP_NET_RAW`),
  `nftables-manager` (`CAP_NET_ADMIN`), `controller` (DB + both), and
  `technitium-builder` (no capabilities; it builds the Technitium releases
  chosen on System → Network and intercepts nothing). All but
  `technitium-builder` run `network_mode: host`. See [interception.md](interception.md) for what
  each does.
- **The base stack must already be healthy** (`proxy`, `sni-router`,
  `technitium`, `dashboard`, `dashboard-tls`, `kids-tls`)
  and the **host tuning
  installed** (`conntrack-tuning/` sysctls, NIC tuning) — a single-NIC
  ARP relay misbehaves without them (see [host-services.md](host-services.md)).
- **Production runs full-duplex** (`controller` is launched with
  `--full-duplex`): without it the real gateway answers a device directly
  and connections stick at `SYN_SENT`.
- **Verification is layered:** dashboard Health page → `nft list ruleset`
  → a client's ARP table → Activity and its DNS activity section →
  Squid/sni-router logs.
- **Day to day, turn interception off from the dashboard** (System →
  Health → Turn off for a while, admin password asked again). The services stand down without stopping, and a 15-minute or
  1-hour off turns itself back on.
- **The kill switch is `docker compose stop controller arp-worker
  nftables-manager`**, for when the dashboard or controller can't be
  reached — name the three services; `--profile interception
  stop` with no names also stops the base `proxy`/`technitium`/`dashboard`.
- **Rehearse the kill switch against a throwaway target first**, before
  pointing interception at anything that matters.
- **Examples below are generic.** Use your own LAN's real interface,
  gateway IP and MAC from the detection commands in step 2.

## Where to change things

| Operational task | Do it here | Then |
|---|---|---|
| Set/fix the LAN interface or gateway | `.env`: `ARP_WORKER_IFACE` / `GATEWAY_IP` / `GATEWAY_MAC` | `docker compose --profile interception up -d` (recreates the containers) |
| Change the DNS redirect port | `.env`: `DNS_PORT` | one variable feeds both Technitium and nftables-manager; see [technitium.md](technitium.md#gotchas) before changing it on a running box |
| Change the reconcile cadence | `.env`: `NFTABLES_POLL_INTERVAL` | recreate `nftables-manager` |
| Turn the masquerade (SNAT) on/off | dashboard System → Network (`snat_enabled`) | applied within one poll cycle, no restart |
| Turn interception off/on | dashboard System → Health → Filtering for the whole house (admin password to turn off); or `docker compose stop …` / `up -d …` (the three services) | corrective ARPs restore every cache either way; see [interception.md](interception.md#turned-off-from-the-dashboard) |
| Check live health | dashboard Health page, or `interception_runtime` in the DB | see [controller.md](../backend/controller.md), [../database/schema.md](../database/schema.md) |
| Re-apply drifted host tuning | `sudo systemctl restart optigate-nic-tuning.service`; re-apply `conntrack-tuning/*.conf` | [host-services.md](host-services.md) |

---

## Step 1 — Prerequisites

Before the first packet goes on the wire:

- [ ] A **Linux host** with Docker; the base stack already built and
      running (`docker compose ps` shows `proxy`, `sni-router`, `technitium`,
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
      rules): tcp `80,443,3129,3130,3131,<DNS_PORT>` (+ `8787`
      if the dashboard is LAN-exposed) and udp `<DNS_PORT>`.
- [ ] **System → Interception → DNS server is green** once the controller runs:
      Technitium answers and runs the newest policy (see
      [technitium.md](technitium.md)). Until the first policy, Technitium
      answers devices SERVFAIL.
- [ ] The box **powers on by itself after a power cut**: the firmware's
      AC power-loss option set to Power On, and checked by unplugging it
      once (see [deployment.md](deployment.md#power-after-an-outage)).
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
(`gateway_changed`) on a mismatch — so a typo here shows up as a
`fail_open` controller card, not as silent mis-poisoning.

## Step 3 — Bring the profile up

```bash
docker compose --profile interception up -d
```

This starts `arp-worker`, `nftables-manager`, `controller` and
`technitium-builder` (the six default services keep running). Confirm all
four came up and stayed up.

A box that also runs protection away from home was started with a second
Compose file: give both, or the controller is recreated without the tunnel
key's volume ([tunnel-manager.md](tunnel-manager.md#upgrading-it)):

```bash
docker compose -f docker-compose.yml -f phase3/tunnel-manager/compose.yml \
  --profile interception --profile away up -d
```

Then:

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
   `bump_v4`), the DNS-pinning, LAN and unseen-sender sets beside them
   ([interception.md](interception.md#sets-and-maps)), the `prerouting` chain's bypass-`return` + DNS/DoT/portal
   redirects, and the `forward_contain` drops. A test device's IP should be
   in the set matching its dashboard state.
3. **The test client's ARP table.** On the client, `arp -a` (or
   `ip neigh`) should show the **box's** MAC for the gateway IP, not the
   router's — that is "poisoned".
4. **Activity and its DNS activity.** The client's lookups now
   show in Activity's DNS activity section under Busiest devices (its
   DNS is redirected to the box), and a blocked category or domain
   appears in Activity.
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
| Authenticated (DNS tier) | `authenticated_v4` | DNS/DoT → Technitium; other traffic forwarded out the box |
| Authenticated + SSL-Bump | `authenticated_v4` + `bump_v4` | as above, plus tcp 80/443 → Squid/sni-router, udp/443 dropped (QUIC falls back) |
| Not yet logged in | `unauthenticated_v4` | DNS + the captive portal (tcp/80 → :3131) only; everything else dropped |
| Paused / quarantined | `quarantine_v4` | all traffic dropped |

## Step 6 — Kill switch and rollback

Two independent ways to stop everything:

1. **Software stop** (preferred):
   ```bash
   docker compose --profile interception stop arp-worker nftables-manager controller
   ```
   Name the three services; `technitium-builder` may keep running: it
   intercepts nothing and does nothing without the controller. This sends
   arp-worker a `shutdown` IPC, which
   makes it send `CorrectiveRepeats` rounds of real-MAC ARP replies so every
   poisoned device's cache points back at the real gateway, and
   nftables-manager tears its table down on SIGTERM so the box returns to
   plain pass-through. **Do not** run `docker compose --profile interception
   stop` with no service names — that also stops the base
   `proxy`/`technitium`/`dashboard`, taking DNS and the dashboard down too.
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
| Controller card `fail_open`, reason `gateway_unverified` | the router isn't answering ARP | check that the router is up and `GATEWAY_IP` is right |
| Controller card `fail_open`, reason `gateway_changed` | the router was replaced, or `GATEWAY_MAC` is wrong; otherwise another device is posing as the router | empty `GATEWAY_MAC` in `.env` and run `setup.sh` again |
| Controller card **amber** `repair_only` | the lease expired — controller stopped heartbeating (crash/restart); the worker already restored ARP and went passive | it self-corrects when the controller reconnects and re-sends targets; check `docker compose logs controller` |
| Controller card `fail_open`, reason mentions consecutive ARP send failures | the bound interface went down | check the NIC / `ARP_WORKER_IFACE` |
| A device briefly loses connectivity right after a stop/switch | switch MAC-table transient | self-heals in ~1 packet; the arpio Ethernet-source fix already prevents the worst of it |
| Mid-download / mid-game stalls, one connection retried with backoff while others work; `conntrack -S` `invalid` climbing | conntrack strict-window / checksum heuristic on the hairpin relay | ensure `conntrack-tuning/*.conf` applied and `nf_conntrack` loaded (Host tuning card green); see [host-services.md](host-services.md) |
| Upstream replies routed around the box (e.g. game disconnects) | the router short-circuits the single-NIC hairpin | enable the masquerade: System → Network → `snat_enabled` |
| Per-connection, timing-dependent failures; connections stuck at `SYN_SENT` | `--full-duplex` not in effect, so the gateway answers the device directly and the box never sees the reply direction | confirm the `controller` service's command includes `--full-duplex` (compose default) |
| Technitium restarts in a loop; no DNS | another process holds `DNS_PORT` or 127.0.0.153:53, or the watchdog finds no policy | `ss -lunp`, `docker compose logs technitium`; see [technitium.md](technitium.md#gotchas) |
| `bypass_v4`/`authenticated_v4` devices can't reach the internet at all | Docker's FORWARD `drop` policy, DOCKER-USER accept rule missing | nftables-manager inserts it automatically; if Docker's own iptables management is disabled there's no drop to work around |
| A satellite-attached wireless client's traffic bypasses the box though its ARP cache shows the box's MAC | the mesh switches that client's unicast path off a route that never reaches the box — the **G1 no-go condition** | stop; this is a design conversation about the interception mechanism for that router, not a tuning tweak |

## Gotchas

- **Never run `docker compose --profile interception stop` without naming
  the three services.** Why: with no service names it also stops the base
  `proxy`/`technitium`/`dashboard`, taking DNS and the dashboard offline — the
  opposite of a safe interception kill switch. Always name
  `arp-worker nftables-manager controller`. Guarded by
  `tests/test_diagnostic_poller.py::test_runbook_kill_switch_names_only_the_interception_services`,
  which reads this file.
- **nftables-manager's redirect port and Technitium's listener must
  agree.** Why: they are configured separately and the profile can't
  discover the port; a mismatch black-holes every device's DNS. Compose
  feeds both from `DNS_PORT` (default 5356; not 5353, which avahi
  squats), so set only that.
- **Interception depends on the host sysctls being applied *this boot*.**
  Why: `nf_conntrack` must load before the sysctl drop-ins, or
  `nf_conntrack_tcp_be_liberal`/`checksum` silently stay at their unsafe
  defaults and downloads stall — a real boot once ran for hours that way.
  The Host tuning Health card and `conntrack-tuning/modules-load/` cover
  this; see [host-services.md](host-services.md).
- **A `fail_open` card never means devices are cut off.** Why: the whole
  interception layer is fail-open by design — a broken controller/worker
  leaves devices with open internet rather than cutting them off. The
  controller card says which it is: devices are NOT tracked or blocked
  (arp-worker gone, or its ARP sends failing), or they are still held to
  the last rules and only newer changes are missing (one cycle after
  another fails, e.g. `gateway_unverified`). Treat a persistent red card
  as "enforcement is off or out of date", and use the kill switch if you
  need a clean, known state.
- **The base stack (`proxy`/`sni-router`/`technitium`) is inert until
  interception redirects traffic into it, but must be healthy first.** Why:
  bringing interception up points real device traffic at Squid, the SNI
  router and Technitium — if any of those is unhealthy, devices hit the
  failure through the redirect. Verify the base stack before step 3.
