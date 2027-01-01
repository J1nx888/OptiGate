# Protection away from home

Protection away from home end to end: how a child's Android phone or tablet keeps OptiGate's filtering on any network through a WireGuard tunnel to the box, how the box knows each one is still connected, and how a parent is told when one goes quiet. Read it before changing anything named `tunnel_*` or `ntfy_*`, `tunnel-manager`, or the Away from home pages.

**Source:** `common/tunnel.py`, `common/tunnel_key.py`, `common/ntfy_sender.py`, `common/ddns.py`, `controller/ddns_sync.py`, `controller/home_address.py`, `common/home_address_status.py`, `dashboard/services/phone_endpoints.py`, `common/device_identity.py` (`resolve_device`), `common/matching.py` (`ip_in_configured_lan(..., tunnel=True)`), `controller/tunnel_policy.py`, `controller/tunnel_status.py`, `controller/tunnel_key_file.py`, `controller/dns_rules.py` (`EligibleDevices`), `phase3/tunnel-manager/`, `dashboard/services/away_from_home.py`, `dashboard/webapi/away_from_home.py`, `spa/src/pages/devices/away/`, `spa/src/pages/devices/AwayCard.tsx`, `common/db.py` (`tunnel_peers`), `common/backup.py`

**Related:** [tunnel-manager](../server/tunnel-manager.md) · [Managing from away (admin phones)](remote-admin.md) · [Devices and identity](devices-and-identity.md) · [DNS filtering](dns-filtering.md) · [Security overview](../security/overview.md) · [Database schema](../database/schema.md) · Design note

## At a glance

- **Its own compose file.** The box's tunnel service ([tunnel-manager](../server/tunnel-manager.md)) is started with a second compose file and its own profile. The dashboard pages stay empty without the service.
- **Off by default, twice.** The household switch `tunnel_enabled` (Integrations > Away from home), then per device (the device page's "Protect away from home" card). While the switch is off no reader treats any address as a tunnel peer, `tunnel-manager` takes its interface and rules down, and the controller computes no status.
- **The same filtering as at home.** A protected device gets one fixed address in the tunnel range (`tunnel_range`, default `10.214.0.0/24`). `resolve_device()` maps it to the device through `tunnel_peers`, so DNS rules, schedules, pauses, decryption and Report entries are the device's own. A paused or quarantined device is quarantined on its tunnel address too, away from home as at home.
- **Fail closed.** The phone runs the official WireGuard app with *Always-on VPN* and *Block connections without VPN*. If the box can't be reached, the phone has no internet.
- **The tunnel stays on at home**. Filtering is identical; the device page shows **At home** or **Away** from the address the tunnel connects from.
- **With a plain VPN app: detects, doesn't prevent.** A child can still switch the VPN off or remove the app. The controller notices (Not seen) and a parent gets an ntfy push. On an Android phone the OptiGate app manages, the child can't: the app is the phone's device owner and keeps the VPN always on.
- **Keys.** The box makes each phone's key pair, shows the private key once inside a QR code and keeps only the public key. New QR code revokes the old one at once.
- **Alerts carry no names.** "OptiGate: a protected device needs attention."; the dashboard shows which device. A phone the OptiGate app manages (Phase 2, design) also sends "OptiGate: protection was changed on a managed phone." at once when its heartbeat says always-on or lockdown is off, and "OptiGate: a managed phone is protected again." when both are back (`controller/managed_protection.py`). One whose tunnel is Connected but which hasn't checked in for 30 minutes sends "OptiGate: a managed phone stopped checking in.", with an Events entry and a banner on every dashboard page that name it (`/meta`'s `checkins_stopped`), and "OptiGate: a managed phone is checking in again." at its next check-in (`controller/managed_checkins.py`).

## Where to change things

| To change | Edit |
|---|---|
| Whether a phone is protected, from its last report (on, off or bypassed) | `common/phone_protection.py` (the controller's alerts and every page) |
| The tunnel range, endpoint parsing, peers (create, new key, delete), At home | `common/tunnel.py` |
| The box key and phone key pairs | `common/tunnel_key.py` (`KeyPair`, `BoxKey`) |
| Which tunnel peers are allowed, bumped or blocked | `controller/tunnel_policy.py` (reuses `policy_state.DeviceClassifier`) |
| Connected / Not seen / VPN off / Pending, and the alerts | `controller/tunnel_status.py` |
| Sending a push to the parents | `common/ntfy_sender.py` |
| Keeping the endpoint's name on deSEC pointing at the home | `common/ddns.py` (`DesecClient`, `DdnsStatus`), `controller/ddns_sync.py` (`DynamicDns`) |
| Following a changed home address without a name | `controller/home_address.py` (`HomeAddress`), `common/home_address_status.py`; what phones are told, `dashboard/services/phone_endpoints.py`; the phone's search, `android/` `core/EndpointSearch.kt`, `core/TunnelEndpoints.kt` |
| The interface, the nftables rules, heartbeats | `phase3/tunnel-manager/` ([tunnel-manager](../server/tunnel-manager.md)) |
| The dashboard API | `dashboard/services/away_from_home.py`, `dashboard/webapi/away_from_home.py` ([API](../dashboard/api.md)) |
| The pages | `spa/src/pages/devices/away/`, `spa/src/pages/devices/AwayCard.tsx`, and `ManagedPhoneCards.tsx` for a phone the app manages ([pages](../frontend/pages.md)) |

## How the pieces fit

```
 child's phone (away)                      home
 ┌──────────────────────┐   UDP 51820   ┌───────────────────────────────────────────────┐
 │ WireGuard app        │──────────────▶│ router port forward ─▶ box                    │
 │ always-on + lockdown │  (example)    │   optigate0 10.214.0.1 ── table optigate_tunnel      │
 │ 10.214.0.2/32        │               │   DNS 53 ─▶ the household's resolver           │
 │ AllowedIPs 0/0, ::/0 │               │   443/80 ─▶ sni-router / Squid (bump devices)  │
 └──────────────────────┘               │   other ─▶ masquerade ─▶ internet              │
                                        └───────────────────────────────────────────────┘
```

Addresses are examples.

| Part | Does |
|---|---|
| Dashboard | Turns the feature on, picks each device's address, makes the key pair, stores the public key, shows the QR code once, sends a test alert |
| Controller | Writes the box key file while the switch is on; classifies each peer into `tunnel_peers.policy` every 10 s; turns heartbeats into a status every 30 s and sends alerts |
| `tunnel-manager` | Every 10 s: loads the rules, makes the interface and its peers match `tunnel_peers`, writes each peer's handshake, received bytes and endpoint address back |
| Resolver, sni-router, Squid | Unchanged. They see the tunnel address and resolve the device from it |

## Setting it up

1. **The router.** Forward one UDP port (default 51820, `.env` `TUNNEL_PORT`) to the box.
2. **A name for the home address.** The phones connect to a host name, since the home address can change. It must point at the home connection's public address, at home too. The box can keep a name hosted on deSEC up to date itself ([The name on deSEC](#the-name-on-desec)).
3. **The service.** Set `TUNNEL_UPLINK_IFACE` in `.env` and start it with its own compose file ([tunnel-manager](../server/tunnel-manager.md#running-it)).
   - *A host firewall.* With UFW or firewalld on, the box also needs the tunnel's UDP port from anywhere, and the LAN ports on the tunnel interface (`optigate0`). `setup.sh` prints these rules and, with UFW and root, offers to add them:

     ```bash
     sudo ufw allow 51820/udp
     sudo ufw allow in on optigate0 to any port 80,443,3129,3130,3131,5356,8787 proto tcp
     sudo ufw allow in on optigate0 to any port 5356 proto udp
     sudo ufw route allow in on optigate0
     ```

     With firewalld: `sudo firewall-cmd --permanent --add-port=51820/udp`, `sudo firewall-cmd --permanent --zone=trusted --add-interface=optigate0`, then `sudo firewall-cmd --reload`. Use your own `TUNNEL_PORT` and the ports `setup.sh` prints.
4. **Integrations > Away from home.**
   - *Protection away from home*: turn the switch on and enter the public address (`host` or `host:port`, setting `tunnel_endpoint`). The tunnel range, the "not seen" time (`tunnel_not_seen_minutes`, 5 to 1440, default 15) and the asleep-at-home time (`tunnel_asleep_minutes`, 15 to 1440, default 60) can stay as they are.
   - *Home address*: a deSEC token, if the name is hosted there.
   - *Alerts to your phone*: the ntfy server (default `https://ntfy.sh`), a reserved topic and an access token, then "Send a test alert". Subscribe to the topic in the ntfy app on each parent's phone.
5. **Each device.** On its page, "Protect away from home" > Turn on. Scan the QR code with the WireGuard app on the phone, then in Android's VPN settings turn on *Always-on VPN* and *Block connections without VPN*. In the VPN app's own settings, set *Battery* to *Unrestricted* and, under *Mobile data*, allow background data and data while Data saver is on; otherwise power saving can stop the tunnel and the device shows VPN off or Not seen. On the home Wi-Fi, set *MAC address type* to *Phone MAC*, so the box keeps knowing the device at home. Android runs one VPN at a time, so another app's VPN (a parental-control app, for example) replaces this one. The device shows Pending until its first handshake, then Connected.

A device can't be protected while it is ignored (Ignore or Bypass, `tunnel.bypass`), and Turn on is refused until the switch is on and the endpoint is set. While any device is protected or any admin phone exists (`tunnel.has_phones`), the tunnel range can't change (`away.range_in_use`) and the endpoint can't be cleared (`away.endpoint_in_use`); a new endpoint is saved, with a notice that app phones pick it up at their next check-in and the others need a new QR code (`away.setup_saved_new_qr`). Turn on, New QR code and Turn off need only the signed-in session.

## The QR code

The configuration the QR code carries (an SVG made on the box by `segno`, in the one response that holds the private key):

```
[Interface]
PrivateKey = <made on the box, shown once>
Address = 10.214.0.2/32
DNS = 10.214.0.1
MTU = 1420

[Peer]
PublicKey = <the box>
Endpoint = home.example.net:51820
AllowedIPs = 0.0.0.0/0, ::/0
PersistentKeepalive = 25
```

`::/0` sends IPv6 into the tunnel, where the box drops it, so IPv6 can't leak around the filter. Closing the dialog drops the configuration from the page; nothing on the box keeps the private key.

- **New QR code** makes a new key pair and replaces the public key: the old configuration stops working within one `tunnel-manager` cycle. The peer goes back to Pending; an open alert stays open until it connects.
- **Turn off** deletes the peer. With lockdown still on, the phone has no internet until a parent removes the VPN on it.

## Status and alerts

The controller (`controller/tunnel_status.py`) reads `tunnel_peers` every 30 seconds:

| Status | When |
|---|---|
| Pending | Never connected since the QR code was made |
| Connected | A handshake in the last 3 minutes, or received bytes grew in the last 60 s |
| Not seen | No handshake for the "not seen" time |
| VPN off (shown as "Asleep or VPN off") | No handshake for 10 minutes while at home: the device's LAN binding seen in the last 5 minutes (tunnel off), or its last check-in from the home network less than the asleep time ago (`tunnel_asleep_minutes`, 15 to 1440, default 60: the phone is asleep) |

- A change to **Not seen** sends one alert and opens it (`tunnel_peers.alerted_at`). Connected again sends a "back" alert and closes it. A second alert needs a new connection and then the whole "not seen" time again.
- **VPN off** shows on the dashboard but sends nothing: the device is at home. A phone asleep at home goes quiet for longer than the "not seen" time (17 to 25 minutes in deep sleep were seen), so a phone last seen at home is Not seen only after the asleep time. One that leaves home with its tunnel off alerts then too, later than one last seen away.
- **Ten quiet minutes before VPN off.** An idle phone checks in every few minutes; with 3 minutes it flipped between Connected and VPN off all day.
- Alerts go out at any hour. Peers that change together share one message.
- **Tapping an alert opens Integrations > Away from home** (ntfy's `Click` header, `HouseholdOrigins.away_from_home`: the dashboard's origin at `DASHBOARD_URL`'s port). The dashboard answers only on the home network, so the link works from there.
- **The alert names no device, so the dashboard does:** while any peer is Not seen, every admin page shows a banner naming the devices (for example "Kid Tablet hasn't checked in") with a link to the page (`away_not_seen` in `GET /meta`, `tunnel.not_seen_devices()`, empty while the feature is off). A parent can acknowledge a Not seen device on the page, which takes it out of the banner until it is Connected again; the push alert is already sent only once. The page and the device's card explain each status that isn't Connected and what to do (`PeerStatusHint`).
- A failed send is logged as a system event, never blocks the status update, and is retried on the next check.
- **Every change is kept 14 days** in `tunnel_status_history`, with where the device was and its last check-in, for reading how long phones sleep (Android's Doze) during the soak. A sleeping phone at home shows **VPN off**, the same as one with its tunnel off; the history shows when each began and how long it lasted.
- **The sender** (`NtfySender.send(message, click)`) retries once after 2 s, only for a network error, a 5xx or a 429, and never follows a redirect, so the token only reaches the configured server. The topic and token are stored secrets (`ntfy_topic`, `ntfy_token`), write-only on the page.

## At home or away

`tunnel-manager` records the address each peer's tunnel connects from, without its port, in `tunnel_peers.last_endpoint` (kept when unknown). An address inside `local_network` reads as **At home**: the phone reaches the box directly. So does the home's own public address (`tunnel.HomeNetwork`): a phone whose traffic doesn't go through the box dials it and the router loops it back with that source. Anything else reads as **Away**.

**At home the tunnel goes straight to the box.** The phone sends it to the home's public address, but the box's interception already routes the phone's traffic through the box, and `tunnel-manager` redirects UDP to the endpoint's public port from a protected device's home address to its own port ([tunnel-manager](../server/tunnel-manager.md#the-tables)). The replies come back from the address the phone sent to, so the app notices nothing. The switch happens as soon as the box takes the phone's traffic on arrival; nothing waits for the app to look the name up again.

A phone at home reaches the box's tunnel whatever its Wi-Fi MAC, as long as the box knows the home's public address (an IPv4 endpoint, or a deSEC name it keeps up to date). A randomized MAC still makes it a new device on the home network, so the box can't tell **VPN off** at home from **Not seen**: the setup asks for the phone's own MAC on the home Wi-Fi. A managed phone (the OptiGate app) also reports its Wi-Fi address in each check-in, so the box knows it there on any MAC and doesn't intercept it.

A phone at home that shows **Away** is going out through the router and back in. That happens while the box doesn't intercept it (interception turned off, a binding not caught yet), or for a flow that started before the rule existed (the first deploy) until it goes idle or the VPN is restarted on the phone.

## Identity and policy

- `resolve_device()` looks an address inside the tunnel range up in `tunnel_peers` only; every other address takes the LAN path through `device_bindings`. Tunnel peers are not bindings, so `arp-worker`, discovery and the LAN policy sets never see them.
- `ip_in_configured_lan(..., tunnel=True)` accepts the range while the switch is on; only the proxy helpers pass `tunnel=True`, and `record_binding()` refuses a tunnel address. This is safe because `tunnel-manager` drops any packet with a tunnel source that didn't arrive on its interface.
- `EligibleDevices` adds one row per peer, so the resolver applies the device's rules to its tunnel address.
- `controller/tunnel_policy.py` classifies each peer's device with the LAN code and writes `allowed`, `bump` or `blocked`. A new peer is `blocked` until the controller's next cycle (up to 10 s): resolver and kids' page only. While interception is turned off from the dashboard, `bump` becomes `allowed`.
- `optigate.home`, the block page, the Kids Dashboard and the Watch page work through the tunnel; each still answers only about the caller's own device.

## Data model

`tunnel_peers`, one row per protected device ([schema](../database/schema.md)): `device_id` (unique), `address` (unique, inside the range), `public_key` (unique), heartbeat columns from `tunnel-manager` (`last_handshake_at`, `rx_bytes`, `rx_changed_at`, `last_endpoint`), `status` and `status_changed_at` from the controller, `policy`, `alerted_at`.

Settings: `tunnel_enabled`, `tunnel_range`, `tunnel_endpoint`, `tunnel_not_seen_minutes`, `tunnel_asleep_minutes`, `tunnel_box_key` (encrypted), `ntfy_server`, `ntfy_topic` and `ntfy_token` (encrypted), `ddns_token` (encrypted), `ddns_status` and `home_address_status` (what the last checks found; not backed up).

Backups carry the peers without heartbeat or status columns, and the box key encrypted (full backup only), so a restored box keeps every phone working without a new QR code. Restoring on the same box leaves the managed phones as they are now, the ones set up since the backup included (`common/kept_phones.py`); the restore preview names them, and any phone a restore of another box's backup would cut off.

## The name on deSEC

When the endpoint's host is a name hosted on deSEC and a deSEC token is saved under *Home address*, the controller keeps the name pointing at the home connection (`controller/ddns_sync.py`, every 60 s while the switch is on):

- **The address** comes from deSEC's check service (`https://checkipv4.dedyn.io/`), at most every 5 minutes. A private, carrier-NAT, loopback or link-local answer is refused: a router can't forward a port from it.
- **The update** (`https://update.dedyn.io/`, the token in an `Authorization: Token` header) sets the A record and clears the AAAA record, since the tunnel listens on IPv4 only. It is sent only when the address or the name changed, or once a day. Both stay inside deSEC's limits (3 checks a minute, 2 updates every 2 minutes).
- **Saving or removing the token** clears the status, so the next cycle checks at once. Changing the endpoint to another name updates that name at once.
- **Failures** are kept in `ddns_status`, shown on the card, logged as a system event (`ddns`) and tried again after 5 minutes. The last address stays as it was.
- **The token** is a stored secret, never sent back to the browser, and sent only to deSEC's update host, without following redirects. In deSEC, make a token that can only change this name (a token policy on its RRset), so a leaked token can't touch anything else.

Nothing happens here for an endpoint that is an IPv4 address (the next section), while the switch is off, or without a token. A name hosted elsewhere needs its own updater (the router's, for example).

## When the home address changes

A phone keeps the endpoint it was given, and an internet provider can change the home's address at any time. Without the parts below, a managed phone would lose its internet for good, at home too, until it was released and set up again.

- **The box follows the address** (`controller/home_address.py`, every 60 s while the switch is on) when the endpoint is an IPv4 address. It asks deSEC's check service at most every 5 minutes, with no account or token. When the same new address is seen twice in a row, it becomes the endpoint (the port stays), Events says so (`home_address`) and the parents get one push, tried again until it is delivered. It only follows an endpoint that was the home's own address at an earlier check: one a parent entered for a second connection is left alone, and *Home address* says it isn't kept up to date. A new endpoint is checked in the next cycle.
- **Phones are told at every check-in** (`services/phone_endpoints.py`): the policy's `endpoints` are the public endpoint, then the box's own address on the home network (`DASHBOARD_URL`'s host and `TUNNEL_PORT`). The app keeps both, and the one it used before (`core/TunnelEndpoints.kt`).
- **The phone looks for the box** (`core/EndpointSearch.kt`) when a check-in fails and the tunnel hasn't heard from the box for 3 minutes (at once when it isn't on the public endpoint, so leaving home doesn't cut it off for long): it starts the tunnel at each endpoint it knows, 12 seconds each, until one connects, and checks in there. None: it goes back to the public one and tries again after 15 minutes, or at the next failed check-in once Wi-Fi or mobile data comes or goes. During an emergency bypass it waits an hour, since starting the tunnel again can cut off what the phone is doing.
- **So:** a phone at home mends itself within minutes of the change, and one that is away when it arrives home. **Away, it has no internet until then** (or until the emergency bypass): nothing outside the home knows the new address. Only a name ([the name on deSEC](#the-name-on-desec)) covers that; each search looks the name up again.
- **A wrong address can't strand a phone.** It tries the new endpoint first and goes back to the one that worked when it doesn't connect.
- **The box's own name and address on the home network** can change too. The policy's `box` names both as they are now, and the app keeps them for its next request (`device/Enrolment.kt`; none, or one that can't be right, changes nothing). When nothing answers at the home address the app knows, the same request goes to the box's address in the tunnel, under the same name and pinned certificate (`core/BoxReach.kt`), so a phone that was away or off during the change learns the new address by itself. Only a request that never left is sent on, since the box takes a signed time once. The address that answered last comes first, so only one request waits for a dead one (10 seconds).
- **VPN-only devices and admin phones** keep what their QR code held: each needs a new one.
- **A stuck tunnel** is started again the same way, within about a minute and a half (`core/TunnelWatch.kt`): the held connection failed twice in a row and the tunnel heard nothing at all in between. A mobile network can stop carrying the tunnel's packets while everything else on it works, and the tunnel would keep that connection for good; a new start gets a new one. While it doesn't help (the box is down, there is no signal), the tries move apart to every 5 minutes, and start over on another network. Nothing is checked while the held connection works, so it costs no battery. Not during an emergency bypass.
- **A tunnel with the wrong route** is started again the same way. When a bypass ends and the full tunnel can't start, Android's library puts the narrow one back: check-ins would work while lockdown leaves the phone without internet. So each check-in compares what the running tunnel carries with what it should (everything, or only the box during a bypass) and starts it again when they differ, at once, then after 1, 2 and 5 minutes.
- An app before this ignores `endpoints`; an older box sends none and the app keeps its own.

The box's own name and home address can change too, when a parent renames the household address in Settings or the box gets another address at home. A phone asks for the box by the two its enrolment code gave, so without the parts below no check-in would get through again.

- **Former names keep working** (`dashboard/dashboard_tls.py`): while the app manages any phone, the box's certificate also carries the household names it carried before.
- **Phones are told the new ones** at every check-in (`services/box_location.py`): the policy's `box` is `{host, address}`, or null while the name isn't on the certificate the box shows yet (a few minutes after a rename) or `DASHBOARD_URL` names no address.
- **The box's tunnel address is the way back**: the app asks there, under the same name and with the same pinned certificate, when the home address doesn't answer.

## USB debugging for an hour

The release app keeps USB debugging locked (`DISALLOW_DEBUGGING_FEATURES`, `adb_enabled` 0). When a phone needs looking at with a computer, a parent opens it from the phone's device page: **USB debugging > Turn on for 1 hour**, at home only (`put_device_managed_debugging` is in `AT_HOME_ONLY`, area `debugging`), after a warning that anyone with a computer could change the phone meanwhile.

- The box keeps the window's end (`managed_devices.debugging_until`, `services/phone_debugging.py`) and sends it as an absolute time (`debugging_until_ms`) in every check-in's policy, so a late check-in doesn't stretch it. Turning it on again restarts the hour; **Turn off now** ends it at the next check-in.
- The phone (`device/Debugging.kt`) pins the end the first time it hears of a window, at no more than an hour from then (`core/DebugWindow.kt`), and keeps the record after the end for as long as the box sends the same value, so a stuck or repeated value, or a box clock running ahead, can't open it again. A box that sends a new end at every check-in is not held to the hour; such a box could push an app update anyway. The phone clears the restriction and sets `adb_enabled` to 1, and sets an exact alarm for the end. At the alarm, at every start once the end has passed, and when the box stops sending it, the phone locks again: the restriction back, `adb_enabled` 0 (which drops a live adb session) and, where Android lets a device owner, wireless debugging off. Locking never waits for the box, and the phone checks in at once after opening or locking, so the device page catches up within seconds.
- Every check-in reports `debugging` (open now, as Android has it); the device page shows it beside the end time. A phone that says it is open with no window, or 10 minutes after its end, is an Events error once (`managed-debugging`); every on and off is an Events entry too.
- While it is open, wireless debugging may open too, and a computer approved once stays approved until Android forgets it (7 days unused by default): the restriction and `adb_enabled` 0 are the real lock. To be confirmed on Test-S23.
- Removal clears the window with everything else; a new enrolment starts locked. An older app ignores the field and stays locked; an older box sends none.
- A parent uses the hour with the setup kit, as the [phone setup guide](phone-setup.md) says under "Fixing a phone that's already set up": the same kit sees the app already manages the phone and gives back usage access, all-files access and `WRITE_SECURE_SETTINGS`.

## Emergency bypass

When the box is down, a managed phone has no internet: its VPN is always on with lockdown, and the tunnel leads to the box. A parent can turn OptiGate's filtering off on the phone itself: **Parent options > Emergency: OptiGate is down**, unlocked with the parent code (from the authenticator app, since the dashboard is down too) or the recovery code. They pick **Until OptiGate is back**, **1 hour**, **4 hours** or **12 hours**, and confirm.

- **What changes on the phone** (`device/EmergencyBypass.kt`): lockdown is lifted (always-on stays), and the tunnel is restarted routing only the box's home address and its address in the tunnel (`core/TunnelScope.kt`, `BoxOnly`), Private DNS goes back to Automatic and is locked, and the tunnel's DNS set to Cloudflare for Families (`1.1.1.3`, `1.0.0.3`), which blocks adult and malware sites. Those resolvers are outside the tunnel's routes, so DNS goes out directly and works with the box down. Everything else leaves directly, unfiltered by OptiGate. Apps, screen time, limits, holds and safety scanning keep working: they run on the phone. Check-ins keep trying the box through the narrow tunnel.
- **How it ends.** Until-back: at the first check-in the box answers. That only says the dashboard answers, not that filtering works: if the part that broke is DNS or the proxy, a parent picks a time instead (the phone's note says so). Timed: at its own alarm (`BypassReceiver`, and at every start once the time is up), whether or not the box answers; with the box still down, lockdown is back and the phone has no internet again. A parent can end it early on the phone (**Turn OptiGate filtering back on**) or, once the box is back, from the device page (**Restore filtering now** in the warning at the top, which works from away too: `post_device_managed_bypass_restore` is remote-OK). The box sends `bypass_end` in the policy and wakes the phone's held connection; the phone ends it at that check-in. Removal ends it with everything else.
- **The phone's own log** (`core/BypassHistory.kt`, `device/BypassStore.kt`): the last 20 in the order they were started, whatever the clock said, with start, end, which code and how it ended; Parent options shows the last 5. The newest 5 go in every heartbeat (`bypasses`), so the box hears of each one however many check-ins were lost.
- **The box** (`services/phone_bypass.py`, table `managed_bypasses`): a new start is an Events error, a new end an Events recovery, and one first heard after it ended (say, a timed one that ran out while the box was down) is one Events entry; each sends one ntfy push that opens the device page. A push can only go once the box is back. While one is on, the heartbeat keeps `bypass_since_ms`, and the "protection was changed" alert neither opens nor closes (`controller/managed_protection.py`); the bypass's own alert says it. A box without ntfy logs the bypass in Events only. At home with the box up, a bypass turns OptiGate's filtering off all the same: the box leaves the phone out of ARP interception while its heartbeat names one (`controller/unintercepted_phones.py`), so only the backup filter blocks sites.
- **Limits.** The backup filter is DNS only: a browser using its own secure DNS, or an app with a hard-coded resolver, isn't filtered while the bypass is on. While a bypass is on, the phone sets Private DNS back to Automatic and locks it (`DISALLOW_CONFIG_PRIVATE_DNS`, lifted when it ends), so the child can't point it elsewhere; the VPN stays locked (`DISALLOW_CONFIG_VPN`), and a bypass can't start without a code. While it's on, the phone's DNS lookups go to Cloudflare.

## Apps outside the tunnel

On a managed phone every app goes through the tunnel except those in `core/OutsideApps.kt`. Today that is only **Android Auto** (`com.google.android.projection.gearhead`), which otherwise refuses to start with "Communication error 21" because it sees a VPN.

- **Both halves are needed.** The tunnel's configuration excludes the app (`ExcludedApplications`, `core/TunnelSettings.kt`), and lockdown's allowlist names it (`setAlwaysOnVpnPackage`, `device/PhonePolicy.kt`); without the second, Android blocks an excluded app altogether.
- **What it means.** What Android Auto itself sends isn't filtered or in Activity. The apps it shows on the car's screen (maps, music, messages) are apps of their own and stay in the tunnel.
- **Only apps on the phone are named**, since Android refuses the VPN settings over one that isn't. The app looks at every start, so one installed later is outside from the next start.
- A phone with the plain WireGuard app can exclude it in the tunnel's own app list, but *Block connections without VPN* then blocks it: only a managing app can set lockdown's allowlist.

## Check in now

A button in the Status card of a managed phone's page, for telling a phone that is off from one that doesn't report. The phone hears it over its held connection (`services/phone_wake.py`) and sends its ordinary heartbeat; the app needed no change.

- **How it went** (`services/phone_check_in.py`): the next heartbeat, asked for or not, answers it. After 90 seconds without one, the phone's held requests tell the rest: each names the newest thing the phone heard of, so one that names the ask means the phone is connected but its report isn't arriving, and none means the phone can't be reached.
- **It can't wake a phone without a network.** Some tablets (seen on a Lenovo) switch their own Wi-Fi off after days unused, and it comes back with the screen. Such a tablet looks unreachable until someone turns it on.
- **Nothing is stored**: the asks are in the dashboard's memory for 5 minutes, and pressing it isn't an Events entry.

## Single-app mode

The phone's owner pins the phone to one app before handing it to a younger child, in the OptiGate app; no parent turns it on. The app side is in `android/README.md`, "Single-app mode".

- **The box** (`services/phone_single_app.py`, table `managed_single_apps`): the heartbeat's `single_app` is the one on, or the last that ended. A new start and a new end are one Events info entry each (`managed-single-app`), with no ntfy push: it is the child's own choice. A newer start closes an older one still open (`superseded`).
- **The device page** shows it at the top while it is on (`PhoneSingleAppAlert`), with the app's name and an End button: `POST .../managed/single-app/end`, remote-OK. The phone hears it over its held connection, ends the mode and locks its screen. The policy's `single_app_end` is the session's start, so an old ask never ends a newer one.

## Gotchas

- **Changing the tunnel range is refused while any device is protected**: every phone's configuration holds its address.
- **A `local_network` that overlaps the range is refused** while the switch is on, and the range can't overlap the LAN or Docker's `172.16.0.0/12` pool.
- **Turning the switch off cuts every protected phone's internet** while lockdown is on. Turn off each device first, or remove the VPN on the phone. While the OptiGate app manages a phone the box refuses it (`away.phones_managed`).
- **A managed phone's device can't be deleted**, one by one, together or as outdated: its tunnel would go with it, and lockdown would leave the phone without internet. Remove management first. For a phone that is lost, wiped or was freed while the box didn't hear of it, *Forget this phone* on its page drops the box's record only; a phone still in use then has no internet until OptiGate is removed on it with the parent or recovery code.
- **Each enrolment is an Events entry** (`managed-enrolment`), and one that takes a managed phone's place says that phone is cut off. The box makes a code for a managed device only after a parent confirms it.
- **The box key**: one that can't be opened (the secrets volume is missing or another one) is never replaced on its own. The controller stores it again from its working copy, `/tunnel/box.key`; without that copy the Away from home page says so, and a parent restores a full backup or makes a new key there. Deleting `tunnel_box_key` makes a new one too. Every phone then needs a new QR code ([security overview](../security/overview.md)).
- **A record changed by hand in deSEC is put back** at the next update (within a day, or at once when the address changes).
- **Away, speed is capped by the home connection's upload.**
