# tunnel-manager

Protection away from home: the box's side of the VPN that
protected phones and tablets use when they are away. The design, threat
model and slices are in the internal design notes.

Every 10 seconds it reconciles the kernel against the database:

1. the guard table, then the `optigate_tunnel` table (loaded whole), then
   one rule in Docker's `DOCKER-USER` chain;
2. the interface (`optigate0` by default): the box's address, key and port, and
   the peers from `tunnel_peers`, plus the admin phones from `admin_peers`
   while `admin_tunnel_enabled` is 1 (the internal design notes);
3. each peer's latest handshake and received bytes, written back to
   `tunnel_peers` only when they change (an admin phone's handshake and
   endpoint to `admin_peers`).

An admin phone is in the set `t_admin` only: it skips every redirect, may
open only the dashboard (TCP 8787 on the box's home address, the
`-dashboard-url` host its configuration carries, or its tunnel address)
and is never forwarded. `-dashboard-bind` (compose passes
`DASHBOARD_BIND`) says where dashboard-tls listens: `0.0.0.0` answers on
both addresses itself, one home-network address gets the phone's
connection forwarded there, and loopback leaves admin phones nothing to
reach.

While the household switch `tunnel_enabled` is off, or the controller has
not written the box key yet, it takes everything down: the interface first,
then the main table, the guard last. It does the same on SIGTERM.

| Package | Role |
|---|---|
| `internal/tunnel` | the network, peers, heartbeats and the key file |
| `internal/rules` | the rules (`Plan`) and loading them (`Firewall`) |
| `internal/link` | the interface (`ip` and wgctrl) |
| `internal/store` | the database: settings, peers, heartbeats |
| `internal/reconcile` | the order of a step and of taking it down |

## Running it

```bash
docker compose -f docker-compose.yml -f phase3/tunnel-manager/compose.yml \
  --profile interception --profile away up -d
```

`.env` needs `TUNNEL_UPLINK_IFACE` (the interface the box reaches the
internet on; there is no default), and optionally `TUNNEL_PORT` (UDP,
default 51820), which the home router forwards to the box.

## Tests

```bash
go vet ./...
go test ./...
```

The rule tests run against knftables' fake; nothing needs `CAP_NET_ADMIN`.
CI runs them in `.github/workflows/tunnel-manager.yml`.
