# Host services

The pieces of OptiGate that run on the Linux host itself rather than in a container: the boot-time NIC tuning, the conntrack and redirect sysctls, the diagnostic poller, the path probe and the IPv6 watch, plus how the dashboard's Health page reads what they write. Read it when a forwarding problem needs diagnosing, when changing a kernel or NIC setting, or when adding a host-side reading to the Health page.

**Source:** `nic-tuning/optigate-nic-tuning.sh`, `nic-tuning/optigate-nic-tuning.service`, `conntrack-tuning/98-optigate-no-send-redirects.conf`, `conntrack-tuning/99-optigate-conntrack.conf`, `conntrack-tuning/modules-load/optigate-nf_conntrack.conf`, `diagnostic-poller/` (`optigate-diagnostic-poller.sh`, `optigate-path-probe.sh`, `optigate-ipv6-watch.py`, their `.service` units, `optigate-diag.sysusers.conf`), `setup.sh`, `dashboard/diagnostic_poller_status.py`, `dashboard/host_tuning_status.py`, `dashboard/device_performance.py`, `dashboard/ipv6_watch.py`, `common/nic_health.py`, `dashboard/services/health.py`
**Related:** [Server overview](overview.md) · [Deployment](deployment.md) · [Interception daemons](interception.md) · [SNI router](sni-router.md) · [Dashboard side services](../dashboard/side-services.md) · [Design decisions](../architecture/design-decisions.md)

## At a glance

- Interception turns the box into a single-NIC relay: every intercepted device's traffic arrives on one interface and leaves on the same one. Kernel defaults assume a client or an ordinary router, so the host needs tuning to forward reliably.
- `optigate-nic-tuning.service` (oneshot, every boot) applies the conntrack pair, CPU performance policy, backlog, `route_localnet`, RPS/RFS, interrupt coalescing, offloads off and EEE off. `route_localnet=1` is a hard prerequisite for `sni-router`'s relay to Squid.
- Two sysctl drop-ins and one modules-load file make the conntrack and redirect settings permanent; `nf_conntrack` must load before `systemd-sysctl` runs or the `net.netfilter.*` keys are silently skipped.
- Three always-running diagnostics units run as the unprivileged `optigate-diag` account with one capability each: the diagnostic poller (`CAP_NET_ADMIN`), the path probe and the IPv6 watch (`CAP_NET_RAW`).
- Logs go to `/var/log/optigate/` (`diagnostic-poller.log`, `path-probe.log`); machine-readable state goes to `/var/lib/optigate/diagnostics/` (`heartbeat`, `tuning`, `device`, `ipv6`), rewritten every 10 seconds.
- The dashboard reads that directory through a read-only bind mount at `/diagnostics`, and reads NIC counters straight from `/proc` and `/sys` (it shares the host's network namespace). Four watcher threads turn the files into Health cards and `system_events` rows.
- Everything is installed by `setup.sh` when it runs as root on Linux. None of it is needed for the containers to start, only for the box to forward well and to be diagnosable.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change or add a NIC or kernel setting applied at boot | `nic-tuning/optigate-nic-tuning.sh` | `diagnostic-poller/optigate-diagnostic-poller.sh` (`TUNING_SYSCTLS` or `tuning_report()`); `tests/test_nic_tuning_script.py::test_script_applies_every_documented_setting`; `tests/test_host_tuning_status.py::test_the_poller_expects_what_the_boot_configuration_sets`; `CRITICAL` in `dashboard/host_tuning_status.py` if drift is urgent |
| Add a persistent sysctl | a new `conntrack-tuning/<NN>-optigate-<name>.conf` (`setup.sh` installs `*.conf` by glob) | `TUNING_SYSCTLS` in the poller; `tests/test_setup_script.py::test_every_sysctl_and_module_drop_in_is_installed` |
| Load another kernel module at boot | `conntrack-tuning/modules-load/` | an explicit `install` line in `setup.sh` (the same test checks each file is named there) |
| Sample a new counter | `diagnostic-poller/optigate-diagnostic-poller.sh` (main loop) | keep process spawns off the 5-per-second path; `tests/test_diagnostic_poller.py` |
| Add a host reading to the Health page | a new state file written next to `heartbeat`; a new `dashboard/<name>.py` reader with `status()`, `check_once()`, `start()` | `dashboard/Dockerfile` COPY line; `start()` call in `dashboard/dashboard.py` `main()`; `dashboard/services/health.py` (`health_view()`, `health_summary()`); `spa/src/pages/health/HostCards.tsx`; `spa/src/i18n/diagnosticPatterns.json` (`tests/test_diagnostic_patterns.py`) |
| Change how a state file is judged | `dashboard/host_tuning_status.py`, `diagnostic_poller_status.py`, `device_performance.py`, `ipv6_watch.py` | `tests/test_host_tuning_status.py`, `tests/test_diagnostic_poller.py`, `tests/test_device_performance.py`, `tests/test_ipv6_watch.py`; message wording also `tests/test_diagnostic_patterns.py` |
| Add a host unit | unit and script in `nic-tuning/` or `diagnostic-poller/` | `setup.sh` root branch and printed fallback; `tests/test_setup_script.py::test_every_systemd_unit_and_sysusers_file_is_installed` and `::test_every_script_a_unit_runs_is_installed_where_the_unit_looks` |
| Change a unit's privileges | the `.service` file | the unit's test (see [Unit hardening](#unit-hardening)); re-check with `systemd-analyze security <unit>` |

## Installation and updates

`setup.sh` installs everything below when it runs as root on Linux (and prints these exact commands when it does not). By hand, from the checkout:

NIC tuning:

```bash
sudo install -m 755 nic-tuning/optigate-nic-tuning.sh /usr/local/bin/optigate-nic-tuning.sh
sudo install -m 644 nic-tuning/optigate-nic-tuning.service /etc/systemd/system/optigate-nic-tuning.service
```

The diagnostics account first (the units refuse to start without it), then the three diagnostics units:

```bash
sudo install -D -m 644 diagnostic-poller/optigate-diag.sysusers.conf /etc/sysusers.d/optigate-diag.conf
sudo systemd-sysusers /etc/sysusers.d/optigate-diag.conf
sudo install -m 755 diagnostic-poller/optigate-diagnostic-poller.sh /usr/local/bin/optigate-diagnostic-poller.sh
sudo install -m 644 diagnostic-poller/optigate-diagnostic-poller.service /etc/systemd/system/optigate-diagnostic-poller.service
sudo install -m 755 diagnostic-poller/optigate-path-probe.sh /usr/local/bin/optigate-path-probe.sh
sudo install -m 644 diagnostic-poller/optigate-path-probe.service /etc/systemd/system/optigate-path-probe.service
sudo install -m 755 diagnostic-poller/optigate-ipv6-watch.py /usr/local/bin/optigate-ipv6-watch.py
sudo install -m 644 diagnostic-poller/optigate-ipv6-watch.service /etc/systemd/system/optigate-ipv6-watch.service
```

The module-load file and the sysctl drop-ins, then enable everything:

```bash
sudo install -m 644 conntrack-tuning/modules-load/optigate-nf_conntrack.conf -t /etc/modules-load.d/
sudo modprobe nf_conntrack
sudo install -m 644 conntrack-tuning/*.conf -t /etc/sysctl.d/
sudo sysctl --system
sudo systemctl daemon-reload
sudo systemctl enable --now optigate-nic-tuning optigate-diagnostic-poller optigate-path-probe optigate-ipv6-watch
```

If `power-profiles-daemon` is installed (it is on Ubuntu desktop installs), mask it, or it puts back its own CPU profile after every boot (step 2 of [NIC tuning](#nic-tuning)). `setup.sh` asks before doing this:

```bash
sudo systemctl mask --now power-profiles-daemon.service
sudo systemctl restart optigate-nic-tuning
```

**Updating** after a `git pull`: `sudo ./setup.sh` reinstalls every file and restarts the four units. By hand, re-run the `install` lines for the files that changed, then `sudo systemctl daemon-reload` and restart the affected units. `enable --now` does not restart a unit that is already running, so a changed script keeps running in its old form until restarted. The account doing day-to-day deploys does not need write access to `/usr/local/bin` or `/etc/systemd/system`; updating host units is an owner (root) action.

**Removing:** `sudo systemctl disable --now <unit>`, delete the installed files, and reboot (or set the sysctls back by hand); the kernel and NIC settings already applied stay in effect until then.

## NIC tuning

`optigate-nic-tuning.sh` is best-effort throughout: an unsupported setting is logged and skipped, never fatal. It logs one `[optigate-nic-tuning]` line per setting to the journal. It never changes routing or forwarding behavior.

### What it sets, in order

| Step | Setting | Value | Why |
|---|---|---|---|
| 1 | `net.netfilter.nf_conntrack_tcp_be_liberal`, `net.netfilter.nf_conntrack_checksum` | `1`, `0` | Second line of defence for the conntrack pair (see [Conntrack and redirect sysctls](#conntrack-and-redirect-sysctls)): a boot where `systemd-sysctl` ran before `nf_conntrack` loaded left both unset for hours. It cannot load the module itself (no `CAP_SYS_MODULE`). |
| 2 | `scaling_governor` and `energy_performance_preference` on every `/sys/devices/system/cpu/cpu*/cpufreq` | `performance` | A fixed-function forwarder should not trade latency for power; removes frequency ramp-up as a variable. Skipped where cpufreq is absent (VMs). Logs a line naming `power-profiles-daemon` if it can still start (anything but masked or not installed): it applies its own profile (governor `powersave`, EPP `balance_performance`) after this step. |
| 3 | `net.core.netdev_max_backlog` | `5000` (kernel default 1000) | Per-CPU backlog behind RPS: absorbs bursts after the NIC ring, which on a cheap NIC cannot be enlarged. |
| 4 | `net.ipv4.conf.all.route_localnet`, `net.ipv4.conf.lo.route_localnet` | `1` | `sni-router` relays with the client's address spoofed and DNATs to `127.0.0.1:3140`; without it the kernel drops those packets as martian and bump/splice HTTPS fails for real devices. The `all` scope is the one that matters. It also exposes loopback-only services to the LAN, which `sni-router`'s `localnet_guard` nftables chain closes again. |
| 5 | Wait for a default route | up to 2 minutes (60 tries, 2 seconds apart) | The interface is auto-detected from `ip route get 1.1.1.1`; after a power cut the router can come up later than the box. Steps 1-4 run first so they land even without a route. |
| 6 | `net.core.rps_sock_flow_entries` | `32768` | Receive Flow Steering: steers each flow to the CPU that reads its socket. |
| 7 | `queues/rx-*/rps_cpus` on the interface | a mask of every core, in the kernel's comma-separated 32-bit groups (`rps_mask()`; one 64-bit shift overflowed at 63 cores) | Receive Packet Steering spreads packet processing across cores even when the NIC has one queue and every interrupt lands on one core. |
| 8 | `queues/rx-*/rps_flow_cnt` | `32768` divided by the number of RX queues | The per-queue RFS table. |
| 9 | `ethtool -C <iface> rx-usecs 50 rx-frames 8` | | Interrupt coalescing: batch received frames instead of one interrupt per frame. |
| 10 | `ethtool -K <iface> gro off gso off tso off` | | On a hairpin relay with a small RX ring, GRO's per-flow bookkeeping during bursts of many small flows let the ring overflow; segmentation offload on the way back out competes for the same CPU. |
| 11 | `ethtool --set-eee <iface> eee off` | | Energy Efficient Ethernet idle states caused stalls waking for a new burst on a common consumer NIC family. |

Pause frames (`ethtool -A`) are deliberately left alone: turning them off did not stop stalls and only turned them into steady `rx_missed` loss (`tests/test_nic_tuning_script.py::test_script_leaves_pause_frames_alone`).

### The unit

`optigate-nic-tuning.service`: `Type=oneshot`, `RemainAfterExit=yes`, `TimeoutStartSec=180` (covers the 2-minute route wait), `After=` and `Wants=network-online.target`, `WantedBy=multi-user.target`. It runs as root (the files it writes are root-owned) with `CapabilityBoundingSet=CAP_NET_ADMIN`, which the `rps_cpus` and `ethtool` writes check. It deliberately omits `ProtectKernelTunables=`, which would make `/proc/sys` and `/sys` read-only. Full directive list: [Unit hardening](#unit-hardening).

### Verifying

```bash
journalctl -u optigate-nic-tuning -b                  # what was applied or skipped this boot
sysctl net.core.netdev_max_backlog net.core.rps_sock_flow_entries net.ipv4.conf.all.route_localnet
cat /sys/class/net/<iface>/queues/rx-0/rps_cpus /sys/class/net/<iface>/queues/rx-0/rps_flow_cnt
ethtool -c <iface> | grep -E '^rx-(usecs|frames):'
ethtool -k <iface> | grep -E '^(generic-receive|generic-segmentation|tcp-segmentation)-offload:'
ethtool --show-eee <iface>
sudo systemctl restart optigate-nic-tuning            # re-apply everything
```

The Health page's Host tuning card shows the same values, checked every 10 seconds (below).

## Conntrack and redirect sysctls

| File | Installed to | Setting | Why |
|---|---|---|---|
| `conntrack-tuning/modules-load/optigate-nf_conntrack.conf` | `/etc/modules-load.d/` | load `nf_conntrack` | Its `net.netfilter.*` keys exist only once the module is loaded. `systemd-modules-load` runs before `systemd-sysctl`, so loading it here makes the drop-in below apply at boot. |
| `conntrack-tuning/98-optigate-no-send-redirects.conf` | `/etc/sysctl.d/` | `net.ipv4.conf.all.send_redirects = 0`, `net.ipv4.conf.default.send_redirects = 0` | A forwarding host whose better next hop is on the sender's own subnet sends that client an ICMP redirect: "skip me, talk to the router directly". Interception depends on being the only path, so the box must never send one. |
| `conntrack-tuning/99-optigate-conntrack.conf` | `/etc/sysctl.d/` | `net.netfilter.nf_conntrack_tcp_be_liberal = 1` | The relay receives and retransmits every packet on the same interface, which breaks conntrack's strict TCP window tracking. A packet marked `invalid` does not carry its connection's mark, so it misses the `ct mark 0x1 accept` exception nftables-manager installs in `DOCKER-USER` and falls through to the FORWARD chain's drop policy: one segment retried with backoff while the rest of the connection looks fine. |
| same file | | `net.netfilter.nf_conntrack_checksum = 0` | With TX checksum offload a packet conntrack inspects on its way back out can still carry a placeholder checksum; validating it marks the packet `invalid` for no real reason. This only affects conntrack's bookkeeping, never the checksum on the wire. |

`setup.sh` installs them, runs `modprobe nf_conntrack` and applies each file with `sysctl -p`. At boot `systemd-sysctl` applies them; `optigate-nic-tuning` re-applies the conntrack pair afterwards.

Not set by any OptiGate file: `net.ipv4.ip_forward`, which Docker Engine enables when it starts and which interception's forwarding depends on. When Docker is the one enabling it, Docker also sets the FORWARD chain's policy to drop, which is why the `DOCKER-USER` exception above exists. The host firewall is only checked by `setup.sh`, never changed without an explicit yes.

## Diagnostic poller

`optigate-diagnostic-poller.sh` (bash 5+, for `EPOCHREALTIME`) samples the counters that diagnosed past intermittent drops and stalls, appends a line to its log whenever any value changed, and every 10 seconds writes the state files the dashboard reads. The 5-per-second path uses shell builtins only, so the poller adds almost no load to the box it is measuring.

### Sampling schedule

| Every | What |
|---|---|
| 0.2 s | `/proc/net/softnet_stat`, `/proc/loadavg`, the interface's `rx_missed_errors`, `rx_dropped`, `tx_errors`, `rx_packets`, `rx_bytes`, `tx_packets`, `tx_bytes`, link state, and the TX queue's BQL `inflight` |
| 1 s | `conntrack -S`, `nft list table ip filter` (FORWARD counters), `nf_conntrack_count`, `tc -s qdisc show dev <iface>` (requeues) |
| 5 s | `conntrack -L`, summarised per client (a `flows` line, only when it changes) |
| 10 s | Re-detect the interface (default route); write `heartbeat`, `tuning` and `device`; rotate the log; re-read the box's own addresses |
| 60 s | The `ethtool -k/-c/--show-eee` checks in `tuning` (cached in between) |

A sample that arrives more than 2 seconds late is logged as `GAP no sample for <N>ms`.

### Log: `/var/log/optigate/diagnostic-poller.log`

UTC timestamps with milliseconds. Rotated at 50 MB with 3 old copies (`.1` to `.3`). Because the packet and byte counters are part of the line, a box carrying traffic writes a line almost every sample; an idle box writes almost nothing.

| Field | Source | Meaning |
|---|---|---|
| `iface=` | default-route interface | `none` until one exists |
| `soft=` | `/proc/net/softnet_stat` | every CPU's row, joined with `\|` (hex: processed, dropped, time squeeze, ...) |
| `rxm=`, `rxd=`, `txe=` | `statistics/rx_missed_errors`, `rx_dropped`, `tx_errors` | NIC ring overflows, drops, transmit errors |
| `load=` | `/proc/loadavg` | 1, 5 and 15-minute load |
| `fwd=IN/ACC/DFW/DROP` | `nft list table ip filter` | packets entering FORWARD, accepted by DOCKER-USER's `ct mark 0x00000001` rule, passed to DOCKER-FORWARD, and the remainder dropped by FORWARD's policy; lifetime totals, `-` if the chains are missing |
| `link=CC/STATE/SPEED/DUPLEX` | `carrier_changes`, `operstate`, `speed`, `duplex` | |
| `ctn=` | `/proc/sys/net/netfilter/nf_conntrack_count` | conntrack entries in use |
| `rxp=`, `rxb=`, `txp=`, `txb=` | `statistics/rx_packets`, `rx_bytes`, `tx_packets`, `tx_bytes` | lifetime totals; bytes per packet tells bulk downloads from small-packet floods, both flat means a stalled NIC |
| `bql=` | `queues/tx-0/byte_queue_limits/inflight` | bytes in flight on the TX side |
| `rq=` | `tc -s qdisc` | qdisc requeues |
| `ct=` | `conntrack -S` | per-CPU `found`, `invalid`, `insert_failed`, `drop`, ... joined with `\|` |

`flows` lines list, per client IPv4 address, `syn=` (TCP `SYN_SENT` without reply), `udp0=` (unreplied unicast UDP) and `mark0=` (flows with conntrack mark 0), or `-` when nothing is wrong. Flows to or from the box's own addresses (DNS and Squid redirects), multicast and broadcast are left out.

### State files: `/var/lib/optigate/diagnostics/`

| File | Format | Read by |
|---|---|---|
| `heartbeat` | `<epoch> <ISO time> <iface or none>` | `dashboard/diagnostic_poller_status.py` |
| `tuning` | header `<epoch> <ISO time>`, then `<name> <expected> <actual> ok\|BAD` per check | `dashboard/host_tuning_status.py` |
| `device` | header `<epoch> <ISO time>`, then tab-separated `uptime`, `load`, `cpu`, `mem`, `temp`, `disk`, `nic`, `throttle`, `edac`, `nvme` lines (format in the script's device-performance section) | `dashboard/device_performance.py` |

Each is written to a `.tmp` file and renamed, so a reader never sees a partial file.

The tuning checks and where each expected value comes from:

| Check | Expected | Applied by |
|---|---|---|
| `net.netfilter.nf_conntrack_tcp_be_liberal` | `1` | `99-optigate-conntrack.conf`, `optigate-nic-tuning.sh` |
| `net.netfilter.nf_conntrack_checksum` | `0` | same |
| `net.core.netdev_max_backlog` | `5000` | `optigate-nic-tuning.sh` |
| `net.core.rps_sock_flow_entries` | `32768` | `optigate-nic-tuning.sh` |
| `net.ipv4.conf.all.route_localnet` | `1` | `optigate-nic-tuning.sh` |
| `net.ipv4.conf.all.send_redirects`, `net.ipv4.conf.default.send_redirects` | `0` | `98-optigate-no-send-redirects.conf` only |
| `cpufreq.scaling_governor`, `cpufreq.energy_performance_preference` | `performance` | `optigate-nic-tuning.sh`; omitted when the host has no cpufreq; `mixed` when cores differ |
| `rps_cpus` | every core's bit, `rx-0` only | `optigate-nic-tuning.sh` |
| `generic-receive-offload`, `generic-segmentation-offload`, `tcp-segmentation-offload` | `off` | `optigate-nic-tuning.sh` |
| `rx-usecs`, `rx-frames` | `50`, `8` | `optigate-nic-tuning.sh` |
| `eee` | `disabled` | `optigate-nic-tuning.sh` |

A value the poller cannot read is written as `?` (`?` for a missing sysctl means `nf_conntrack` is not loaded).

### Environment overrides

`OG_DIAG_LOG_DIR` (default `/var/log/optigate`), `OG_DIAG_STATE_DIR` (default `/var/lib/optigate/diagnostics`), `DEV_SYS`/`DEV_PROC` (fixture trees for the device report). `OG_DIAG_LIB=1` makes `source` define the functions and return before the loop; the tests use it.

## Path probe

`optigate-path-probe.sh` checks the box's own connectivity from its own network stack (its own address, out of the same NIC). It does not go through the interception forwarding path; it answers "could the box itself reach the router and the internet at that second" when someone reports an outage. It uses only `ping`, `getent` and bash's `/dev/tcp`.

| Probe | Every | Target | Bad when |
|---|---|---|---|
| Gateway ping | 2 s | the default route's gateway, re-read each minute (`127.0.0.1` if there is none) | no reply in 1 s (`LOSS`) or slower than 40 ms |
| Internet ping | 2 s | `OG_PROBE_PING_HOST` (default `1.1.1.1`) | `LOSS` or slower than 150 ms |
| TCP connect | 10 s | `OG_PROBE_TCP_HOST:443` (default `1.1.1.1`) | no connection in 2 s (`FAIL`) or slower than 800 ms |
| TCP connect | 10 s | `OG_PROBE_ROBLOX_HOST:443` (default `www.roblox.com`, resolved once a minute) | same; `NODNS` when it does not resolve (not counted as a failure) |

Log: `/var/log/optigate/path-probe.log`, rotated at 20 MB with 3 old copies. A healthy box writes one line a minute; a bad cycle writes a line immediately:

```text
2027-01-15T08:00:03.123Z SUM cycles=30 gw=0/30 avg=2.4 max=8.1 net=0/30 avg=14.2 max=22.0 tcp=0/6 max=48
2027-01-15T08:00:15.441Z BAD gw=LOSS net=15.2 tcp=FAIL rbx=51
```

`gw`/`net` are ping round trips in ms, `tcp`/`rbx` TCP connect times in ms, `F/N` is failed/total for the minute. Overrides: `OG_PROBE_LOG_DIR`; `OG_PROBE_LIB=1` for the tests.

## IPv6 watch

OptiGate filters IPv4 only: ARP interception, nftables, device bindings and the DNS redirect are all IPv4. If anything on the LAN starts announcing IPv6 (a router firmware update or reset can turn it back on), devices can reach dual-stack sites around every block, and an announced IPv6 DNS server bypasses OptiGate's DNS filtering. `optigate-ipv6-watch.py` is the alarm for that. It changes nothing on the box.

- Listens on the IPv4 default-route interface with the lowest metric (from `/proc/net/route`; `OG_IPV6_IFACE` overrides) on a raw ICMPv6 socket filtered to router advertisements. An advertisement counts only if it is well-formed (RFC 4861), from a link-local address on that interface, with hop limit 255.
- Sends a router solicitation to `ff02::2` every 5 minutes, so a router that only answers solicitations is still seen.
- Merges options a router splits across several advertisements. A prefix, route or DNS server is dropped when withdrawn (lifetime 0) or when its lifetime runs out without being heard again (all ones is forever). A router silent for 15 minutes is forgotten.
- Rewrites `/var/lib/optigate/diagnostics/ipv6` every 10 seconds (`OG_DIAG_STATE_DIR` overrides the directory). Tab-separated after a `<epoch> <ISO time> <iface>` header:

  | Line | Fields |
  |---|---|
  | `solicit` | epoch of the last solicitation, `ok` or the error text |
  | `router` | source, MAC or `-`, router lifetime, managed (0/1), other (0/1), first seen, last seen, count |
  | `prefix` | source, prefix/length, autonomous, on-link, valid lifetime, preferred lifetime |
  | `route` | source, prefix/length, lifetime (route information option) |
  | `dns` | source, address, lifetime (RDNSS option) |

- Exits (and is restarted by systemd) when the default route moves to another interface, or 30 seconds after finding no default route. Log lines go to the journal.

## Upgrade service

Upgrade now on the dashboard is done by a host unit, so the dashboard never gets root or the Docker socket. The design and its reasons: the internal design notes.

- `optigate-upgrade.path` watches `/var/lib/optigate/upgrade-request/request.json` and starts `optigate-upgrade.service` (oneshot, root, up to 3 hours), which runs `/usr/local/lib/optigate/upgrade/optigate_upgrade.py run` on the checkout named in `/etc/default/optigate-upgrade`.
- `/var/lib/optigate/upgrade-request/` (0700, uid 13, the dashboard's account) is the one host folder the dashboard can write, mounted at `/upgrade-request`. On Debian and Ubuntu uid 13 is also the host's own `proxy` account, so a process running as that account on the host could drop a request too; the service still accepts only a release signed with the release key, and only from that one file. The service reads the request once (at most 4 KB, a plain file only, never through a link) and deletes it; it uses only the action and a version number.
- `/var/lib/optigate/upgrade/` (root) holds `installed.json` (the release tag at HEAD, its commit and the `origin` URL without any user name or token, written at the end of every `setup.sh` run), the installed copy of `upgrade/allowed_signers`, `status.json` (the step, the end of the log), `go_back.json`, `backup/` (0700: the database copy, `.env` and `meta.json`) and `lock`. It's mounted read-only at `/upgrade`. The full log is `/var/log/optigate-upgrade/upgrade.log`, in a folder of its own that only root writes (`/var/log/optigate` belongs to the diagnostics account); it is never written through a link.
- **The checkout must be root's alone.** Whoever can change `setup.sh` or `.git/config` while root runs them has root, so the service refuses any request when the checkout, `.git`, `.git/config`, `setup.sh`, `upgrade/allowed_signers` or a folder above the checkout belongs to another account, is writable by group or others, or is a link. `install.sh`'s `/opt/optigate` passes. `setup.sh` checks the same paths and, for such a checkout, doesn't install the upgrade service and prints the fix. A checkout cloned by a normal account upgrades by hand, or after `sudo chown -R root:root <checkout> && sudo chmod -R go-w <checkout>`.
- **An upgrade:** refuses a development checkout, a version that isn't newer, a checkout moved by hand since the last install, local changes and under 5 GB free; fetches `refs/tags/v<version>` into `refs/optigate-upgrade/`, checks the tag object's name, verifies its SSH signature against the **installed** `allowed_signers` (git 2.34 or newer; an older git is named as the reason), backs up the database (SQLite online backup in a one-off container of the dashboard's image, no network), checks out the tag and runs `setup.sh` without a terminal, in its own process group, so the 2-hour limit stops `docker compose` with it. Go back is offered only from here on: an upgrade that stops before the checkout moves changed nothing.
- **Go back** (for 7 days after the upgrade, while the box runs the new release or the upgrade stopped inside `setup.sh`; never once another version was installed by hand, which `record-installed` notes): checks out the commit from before; `setup.sh` builds the older images first, while the box keeps running, then runs `restore-database` through `OG_SETUP_BEFORE_UP` just before `docker compose up`, with the copy of the program kept in `backup/` (the program that made the copy; the older release's is installed by then). It stops the project's containers, puts the database copy and `.env` back, and starts the stopped containers again if the copy fails, so the box is never left down. The copy is then deleted.
- git runs as root with the checkout's hooks, fsmonitor and ssh helper switched off as well. `allowed_signers` and `.env` are copied only as plain files, never through a link.
- `setup.sh` reinstalls and restarts only the `.path` unit, never the service, since the service is what runs `setup.sh` during an upgrade.
- One `setup.sh` at a time: it holds `/run/optigate-setup.lock` (a run as root), and `install.sh` takes it before it touches the checkout, so an upgrade from the dashboard and a run by hand can't overlap. A second run stops with a message.
- If `docker compose up` fails, `setup.sh` tries once more, then starts whatever containers there are, the ones from before or their replacements, and exits with an error. A failed upgrade or Go back never leaves the box stopped.
- **An upgrade cut short is finished**. The service also starts at every boot. When `status.json` never reached its end (`InterruptedUpgrade`), it runs `setup.sh` again on the release already checked and copied aside, or goes back again. If the box was turned off before anything changed, or another version was installed by hand since, it says so and changes nothing. A new request goes first. `setup.sh` knows what to start from `.setup-unfinished` ([deployment.md](deployment.md#a-run-cut-short)).

By hand:

```bash
sudo install -d -m 755 /usr/local/lib/optigate/upgrade /var/lib/optigate/upgrade
sudo install -m 644 upgrade/optigate_upgrade.py common/release_version.py -t /usr/local/lib/optigate/upgrade/
sudo install -d -m 700 -o 13 -g 13 /var/lib/optigate/upgrade-request
echo "OPTIGATE_CHECKOUT=$PWD" | sudo tee /etc/default/optigate-upgrade
sudo install -m 644 upgrade/optigate-upgrade.service upgrade/optigate-upgrade.path -t /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable optigate-upgrade.service
sudo systemctl enable --now optigate-upgrade.path
```

## The `optigate-diag` account

`diagnostic-poller/optigate-diag.sysusers.conf` declares a system user with no home directory and `/usr/sbin/nologin`; `setup.sh` installs it as `/etc/sysusers.d/optigate-diag.conf` and runs `systemd-sysusers` before enabling any unit that uses it. Systemd creates `/var/log/optigate` and `/var/lib/optigate/diagnostics` for the units (`LogsDirectory=`, `StateDirectory=`) and keeps them owned by that account, mode 0755 with files 0644 (`UMask=0022`), so uid 13 inside the dashboard container can read them.

## Unit hardening

Least privilege, checked with `systemd-analyze security`.

| Directive | `optigate-nic-tuning` | `optigate-diagnostic-poller` | `optigate-path-probe` | `optigate-ipv6-watch` |
|---|---|---|---|---|
| `Type` | `oneshot` (`RemainAfterExit=yes`, `TimeoutStartSec=180`) | `simple` | `simple` | `simple` |
| `Restart` | none | `always`, `RestartSec=5` | `always`, `RestartSec=5` | `always`, `RestartSec=5` |
| `Nice` | default | `10` | `10` | `10` |
| `User`/`Group` | root | `optigate-diag` | `optigate-diag` | `optigate-diag` |
| `AmbientCapabilities` | none | `CAP_NET_ADMIN` (`conntrack -S/-L`, `nft list`) | `CAP_NET_RAW` (`ping`) | `CAP_NET_RAW` (raw ICMPv6 socket) |
| `CapabilityBoundingSet` | `CAP_NET_ADMIN` | `CAP_NET_ADMIN` | `CAP_NET_RAW` | `CAP_NET_RAW` |
| `ProtectKernelTunables` | not set (it writes `/proc/sys` and `/sys`) | `yes` | `yes` | `yes` |
| `LogsDirectory` | none | `optigate` (0755) | `optigate` (0755) | none (journal) |
| `StateDirectory` | none | `optigate/diagnostics` (0755) | none | `optigate/diagnostics` (0755) |
| `UMask` | default | `0022` | `0022` | `0022` |
| `RestrictAddressFamilies` | `AF_UNIX AF_INET AF_INET6 AF_NETLINK` | same | same | `AF_UNIX AF_INET6` |
| `ExecStart` | `/usr/local/bin/optigate-nic-tuning.sh` | `/usr/local/bin/optigate-diagnostic-poller.sh` | `/usr/local/bin/optigate-path-probe.sh` | `/usr/bin/python3 -I -B /usr/local/bin/optigate-ipv6-watch.py` |

Common to all four: `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`, `PrivateDevices=yes`, `ProtectKernelModules=yes`, `ProtectKernelLogs=yes`, `ProtectControlGroups=yes`, `ProtectClock=yes`, `ProtectHostname=yes`, `RestrictNamespaces=yes`, `RestrictRealtime=yes`, `RestrictSUIDSGID=yes`, `LockPersonality=yes`, `MemoryDenyWriteExecute=yes`, `SystemCallArchitectures=native`, `SystemCallFilter=@system-service`, `SystemCallErrorNumber=EPERM`, `After=`/`Wants=network-online.target`, `WantedBy=multi-user.target`.

`ping` gets its capability from the unit because `NoNewPrivileges` disables its own file capability; unprivileged ICMP sockets would need none but depend on `net.ipv4.ping_group_range`, which differs between hosts and would change for every user if widened. `python3 -I -B` ignores `PYTHON*` variables and the user site directory and writes no bytecode.

Tests: `tests/test_nic_tuning_script.py::test_unit_keeps_only_the_capability_it_needs` and `::test_unit_can_still_write_kernel_tunables`, `tests/test_diagnostic_poller.py::test_unit_restarts_forever_starts_at_boot_and_is_confined`, `tests/test_path_probe.py::test_unit_restarts_forever_starts_at_boot_and_is_confined`, `tests/test_ipv6_watch.py::test_unit_is_confined_to_the_raw_socket_capability`.

## How the dashboard reads host output

`docker-compose.yml` bind-mounts `/var/lib/optigate/diagnostics` into the dashboard at `/diagnostics:ro` (`OG_DIAGNOSTICS_DIR` overrides the path). If the units were never installed, Docker creates the directory empty and the four file-based cards say "not installed". It also mounts `/var/log/optigate` at `/diagnostics-log:ro` (`OG_DIAGNOSTICS_LOG_DIR`), read only while live NIC monitoring is on. The dashboard gets no other host access: NIC counters come from `/proc/net/route` and `/sys/class/net/`, which show the host's interfaces because the container shares the host's network namespace.

`dashboard/dashboard.py` `main()` starts one daemon thread per reader (`diagnostic_poller_status.start()`, `host_tuning_status.start()`, `device_performance.start()`, `ipv6_watch.start()`), each running `check_once()` every 60 seconds on its own database connection. Each logs one `system_events` row when a problem appears and one when it clears, never one per check; the first check after a dashboard start counts an existing problem as new. For the tuning, device and IPv6 readers a stale or missing file never closes an open incident (for the poller reader, staleness is the incident).

| Reader | File | States (`status()`) | Stale after | Event source | Events |
|---|---|---|---|---|---|
| `dashboard/diagnostic_poller_status.py` | `heartbeat` | `running`, `stale`, `not_installed` (an empty or garbled file is `stale`) | 60 s | `diagnostic_poller` | `error` when it stops ("no heartbeat for ..."), `recovery` when it is back |
| `dashboard/host_tuning_status.py` | `tuning` | `ok`, `drift`, `stale`, `not_installed` | 60 s | `host_tuning` | `error` on drift, naming each wrong setting and suggesting `sudo systemctl restart optigate-nic-tuning.service` ("urgent" when a `CRITICAL` conntrack setting is wrong); `recovery` when all match |
| `dashboard/device_performance.py` | `device` | `ok`, `warning`, `stale`, `not_installed` | 60 s | `device_health` | per warning: a sensor within 10 °C of its limit or alarming, a disk 90% full (critical at 98%), under 10% memory available, swap half used, link down or at 100 Mb/s or half duplex, EDAC errors, an NVMe drive not `live`; `info` when the CPU throttle count rises |
| `dashboard/ipv6_watch.py` | `ipv6` | `clear`, `notice`, `exposed`, `stale`, `not_installed` | 60 s | `ipv6_watch` | per announcer: `internet` (a default route plus a public 2000::/3 autonomous prefix or DHCPv6 addresses, critical), `dns` (an announced IPv6 DNS server, critical), `local` (anything else, such as a smart-home hub with only an fd00::/8 prefix, `info`) |
| `common/nic_health.py` | `/proc/net/route`, `/sys/class/net/<iface>/queues/rx-*/rps_cpus`, `statistics/rx_missed_errors`, `rx_dropped`, `rx_packets` | `available` or not; `rps_enabled`; lifetime counters and counters since the admin's last reset | n/a | none | none; the reset stores a baseline in setting `nic_health_baseline` and never touches the NIC |

`dashboard/services/health.py` `health_view()` assembles these for `GET /api/v1/health` (keys `nic`, `diagnostic_poller`, `device_performance`, `ipv6`, `host_tuning`); the new app shows them at `/app/health/host`. `health_summary()` turns each into an Overview tone, which also drives the sidebar's problem count:

| Area | ok | warn | bad | off |
|---|---|---|---|---|
| `poller` | `running` | | `stale` | `not_installed` |
| `tuning` | `ok` | `stale`, or drift of non-critical settings | drift of a conntrack setting | `not_installed` |
| `device` | `ok` | `warning`, `stale` | | `not_installed` |
| `ipv6` | `clear` | `notice`, `stale` | `exposed` | `not_installed` |
| `nic` | no loss, or loss below 0.1% | loss of 0.1% or more | loss of 1% or more | not available |

**Live monitoring.** The Network card's **Start live monitoring** shows every second's packets and losses for troubleshooting. Nothing new samples the card: the dashboard reads this poller's log (mounted read-only at `/diagnostics-log`) only while monitoring is on, from where it was when turned on, following the log's rotation, and stores one row per second (`nic_live_samples`). It switches itself off after an hour, and rows are deleted 24 hours after their second. It needs the poller running. A second is flagged **worth a look** when it lost packets while the card carried less than half the busiest second in the half-hour chart, or as part of three or more lossy seconds in a row. While it's on, System → Health and the sidebar show an amber *Live network monitoring* line. `POST /api/v1/health/nic-live` `{"on": true|false}`.

NIC loss is judged only after 100,000 packets (since the last reset if there is one, otherwise over the interface's lifetime). Resetting is `POST /api/v1/health/nic-baseline`. Page and API details: [dashboard/api.md](../dashboard/api.md), [frontend/pages.md](../frontend/pages.md).

## Troubleshooting

```bash
systemctl status optigate-nic-tuning optigate-diagnostic-poller optigate-path-probe optigate-ipv6-watch
journalctl -u optigate-diagnostic-poller -u optigate-path-probe -u optigate-ipv6-watch --since -1h

cat /var/lib/optigate/diagnostics/heartbeat            # "<epoch> <time> <iface>": the poller is alive
cat /var/lib/optigate/diagnostics/tuning                # every expected setting with ok/BAD
grep ' BAD$' /var/lib/optigate/diagnostics/tuning        # only the wrong ones
sudo systemctl restart optigate-nic-tuning              # re-apply the tuning
sudo sysctl -w net.netfilter.nf_conntrack_tcp_be_liberal=1 net.netfilter.nf_conntrack_checksum=0   # the conntrack pair alone
sudo sysctl --system                                    # re-apply every sysctl drop-in (send_redirects included)
lsmod | grep nf_conntrack                               # the module must be loaded for the conntrack keys to exist

tail -f /var/log/optigate/diagnostic-poller.log         # while reproducing a drop or stall
grep -E ' (GAP|flows) ' /var/log/optigate/diagnostic-poller.log | tail
grep ' BAD ' /var/log/optigate/path-probe.log | tail    # when could the box itself not reach out
sudo conntrack -S                                        # watch "invalid" climb when the conntrack pair is off

cat /var/lib/optigate/diagnostics/ipv6                  # who is announcing IPv6
systemd-analyze security optigate-diagnostic-poller     # exposure score of a unit
```

| Symptom | Likely cause | Fix |
|---|---|---|
| Health card "not installed" | units never installed, or not Linux | install them ([Installation and updates](#installation-and-updates)) |
| Poller unit fails with status `217/USER` | the `optigate-diag` account does not exist | install the sysusers file and run `systemd-sysusers` before starting the units |
| Downloads start, then slowly stall; `conntrack -S` shows `invalid` climbing | `nf_conntrack_tcp_be_liberal`/`nf_conntrack_checksum` not in effect (module loaded after `systemd-sysctl`) | restart `optigate-nic-tuning`; make sure the modules-load file is installed |
| Bump/splice HTTPS fails for devices; `sni-router` logs a `route_localnet` warning; Events show `sni_router_relay` | `net.ipv4.conf.all.route_localnet` is 0 | restart `optigate-nic-tuning` |
| Tuning card shows the RPS and ethtool checks wrong after boot | no default route within the 2-minute wait, so per-interface tuning was skipped | restart `optigate-nic-tuning` once the network is up |
| Health reports `cpufreq.scaling_governor` and `cpufreq.energy_performance_preference` drifted after every reboot (`powersave`, `balance_performance`) | `power-profiles-daemon` applies its own "balanced" profile after the tuning | `sudo systemctl mask --now power-profiles-daemon.service`, then restart `optigate-nic-tuning`; `setup.sh` offers this |
| IPv6 card "exposed" | the router (or another device) announces IPv6 | turn IPv6 off on the router; OptiGate cannot filter it |

## Gotchas

- **`nf_conntrack` must load before `systemd-sysctl` runs.** Otherwise the `net.netfilter.*` keys do not exist yet and are silently skipped, and downloads slowly choke as legitimate packets are marked invalid. The modules-load file is the first line of defence and the tuning script the second. `tests/test_nic_tuning_script.py::test_the_module_is_loaded_early_and_setup_installs_it`, `::test_script_reapplies_the_conntrack_sysctls_after_loading_the_module`.
- **`route_localnet=1` is required for sni-router, and it is a loosening.** Without it the relay to `127.0.0.1:3140` is dropped as martian; with it, loopback-only services become reachable from the LAN unless `sni-router`'s `localnet_guard` chain is in place. `tests/test_nic_tuning_script.py::test_script_applies_every_documented_setting`, `tests/test_sni_router_relay_prerequisites.py::test_reports_route_localnet_off`.
- **The tuning unit runs once per boot and gives up on per-interface tuning after 2 minutes without a default route.** It exits successfully, so nothing restarts it; the Host tuning card is what shows the gap. No test of the timeout itself.
- **The tuning script's expected values live in three places.** The script, the sysctl drop-ins and the poller's checks must agree, or the Health page reports drift that is not real (or misses drift that is). `tests/test_host_tuning_status.py::test_the_poller_expects_what_the_boot_configuration_sets`.
- **The drift event always suggests restarting `optigate-nic-tuning`, which does not set `send_redirects`.** Those two come only from `98-optigate-no-send-redirects.conf`; re-apply with `sudo sysctl --system`. No test.
- **An ethtool feature the NIC does not support reads as `?` and is reported wrong.** The tuning script skips unsupported knobs, but the poller compares `?` with the expected value and writes `BAD`, so a NIC without EEE or coalescing support (common on virtual NICs) shows permanent non-critical drift. No test.
- **The Health page's manual install hint for the poller omits the account step.** The unit has `User=optigate-diag`; without `systemd-sysusers` it fails with `217/USER`. `setup.sh` and this doc include the step. `tests/test_diagnostic_poller.py::test_service_account_is_created_by_setup` covers `setup.sh` only.
- **`enable --now` does not restart a running unit.** After updating a script, restart its unit or it keeps running the old copy. `setup.sh` enables and then restarts each unit for this reason. `tests/test_setup_script.py::test_every_systemd_unit_and_sysusers_file_is_installed`.
- **Leave pause frames alone.** Turning them off was tried and only converted stalls into steady `rx_missed` loss. `tests/test_nic_tuning_script.py::test_script_leaves_pause_frames_alone`.
- **The poller must not spawn processes on its 5-per-second path.** The box it measures is the one short on CPU and softirq time; only `conntrack`, `nft` and `tc` run, once a second, and `conntrack -L` every 5 seconds. `tests/test_diagnostic_poller.py::test_poller_records_packet_byte_and_tx_queue_counters` checks the readings, not the cost.
- **No unit may use `sudo`.** Under systemd a `sudo -n` silently produced empty readings for a non-root user; privileges come from the unit's capabilities instead. `tests/test_diagnostic_poller.py::test_poller_samples_what_diagnosed_past_incidents_and_heartbeats`, `tests/test_path_probe.py::test_script_only_reads_and_probes`, `tests/test_ipv6_watch.py::test_script_never_changes_ipv6_settings`.
- **The IPv6 watch only observes.** It must never touch `accept_ra`, `disable_ipv6` or run subprocesses; IPv6 has to be turned off on the router. `tests/test_ipv6_watch.py::test_script_never_changes_ipv6_settings`.
- **A watcher's first check after a dashboard restart re-reports an existing problem.** By design, so a problem that began while the dashboard was down still gets an event. `tests/test_diagnostic_poller.py::test_a_poller_already_down_when_the_dashboard_starts_is_reported`, `tests/test_host_tuning_status.py::test_drift_already_present_when_the_dashboard_starts_is_reported`.
- **A new reader module must be copied into the dashboard image.** The image copies `dashboard/*.py` by name; a missing module crash-loops the container. `tests/test_host_tuning_status.py::test_dashboard_dockerfile_copies_every_dashboard_module_the_app_imports`.
