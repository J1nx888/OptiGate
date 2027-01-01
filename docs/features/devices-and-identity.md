# Devices and identity

How OptiGate knows who is on the network: people, devices, groups and the MAC-to-IP bindings that tie a packet to a device; how a new device is discovered, logged in at the captive portal or let through by an admin; and how that turns into an interception policy (login page, filtered, decrypted, ignored or cut off). Read it before changing discovery, the Devices, Groups or Users pages, the captive portal, pauses, or anything that resolves an IP to a person.

**Source:** `common/db.py` (`users`, `groups`, `devices`, `device_bindings`, `network_events`, `binding_move_checks`, `spoof_quarantine`), `common/identity.py`, `common/device_identity.py`, `common/policy_class.py`, `common/oui_lookup.py`, `controller/discovery.py`, `controller/rtnetlink_listener.py`, `dashboard/dns_report_sync.py`, `controller/active_scan.py`, `controller/network_sweep.py`, `controller/mdns_lookup.py`, `controller/move_verifier.py`, `controller/desired_state.py`, `controller/policy_state.py`, `controller/offlan_purge.py` (`OffLanJunkPurge`), `phase3/nftables-manager/internal/nft/unseen.go`, `dashboard/captive_portal_server.py`, `dashboard/services/devices.py`, `dashboard/services/groups.py`, `dashboard/services/users.py`, `dashboard/services/pausing.py`, `dashboard/services/settings_cards.py` (network, stale devices), `dashboard/webapi/{devices,groups,users,settings}.py`, `spa/src/pages/devices/`, `spa/src/pages/users/`

**Related:** [Interception](../server/interception.md) · [Controller](../backend/controller.md) · [Side services](../dashboard/side-services.md) · [Security overview](../security/overview.md) · [DNS filtering](dns-filtering.md) · [Database schema](../database/schema.md)

## At a glance

- **Identity is the MAC address.** A `devices` row per MAC; `device_bindings` records every MAC-to-IPv4 pairing seen, with one active binding per IP. Everything that judges traffic (Squid helpers, the Watch page, the captive portal, the block page, the DNS policy, nftables sets) goes from source IP to binding to device.
- **People and groups.** A device belongs to at most one person (`devices.user_id`) or one shared-device group (`devices.group_id`), never both (a CHECK). Person-only rules (Crunchyroll shows, YouTube) need a person; domains, categories and schedules can target people, groups or single devices.
- **Discovery runs in the controller** (interception profile): the kernel's neighbour table, live (`rtnetlink`) and every 30 s (`snapshot`), plus nudges that make devices show up (`newcomers`, `active_scan`, `network_sweep`, nftables' unseen-sender detection). The DNS App's events (read by the dashboard) refresh freshness.
- **A MAC seen for the first time gets a `devices` row automatically**, unauthenticated, so it lands on the captive portal. A MAC an admin types in, or picks a person or group for, is trusted (`is_authenticated = 1`).
- **Five policy outcomes** (`common/policy_class.py`): BYPASS ("Not filtered"), QUARANTINE (paused, locked out, or a MAC-spoofing suspect), AUTHENTICATED, PREAUTH (login page), plus the independent bump flag (`bump_eligible()`: decrypted checks), mirrored 1:1 by nftables sets.
- **Captive portal:** every PREAUTH device's plain HTTP goes to `dashboard/captive_portal_server.py` (port 3131); a person's username and password authenticate the device and, if it has no owner, assign it to them. It never enables bump.
- **"Go online without signing in"** (`bypass_login`, per device or per group) authenticates without a login but keeps filtering; **"Not filtered"** (`ignored`, per device or per group) takes the device out of everything.
- **Off-LAN addresses are never recorded:** every binding write checks the `local_network` setting (space-separated IPv4 CIDRs; empty disables the check).
- **Vendor names and mDNS hostnames are display-only**; nothing is ever matched or merged on them.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change how a MAC/IP sighting is recorded | `common/identity.py` `record_binding()`, `_record_binding_locked()` | `tests/test_identity_bindings.py`; [schema](../database/schema.md) for any new `network_events.event_type` |
| Add a discovery source | A `controller/*.py` module with a `run_loop()`, started from `controller/main.py` `run()`; writes only through `identity.record_binding()` or `touch_binding_by_ip()` | The `device_bindings.source` CHECK in `common/db.py` (a new source needs a table rebuild); [controller doc](../backend/controller.md); a `tests/test_controller_*.py` file |
| Change which neighbour states count | `_TRUSTED_STATES`, `CONFIRMED_STATES` in `controller/discovery.py`; the masks in `controller/rtnetlink_listener.py` | `tests/test_controller_discovery.py::test_snapshot_records_stale_entries_as_unconfirmed`, `tests/test_controller_rtnetlink_listener.py` |
| Change how Squid finds the device for an IP | `common/device_identity.py` `resolve_device()` | `tests/test_device_identity.py`; every caller (`proxy/*.py`, `captive_portal_server.py`, `block_page_server.py`, `dns_report_sync.py`, `services/youtube_watch.py`) |
| Change a policy class or the bump rule | `common/policy_class.py` `classify_device()`, `bump_eligible()` | `controller/policy_state.py`, `controller/desired_state.py`, `dns_rules.EligibleDevices` and every raw-SQL BYPASS filter; the Go side's set names; `tests/test_policy_class.py`, `tests/test_controller_policy_state.py` |
| Change the captive portal | `dashboard/captive_portal_server.py` `_handle_login()` | `tests/test_captive_portal_server.py`; [side services](../dashboard/side-services.md) |
| Change a device's settings (whose it is, filtering, signing in) | `dashboard/services/devices.py` (`update_device()`, `bypass_login()`, `bulk_set_ignored()`, `parse_device_assignment()`) | `AboutDeviceCard.tsx` and its rows, `DevicesPage.tsx`, `AssignmentPicker.tsx`, `spa/src/api/endpoints/devices.ts`; `tests/test_api_devices.py` |
| Change groups | `dashboard/services/groups.py` | `GroupDetailPage.tsx`, `AboutGroupCard.tsx`; `tests/test_api_groups.py` |
| Change pausing | `dashboard/services/pausing.py`, `services/devices.py` `pause_all()`; `controller/policy_state.py` | `captive_portal_server._handle_login()` (refuses paused logins); `tests/test_controller_policy_state.py::test_a_paused_users_new_device_is_quarantined_too`, `tests/test_api_devices.py::test_pause_all_keeps_the_admins_own_device_and_excludes_ignored` |
| Change the "New on the network" card | `services/devices.py` `list_view()` (`pending_sql`), `dismiss_pending()` | `controller/mdns_lookup.py` `select_pending_targets()` (same filter); `tests/test_api_devices.py::test_pending_rules` |
| Change the MAC-spoof guard or held returns | `identity._hold_move()`; `controller/move_verifier.py` | `controller/policy_state.py` and `desired_state.py` (spoof quarantine); `tests/test_mac_spoof_guard.py`; [security overview](../security/overview.md) |
| Change stale-device cleanup | `services/devices.py` `stale_devices()`; `services/settings_cards.py` `StaleDevicesCard.cleanup()` | `OldDevices` in `spa/src/pages/settings/DataSettings.tsx` |
| Change the LAN range rules | `services/settings_cards.py` `LocalNetwork`, `NetworkCard.update()`; `matching.ip_in_configured_lan()` | nftables-manager's LAN set (`ApplyLANNets`); `tests/test_identity_bindings.py::test_record_binding_ignores_an_off_lan_ip` |
| Refresh the vendor table | `common/data/oui_prefixes.tsv` (its header says how) | `tests/test_oui_lookup.py` |
| Add a column to `devices`, `groups` or `users` | `common/db.py` `SCHEMA` and `_migrate_locked()` | `common/backup.py` (copied with the table automatically); any query that selects columns explicitly (`dns_rules.EligibleDevices`, `compute_desired_policy()`, `DEVICE_LIST_SELECT`); [schema](../database/schema.md) |

## The model

| Table | What it is | Key rules |
|---|---|---|
| `users` | A person: captive-portal login (`username`, PBKDF2 `password_hash`), `display_name`, `paused_at`, YouTube options | Usernames match case-insensitively at login, so `add_user()` refuses a second one differing only by case |
| `groups` | A named set of shared devices ("TVs", "IoT") | `ignored` and `bypass_login` apply to every member, OR-ed with each member's own flag |
| `devices` | One per MAC | `user_id` or `group_id`, never both; `ignored`, `bypass_login`, `is_authenticated` (schema default 1), `bump_enabled`, `quarantined_at`, `label`, `pending_dismissed_at` |
| `device_bindings` | Every MAC-IPv4 pairing seen | `UNIQUE(mac_address, ipv4_address)`; `active` marks the current holder of an IP; `device_id` NULL = not linked to a device (a MAC with an earlier binding but no device row, or one whose device was deleted); `source`, `last_seen_at`, `last_confirmed_at`, `hostname` |
| `network_events` | Identity events: `ip_reassigned`, `ip_changed`, `device_auto_created`, `binding_pending_association`, `move_held`, `move_dismissed` | Kept 90 days (`dashboard/dns_report_sync.py`) |
| `binding_move_checks` | A not-filtered or no-sign-in device's move to a new IP, or any device's return to an old one, held for checking | One row per MAC |
| `spoof_quarantine` | An IP caught using a copy of such a device's MAC, or borrowed from another device | Quarantined until cleared, or until its own device is back |

`devices.last_seen_at` is never written; "last seen" and the current address always come from `device_bindings`. A device has no YouTube stage of its own ([YouTube](youtube.md)). Deleting a person or group leaves its devices in place, unassigned (`ON DELETE SET NULL`); deleting a device orphans its bindings (`device_id` NULL) rather than losing them. Full columns: [schema](../database/schema.md).

## Discovery

All sources write through `common/identity.py`; nothing else inserts into `device_bindings`.

| Source | Module | `source` | What it does | Cadence (default) |
|---|---|---|---|---|
| Live kernel events | `controller/rtnetlink_listener.py` | `rtnetlink` | Records each IPv4 `RTM_NEWNEIGH` on the LAN interface | Instant |
| Neighbour snapshot | `controller/discovery.py` | `snapshot` | Parses `ip -4 neigh show`; catches what the listener missed | `--discovery-interval` 30 s |
| DNS lookups | `dashboard/dns_report_sync.py` (the DNS App's `resolved` events) | `adguard` (the name is kept: "seen in DNS lookups") | Refreshes `last_seen_at` of an existing active binding (`touch_binding_by_ip()`); never creates one, DNS carries no MAC | 5 s, in the dashboard |
| Stale nudge | `controller/active_scan.py` | (recorded as `snapshot`) | Sends one UDP datagram to bindings unseen for `--active-scan-stale-after` (300 s), at most `--active-scan-limit` (5) per cycle, so the kernel re-resolves them; they take turns, so devices that are off don't hold up the rest | `--active-scan-interval` 60 s |
| New devices | `controller/newcomers.py`, `phase3/arp-worker/internal/worker/strangers.go` | (recorded as `rtnetlink`) | arp-worker hears a device it has no target for ask for the router, which every device does before it can go online, and the controller nudges that address | Within about 4 s of the question; again after 10 s, 3 times at most |
| Whole-LAN sweep | `controller/network_sweep.py` | (recorded as `snapshot`) | Nudges every address in `local_network` (at most 4,096) so silent devices appear | `network_sweep_interval_minutes` (60), `network_sweep_enabled`; System > Settings, Look for new devices "Run now" |
| Unseen senders | `phase3/nftables-manager/internal/nft/unseen.go` | (recorded as `rtnetlink`) | A LAN source in no policy set (typically a device that just changed IP) is added to `unseen_v4` and nudged, so the listener records it within seconds | Every nftables-manager cycle |
| Held-move check | `controller/move_verifier.py` | `active_scan` | Applies or rejects a held move (see [MAC-spoof guard](#mac-spoof-guard)) | Every 10 s |
| mDNS name | `controller/mdns_lookup.py` | (display only) | Reverse-PTR lookup for devices awaiting login; writes `device_bindings.hostname` | `--mdns-lookup-interval` 120 s, 5 per cycle |

The listener and the snapshot ignore other interfaces when `--lan-iface` (`ARP_WORKER_IFACE`) is set, so Docker bridge neighbours never become devices. At start, `controller/offlan_purge.py` `OffLanJunkPurge.run()` (called from `ControllerStartup`) deletes device rows whose every binding is outside `local_network` and that carry no admin decision at all. `--no-discovery`, `--no-rtnetlink`, `--no-active-scan`, `--no-network-sweep` and `--no-mdns-lookup` switch sources off.

## Recording a sighting

`identity.record_binding(conn, mac, ip, source, confirmed=…)` runs in one `BEGIN IMMEDIATE` transaction:

| Case | Result |
|---|---|
| IP outside `local_network` | Ignored |
| Same MAC and IP already active | `last_seen_at` refreshed; an orphaned binding re-attaches to a device with that MAC |
| Unconfirmed sighting (kernel state STALE, DELAY or PROBE) when the IP or MAC is held by another active binding | Ignored: an unverified or forged ARP entry can't move an address |
| IP in `spoof_quarantine` | The quarantined MAC isn't bound there; an ordinary device's is checked again. A different MAC confirmed there clears the quarantine |
| Confirmed move of a not-filtered or no-sign-in device's MAC while it still holds another IP | Held in `binding_move_checks` |
| IP held by another MAC | That binding deactivated, `ip_reassigned` event |
| MAC held at another IP | That binding deactivated, `ip_changed` event, and a `device_discovery` Events entry "… moved from … to …" |
| MAC never seen before (no device, no binding of any kind) | New `devices` row with `is_authenticated = 0`, `device_auto_created` event, and a "New device discovered" Events entry |
| MAC seen before but with no device row | Binding left unlinked (`binding_pending_association`), never auto-created again |

Confirmed states are REACHABLE, PERMANENT and NOARP (`discovery.CONFIRMED_STATES`, `rtnetlink_listener._CONFIRMED_STATE_MASK`).

## Resolving an IP to a device

`common/device_identity.py` is what the Squid helpers, the captive portal, the block page, Activity back-fill and the Watch page use.

| Function | Returns |
|---|---|
| `resolve_device(conn, ip)` | The device of the IP's most recently seen active binding, whatever its assignment; for an active but orphaned binding, re-attaches it to the device with that MAC or creates a fresh pending device (one transaction, safe against two requests at once); None when the IP has no active binding |
| `resolve_user_for_device(conn, device)` | The device's person, or None for a group, unassigned or missing device |
| `log_identity_fields(device, user)` | `(user_id, username, device_id)` for `access_log`: the person's username, else the device's label or MAC, else `"(unauthenticated)"` |

Resolving the device first, and the person separately, keeps a group- or device-only identity from being mistaken for "no identity": a group's TV is still matched against the group's domains.

## Policy classes and interception

`classify_device(row, group_ignored)` decides in this order, matching nftables' own rule order:

| Class | Condition | nftables set | What the device gets |
|---|---|---|---|
| BYPASS | `ignored`, or its group's `ignored` | `bypass_v4` | Nothing touched: not ARP-redirected, no DNS redirect, no per-device DNS rule, can't be paused |
| QUARANTINE | `quarantined_at` set (plus the overlays below) | `quarantine_v4` | Reaches only the Troubleshooting Page and the Kids Dashboard on the box (tcp 80, 443) and DNS answered with the box's address; every other packet dropped |
| AUTHENTICATED | `is_authenticated`, or "Go online without signing in" on the device or its group | `authenticated_v4` | DNS (udp/tcp 53, tcp 853) sent to Technitium; everything else forwarded |
| PREAUTH | otherwise | `unauthenticated_v4` | DNS to Technitium, which answers every name with 192.0.2.1 and looks nothing up (`HeldDeviceRules`); plain HTTP to the captive portal (3131); nothing forwarded |
| bump (extra) | `bump_eligible()`: `bump_enabled` and AUTHENTICATED | `bump_v4` | tcp/80 to Squid (3129), tcp/443 to sni-router (3130), udp/443 (QUIC) dropped, HTTPS on ports 2053, 2083, 2087, 2096 and 8443 refused |

`controller/policy_state.py` `compute_desired_policy()` computes the sets every controller cycle from active bindings (LEFT JOIN, so an orphaned binding still lands in PREAUTH) and stores them in `interception_runtime.desired_policy_json`, which nftables-manager applies. It adds overlays that never write `quarantined_at`: a non-BYPASS device goes to QUARANTINE while its person is paused, the whole house is paused (except the exempt device) or a lockout schedule is active for it; an IP in `spoof_quarantine` goes to QUARANTINE only; the gateway is in no set. `controller/desired_state.py` makes every non-ignored device with an active binding, plus every spoof-quarantined IP, an ARP-redirection target, except a managed phone at home recently reporting its tunnel locked on or an emergency bypass, and the device holding that phone's reported Wi-Fi address when it is unassigned and on a randomized MAC (`controller/unintercepted_phones.py`). Details of the sets and rules: [interception](../server/interception.md).

## New device, end to end

1. A tablet joins the Wi-Fi. The box's kernel learns its MAC and address (arp-worker heard it ask for the router and the controller nudged it; failing that, a network sweep or an unseen-sender nudge), and the rtnetlink listener calls `record_binding(..., source='rtnetlink')`.
2. The MAC is new, so `record_binding()` creates `devices(mac, is_authenticated=0)`, an Events entry "New device discovered", and an active binding.
3. Within one controller cycle (`--poll-interval`, 5 s) `compute_desired_policy()` puts its IP in `unauthenticated_v4`; nftables-manager applies it; `desired_state` adds it as an ARP target.
4. The tablet's captive-portal probe (any plain-HTTP URL) is redirected to port 3131, and the OS shows "Sign in to network". The page shows the device's IP and MAC so a parent can find it in the dashboard.
5. The kid types their username and password, and a device name if the device has none. `_handle_login()` checks the rate limits, the password and pauses, then sets `is_authenticated = 1`, the device's `user_id` if it has no owner, no group and isn't ignored, and its label if it had none. It logs a `captive_portal_login` Events entry.
6. Next cycle the device moves to `authenticated_v4`; its DNS now goes through the DNS App with the person's categories, domains and schedules ([DNS filtering](dns-filtering.md)). Login never enables bump; if the same person has another bump-enabled device, the success page says this one only has basic access.
7. Alternatively, a parent acts from the "New on the network" card or the device's page: give it to a person or group (which authenticates it), "The whole house" (online without signing in, as no one's), "Don't filter it", or "Not now" (hide until it is active again).

## Captive portal

`dashboard/captive_portal_server.py` is a small `ThreadingHTTPServer` started by `dashboard.py` `main()` on port 3131 unless `CAPTIVE_PORTAL_DISABLED` is set.

| Rule | Detail |
|---|---|
| Every GET, any path or Host | The same login page, so every OS's captive-portal check opens it |
| No admin action | The page has no admin login; parents act in the dashboard |
| Device name | Required when the device has no label; a missing name never spends the rate-limit budget |
| Rate limits | 5 failures per source IP per 60 s; 10 per existing username per 300 s, across IPs |
| Unknown usernames | Checked against a dummy hash, so timing doesn't reveal which usernames exist |
| Paused person or whole-house pause | Login refused with "Internet is paused for this account right now" |
| Failures | `captive_portal_login` error events with the device's MAC in `detail`, which the awaiting-login card counts |
| Limits | 16 KiB request body, 15 s idle timeout |
| HTTPS | Not intercepted: no certificate an unenrolled device trusts |

## Go online without signing in, and Not filtered

| | Go online without signing in (`bypass_login`) | Not filtered (`ignored`) |
|---|---|---|
| Set on | A device (`POST /api/v1/devices/<id>/bypass-login`, or its edit form) or a group (`PUT /api/v1/groups/<id>/bypass-login`) | A device (assignment `ignored`, `POST /api/v1/devices/bulk-ignore`) or a group (`PUT /api/v1/groups/<id>/ignored`) |
| Policy class | AUTHENTICATED without logging in | BYPASS |
| Filtering | Still filtered by its person, group or own rules | None at all |
| Typical use | A smart TV or speaker that can't log in | The admin's own laptop, a guest's phone |
| Assignment | Unchanged, and it never sets "Not filtered" | Clears a device's person and group; filtered again, it belongs to no one until someone is picked |
| MAC-spoof guard | Applies | Applies |
| On a device protected away from home | Works | Refused (`devices.unfiltered.tunnel`), for the device and for its group: the tunnel carries only filtered devices, so it would have no internet |

Effective values are the device's flag OR its group's (`(d.bypass_login OR g.bypass_login)` in every policy query). Assigning a device to a person or group, or adding it to a group, sets `is_authenticated = 1`; nothing in the dashboard clears it.

## Pausing

| Action | API (`/api/v1`) | Service | Effect |
|---|---|---|---|
| Pause / resume a device | `POST /devices/<id>/pause`, `/resume`; `POST /devices/bulk-pause`, `/bulk-resume` | `devices.pause_device()`, `resume_device()`, `bulk_pause()`, `bulk_resume()` | Sets / clears `quarantined_at`; refused for an ignored device or one in a group that isn't filtered |
| Pause / resume a person | `POST /users/<id>/pause`, `/resume`; `POST /users/bulk-pause`, `/bulk-resume` | `pausing.pause_user()`, `resume_user()`, `bulk_pause_users()`, `bulk_resume_users()` | Sets / clears `users.paused_at` and the person's non-ignored devices' `quarantined_at`; a device the person logs in later is paused too |
| Pause / resume a group | `POST /groups/<id>/pause`, `/resume` | `groups.pause_group()`, `resume_group()` | Members' `quarantined_at`; refused for a group that isn't filtered |
| Pause / resume the whole house | `POST /devices/pause-all`, `/resume-all` | `devices.pause_all()`, `resume_all()` | `household_paused_at` setting, every non-ignored device paused except the device that clicked (`household_pause_exempt_device_id`); resume clears every device, every person's pause and the setting |

Enforcement is the QUARANTINE set (`compute_desired_policy()`), so a pause takes effect within one controller cycle and only while interception runs. Pausing is never a DNS rule.

## MAC-spoof guard

Identity is the MAC, so a machine copying a not-filtered or no-sign-in device's MAC could inherit its unfiltered or login-free access.

1. A confirmed sighting of such a device's MAC at a new IP while it still holds another is held (`identity._hold_move()`, `binding_move_checks`, `move_held` event).
2. `controller/move_verifier.py` waits `SETTLE_SECONDS` (60 s), nudges the old IP, and waits `ANSWER_SECONDS` (10 s).
3. If the old binding was confirmed after the nudge, both addresses answer with one MAC: the new IP goes into `spoof_quarantine` (dropped, still ARP-redirected so the drop applies) with a `mac_spoof` error event. Otherwise the move is applied.
4. The Devices page lists quarantined addresses with a Clear button (`DELETE /api/v1/spoof-quarantine/<ipv4>`, `devices.clear_spoof_quarantine()`, which logs a `mac_spoof` recovery).

A genuine DHCP move of such a device takes about 70 s to apply. A copy used while the real device is offline can't be told apart.

## Returns to an old address

A device's old address can answer ARP long after the device left it, seen in a real household as a phone asleep overnight answering every network sweep for its previous address. Each answer is a confirmed sighting. It used to move the binding back until the real address was confirmed again: the real address was in no policy set for up to 98 s, and the sets and both DNS servers' rules were rewritten twice per sweep.

So any device's confirmed sighting at an address it held before is held in `binding_move_checks` too, while a move to an address it never held still applies at once. `controller/move_verifier.py` resolves it with the same timing:

- The current address no longer answers: the move applies. A real return to an old lease takes about 70-90 s, during which the new address is in no policy set and its traffic is dropped.
- Both answer ARP: the move applies only if the new address answers an ICMP echo, the current one doesn't (`controller/address_probe.py`), and no other device is bound to the new address. Otherwise the binding stays and a `move_dismissed` event is recorded. Nothing in the policy changes.
- Except when another device is bound to the new address, hasn't been confirmed there since, and this device answers there: the address is borrowed. It used to keep the other device's rules, even while the borrower was paused. Now it is quarantined, the parent gets an event, and it goes back to its own device when that is confirmed there.

When a device does change address, arp-worker no longer tells it the gateway's real MAC (`restorationSet()`, `stillIntercepted`). It stays a target under the new address, and that message let it reach the router directly until the next poisoning tick, up to about 3 s, past every filter and any quarantine.

## Devices pages

| Screen | API (`/api/v1`) | Notes |
|---|---|---|
| Devices roster (`DevicesPage.tsx`) | `GET /devices?q=&owner=&page=&per_page=` | Paginated, in name order, searchable by name, maker, MAC, hostname, IP, person and group, filtered by whose they are; also returns the awaiting-login list, spoof quarantine, groups, whole-house pause state and assignment options; devices whose bindings are all off-LAN are hidden |
| Add, import, export | `POST /devices`, `POST /devices/import` (CSV `mac_address,label`, 1 MB), `GET /devices/export.csv` | A typed or imported MAC is trusted (`is_authenticated` default 1) |
| Device page (`DeviceDetailPage.tsx`) | `GET`, `PATCH`, `DELETE /devices/<id>` | Label, assignment (`""`, `ignored`, `user:<id>`, `group:<id>`), `bump_enabled`, `bypass_login` |
| Quick actions | `POST /devices/<id>/bypass-login`, `/dismiss-pending`, `/pause`, `/resume` | |
| Bulk actions | `POST /devices/bulk-assign-group`, `/bulk-ignore`, `/bulk-pause`, `/bulk-resume`, `/bulk-delete` | |
| Group page (`GroupDetailPage.tsx`) | `POST /groups`, `GET`, `DELETE /groups/<id>`, `GET /groups/<id>/domains`, `DELETE /groups/<id>/domains/<domain_id>`, `POST /groups/<id>/devices`, `DELETE /groups/<id>/devices/<device_id>`, `PUT /groups/<id>/bypass-login`, `PUT /groups/<id>/ignored`, `POST /groups/<id>/pause`, `/resume` | Adding a device takes it from its child, filters it again and lets it online |
| Person page (`UserDetailPage.tsx`, `DevicesTab.tsx`) | `GET /users/<id>` | The person's devices, pause state, schedules, sites and shows |
| System > Settings, Many devices at once (`DataSettings.tsx`) | `PUT /settings/device-stale-days`, `POST /devices/cleanup-stale` | Stale cleanup, device import |
| System > Settings, Your home network (`NetworkSettings.tsx`) | `PUT /settings/network`, `POST /settings/network-sweep/run` | `local_network`, sweep, ARP stall detector, masquerade |

The **"New on the network"** card lists devices not ignored, not going online without signing in (device or group), not authenticated and not dismissed (a dismissal lapses once the device has a newer binding sighting or login attempt). Each row is named by its label, the mDNS name or the vendor (`oui_lookup.vendor_for_mac()`, longest IEEE prefix from `common/data/oui_prefixes.tsv`), and says how often a sign-in on it was refused. The roster's chips come from `spa/src/pages/devices/status.ts` `deviceException()`: not filtered, paused, or no internet yet. Endpoint details: [API reference](../dashboard/api.md).

**Stale devices:** `device_stale_days` (empty = off) lists devices whose newest binding is older than that many days; a device never seen at all is never listed. Cleanup is a manual button that deletes exactly the listed rows (`settings_cards.StaleDevicesCard.cleanup()`); a deleted device that comes back is treated as new: its orphaned binding puts it in PREAUTH, and a fresh pending device row is created the next time anything resolves its IP (the portal, or Activity's query-log back-fill every 15 s).

## File map

| Scope | File | Role |
|---|---|---|
| backend | `common/identity.py` | `record_binding()`, held moves, auto-create, `touch_binding_by_ip()` |
| backend | `common/device_identity.py` | IP to device, device to person, log identity |
| backend | `common/policy_class.py` | `classify_device()`, `bump_eligible()`, set names |
| backend | `common/oui_lookup.py`, `common/data/oui_prefixes.tsv` | Vendor names, display only |
| backend | `common/matching.py` | `ip_in_configured_lan()`, grants by person, group or device |
| backend | `controller/discovery.py`, `controller/rtnetlink_listener.py`, `controller/active_scan.py`, `controller/network_sweep.py`, `controller/mdns_lookup.py`, `controller/move_verifier.py`; `dashboard/dns_report_sync.py` | Discovery sources |
| backend | `controller/policy_state.py`, `controller/desired_state.py` | nftables sets and ARP targets |
| backend | `controller/main.py` | Starts every source; off-LAN purge |
| server | `phase3/nftables-manager/internal/nft/knftables_adapter.go`, `unseen.go` | The per-class rules; unseen-sender nudges |
| server | `phase3/arp-worker/` | ARP redirection of the target list ([interception](../server/interception.md)) |
| server | `proxy/sni_helper.py`, `proxy/authz_helper.py` | Identity from `%>a` via `resolve_device()` |
| dashboard | `dashboard/captive_portal_server.py` | Login page on port 3131 |
| dashboard | `dashboard/services/devices.py`, `dashboard/services/groups.py`, `dashboard/services/users.py`, `dashboard/services/pausing.py` | Devices, groups, people, pauses |
| dashboard | `dashboard/services/settings_cards.py` | `local_network`, sweep settings, stale cleanup |
| dashboard | `dashboard/webapi/devices.py`, `groups.py`, `users.py`, `settings.py` | API routes |
| frontend | `spa/src/pages/devices/` (`DevicesPage.tsx`, `NewDevicesCard.tsx`, `AllDevicesTab.tsx`, `GroupsTab.tsx`, `DeviceDetailPage.tsx`, `GroupDetailPage.tsx`, `AssignmentPicker.tsx`, `status.ts`) | Devices and groups |
| frontend | `spa/src/pages/users/` (`UsersPage.tsx`, `UserDetailPage.tsx`, `DevicesTab.tsx`) | People |
| frontend | `spa/src/pages/settings/DataSettings.tsx`, `NetworkSettings.tsx` | Stale cleanup, import, LAN range, sweep |
| database | `common/db.py` | The tables above, `relink_orphaned_bindings()` |
| database | `common/backup.py` | People, groups and devices backed up; bindings and identity history not; a restore re-links bindings by MAC |
| tests | `tests/test_identity_bindings.py`, `tests/test_device_identity.py`, `tests/test_mac_spoof_guard.py` | Binding rules, resolution, spoof guard |
| tests | `tests/test_policy_class.py`, `tests/test_controller_policy_state.py`, `tests/test_controller_desired_state.py` | Classes, sets, ARP targets |
| tests | `tests/test_controller_discovery.py`, `tests/test_controller_rtnetlink_listener.py`, `tests/test_dns_report_sync.py`, `tests/test_controller_active_scan.py`, `tests/test_controller_network_sweep.py`, `tests/test_controller_mdns_lookup.py`, `tests/test_controller_offlan_purge.py` | Discovery |
| tests | `tests/test_captive_portal_server.py`, `tests/test_api_devices.py`, `tests/test_api_groups.py`, `tests/test_api_users.py`, `tests/test_oui_lookup.py` | Portal and dashboard |
| tests | `spa/src/pages/devices/DevicesPage.test.tsx`, `DevicesPages.test.tsx`, `spa/src/pages/users/*.test.tsx`, `spa/e2e/devices.spec.ts`, `spa/e2e/users.spec.ts` | Frontend |

## Gotchas

- **An auto-discovered device starts unauthenticated; an admin-entered one starts trusted.** Typing a MAC (or importing one) is the vouching act and the only way a device without a browser can get online; don't "fix" `add_device()` to set `is_authenticated = 0`. Guarded by `tests/test_api_devices.py::test_add_trusts_a_typed_mac_and_normalizes_it` and `tests/test_identity_bindings.py::test_new_mac_auto_creates_a_pending_devices_row_and_event`.
- **Only a MAC never seen before is auto-created.** A MAC with any earlier binding stays unlinked, so deleting a device doesn't make it reappear on its own. Guarded by `tests/test_identity_bindings.py::test_an_already_known_unassociated_mac_is_never_retroactively_auto_created`.
- **Unconfirmed neighbour entries never move an address.** The kernel keeps old addresses as STALE and creates STALE entries from any ARP request, forged ones included. Guarded by `tests/test_identity_bindings.py::test_an_unconfirmed_sighting_never_takes_an_ip_from_its_active_holder`.
- **One active binding per IP, enforced inside one transaction.** Two writers racing could otherwise leave two active rows and attribute traffic to the wrong device. Guarded by `tests/test_identity_bindings.py::test_record_binding_never_leaves_two_active_bindings_for_one_ip`.
- **Orphaned bindings must stay in policy.** Every policy query LEFT JOINs from `device_bindings`, so a deleted device's traffic lands in PREAUTH instead of dropping out of interception (unfiltered). Guarded by `tests/test_controller_policy_state.py::test_deleting_a_device_lands_its_orphaned_binding_in_unauthenticated_not_nowhere` and `tests/test_controller_desired_state.py::test_deleting_a_device_does_not_drop_its_active_binding_out_of_scope`.
- **Re-adding or restoring a device must re-link its bindings by MAC.** Otherwise every binding stays orphaned and the whole household lands on the login page. Guarded by `tests/test_api_devices.py::test_add_relinks_a_deleted_devices_bindings` and `tests/test_device_identity.py::test_resolve_device_attaches_an_orphaned_binding_to_a_re_added_device_with_its_mac`.
- **A group's "Not filtered" and "Go online without signing in" are OR-ed with each member's own flag in every policy query.** A query reading only `devices.ignored` or `devices.bypass_login` treats an unfiltered group's devices as filtered. Guarded by `tests/test_policy_class.py::test_group_ignored_is_bypass_even_when_devices_ignored_is_0` and `tests/test_controller_policy_state.py::test_a_device_in_a_skip_login_group_is_authenticated_without_logging_in`.
- **Bump needs authentication, not just the flag.** `bump_eligible()` re-derives the class, so an ignored, paused or not-logged-in device is never redirected to Squid. Guarded by `tests/test_policy_class.py::test_bump_eligible_false_for_preauth_device_even_with_flag_set` and `tests/test_controller_policy_state.py::test_bump_enabled_device_under_an_active_lockout_is_excluded_from_bump`.
- **Going online without signing in is not "Not filtered".** It only skips the login; the device stays filtered by its owner's rules. Guarded by `tests/test_api_devices.py::test_bypass_only_skips_the_login` and `tests/test_policy_class.py::test_bypass_login_is_not_the_same_as_ignored`.
- **A pause belongs to the person and the house, not just the devices that existed.** A paused person's newly logged-in device and a device joining during a whole-house pause are quarantined too, and the portal refuses their login. Guarded by `tests/test_controller_policy_state.py::test_a_paused_users_new_device_is_quarantined_too` and `tests/test_captive_portal_server.py::test_login_is_refused_for_a_paused_kid`.
- **The device that pauses the house stays online.** Otherwise the admin loses the page with the Resume button. Guarded by `tests/test_controller_policy_state.py::test_the_device_that_paused_the_house_stays_online`.
- **"Resume everything" also lifts every individual pause.** `resume_all()` clears all `quarantined_at` and every person's `paused_at`, not only the whole-house pause. No guarding test.
- **Devices that aren't filtered can't be paused.** BYPASS outranks QUARANTINE, so the pause routes refuse instead of reporting a pause that does nothing. Guarded by `tests/test_api_devices.py::test_pause_is_refused_for_ignored_and_ignore_mode_group_devices`.
- **The portal login never sets a person on a device in a group.** `user_id` and `group_id` are exclusive, and setting both made the login crash. Guarded by `tests/test_captive_portal_server.py::test_a_group_assigned_device_logging_in_does_not_crash`.
- **Off-LAN and other-interface neighbours must never become devices.** Docker bridge addresses would otherwise appear as unauthenticated devices whose forwarded traffic is dropped. Guarded by `tests/test_identity_bindings.py::test_record_binding_ignores_an_off_lan_ip` and `tests/test_controller_discovery.py::test_parse_with_lan_iface_skips_other_interfaces`.
- **An empty `local_network` turns every LAN check off,** including the Squid helpers' `outside_lan` denial and unseen-sender detection. Guarded by `tests/test_identity_bindings.py::test_record_binding_records_everything_when_local_network_is_unset`.
- **Vendor names and mDNS hostnames are hints for a human only.** Never auto-associate, merge or label a device from them. No guarding test; `common/oui_lookup.py` and the `device_bindings.hostname` schema comment state the rule.
- **A device that changes IP briefly gets only the household-wide DNS rules.** Per-device rules name IPs; the new address is covered once discovery records it (seconds, with unseen-sender detection) and the next DNS policy is written (up to about 11 s). Guarded by `tests/test_identity_bindings.py::test_a_device_move_is_shown_on_the_events_page` (the move is at least visible).
