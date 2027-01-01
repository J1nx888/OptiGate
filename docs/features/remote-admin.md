# Managing from away (admin phones)

Remote admin end to end: how an admin's phone opens the dashboard from anywhere through the away-from-home tunnel, how the box tells at home from away, and what stays at home. Read it before changing anything named `admin_peers`, `admin_phones`, `remote_admin` or `remote_policy`, the `t_admin` rules in `tunnel-manager`, or the Your own phones card.

**Source:** `common/tunnel.py` (`create_admin_peer`, `replace_admin_key`, `delete_admin_peer`, `HomeNetwork`, `public_address`), `dashboard/services/admin_phones.py`, `dashboard/webapi/admin_phones.py`, `dashboard/services/remote_admin.py` (`caller`, `RemoteActivity`), `dashboard/webapi/remote_policy.py` (`REMOTE_OK`, `AT_HOME_ONLY`), `dashboard/webapi/guards.py`, `dashboard/admin_sessions.py` (`REMOTE_IDLE_TIMEOUT`, `REMOTE_ABSOLUTE_LIFETIME`), `dashboard/dashboard_tls.py` (`desired_names`), `phase3/tunnel-manager/internal/rules/plan.go` (`adminRedirectRules`, `adminInputRules`), `phase3/tunnel-manager/internal/tunnel/dashboard.go`, `spa/src/pages/devices/away/OwnPhonesCard.tsx`, `spa/src/api/endpoints/adminPhones.ts`, `spa/src/components/AtHomeOnly.tsx`, `spa/src/components/shell/TopBar.tsx`

**Related:** [Protection away from home](away-from-home.md) · [tunnel-manager](../server/tunnel-manager.md) · [API](../dashboard/api.md#admin-phones-webapiadmin_phonespy) · [Security overview](../security/overview.md#remote-callers) · [Database schema](../database/schema.md#admin_peers) · Design note and threat model

## At a glance

- **Needs away from home.** It rides on away from home's tunnel ([away-from-home.md](away-from-home.md)).
- **Off by default.** The setting `admin_tunnel_enabled` (Integrations > Away from home > Your own phones) turns on only while away from home is on, an endpoint is set, ntfy alerts are set up and `DASHBOARD_BIND` is something the tunnel can reach (not loopback).
- **The dashboard only.** An admin phone is a tunnel peer in `admin_peers`, never in `tunnel_peers`, so no child's-device reader sees it. The box lets it open TCP 8787 and nothing else, and never forwards its traffic. The rest of the phone's traffic stays outside the tunnel.
- **One address on every device**. The phone's configuration sends only the box's home address (`DASHBOARD_URL`'s IPv4 host) into the tunnel, so its bookmark is the same `https://<home address>:8787` every computer at home uses. Without an IPv4 host it gets the box's tunnel address instead.
- **Two factors.** The phone's tunnel key gets it to the sign-in page; the admin password signs it in. The session is bound to that phone: 30 minutes idle, 12 hours at most.
- **At home or away, from where the tunnel connects.** At home the phone works like any home computer: no badge, nothing greyed out, nothing extra logged. Away, the at-home list is refused, every change goes into Events with the phone's name, and the first away use of a session sends one ntfy alert.

## Where to change things

| To change | Edit |
|---|---|
| Adding, a new QR code, removing, the switch and its checks, the phone's configuration | `dashboard/services/admin_phones.py` (`AdminPhones`, `dashboard_address`); the configuration text in `dashboard/services/tunnel_config.py` (`TunnelConfig`, shared with device phones) |
| Addresses and keys (admin phones from the top of the range, one key and address space with `tunnel_peers`) | `common/tunnel.py` |
| At home or away | `common/tunnel.py` (`HomeNetwork`, `public_address`); the Go side reads the public address the same way (`publicAddress`) |
| Who is remote, the session binding | `dashboard/webapi/guards.py`, `dashboard/services/remote_admin.py` (`caller`), `dashboard/admin_sessions.py` |
| Which writes work away from home | `dashboard/webapi/remote_policy.py`; an integration folder's own endpoints in its `webapi.py` (`REMOTE_OK`, `AT_HOME_ONLY`) |
| The sign-in alert and Events entries | `dashboard/services/remote_admin.py` (`RemoteActivity`) |
| The firewall rules for admin phones | `phase3/tunnel-manager/internal/rules/plan.go`, `internal/tunnel/dashboard.go` ([tunnel-manager](../server/tunnel-manager.md)) |
| The certificate's names | `dashboard/dashboard_tls.py` (`desired_names` adds the tunnel address while away from home is on) |
| The card, the badge, greyed-out actions | `spa/src/pages/devices/away/OwnPhonesCard.tsx`, `spa/src/components/shell/TopBar.tsx`, `spa/src/components/AtHomeOnly.tsx` (`SectionCard atHomeOnly`) |

## How the pieces fit

```
 admin's phone (anywhere)                    home
 ┌────────────────────────┐  UDP 51820   ┌───────────────────────────────────────────┐
 │ VPN app                │─────────────▶│ router forward ─▶ box, optigate0 10.214.0.1      │
 │ 10.214.0.254/32        │  (example)   │   optigate_tunnel, set t_admin:            │
 │ AllowedIPs             │              │     TCP 8787 on 192.168.1.200 or           │
 │   192.168.1.200/32     │              │       10.214.0.1 ─▶ accept                 │
 │ no always-on, no       │              │     everything else ─▶ drop, never forward │
 │ lockdown               │              │   dashboard-tls :8787 ─▶ dashboard         │
 └───────────┬────────────┘              │     caller in the tunnel range ─▶ remote   │
             │                           └───────────────────────────────────────────┘
   browser: https://192.168.1.200:8787
```

Addresses are examples.

| Part | Does |
|---|---|
| Dashboard | Adds a phone at home: picks its address, makes the key pair, keeps the public key, shows the QR code once. Treats a caller in the tunnel range as an admin phone; serves only one in `admin_peers` while the switch is on |
| `tunnel-manager` | Adds each admin phone to `optigate0` and `t_admin` while `admin_tunnel_enabled` and `tunnel_enabled` are on; writes its handshake and endpoint address to `admin_peers` |
| Controller | Nothing. Admin phones have no policy, status or alerts of their own |

## Setting it up

1. **Away from home first**: the switch, the endpoint and ntfy alerts ([Setting it up](away-from-home.md#setting-it-up)).
2. **`DASHBOARD_BIND`** must not be loopback. `0.0.0.0` lets the dashboard answer on both addresses itself; one home-network address gets the phone's connection forwarded to it. Compose passes it to both `dashboard-tls` and `tunnel-manager` (`-dashboard-bind`).
3. **Integrations > Away from home > Your own phones**: turn on *Open this dashboard from your phones*. The card lists anything still missing.
4. **Add your phone** (at home only), give it a name, and on the phone:
   - install the VPN app the children's devices use, add a tunnel and scan the QR code;
   - leave *Always-on VPN* and *Block connections without VPN* off: the tunnel carries only the dashboard, and lockdown would cut the phone's internet;
   - install the OptiGate certificate, so a warning on the dashboard's address means it isn't the box (don't sign in);
   - bookmark the address the dialog shows and use it at home and away.

The QR code is shown once. *New QR code* (at home only) replaces the key and ends the phone's sessions. A phone set up while the box had no IPv4 `DASHBOARD_URL` carries the tunnel address; it keeps working until it gets a new code.

## At home or away

`tunnel-manager` writes the address the phone's tunnel connects from to `admin_peers.last_endpoint` every 10 seconds. `tunnel.HomeNetwork` reads it as **at home** when it is inside `local_network` or is the home connection's own public address (`tunnel.public_address`: the endpoint's IPv4 host, or the `ddns_status` address for the endpoint's name). Anything else is **away**. The SPA reads it from `/meta` every 30 seconds, so the badge follows the phone within about 40 seconds.

The public address matters for a phone the box doesn't route (an ignored device, as admin phones usually are): its tunnel dials the home's public address and the router loops it back with that address as the source. Without this it would read as away at home.

With the tunnel off at home the phone is an ordinary home device, and a session it started through the tunnel doesn't work there: sign in again.

## Away from home

- **Refused with 403 `remote.at_home_only`** ("Only from the home network"): adding a phone or a new QR code for one, the admin password and account, away from home's settings and turning remote admin on, protecting a device or its new QR code, backups, the CA, and network and interception settings. The table and the reasons are in the design note. Removing a phone, removing all of them, and turning remote admin **off** work from away, so a lost phone can be cut off from another.
- **Every write endpoint is classified** in `remote_policy.py` or its integration folder; an unclassified one is refused remotely, and a test fails while any write endpoint is unclassified.
- **Events:** each sign-in ("Signed in on Sam's phone, away from home"), each remote write with the action's own notice and the phone's name, and each refused at-home action.
- **The alert:** the first use of a session away from home, a sign-in away or a phone that leaves home signed in (`admin_sessions.away_at`), sends "One of your own phones is using OptiGate from away from home." once per session, with no names. A sign-in at home sends nothing.
- **The SPA** shows an "Away from home" badge in the top bar and greys out the at-home actions with the reason.

## Data model

`admin_peers` ([schema](../database/schema.md#admin_peers)): `name`, `address` (unique, inside the tunnel range, from the top down), `public_key` (unique across both tables), `created_at`, `last_handshake_at` and `last_endpoint` from `tunnel-manager`, `last_sign_in_at`. `admin_sessions.admin_peer_id` (CASCADE) binds a session to its phone, so removing a phone ends its sessions; `admin_sessions.away_at` marks the alert as sent.

Setting: `admin_tunnel_enabled`. Backups leave `admin_peers` out: after a restore, phones are added again at home, so an old backup can't bring back a removed phone.

## Gotchas

- **Turning away from home off cuts every admin phone too**, and the box empties `t_admin`. Turning remote admin off signs every phone out; the rows stay.
- **A phone that also runs another VPN** must switch between them: Android runs one at a time.
- **The tunnel range can't change, nor the endpoint be cleared, while any admin phone exists** (`tunnel.has_phones`, `away.range_in_use`, `away.endpoint_in_use`), as for protected devices: each phone's configuration holds its address and the endpoint. Remove the admin phones first. A phone left outside the range anyway (an older box, or a restore) is left off `optigate0` by `tunnel-manager`, which logs "admin phone left out". A new endpoint asks for a new QR code for each admin phone too.
- **A certificate warning on the bookmark** away with the tunnel off means another network has a device on that address (threat model row 18): don't sign in.
- **Rebuilds:** the dashboard and `tunnel-manager` read the at-home rule; the controller's children's At home / Away reads the same `HomeNetwork`, so it changes with the controller's next rebuild.
