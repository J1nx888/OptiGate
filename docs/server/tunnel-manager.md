# tunnel-manager (protection away from home)

The box's side of the WireGuard tunnel that protected phones and tablets use away from home: the Go service, its compose file, its nftables tables, and how to run, check and roll it back. Read it before changing anything under `phase3/tunnel-manager/` or its compose file. What the feature does end to end is in [features/away-from-home.md](../features/away-from-home.md); admin phones on the same tunnel in [features/remote-admin.md](../features/remote-admin.md).

**Source:** `phase3/tunnel-manager/` (Go), `phase3/tunnel-manager/compose.yml`, `.github/workflows/tunnel-manager.yml`, `controller/tunnel_key_file.py`, `common/tunnel_key.py`
**Related:** [features/away-from-home.md](../features/away-from-home.md) · [interception.md](interception.md) · [overview.md](overview.md) · [deployment.md](deployment.md) · [../security/overview.md](../security/overview.md) · the internal design notes

## At a glance

- **Its own compose file.** It is not in `docker-compose.yml`; it is added with a second `-f` (`phase3/tunnel-manager/compose.yml`) and its own profile, `away`. Its tests run in their own CI workflow, `.github/workflows/tunnel-manager.yml`.
- **Host network, `NET_ADMIN`.** Like `nftables-manager`. It depends on the controller and mounts the database (`optigate_config`) and the key volume `optigate_tunnel` read-only.
- **Reconciles every 10 seconds** (`-interval`): rules, then the interface (`optigate0`, `-interface`) and its peers from `tunnel_peers`, then heartbeats back to `tunnel_peers`.
- **Admin phones**: while `admin_tunnel_enabled` is on, the rows of `admin_peers` join `optigate0` and the set `t_admin`. They may open only the dashboard (TCP 8787) and are never forwarded ([features/remote-admin.md](../features/remote-admin.md)).
- **The direct path at home.** Protected devices at home send their tunnel to the home's public address; the box, which their traffic already passes through, redirects it to itself.
- **Takes everything down** while `tunnel_enabled` is off, while there is no box key file yet, and on SIGTERM: the interface first, then `optigate_tunnel`, the guard last. If the process dies, the kernel keeps all three, so tunnels keep working and stay filtered. SIGTERM also cuts short a cycle in progress, and Compose waits 30 seconds (`stop_grace_period`) before killing it, so the tunnel is taken down rather than left on its last rules. A start that fails (a missing setting, a database it can't open) removes the interface a previous run left, then exits. A database or key file that can't be read changes nothing for up to a minute (`reconcile.StaleAfter`); after that, or when nothing was read since the process started, the tunnel is taken down, since the last policy read may be one that now blocks a device.
- **Self-contained rules.** Its own tables (`optigate_tunnel`, `optigate_tunnel_guard`), its own conntrack mark `0x214` and one rule of its own in Docker's `DOCKER-USER` chain. Nothing depends on `nftables-manager`, and restarting that leaves the tunnel alone.
- **The box key** is the encrypted setting `tunnel_box_key`. A Go service can't open stored secrets, so the controller writes it to `/tunnel/box.key` (mode 0600) while the switch is on and removes it when it goes off (`controller/tunnel_key_file.py`). A phone's private key is never written anywhere.

## Where to change things

| To change | Edit |
|---|---|
| The network, peers, heartbeats, the key file | `internal/tunnel` |
| The rules (`Plan`) and loading them (`Firewall`) | `internal/rules` |
| The interface (`ip` and wgctrl), the endpoint address | `internal/link` |
| Reading settings and peers, writing heartbeats | `internal/store` |
| The order of a step and of taking it down | `internal/reconcile` |
| Flags, defaults | `cmd/pp-tunnel-manager/main.go` |
| The service, its volume, `.env` variables | `phase3/tunnel-manager/compose.yml` |

## Running it

```bash
docker compose -f docker-compose.yml -f phase3/tunnel-manager/compose.yml \
  --profile interception --profile away up -d
```

| `.env` | Default | Meaning |
|---|---|---|
| `TUNNEL_UPLINK_IFACE` | none (required) | The interface the box reaches the internet on, as for `arp-worker` |
| `TUNNEL_PORT` | `51820` | The UDP port the phones connect to; forward it from the home router. The dashboard reads it too, to tell managed phones where the box is on the home network |

It also reads `DNS_PORT` (`-dns-port`, Technitium's DNS port, where away devices' DNS goes) and `DASHBOARD_URL` (its IPv4 host is the block-page address, and the dashboard address an admin phone opens), as `nftables-manager` does, and `DASHBOARD_BIND` (`-dashboard-bind`, default `127.0.0.1`): where dashboard-tls listens, so admin phones' connections reach it.

Nothing happens until the switch is on under Integrations > Away from home: the controller writes the key file within one cycle, then `tunnel-manager` brings the interface up.

## One cycle

1. **Rules first.** The guard table, then `optigate_tunnel` loaded whole in one transaction, then the `DOCKER-USER` rule (found by its comment). If the rules can't be loaded, or the interface or its peers can't be set (a port taken after a reboot, for example), the interface is removed, so no phone keeps a tunnel the database no longer gives it.
2. **The interface.** Creates `optigate0` if missing and marks it as OptiGate's (alias `optigate-tunnel`). An interface with that name and no mark is someone else's: it is never changed or deleted, and the tunnel stays down with an error until `-interface` names another. One left unmarked by an older version is recognised by the box's key and marked. Before 2.0 the interface was `wg0`; a `wg0` with the box's key is deleted, any other `wg0` is left alone. It then sets the box's address (the first address of `tunnel_range`), its key and port, and makes the peers match `tunnel_peers`, plus `admin_peers` while `admin_tunnel_enabled` is on: add and remove, never change a key in place. Each peer is allowed only its own `/32`. An admin phone outside the range, or with an address or key a device already has, is left out and logged ("admin phone left out").
3. **Heartbeats.** Each peer's latest handshake, received bytes and endpoint address (without the port) go to `tunnel_peers` (an admin phone's handshake and endpoint to `admin_peers`), only when they change. An unknown endpoint keeps the stored one. A recreated interface (a restart, an upgrade) knows no handshake and counts bytes from 0 again: the stored handshake is kept, and a smaller count is only a new starting point, so it doesn't count as the phone being seen or lost.

Each cycle also reads the public port from `tunnel_endpoint` (51820 when it has none), the home's public address (the endpoint's own when it is an IPv4 address, else the one in `ddns_status` for the endpoint's name), and the active `device_bindings` addresses of every device with a peer, for the direct path at home.

The peers' policy (`tunnel_peers.policy`: `allowed`, `bump` or `blocked`) comes from the controller. Anything else reads as `blocked`. The table is reloaded whole when any peer's set changes.

## The tables

`optigate_tunnel` (IPv4):

- **Anti-spoofing** (raw prerouting): drops any packet with a source in the tunnel range that didn't arrive on `optigate0` or `lo` (sni-router relays bump connections to Squid over `lo` with the client's address).
- **Sets**: `t_allowed`, `t_bump`, `t_blocked`, from `tunnel_peers.policy`; `t_admin`, the admin phones.
- **Admin phones** (nat prerouting, first): `t_admin` returns before every redirect. When `DASHBOARD_BIND` is one address, a phone's TCP 8787 to the box's other dashboard address (home or tunnel) is DNATed to it.
- **Redirects** (nat prerouting, from `optigate0` only): DNS on 53 (UDP and TCP) to the household's resolver; for `t_bump`, TCP 443 to sni-router and TCP 80 to Squid.
- **At home** (`t_at_home`, nat prerouting, before `nftables-manager`): UDP to the endpoint's public port is redirected to the listen port. When the home's public address is known, that is UDP to that address from any source but the tunnel: the router forwards it to the box anyway, and a phone with a randomized MAC joins as a new device that isn't let out, so matching `t_home` would leave its tunnel nowhere to go. While the address is unknown, only from an address in `t_home` (the protected devices' active home addresses) and when not already addressed to the box, so other VPNs on the same port aren't captured. Running before `nftables-manager`'s chain, the redirect also wins over its quarantine drop; inside the tunnel the device gets its own policy. With no endpoint stored the chain is empty. Lockdown leaves only the VPN app's own packets outside the tunnel, so nothing else of the device's matches.
- **Forward**: from `optigate0` to the uplink only, never to a private address, only from `t_allowed`. UDP 443 is dropped for `t_bump` so browsers fall back to TLS, and HTTPS on Cloudflare's other ports (2053, 2083, 2087, 2096, 8443) is refused, as at home. Every accepted connection gets the conntrack mark `0x214`.
- **Input isolation**: from `optigate0`, only established traffic, redirected resolver and proxy traffic, TCP 80 and 443 to the box's tunnel address and to the block-page address (the kids' pages and the plain-http block page), and ping. Each accept sets the packet mark `0x214`; the rest is dropped. SSH, the admin dashboard and Technitium's console are closed to peers. Right after established traffic, `t_admin` gets TCP 8787 to the box's home address (`DASHBOARD_URL`'s host) or tunnel address (or to `DASHBOARD_BIND` when that is one address), with the mark; everything else from `t_admin` is dropped, ping and the kids' pages too. Loopback `DASHBOARD_BIND` gives admin phones no accept.
- **Masquerade** for tunnel sources leaving on the uplink.

`optigate_tunnel_guard`: one input chain after the main table that drops anything from `optigate0` without the mark `0x214`. Only the main table sets that mark, so if the main table is deleted by hand, the box stays closed to peers.

`DOCKER-USER`: one rule, accept `ct mark 0x214`, comment `optigate tunnel: allow marked connections (tunnel-manager)`. Without the main table nothing is marked and Docker's forward policy drops the tunnel's traffic: fail closed.

## Checking it

On the box (read-only):

```bash
docker logs --tail 50 optigate-tunnel-manager
sudo nft list table ip optigate_tunnel
sudo nft list table ip optigate_tunnel_guard
sudo iptables -S DOCKER-USER
ip -brief addr show optigate0
```

The dashboard's Integrations > Away from home page shows each device's status, last check-in and At home or Away.

## Upgrading it

Run the install command again, or `git pull` and `sudo ./setup.sh`, as for any upgrade ([deployment](deployment.md)). `setup.sh` reads the Compose files the running controller was started with, this one included, and rebuilds every service the box is running, `tunnel-manager` too. Its profile needs nothing more: the service is named, so Compose starts it whatever profiles are given.

By hand, the command that started it, with `--build`:

```bash
docker compose -f docker-compose.yml -f phase3/tunnel-manager/compose.yml \
  --profile interception --profile away up -d --build
```

An upgrade done without this file (`docker compose up -d --build` alone) leaves `tunnel-manager` on its old image, and recreates the controller without the key file's volume, so the next cycle can't hand the key over. The image is built with `phase3/` as its context, for the shared `gocommon` module. Recreating the service takes the interface down for a few seconds: a phone with lockdown on is without internet until it is back up, and every phone's next handshake brings its tunnel back.

## Rolling it back

1. Turn the switch off under Integrations > Away from home. Within a cycle the interface, the table and the guard go, and the controller removes the key file. Protected phones with lockdown on lose their internet until the VPN is removed on each one.
2. Stop the service:

   ```bash
   docker compose -f docker-compose.yml -f phase3/tunnel-manager/compose.yml \
     --profile away stop tunnel-manager
   ```

   It takes everything down on SIGTERM too.
3. Remove the router's port forward.

**The release that removed AdGuard Home** ([deployment.md](deployment.md#moving-from-adguard)) renamed this service's DNS flag to `-dns-port`, so an image from before it exits at start under a newer compose file: build the service before recreating it.

## Build and test

```bash
cd phase3/tunnel-manager
go vet ./...
go test ./...
```

The rule tests run against knftables' fake; nothing needs `CAP_NET_ADMIN`. CI runs them in `.github/workflows/tunnel-manager.yml`, also when `phase3/gocommon/` changes: the `DOCKER-USER` rule, the database open, `DASHBOARD_URL`'s address, the ports and the non-public ranges come from there, and the image is built with `phase3/` as its context. The design's checks on the test VM (input isolation, fail closed, restarts) are in the design note.

## Gotchas

- **Never delete the guard while the interface is up.** With the main table gone too, the box's SSH and admin dashboard answer peers.
- **`TUNNEL_UPLINK_IFACE` has no default.** A wrong interface leaves tunnels connected with no internet.
- **The interface goes before the tables** when taking down, and the guard comes before the interface when bringing up. `internal/reconcile` owns the order; keep it.
- **It doesn't update DNS for the home address**: the controller does, for a name on deSEC ([The name on deSEC](../features/away-from-home.md#the-name-on-desec)).
- **A flow that predates the at-home rule keeps its path** until it is idle: conntrack decides NAT on a flow's first packet and the keepalive keeps it alive. Restart the VPN on the phone, or `sudo conntrack -D -p udp --orig-src <phone> --orig-port-dst <port>`.
- **The direct path needs interception.** A device the box doesn't intercept sends its tunnel to the router, which has to loop it back.
