# Squid helpers

How Squid's two `external_acl_type` helpers decide: the line protocol, the pre-decryption (SNI) decision in `proxy/sni_helper.py`, the HTTP-layer decision in `proxy/authz_helper.py`, what they log, and how they behave under load and failure. Read it before changing any proxy decision or adding a check.

**Source:** `proxy/sni_helper.py`, `proxy/authz_helper.py`, `common/squid_helper.py`, `common/logging_util.py`, `common/device_identity.py`, `common/matching.py`, `common/destination_check.py`, `common/cr_urls.py`, `common/series_resolve.py`, `common/cr_api.py`, `common/yt_policy.py`, `common/yt_urls.py`, `common/yt_api.py`
**Related:** [Squid proxy container](../server/proxy.md), [sni-router](../server/sni-router.md), [Common library](common-library.md), [Backend overview](overview.md), [Crunchyroll](../features/crunchyroll.md), [YouTube](../features/youtube.md)

## At a glance

- Two scripts in the proxy image at `/opt/optigate/`, started by Squid as needed: `sni_helper.py` in four modes (`trusted`, `bump`, `splice`, `block_page`, up to 10 processes each) and `authz_helper.py` (up to 20).
- Only devices in nftables' `bump_v4` set reach Squid at all. Their HTTPS goes through sni-router, which relays only SNIs matching a `bump` or `splice` domain (plus known ECH placeholders); their plain HTTP is redirected straight to Squid's port 3129.
- `sni_helper.py` decides once per TLS connection, before decryption, from the client IP and the SNI. `authz_helper.py` decides every decrypted request of a bumped connection and every plain-HTTP request, from the client IP, host, path, real destination and Referer.
- Identity is the source IP: `device_identity.resolve_device()` (active `device_bindings` row to `devices` row), then `resolve_user_for_device()`. There is no login at this layer.
- No cached verdicts: `ttl=0 negative_ttl=0`, and every call reads SQLite.
- Fail closed: a malformed line, an exception, an unknown device, an unrecognized guarded URL or a failed lookup denies. Unconfigured domains are deliberately allowed, matching the DNS tier.
- Each handler returns a `Decision`: the verdict plus the `access_log` rows that record it. Squid is answered first; the rows are then queued and written in batches by the helper process's `AccessLogWriter`, deduplicated over five minutes; some allows are never logged.
- Network calls happen only in `authz_helper.py`: DNS for the plain-HTTP destination check, Crunchyroll's CMS API on a cache miss, YouTube's Data API for an uncached embedded video.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change the pre-decryption decision | `proxy/sni_helper.py` handlers | `tests/test_helpers_protocol.py` (`test_sni_*`), this doc |
| Add an SNI mode | `sni_helper.HANDLERS` plus a new `external_acl_type`, `acl` and `ssl_bump` line in `proxy/squid.conf.template` | `tests/test_squid_conf_regressions.py::test_sni_helper_field_count_matches_squid_conf_template` (its mode list), `controller/sni_router_sync.py` if the mode needs connections relayed, [proxy.md](../server/proxy.md) |
| Change the HTTP-layer order | `authz_helper.decide()` | `tests/test_helpers_protocol.py` (`test_authz_*`), this doc |
| Pass Squid a new field | the `authz_check` FORMAT in `proxy/squid.conf.template`, the field count in `authz_helper.main()`, a defaulted parameter before `_data` | `tests/test_squid_conf_regressions.py::test_authz_helper_field_count_matches_squid_conf_template` |
| Crunchyroll show gating | `authz_helper._decide_crunchyroll()`, `common/cr_urls.py`, `common/series_resolve.py` | `tests/test_cr_urls.py`, `tests/test_series_resolve.py`, `defaults/seed_defaults.py` `CRUNCHYROLL_PATHS` |
| Whether a person is managed by Crunchyroll at all | `integration_registry.enabled_for_user()` in `authz_helper.decide()`, before `_decide_crunchyroll()`: off for that person means allowed, unchecked and unlogged | `tests/test_helpers_protocol.py::test_authz_crunchyroll_does_not_check_a_person_it_is_switched_off_for`, [Crunchyroll](../features/crunchyroll.md) |
| YouTube embed gating | `authz_helper._decide_youtube()`, `common/yt_urls.py`, `common/yt_policy.py` | `tests/test_authz_youtube.py`, [YouTube](../features/youtube.md) |
| Plain-HTTP destination check | `common/destination_check.py` | `tests/test_destination_check.py`, `dns_nameservers` in `proxy/squid.conf.template`, `BOX_RESOLVER` in `common/dns_layout.py` |
| Add or rename a logged reason | the `log_access()` call | `dashboard/services/report.py` `ACCESS_LOG_REASON_LABELS` / `UNAPPROVABLE_REASONS`, `spa/src/i18n/locales/en/report.json`, the "Access-log reason values" table in [schema](../database/schema.md) |
| Dedupe rules | `common/logging_util.py` | `tests/test_logging_dedupe.py` |

## The helper protocol

Implemented once in `common/squid_helper.run()`; each script's `main()` calls it with its field count and handler.

- **One request per line.** Fields are separated by spaces and percent-encoded by Squid; `run()` splits on whitespace and decodes each field with `urllib.parse.unquote()`. Squid leaves a `%` already in the address as it is, so the decoded `%PATH` is not always what the site is sent: `/a%3f/../b` reads as `/a?/../b`. Each field is a `squid_helper.Field`, the decoded text with what Squid wrote in `.raw`. A check that goes by an address's exact form must judge `.raw`, and refuse a value without one. A value Squid doesn't have arrives as `-` (for example a missing Referer).
- **A trailing `%DATA` field.** Squid appends `%DATA` to every helper line unless the FORMAT already contains it, and no ACL here passes a static argument, so it is always `-`. Both FORMATs declare it explicitly, it is counted in the field count, and every handler ends with an unused `_data: str = "-"` parameter.
- **No channel IDs.** No `concurrency=` option is set, so lines carry no channel-ID prefix and each process answers one request at a time, in order.
- **Replies are a bare `OK` or `ERR`**, one per line, flushed immediately. No `key=value` pairs (`message=`, `tag=`, `user=`) and no `BH` are ever sent.
- **A wrong field count is `ERR`** without calling the handler.
- **A handler exception is `ERR`.** `run()` prints `<name> error: <exception>` to stderr (Squid's `cache.log`) and keeps reading; one bad line never kills the process.
- **One connection per process.** `run()` opens one `db.get_conn()` and reuses it for every line. It never runs `db.init_db()`: `proxy/entrypoint.sh` does that once before Squid starts.

| Helper | Field count | Fields, in order | Handler signature |
|---|---|---|---|
| `sni_helper.py <mode>` | 3 | `%>a` client IP, `%ssl::>sni` TLS SNI, `%DATA` | `handle_<mode>(conn, client_ip, sni, _data="-")` |
| `authz_helper.py` | 8 | `%>a` client IP, `%DST` requested host (may carry `:port`), `%PATH` path plus query, `%>la` / `%>lp` the address and port the device really connected to, `%{Referer}>h` Referer, `%METHOD` request method, `%DATA` | `decide(conn, client_ip, dst, path, local_ip="-", local_port="-", referer="-", method="-", _data="-")` |

sni-router preserves the device's source address on its relay to Squid, so `%>a` is the device's IP for HTTPS as well as plain HTTP. An absent SNI arrives as `-` and matches no domain.

## How Squid uses the answers

The full configuration is in [proxy.md](../server/proxy.md); what matters here:

| `external_acl_type` | ACL | Helper | Used by |
|---|---|---|---|
| `sni_trusted_check` | `sni_trusted` | `sni_helper.py trusted` | `ssl_bump splice step2 sni_trusted mark_spliced` |
| `sni_bump_check` | `sni_bump` | `sni_helper.py bump` | `ssl_bump bump step2 sni_bump` |
| `sni_splice_check` | `sni_splice_allowed` | `sni_helper.py splice` | `ssl_bump splice step2 sni_splice_allowed mark_spliced` |
| `sni_block_page_check` | `sni_show_block_page` | `sni_helper.py block_page` | `ssl_bump bump step2 sni_show_block_page` |
| `authz_check` | `authz_allowed` | `authz_helper.py` | `http_access allow authz_allowed` |

- Every line has `ttl=0 negative_ttl=0`; the SNI pools have `children-max=10` and a `queue-size` too large to fill (Squid splices a connection whose check doesn't fit), `authz_check` has `children-max=20`.
- The `ssl_bump` rules are tried in the order above after `ssl_bump peek step1`; the first `OK` wins and `ERR` moves on to the next rule. After all four, `ssl_bump terminate step2 all` closes the connection without decrypting it.
- `http_access`: `deny manager` (Squid's status pages), then `allow localhost` (local requests never reach `authz_check`), the CONNECT rules for the tunnel phase (a spliced connection passes only with the mark its `ssl_bump` rule set), then `allow authz_allowed`, then `deny all`. An `ERR` from `authz_helper.py` is therefore a denial; when `DASHBOARD_URL` is set, `proxy/entrypoint.sh` appends a `deny_info` line that sends the browser to the dashboard's `/blocked` page.

## Identity resolution

Both helpers resolve identity the same way, and only after the LAN check:

1. **LAN check.** `matching.ip_in_configured_lan()` against the `local_network` setting (space-separated CIDRs; empty disables the check). Outside the LAN is denied as `outside_lan`. It runs first because `identity.record_binding()` never records an off-LAN address, so such a client would otherwise look merely unknown.
2. **Device.** `device_identity.resolve_device(conn, client_ip)`: the device on the newest active binding for the IP, whether or not it is assigned to anyone. An orphaned active binding (its device was deleted) is healed on the spot by creating or re-attaching a `devices` row. `None` means unknown.
3. **User.** `device_identity.resolve_user_for_device()`: the device's user, or `None` for a group-assigned or unassigned device. A device without a user is still an identity: group and device grants apply to it.
4. **Log fields.** `device_identity.log_identity_fields()`: the user's id and username; else the device's label (or MAC) as the username with its `device_id`; else `(unauthenticated)`.

## SNI decision (sni_helper.py)

One script, four modes selected by its single argument (`HANDLERS`). Each calls `matching.find_domain(conn, sni)`: the first `domains` row, by `id`, whose anchored suffix pattern matches.

| Mode | Returns `OK` when | Checks identity | Logs |
|---|---|---|---|
| `trusted` | the domain's mode is `trusted` | no | never |
| `bump` | the domain's mode is `bump`; for an integration's own site, also that the device's person is switched on for it | no (the HTTP layer checks every request); yes for an integration's own site | never |
| `splice` | see the steps below | yes | every decision |
| `block_page` | the `block_page_mode` setting is exactly `redirect` (default `terminate`) | no | never |

`handle_splice()` step by step:

1. The domain exists but its mode isn't `splice`: `ERR`, unlogged. Only reachable if the mode changed between two rule evaluations of the same connection. Exception: an integration's own site (registry `Site`, `integration_registry.by_domain_pattern()`), which `handle_bump()` decrypts only for its switched-on people. For any other device it continues to step 2, and after step 3 it is allowed as `unconfigured_domain` (passed untouched). A device whose person *is* switched on is refused (`domain_not_assigned`), so a switch flipped between the two checks never lets it through undecrypted.
2. Client outside the LAN: log `outside_lan`, `ERR`.
3. No device for the IP: log `not_authenticated`, `ERR`.
4. No `domains` row: log `unconfigured_domain` (allowed), `OK`. Unconfigured domains are allowed at the DNS tier too, so enabling SSL-Bump on a device must not turn its whole traffic into allow-list-only.
5. Otherwise `matching.device_domain_reason()`: `global_domain`, `user_domain`, `group_domain` or `device_domain` logs as allowed and returns `OK`; no grant logs `domain_not_assigned` and returns `ERR`.

What each kind of connection gets:

| Connection | Result |
|---|---|
| SNI matches a `trusted` domain | spliced, unchecked, unlogged |
| SNI matches a `bump` domain | decrypted; `authz_helper.py` decides each request |
| SNI matches an integration's own site, device's person switched on for it | decrypted; that integration's check decides each request |
| SNI matches an integration's own site, any other known LAN device | spliced, logged `unconfigured_domain` |
| `splice` domain, known LAN device with a grant | spliced, logged with the grant reason |
| no domain row, known LAN device | spliced, logged `unconfigured_domain` |
| anything else reaching `handle_splice()`: off-LAN, unknown device, or a `splice` domain without a grant | logged by `handle_splice()`; then with `block_page_mode = terminate` closed by the terminate rule, with `redirect` decrypted so `authz_helper.py` can deny it with a page (renders cleanly only on a device that trusts the OptiGate CA) |

Because sni-router relays only `bump` and `splice` SNIs (and ECH placeholders), a `trusted` domain or an unconfigured one reaches these rules only when its SNI also matches a relayed pattern, or while sni-router's list lags the database ([sni-router](../server/sni-router.md)). A `splice` log row from this layer never has a path: nothing is decrypted.

## HTTP-layer decision (authz_helper.py)

While an integration uses a site the parent has a rule for, that rule decides for everyone the integration isn't on for, in both helpers (`site_grants.SiteGrants`, `_decide_by_own_rule()`). A site belongs to an integration only while the integration's own row is there (`SiteGrants.integration()`): while it is off, a parent's rule for the same site is an ordinary rule.

`decide()` sees every request on a bumped connection, every request on a connection bumped only to show the block page, and every plain-HTTP request from a `bump_v4` device whatever its domain's mode.

```text
request ─▶ LAN check ──fail──▶ deny  outside_lan
             │
             ▼
           device for IP? ──none──▶ deny (unlogged)
             │
             ▼
           TLS connection's SNI isn't the Host? ──yes──▶ deny  address_mismatch
             │
             ▼
           plain HTTP (port not 443, address known)?
             └─yes─▶ destination_check ──mismatch / unverified──▶ deny  address_mismatch / address_unverified
             │
             ▼
           find_domain(host)
             ├─ none ─────────▶ allow  unconfigured_domain
             ├─ trusted ──────▶ allow (unlogged)
             ├─ splice ───────▶ device_domain_reason ──▶ allow <grant> / deny domain_not_assigned
             └─ bump ─────────▶ device_domain_reason ──none──▶ deny domain_not_assigned
                                  │
                                  ├─ host is www.youtube-nocookie.com ──▶ YouTube check
                                  ├─ domain kind crunchyroll ──▶ no user: deny show_requires_user
                                  │                              else Crunchyroll check
                                  └─ otherwise: path rules ──▶ allow <grant> / deny path_not_allowed
```

Step details:

1. **Host.** `_split_host_port(dst)` drops a `:port` (and the brackets around an IPv6 literal); an empty path becomes `/`.
2. **LAN and device** as in [Identity resolution](#identity-resolution). An unknown device is denied without a log row.
2b. **Host names the connection's site.** `sni` (`%ssl::>sni`) is the name the decrypted request's TLS connection was opened to, `-` for plain HTTP. Squid checks the server certificate against the SNI, never the Host header, and sends the request down that connection, so a Host that isn't the SNI (case and a trailing dot ignored) is denied `address_mismatch`. Otherwise one hand-made request on a bump-mode site would be judged as another name, skipping its path rules and Crunchyroll's show check. Browsers never send one: Squid speaks HTTP/1.1 to them. Test: `tests/test_authz_host_sni.py`.
3. **Destination check.** Runs only when `local_ip` is known and `local_port` is neither `443` nor `-`, that is, for plain HTTP. Squid runs with `host_verify_strict off`, so a request could name an allowed site in its Host header while connecting elsewhere (a hosts-file entry, a hand-made request). `_DESTINATIONS.check(host, local_ip, destination_check.LOOKUPS)` must find the destination among the host's addresses, asked of Technitium's box listener (`127.0.0.153:53`, the cache the device's own lookup filled); each address is remembered for 30 minutes; LAN and IPv6 destinations are exempt. Over HTTPS, Squid checks the server certificate against the SNI instead, and step 2b ties the Host to the SNI.
4. **Domain lookup** with `matching.find_domain()`. No row: allowed, `unconfigured_domain`. `trusted`: allowed, unlogged. `splice` (reached over plain HTTP, or on a block-page bump): the same grant check as `handle_splice()`, logged with the path, no path rules.
5. **Bump-mode grant.** `device_domain_reason()` must return a grant, else `domain_not_assigned`.
6. **An integration's decrypted host**, its embedded player's or its own site's (`SiteGrants.integration_at(hostname, domain)` names an integration): that integration's check from `_HOST_DECISIONS`, which decides every request to the host (no path rules apply); YouTube's is `_decide_youtube()`, below; an integration folder's is its `proxy.decide()` ([integration folders](../architecture/integration-folders.md)). A registered player or site with no check is denied. Routed by hostname; the host's domain row stays `kind='generic'`. Every integration with an `Embed` or a `Site` must have an entry (`tests/test_authz_youtube.py::test_every_embedded_player_in_the_registry_has_a_check_and_requests_reach_it`).
7. **Crunchyroll** (`domains.kind = 'crunchyroll'`): without a user, deny `show_requires_user` (`user_shows` exists per user only); otherwise `_decide_crunchyroll()`, below.
8. **Generic bump domain: path rules.** First `sent_path.SentPath.of(path)`: a path that isn't a `Field`, or that has a dot segment in any reading (decoded until nothing changes, a backslash as a slash), is denied `path_hidden`. Then `_path_allowed_or_bare_root()`: a domain with no `domain_paths` rows allows only `/`; a domain with rules allows a path when any rule matches (`matching.path_allowed()`, `re.search`, case-insensitive, 0.5 s timeout). Allowed rows carry the grant reason; a miss is `path_not_allowed`.

### Crunchyroll check

`_decide_crunchyroll()` builds `https://<host><path>` and classifies it with `cr_urls.classify()`. The shapes and the path rules read the decoded path, so one that could be read as another is made `BLOCKED_SHAPE` first (`common/sent_path.py`): not a `Field`, a dot segment in any reading, or, for `OTHER` only, a backslash, `;`, control character, encoded `?` or `#`, or anything encoded twice.

| Kind | Outcome |
|---|---|
| `CMS_OBJECTS` (objects, series metadata, season episode lists) | allowed, unlogged |
| `SERIES_PAGE`, `UP_NEXT` | allowed, unlogged: browsing and discovery need no approval |
| `BLOCKED_SHAPE` | denied, `blocked_shape` |
| `OTHER` | the domain's path rules (`_path_allowed_or_bare_root()`): allowed unlogged, or denied `path_not_allowed` |
| `WATCH_PAGE`, `PLAYBACK` | the show-resolution chain below |

Show-resolution chain for `WATCH_PAGE` and `PLAYBACK`:

1. `series_resolve.resolve_series_ids(conn, ids)` answers from `series_cache` (positive 30 days, negative 1 hour).
2. Misses go to `cr_api.SeriesResolver.resolve()`: an anonymous token from `/auth/v1/token`, then one GET of `/content/v2/cms/objects/<ids>`; a 401 retries once with a fresh token. Answers are cached.
3. If the API fails, an expired positive cache row is served; any id without positive history makes the whole call `None`, and the request is denied `resolution_failed`.
4. Each id's series is checked with `matching.user_has_show()`. One row per id: `show_approved` or `show_not_approved`, with `series_id` and, when any user has the show approved, its `series_name` (otherwise Activity page or the Kids Dashboard fills the name in later). Every row carries the device's id. The request is allowed only if every id is approved.

These rows carry `user_id`, but `_decide_crunchyroll()` doesn't pass `device_id`, so they have none.

### YouTube check

`_decide_youtube()` gates only people switched on for the integration (`yt_policy.effective_stage()` is `curated`: household switch `yt_enabled` on and the device's user switched on). For anyone else, or with the switch off, every request to the embed host is allowed and unlogged, so embedded videos on other websites keep working on bump devices.

For a switched-on person, a path that could be read as another one (`SentPath.has_dot_segment()`) is denied, `yt_blocked_shape`. Then, by `yt_urls.classify(path.raw)`, the address as YouTube is sent it:

| Request class | Outcome |
|---|---|
| `STATIC`, `PLAYER_API` | allowed, unlogged (player code, pings; `PLAYER_API` carries ids only in the POST body) |
| `STATS` | always allowed; each id that `yt_policy.decide_video()` (cache only, no quota) doesn't allow is logged as allowed with `yt_unapproved_play`: detection of what is really playing |
| `EMBED_PAGE` | the Referer's origin must be a Watch-page origin (`watch_origin.watch_origins()`: `https://<optigate hostname>`, no port), else denied `yt_bad_referer`, with one stderr line (Squid's `cache.log`) naming the device, the video and `watch_origin.describe_referer()`: the Referer's scheme and host only, or `absent` / `malformed`; then `yt_policy.decide_video(..., resolver=yt_api.resolve_video)`, logged with its reason |
| `EMBED_OTHER`, `OTHER` | denied, `yt_blocked_shape` |

Restricted Mode: an `EMBED_PAGE` past the Referer gate whose `local_ip` (the address the device connected to) is one of `yt_restricted.ADDRESSES` gets a second row, `yt_restricted_mode`, with the video's own verdict and a stderr line. It never changes the verdict. `main()` starts the address lookup when the helper starts.

`decide_video()` order and reasons are in [common-library.md](common-library.md#yt_policy). An uncached video costs one Data API unit through `yt_api.resolve_video()`; any lookup failure (quota, network, no key) denies with `yt_resolution_failed`. Rows carry the video id in `series_id` and its title in `series_name`.

## Reasons the helpers log

The canonical list of every `access_log.reason` value, including those written by the dashboard, is the "Access-log reason values" table in [schema](../database/schema.md). The ones these helpers write:

| Reason | Allowed | Written by | When |
|---|---|---|---|
| `outside_lan` | no | both | client IP outside `local_network` |
| `not_authenticated` | no | `handle_splice()` | no active binding for the client IP |
| `unconfigured_domain` | yes | `handle_splice()`, `decide()` | no `domains` row matches |
| `global_domain`, `user_domain`, `group_domain`, `device_domain` | yes | `handle_splice()`, `decide()` | the grant that allowed it |
| `domain_not_assigned` | no | `handle_splice()`, `decide()` | no grant on any axis |
| `address_mismatch`, `address_unverified` | no | `decide()` | plain HTTP to an address that isn't the host's, a decrypted request whose Host isn't its connection's SNI, or no resolver answered |
| `path_not_allowed` | no | `decide()`, `_decide_crunchyroll()` | no path rule matched (or no rules and not `/`) |
| `show_requires_user` | no | `decide()` | Crunchyroll on a device without a user |
| `path_hidden` | no | `decide()` | a generic bump domain's path that could be read as another one |
| `blocked_shape` | no | `_decide_crunchyroll()` | guarded URL in an unrecognized shape, or a path that could be read as another one |
| `resolution_failed` | no | `_decide_crunchyroll()` | no usable series resolution |
| `show_approved`, `show_not_approved` | yes / no | `_decide_crunchyroll()` | per object id |
| `yt_bad_referer` | no | `_decide_youtube()` | embed not opened from the Watch page |
| `yt_blocked_shape` | no | `_decide_youtube()`, `decide_video()` | embed form that could play other videos, or a malformed id |
| `yt_unapproved_play` | yes | `_decide_youtube()` | playback stats for an unapproved video |
| `yt_restricted_mode` | the video's | `_decide_youtube()` | the embed page arrived at YouTube's Restricted Mode address |
| `yt_video_approved`, `yt_channel_approved` | yes | `decide_video()` | direct or channel approval |
| `yt_not_approved`, `yt_short_not_included`, `yt_video_not_included`, `yt_live_not_included`, `yt_blocked_by_parent`, `yt_resolution_failed` | no | `decide_video()` | see [common-library.md](common-library.md#yt_policy) |

## Decision logging

- **One writer.** Every row is an `AccessLogEntry` in the handler's `Decision`, written by `logging_util.write_access()` on the writer thread, with `user_id`, `username`, `domain`, `path` (`None` at the SNI layer), `allowed`, `reason`, `device_id` (missing on the Crunchyroll rows, see above) and `ip_address` (the raw client IP, kept even when no device resolved).
- **Five-minute dedupe.** A row is skipped when one with the same `username`, `domain`, `allowed`, `series_id` and path (query string removed) exists within `DEDUPE_WINDOW_SECONDS` (300). The reason, device, IP and series name are not part of the key. A path-less SNI row and a later path-bearing HTTP row are different keys, so the richer row is never hidden.
- **Never changes a verdict, never delays one.** `squid_helper.run()` writes `OK`/`ERR` and flushes before it queues the rows. A held write lock makes the rows wait in the queue (10,000 per helper process; then the oldest are dropped and counted on the Health page), not the connection. A helper also skips a repeat of a key it logged itself in the last five minutes without asking the database.
- **Not logged:** `trusted` domains at either layer; `bump` and `block_page` SNI answers; unknown devices at the HTTP layer; Crunchyroll metadata, series pages, up-next and allowed `OTHER` paths; the YouTube player's own requests, stats for approved videos, and everything for people not switched on.
- **Readers:** Activity page (labels in `dashboard/services/report.py`), and the `/blocked` page, which shows the newest denial for the requesting IP from the last 30 seconds, or an older one at the same host that can be asked for ([routes](../dashboard/routes.md#public-routes)).

## Performance and failure behavior

| Situation | Behavior |
|---|---|
| Normal request | a few indexed SQLite reads, plus `find_domain()`, which tests every `domains` row's compiled regex in Python; an SNI decision for a `splice` domain runs it in up to three pools (`trusted`, `bump`, `splice`) |
| A request needs the network | that child blocks: destination check up to 1.5 s (Technitium's box listener); a Crunchyroll lookup up to 5 s, plus 5 s for a token; a YouTube lookup up to 5 s plus a 3 s Shorts probe. Squid sends other requests to other children of the same pool |
| Pathological admin regex | each domain or path search stops after 0.5 s (`SIGALRM`) and counts as no match |
| Database busy | each connection waits up to 5 s (`busy_timeout`); a lock while logging drops the row; a lock on any other write (the device self-heal, the series cache) raises, so that request gets `ERR` |
| Crunchyroll API down | already-resolved shows keep working from cache, even past expiry; new ids are denied `resolution_failed`; the error is kept in the `cr_resolver_last_error` setting |
| YouTube API down, out of quota or unconfigured | cached videos decide normally; an uncached embed is denied `yt_resolution_failed` |
| No DNS answer for a plain-HTTP host | denied `address_unverified` |
| Exception in a handler | `ERR`, one stderr line in `cache.log`, the process keeps serving |
| A helper script fails to import (syntax error, missing module, a 3.12-only construct) | every child of that pool dies as Squid starts it; see `cache.log` |
| Dashboard edit | applies to the next helper call; nothing to reload |

## Adding a check

For a check at the HTTP layer:

1. Decide where it belongs in `decide()`: after the device is known, and after `device_domain_reason()` if the domain's own grant should still gate it (the YouTube and Crunchyroll checks are placed there).
2. Put URL classification in a pure module in `common/` (no I/O, an explicit blocked-shape kind for anything guarded but unrecognized) and the policy in a module that takes `conn` and the device row and returns `(allowed, reason)`; inject any network lookup as a callable.
3. Return a `Decision` whose `AccessLogEntry` records the outcome, with `device_id` and `ip_address`; never write to `access_log` from a handler; give each outcome its own reason and register it (see [Where to change things](#where-to-change-things)).
4. Deny on malformed input, timeouts and lookup failures; cache lookups in SQLite, not in the process, so every child and the dashboard agree.
5. If the check needs a new Squid field: add the format code before `%DATA` in the `authz_check` FORMAT, raise `authz_helper.FIELD_COUNT`, and add a parameter with a `"-"` default before `_data`.
6. Test it through `decide()` with the `conn` fixture (see `tests/test_helpers_protocol.py` and `tests/test_authz_youtube.py`), and the pure module directly.

For a new decision before decryption: add a `handle_<mode>(conn, client_ip, sni, _data="-")` and a `HANDLERS` entry, an `external_acl_type sni_<mode>_check` line with FORMAT `%>a %ssl::>sni %DATA`, an `acl`, and an `ssl_bump` rule at the right position (first match wins), and add the mode to `test_sni_helper_field_count_matches_squid_conf_template`. If the connections it needs aren't `bump` or `splice` domains, sni-router won't relay them to Squid until `controller/sni_router_sync.py` pushes them ([sni-router](../server/sni-router.md)).

## Gotchas

- **The field count must include `%DATA`.** Squid sends `%DATA` on every helper line whether or not the FORMAT names it, so a helper receives one field more than the FORMAT's other macros; the FORMATs declare it explicitly to make that visible. A count that misses it makes the helper answer `ERR` to every line, and every connection falls through to the terminate rule. Guards: `tests/test_squid_conf_regressions.py::test_sni_helper_field_count_matches_squid_conf_template`, `test_authz_helper_field_count_matches_squid_conf_template`.
- **`http_access allow CONNECT step2 marked_spliced` must keep `CONNECT`.** Squid's step state doesn't reset after a bump, so a bare `allow step2` would allow the first decrypted request before `authz_allowed` is consulted. Guard: `tests/test_squid_conf_regressions.py::test_step_acls_in_http_access_are_qualified_with_connect`.
- **The final `ssl_bump` rule must stay `terminate`.** Under the default `block_page_mode = terminate` it is the only thing that refuses an unassigned `splice` domain; `splice` there would pass it unfiltered. Guard: `tests/test_squid_conf_regressions.py::test_ssl_bump_catchall_is_still_terminate_not_splice`.
- **`block_page_mode` defaults to `terminate`, and anything but the exact string `redirect` terminates.** `proxy/entrypoint.sh` seeds `terminate`; `handle_block_page()` never logs. Guards: `tests/test_helpers_protocol.py::test_sni_handle_block_page_unrecognized_mode_value_denies`, `test_sni_handle_block_page_terminate_does_not_double_log_configured_domain`.
- **The `bump` and `trusted` modes check no identity**, except for an integration's own site. Any device reaching Squid gets a `bump` domain decrypted; authorization happens per request in `authz_helper.py`. An integration's own site is decrypted only for a device whose person it is switched on for (so other people's apps for that service keep working). Guards: `tests/test_helpers_protocol.py::test_sni_handle_bump_true_only_for_bump_mode`, `tests/test_sni_site_decryption.py`.
- **A bump domain with no path rules allows only `/`.** Add `domain_paths` rows for anything else. Guards: `tests/test_helpers_protocol.py::test_authz_generic_bump_domain_no_path_rules_denies_beyond_root`, `test_authz_generic_bump_domain_no_path_rules_still_allows_bare_root`.
- **Unconfigured domains are allowed at both layers.** Squid is a refinement for configured domains, not a stricter gate than DNS. Guards: `tests/test_helpers_protocol.py::test_sni_handle_splice_unconfigured_domain_allowed_and_logged`, `test_authz_unconfigured_domain_allowed`.
- **ECH placeholders are relayed to Squid but have no `domains` row.** sni-router sends `cloudflare-ech.com` to Squid so a regression of the DNS-side ECH strip fails loudly; Squid's own forgery check normally kills such a connection before any helper runs, but if a helper were asked, `handle_splice()` would treat the placeholder as an unconfigured domain and splice it. The real protection is the DNS policy's ECH strip (`controller/dns_rules.py` `EchStripRules`, [controller](controller.md)).
- **Route YouTube by hostname, never by `domains.kind`.** Widening `kind`'s CHECK means rebuilding `domains`, which cascade-deletes every grant; the embed host's row stays `kind='generic'`. Guard: `tests/test_yt_policy.py::test_ensure_embed_domain_creates_then_repairs_the_row`.
- **YouTube stats are never blocked; the embed page load is the gate.** Blocking stats doesn't stop playback, so they only feed `yt_unapproved_play`. Guard: `tests/test_authz_youtube.py::test_stats_for_an_unapproved_video_are_allowed_but_flagged_without_spending_quota`.
- **Crunchyroll browsing is never gated; only watching is.** Series pages, up-next and CMS metadata are allowed for everyone so a kid can find a show and ask for it. Guards: `tests/test_helpers_protocol.py::test_authz_crunchyroll_series_page_always_allowed`, `test_authz_crunchyroll_up_next_always_allowed`.
- **The Crunchyroll path rules are a fallback, never a gate for watching.** A blanket `^/content/v[0-9]+/` or `^/playback/...` rule would allow unrecognized shapes regardless of approval; `db._migrate_locked()` removes those two old rules. Guards: `tests/test_helpers_protocol.py::test_authz_crunchyroll_content_v2_no_longer_blanket_allowed`, `tests/test_db_crunchyroll_paths_migration.py::test_migrate_removes_the_stale_blanket_rules_and_seeds_the_narrow_replacements`.
- **Don't delete an expired positive `series_cache` row before re-resolving.** The stale fallback needs it when the API is down. Guard: `tests/test_series_resolve.py::test_resolver_failure_with_stale_positive_cache_serves_stale`.
- **The destination check applies only to plain HTTP with a known destination.** HTTPS (`local_port` 443) and requests where Squid sent `-` skip it, and an unknown device is denied before any lookup. Guards: `tests/test_helpers_protocol.py::test_authz_https_and_unknown_destinations_skip_the_check`, `test_authz_unknown_devices_are_denied_before_any_lookup`.
- **Keep `destination_check.LOOKUPS` and Squid's `dns_nameservers` on the same resolver.** Both must use the server the devices' DNS uses, or CDN rotation produces false mismatches. Guard: `tests/test_destination_check.py::test_squid_asks_what_the_check_asks`, `::test_the_check_asks_only_technitiums_box_listener`.
- **While Technitium answers the devices, a host that SafeSearch rewrote for the device is denied `address_mismatch` over plain HTTP.** The box's lookup is unfiltered, so it returns the real address, not the SafeSearch one the device connected to ([proxy.md](../server/proxy.md#gotchas)). No test.
- **The helpers run on Debian's Python 3.11 with no third-party packages.** Tests run on 3.12, so a 3.12-only construct passes CI and kills the helpers in production.
