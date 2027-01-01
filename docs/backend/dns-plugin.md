# DNS plugin

The OptiGate DNS App for Technitium DNS Server (`dns-plugin/`): the C# engine that applies the controller's per-device DNS policy to every query a device sends. Read this before changing how a query is decided, what `policy.json` may contain, or the plugin's tests.

**Source:** `dns-plugin/` (`src/OptiGate.Dns.Core/`, `src/OptiGate.Dns.Core/Explain/`, `src/OptiGate.Dns.App/`, `tests/OptiGate.Dns.Core.Tests/`, `tests/OptiGate.Dns.App.Tests/`, `tools/fetch-technitium-refs.sh`), `tests/dns_contract/`, `technitium/Dockerfile`, `technitium/entrypoint.sh`, `.github/workflows/tests.yml` (job `dotnet`)
**Related:** [Backend overview](overview.md) · [Controller](controller.md) · [Testing overview](../testing/overview.md)

## At a glance

- **The engine stands alone.** `OptiGate.Dns.Core` reads `policy.json` and decides queries. It references nothing from Technitium, so it builds and tests anywhere. The parser and the engine (`PolicySnapshot`, `RuleSet`, `PolicyEngine`) open no file and read no clock; the runtime around them (`PolicyStore`, `EventSpool`, `StatusWriter`) does, through a `TimeProvider` that tests set by hand. The Technitium adapter is a separate assembly (`OptiGate.Dns.App`), so the engine never depends on the DNS server.
- **It enforces; it never authorizes.** Who may use what is computed in Python by the controller, which writes `policy.json`. The engine only matches names against the rules it is given.
- **A strict reader.** `PolicySnapshot.Parse` refuses the whole file for a missing key, a wrong type, a client or block-page address that isn't a canonical IPv4 address, an unknown action or query type, a match without exactly one key, a name that isn't lower case without a trailing dot, a key on the wrong action, or a top-level key the schema doesn't have (one used to be ignored). A refused file never replaces the policy in force.
- **One decision order** (below), implemented by `PolicyEngine.Decide`. An engine never changes after it is built: a new policy is a new engine.
- **Regexes run on .NET's `RegexOptions.NonBacktracking`**, which matches in linear time like RE2. A pattern it can't build is skipped and listed in `PolicyEngine.SkippedRegex`.
- **One contract with Python.** `tests/dns_contract/` holds a policy and the decisions the Python reference makes for it; `tests/test_dns_contract.py` and `ContractTests` both check them.
- .NET 10 (pinned by `dns-plugin/global.json`), nullable on, warnings are errors, xUnit v3, package versions in `Directory.Packages.props` with lock files, packages from nuget.org only (`dns-plugin/nuget.config` clears every other feed, whatever a machine's own NuGet settings say).
- **The adapter.** `OptiGate.Dns.App` implements Technitium's blocking, authoritative and query-logger interfaces with Preference 10 (before other apps). It decides before Technitium's cache, so the cache can't leak one device's answer to another.
- **Fails closed.** No policy, no runtime, or any exception in a handler answers SERVFAIL to devices; Technitium alone would resolve the query unfiltered.
- **Files on /config/dns.** `policy.json` is polled every second and swapped in fully built; events go to `events/<unix-nanos>.jsonl` and Activity's lookup counts to `counts/<unix-nanos>.jsonl` every minute; `status.json` is rewritten every 5 s.
- **Probe and watchdog.** The box's TXT query for `optigate-probe.home.arpa` gets `"policy=<version>"` (or `"policy=none"`); the container's entrypoint stops Technitium when the plugin doesn't answer, and the compose healthcheck needs a real version.
- **Explain query.** The box can ask why a client gets its answer: a TXT query for `<name>.<type>.<client>.explain.optigate-probe.home.arpa` gets `PolicyEngine.Explain`'s decision, step and sources as `key=value` strings ([Explain query](#explain-query)). Devices get nothing from it.
- **Licence: GPL-3.0, for `dns-plugin/` only** (`dns-plugin/LICENSE`). The rest of the repository talks to the plugin through files, not by linking, and is not covered.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change the decision order or a step's result | `src/OptiGate.Dns.Core/Engine/PolicyEngine.cs` `Decide` | the Python reference in `tests/dns_contract/build_fixture.py`, then `python tests/dns_contract/build_fixture.py --write`; `PolicyEngineTests`; this doc |
| Add a `policy.json` field | `Policy/PolicySnapshot.cs` and the type that holds it | the writer in `controller/dns_policy.py`; `PolicySnapshotTests`; regenerate the fixture |
| Add a matcher (categories, filter lists, local names, SafeSearch) | a new class, built in the `PolicyEngine` constructor | one step in `Decide`, at its number in the decision order |
| Change the hashed set format or lookup | `Sets/HashedSetFile.cs`, `Sets/NameHash.cs` | `common/hashed_set.py` (same layout and hash); the golden values in `NameHashTests` and `tests/test_hashed_set.py`; the format in [Category sets](#category-sets) below |
| Change the regex engine's options | `Matching/RuleSet.cs` `PatternOptions` | `dashboard/services/patterns.py` (what admins may type) |
| Change which clients count as the box | `Engine/ClientAddress.cs` | `ValueTypeTests` |
| Add a C# test | the matching `*Tests.cs` in `tests/OptiGate.Dns.Core.Tests/` or `tests/OptiGate.Dns.App.Tests/` | nothing in CI: the `dotnet` job runs the solution |
| Change an answer's shape, TTL or tag | `src/OptiGate.Dns.App/ResponseFactory.cs` | `ResponseFactoryTests` |
| Change what a Technitium hook does | `src/OptiGate.Dns.App/App.cs` | `AppTests`; the wiring table below |
| Add an answer step | `src/OptiGate.Dns.App/Answers/`, the list in `PluginRuntime.Start` | the order in [Answer steps](#answer-steps); `AnswerPipelineTests` |
| Change the events or status.json format | `Spool/DnsEvent.cs`, `Status/StatusWriter.cs`, `Status/PluginCounters.cs` | Files on /config/dns below; their readers, `dashboard/dns_report_sync.py` (events) and `common/dns_status.py` (status.json) |
| Change what Activity's traffic figures count | `Status/TrafficCounts.cs`; `Engine/Decision.cs` (`CountsAsBlock`); its calls in `App.cs` (`InsertLog`, `AnswerDeviceAsync`) and the filter-list address and rebinding steps | Files on /config/dns below; the reader `dashboard/dns_report_sync.py` (`CountLine`, `TrafficCounter`); `TrafficCountsTests`, `DecisionTests`, `AppTests` |
| Move to another Technitium version | the `FROM` in `technitium/Dockerfile`, and in `dns-plugin/tools/fetch-technitium-refs.sh` `VERSION`, `ARCHIVE_SHA256` (the checksum technitium.com lists for that release) and the two commits (DnsServer tag `v<version>`, TechnitiumLibrary tag `dns-server-v<version>`), together | `tests/test_technitium_pins.py`; run the script, then the C# tests against the new DLLs; the releases an admin picks on the box need no change here: technitium-builder publishes the App against each (docs/server/technitium.md, "Technitium versions"), and a release whose SDK the App doesn't compile against is refused before any switch |
| Change how a local name is answered | `src/OptiGate.Dns.App/ResponseFactory.cs` `ForAsync` (`LocalTtl`, `MaxLocalHops`) | `LocalAnswerTests`; the Answers table |
| Change the backup resolver | `src/OptiGate.Dns.App/Answers/BackupStep.cs`, `BackupUpstream.cs`; `Policy/BackupResolver.cs`; `common/dns_resolver.py` `BackupResolver` | `BackupStepTests`, `PolicySnapshotTests`, `tests/test_dns_resolver.py`; [Answer steps](#answer-steps) |
| Change the private ranges | `Engine/AnswerAddress.cs` | `AnswerAddressTests`; [DNS filtering](../features/dns-filtering.md#protections) |
| Change what an explanation says or its format | `Engine/PolicyEngine.cs` `Explain`, `Matching/FilterListIndex.cs` `Explain`, `Explain/ExplainAnswer.cs` | `ExplainTests`, `ExplainAnswerTests`, `ExplainQueryTests`; `dashboard/services/dns_explain.py`; [Check a name](../features/check-a-name.md) |

## Layout

```
dns-plugin/
  OptiGate.Dns.sln, global.json, Directory.Build.props, Directory.Packages.props, nuget.config, LICENSE (GPL-3.0)
  src/OptiGate.Dns.Core/
    Policy/    PolicySnapshot (policy.json), PolicyRule, CategoryRule, FilterList, BackupResolver, RuleMatch, RuleAction, SafeSearchPolicy, SafeSearchRewrite, LocalNameEntry, RewriteScope, ClientRefs, JsonFields, PolicyFormatException; PolicyStore (polls and swaps)
    Matching/  RuleSet: exact, suffix and regex indexes; CategoryIndex: category hits; FilterListIndex: filter lists (options, custom answers, $badfilter across lists); CustomAnswer, ClientCondition, AddressCondition: a rules line's rewrite, client and ipaddress values; SafeSearchIndex: exact SafeSearch hosts; LocalNameIndex: local names
    Sets/      NameHash, NameSuffix, QuerySuffixes, HashedSetFile, SetCache, SetReference, HashedSetException, FilterListRule, FilterListRuleKind, FilterListRuleGroup, FilterListRulesFile, RuleModifiers, RuleNames, WrittenAddress
    Engine/    PolicyEngine, Decision, DecisionKind, AnswerRecord, QueryType, QueryTypes, ClientAddress, QueryName, QueryMatches
    Explain/   ExplainQuestion, ExplainAnswer, Explanation, ExplainItem, ExplainSource, ExplainRole, DecisionStep, CategoryHit, FilterListExplanation, RuleSources
    Spool/     DnsEvent, EventSpool (events/), ClientQuota
    Status/    PluginCounters, StatusWriter (status.json), TrafficCounts (counts/)
    IPluginLog, IsoTime
  src/OptiGate.Dns.App/   App, ResponseFactory, PluginRuntime, ServerLog, PluginConfig, dnsApp.config
    Answers/   IAnswerStep, AnswerContext, AnswerPipeline, BackupStep, IBackupUpstream, BackupUpstream, FilterListAddressStep, AaaaFilterStep, RebindingStep
  tools/fetch-technitium-refs.sh   Technitium's DLLs into refs/ (gitignored) for builds outside the image
  tests/OptiGate.Dns.Core.Tests/   one *Tests.cs per area, ContractTests over tests/dns_contract/
  tests/OptiGate.Dns.App.Tests/    ResponseFactoryTests, AppTests, AnswerPipelineTests, FilterListAddressStepTests, against the real Technitium DLLs
```

## The decision order

For one query from client C for name N, type T (`PolicyEngine.Decide`):

1. **Normalize.** N is lower-cased with one trailing dot removed (`QueryName`); C is unmapped from IPv4-mapped IPv6 (`ClientAddress`).
2. **Box.** 0.0.0.0, ::, 127.0.0.0/8 and ::1 are the box: allowed on the bypass path, no filtering at all.
3. **No policy.** Before any policy loads (`PolicyEngine.NoPolicy`), every other client gets SERVFAIL.
4. **Canary.** An `nxdomain` rule that applies to C and matches N gives NXDOMAIN, even when a bypass matches.
5. **Collect** the rules that apply to C (`clients` null, or listing C) and match N: hard (deny), strip (`strip_https`, only for HTTPS), bypass (only when `qtypes` is null or holds T). A suffix rule matches its name and every subdomain, an exact rule only its names, a regex rule what its pattern matches. Categories after the rules: a category hits when an entry covers the name (the name or a parent is in its set, or one of its regexes matches) and that entry's `except` doesn't list the client; a hit is hard, or soft when the category yields to a bypass.
6. **Hard → block.** The block page is shown when any matching deny asks for it and the policy has a `block_page_ip`. The reason is the first matching deny's `report`, first in `rules` order. When every hard match is a category with the same `answer` other than `block`, that answer replaces the block (`Decision.CategoryAnswer`: NXDOMAIN or NODATA, reason `dns_category_deny`, the category, no page); a mix keeps the block.
7. **Soft → block** unless a bypass matches (soft matches come from big categories); the first soft match's `answer` other than `block` replaces the block the same way.
8. **Strip → empty answer** (NOERROR, no records) for HTTPS queries.
9. **Local names.** An exact `local_names` entry for N, else the nearest `*.suffix` entry above N (`LocalNameIndex`; the first entry for a name wins), gives LOCAL with its address or alias target. A deny or the HTTPS strip still wins; the bypass path, filter lists and SafeSearch never see a local name.
10. **Bypass → allowed** on the bypass path: Technitium skips its CNAME re-check for the name, as AdGuard's `@@` did.
11. **Filter lists** (`FilterListIndex.Decide`): each list's set by the name and each parent (exact entries only for the name), less the entries a badfilter entry in any list cancels; then each list's `.rules` lines whose pattern covers the name and whose `dnstype`, `denyallow`, `to` and `client` fit (lines a `$badfilter` line cancels, and lines on answers, left out). A list's custom answer decides first (a response code, then an alias, then the query type's records, then a block-like answer; answers an exception turns off left out; a list whose `own` is false gives only block-like answers unless `rewrite_scope` is `all`): REWRITE (reason `dns_filter_rewrite`, `Records` or an alias `Target`) or a list answer (`Decision.ListAnswer`: BLOCK, NODATA, NXDOMAIN, REFUSED or SERVFAIL, reason `dns_native_filter_deny`). Otherwise precedence across all lists (an important exception, then an important block, then an exception, then a block); a block names the first list holding the winning kind, reason `dns_native_filter_deny`, no block page.
12. **SafeSearch.** On for C when C is in `safesearch.on`, or C isn't in `safesearch.off` and `default` is true (`SafeSearchPolicy.AppliesTo`); then an N equal to one of a rewrite's `hosts` (exact, never a subdomain) gives SAFESEARCH with that rewrite's `cname` as `Target`, whatever T is (`SafeSearchIndex`).
13. Otherwise **allowed** on the normal path.

A deny always beats a bypass and the HTTPS strip.

## The Technitium adapter

| Technitium calls | When | What the plugin does |
|---|---|---|
| `InitializeAsync(dnsServer, config)` | When the app loads, before the DNS listeners open (handlers register only after it returns). Again on `/api/apps/config/set`, on the same instance, while queries flow. | Parses `dnsApp.config`, starts the runtime, or keeps it when nothing changed. A changed directory builds a new runtime, swaps it in, then disposes the old one. |
| `IsAllowedAsync(request, remoteEP)` | Every recursive query, before the cache; and for each CNAME target when the name wasn't allowed | `true` for the box and for an `AllowBypass` decision (skips Technitium's CNAME re-check) |
| `ProcessRequestAsync(request, remoteEP)` (blocking) | When no app's `IsAllowedAsync` said true | The plugin's answer for Block, NoData, NxDomain, ServFail and SafeSearch (awaits `ResponseFactory.ForAsync`; for SafeSearch it looks the target up first); `null` for Allow; SERVFAIL on any exception |
| `IDnsAuthoritativeRequestHandler.ProcessRequestAsync` | Every query that no zone answered, before recursion; for locally served zones such as `home.arpa`, before Technitium answers them itself | The probe's TXT answer for box clients; `null` otherwise |
| `PostProcessAsync` | Every response, before it is sent | Box clients and answers Technitium didn't resolve pass; the rest run the answer steps; no runtime → SERVFAIL for devices |
| `InsertLogAsync` | After each response is sent, on Technitium's single shared "Stats" thread | Enqueues a `resolved` event without blocking |
| `Dispose()` | Unload, update, uninstall, shutdown | Disposes the runtime, flushing queued events |

The box (0.0.0.0, ::, 127.0.0.0/8, ::1) is allowed before anything else; Technitium's own lookups and Squid are never filtered.

## Answers

| Decision | RCODE | Answer | Tag |
|---|---|---|---|
| Block, A | NOERROR | the block page's IPv4, or 0.0.0.0 | null → Blocked |
| Block, AAAA | NOERROR | `::`, or nothing (with SOA) when the block page is shown | null → Blocked |
| Block, other types | NOERROR | nothing, SOA | null → Blocked |
| NoData (HTTPS strip) | NOERROR | nothing, SOA | Authoritative |
| NxDomain | NXDOMAIN | SOA of the parent | null → Blocked |
| ServFail | SERVFAIL | nothing | Authoritative |
| Refused (a filter list's) | REFUSED | nothing | null |
| Rewrite, records | NOERROR | the decision's records (all of the query's type), TTL 10 | Authoritative |
| Rewrite, no record of the type | NOERROR | nothing, SOA | Authoritative |
| Rewrite, alias | as a local alias (`LocalAsync`) | `<name> CNAME <target>` (TTL 60) through the local names, then the target's records from `DirectQueryAsync`; SERVFAIL when the lookup fails | Authoritative |
| SafeSearch, A or AAAA | NOERROR | `<name> CNAME <target>` (TTL min(300, the target's shortest record), at least 1; 10 when the target has no record of the type), then the target's records, looked up with `DirectQueryAsync` as the box | Recursive |
| SafeSearch, other types | NOERROR | nothing, SOA | Authoritative |
| SafeSearch, target lookup failed or timed out | SERVFAIL | nothing | Authoritative |
| Local, address, A | NOERROR | an A record, TTL 60 | Authoritative |
| Local, address, other types | NOERROR | nothing, SOA | Authoritative |
| Local, alias | the target's NOERROR or NXDOMAIN | the CNAME chain (TTL 60) through up to 3 more local names, then the target's records from `DirectQueryAsync`; SERVFAIL for a longer chain, a loop, or a lookup that fails or times out | Authoritative |
| Allow, AllowBypass | — | Technitium resolves | — |
| Probe (box, TXT) | NOERROR | TXT `policy=<version>` or `policy=none`, TTL 0 | Authoritative |
| Explain (box, TXT under `explain.optigate-probe.home.arpa`) | NOERROR | one TXT record of `key=value` strings ([Explain query](#explain-query)), TTL 0 | Authoritative |

TTL 10 everywhere else. No Extended DNS Error is sent, so no list or rule name reaches a device.

## Answer steps

`App.PostProcessAsync` runs `AnswerPipeline`: responses not tagged null, `Recursive` or `Cached` pass unchanged; the box's own answers get only `BackupStep`; the decision for the question is computed at most once, the first time a step needs it (`AnswerContext.Decision`), so an answer no step acts on costs no second decision; each step may return a replacement, which the next step sees; a replacement that ends resolution carries Tag `Blocked` or `Authoritative`, so later steps leave it alone; any exception answers SERVFAIL (logged at most once a minute), because Technitium would otherwise keep the answer from before the step. Steps, in order: `BackupStep`, `FilterListAddressStep`, `AaaaFilterStep`, `RebindingStep` (below). Steps change only answers `ResponseChecks.IsResolved` accepts (Tag null, `Recursive` or `Cached`), so a replacement that ends resolution must carry another tag (`Blocked` or `Authoritative`). `protections` is parsed into `PolicySnapshot.Protections` (`ProtectionSettings`) and read by the answer steps through `PolicyEngine.Protections` and `PolicyEngine.IsDevice()`; `Decide` never reads it.

`BackupStep` (the backup resolver): Technitium has no backup-only forwarder (with several forwarders it asks them all at once, or orders them by speed), so the plugin keeps the backup itself. When the response is a SERVFAIL Technitium resolved or cached (Tag null, `Recursive` or `Cached`; the plugin's own SERVFAIL is tagged `Authoritative` and never retried) and the policy has `backup_resolver` servers, `BackupLookup` asks them the same question over DNS-over-HTTPS (`BackupUpstream`: one `DnsClient` per server list, kept until a policy names other servers, all servers at once, 2 s timeout, 1 retry, Technitium's proxy when set; no name lookup, it connects to the address in brackets). A NOERROR or NXDOMAIN answer replaces the failure (`ResponseFactory.Resolved`: the backup's answer and authority records, Tag `Recursive`), counted as `backup_answered`; anything else (no answer, SERVFAIL, REFUSED) keeps Technitium's SERVFAIL, counted as `backup_failed`. It runs first, so the steps after it examine a backup answer as they would Technitium's. The question was decided before resolution, so a blocked name never reaches the backup; the answer's CNAME targets are decided here, as Technitium re-checks them, and a target that decides `Block`, `NxDomain` or `NoData` gets that decision's answer instead (Tag `Blocked`, counted, reported and logged like the decision's own), except on the bypass path, where Technitium skips the re-check too. It also runs for the box (Squid, the sni-router and the controller resolve through Technitium), which decides as the bypass path. The plugin's own lookups (`DirectQueryAsync`, for SafeSearch targets and local aliases) aren't post-processed, so `ResponseFactory` asks `BackupLookup` itself when one fails. The device has already waited Technitium's client timeout (2 s) when the backup is asked, so a cache here couldn't make a failing lookup quick: answers aren't cached, and every failed lookup asks again. The backup servers (always one of the presets: Quad9, Cloudflare, Google) validate DNSSEC themselves, so the plugin doesn't.

`FilterListAddressStep`: the A and AAAA records' addresses meet each list's address rules (with their `client` and `dnstype` options), the lines with `ipaddress` whose pattern covers the queried name and, as text, its names and regexes (`PolicyEngine.DecideAddresses(client, name, type, addresses)`); only when a list blocks one does it ask for the decision, and it acts on the normal path only (decision Allow or SafeSearch); a block becomes the list's block (`0.0.0.0` / `::`, TTL 10, Tag `Blocked`), counted as `blocked`, with a `dns_native_filter_deny` event naming the list.

`AaaaFilterStep`: with `aaaa_filter` on, for an AAAA question from one of the policy's devices whose resolved answer holds AAAA records, it asks Technitium for the name's A record (`DirectQueryAsync`, as the box: never filtered, usually from the cache). If the A lookup completed (NOERROR or NXDOMAIN) without an A record, the answer is kept; otherwise it becomes NODATA (one SOA, TTL 10, Tag `Authoritative`), counted as `aaaa_filtered`. A failed, dropped or timed-out A lookup withholds the AAAA answer too; any other exception is the pipeline's SERVFAIL.

`RebindingStep`: with `rebinding` on, for an A or AAAA question whose name isn't a local name (decision `Local`) or under an exception (`ProtectionSettings.AllowsPrivateAnswers`), it removes the A and AAAA records whose address is private (`AnswerAddress.IsPrivate`: 0.0.0.0/8, 10/8, 100.64/10, 127/8, 169.254/16, 172.16/12, 192.168/16, 224/4 (multicast), 255.255.255.255, `::`, `::1`, fc00::/7 and fe80::/10 (IPv4-mapped forms included, and NAT64 `64:ff9b::/96` and 6to4 `2002::/16` addresses carrying a listed IPv4 address)). A partial removal keeps the rest of the resolver's response and its Tag (`Clone(answer: …)`); with no address left the answer is the plugin's NODATA tagged `Blocked`. Each changed answer counts `rebinding_blocked` and records a `dns_rebinding_deny` block event (no category or list). It checks the query name, not CNAME targets, and applies on the bypass path too. It looks at the addresses first and asks for the question's decision only when one is private, so an ordinary answer costs no second decision.

## Fail-closed rules

- No policy loaded → SERVFAIL for every device.
- An exception in `IsAllowedAsync` → not allowed (so `ProcessRequestAsync` runs); in `ProcessRequestAsync` → SERVFAIL. Hook failures are logged at most once a minute, with a count of the rest.
- Code that can't load (OptiGate.Dns.Core missing or unloadable) → the same answers. .NET throws that while it compiles a method, before the method's own `try` runs, so each hook in `App` (and `Dispose`) is a guard around a `NoInlining` method that does its work. The guards name only Technitium's types, which the plugin is always built against (the image's release, or technitium-builder's build for each other release), and `ResponseFactory.ServFail`. Their outcomes: not allowed, SERVFAIL (the blocking answer, and every answer after it, the box's included), no probe answer (the watchdog acts), and no event. An answer task that faults later (`ClosedOnFault`) is SERVFAIL too. Logged at most once a minute. Guard: `AppWithoutCoreTests` loads the App with OptiGate.Dns.Core refusing to load. Found by technitium VM step 7: before the guards, a release whose Core DLL was missing answered a device unfiltered in the second before its start-up probe rolled it back.
- A refused `dnsApp.config` at load → no runtime: SERVFAIL for devices, no probe answer, and the watchdog restarts the container, whose entrypoint reinstalls the image's config.
- A refused `policy.json` → the last good policy stays in force and `status.json`'s `policy_error` says why.
- The plugin not loaded → the watchdog stops Technitium (below).
- An exception in an answer step → SERVFAIL.
- A SafeSearch target that can't be resolved → SERVFAIL, counted as `servfail`.
- A decision kind this build can't answer (`Local` before its section) → SERVFAIL.

## Files on /config/dns

- **`policy.json`**: polled every second by modification time and size, parsed, built and swapped in with one write; the first load happens before Technitium opens its listeners.
- **`events/`**: one JSON object per line: `ts`, `client`, `name`, `qtype`, `kind` (`block`, `resolved` or `rewrite`), and for a block its `reason` plus `category` or `list` when set; a `rewrite` (a filter list's custom answer) carries `reason` `dns_filter_rewrite` and `list`. The spool: a queue of 4,096 (a full queue drops and counts), of which one client takes at most 512 between two writes (`ClientQuota`), so one device's flood of lookups only loses its own events, dedupe per client, name and kind for 60 s, each spool's own `pending-<id>.tmp` renamed to `<unix-nanos>.jsonl` every 2 s or at 500 lines, at most 2,000 files. At start a spool renames a pending file a crash left (and a `pending.jsonl` from an earlier release); its own name keeps the spool a reload starts off the replaced one's file. The dashboard deletes what it reads.
- **`counts/`**: Activity's lookup counts, per UTC hour and client, written every minute (and when the plugin stops) through a temporary `pending-<random>.tmp` and a rename to `<unix-nanos>.jsonl`, at most 1,000 lines a file, at most 2,880 files kept. One JSON object per line: `{"kind":"allowed","hour":"2026-10-29T18","client":…,"count":n}` for a client's lookups less its blocks (never below 0); `{"kind":"blocked","hour":…,"client":…,"count":n}` per reason, category and list (`reason`, `category`, `list` when set); `{"kind":"dropped","count":n}` for counts past the 20,000 keys a minute holds. A lookup is counted in `InsertLogAsync` (once per response sent; `IsAllowedAsync` also runs for CNAME re-checks); a block where it is decided: a decision with `Decision.CountsAsBlock` (a `Block`, `NxDomain` or `Refused`, or a `NoData` or `ServFail` that carries a Report reason; the HTTPS-record strip, a `NoData` with none, is an allowed lookup), the filter-list address step, and the rebinding step when it leaves no address. The box is never counted. A failed write keeps the counts for the next minute; a restart loses at most the last minute. The dashboard deletes what it reads.
- **`status.json`**: every 5 s, through a temporary file and a rename: `schema`, `at`, `started_at`, `plugin_version`, `policy_version`, `policy_generated_at`, `policy_error`, `counters`, `sets`, `skipped_regex`, `events_written`, `events_dropped`. `queries` and `bypassed` count `IsAllowedAsync` calls from devices, CNAME re-checks included; the other counters count the answers the plugin gave (`refused`: a filter list's REFUSED answers, after `servfail`; `rewritten`: SafeSearch rewrites and filter lists' custom answers). A list's REFUSED and SERVFAIL answers count as blocks in `counts/`, like its other blocks.

## Health probe and watchdog

- **The probe.** From the box, a TXT query for `optigate-probe.home.arpa` on `DNS_PORT` gets `"policy=<64 hex>"`, or `"policy=none"` before a policy loads. A device asking gets nothing from the plugin.
- **The healthcheck** (compose) needs `policy=` plus 64 hex digits: unhealthy without a policy, by design.
- **The start-up window.** Technitium binds its LAN listener about 1 s before its loopback one, and the probe runs on loopback, so a plugin that fails to load leaves about 1 s of unfiltered answers per start before the watchdog stops it (measured).
- **The watchdog** (`technitium/lib/watchdog.sh`) runs beside the server. At start-up it probes every second for at most 60 s; Technitium loads its apps before opening its listener, so its first answer decides: the plugin's TXT means loaded, any other answer means not loaded. Then it probes every 10 s, and three misses in a row stop the server with the log line `OptiGate DNS plugin isn't answering; stopping Technitium so devices get no DNS rather than unfiltered DNS`: TERM, then KILL after 30 s if the shutdown hangs. The entrypoint exits 1, Docker restarts the container, and the entrypoint reinstalls the plugin.

## Explain query

The box asks why a client gets its answer with a TXT query. Rules → Filters → Check a name and the Kids Dashboard's site check use it ([Check a name](../features/check-a-name.md)).

**Question.** TXT, class IN, `<name>.<type>.<client>.explain.optigate-probe.home.arpa` (`ExplainQuestion`):

- `<name>`: the name to explain, one or more labels, as a device asks it (normalized like any query: lower case, no trailing dot).
- `<type>`: `a`, `aaaa`, `cname`, `mx`, `ptr`, `srv`, `txt`, `https`, `type<n>` for any other wire number (1–65535, no leading zero, never a named type's number), or `other`.
- `<client>`: an IPv4 address with dashes for its dots (`192-168-1-10`, canonical only), or `unknown`: a device OptiGate doesn't know, explained as `255.255.255.255`, which no device has.

**Who gets an answer.** Only the box (0.0.0.0, ::, 127.0.0.0/8, ::1), as for the probe. For any other client the DNS App returns nothing, as for every name under the probe zone, and Technitium answers the name itself.

**Answer.** NOERROR, authoritative, one TXT record with TTL 0 (`ResponseFactory.Explain`), written by the engine in force (`PolicyEngine.Explain`, then `ExplainAnswer.For`). Its character-strings, in this order:

1. `v=1`, `policy=<version>` (`none` before a policy loads), `name=`, `qtype=` (the type's name in upper case, `TYPE<n>`, or `OTHER`), `client=` (the address, or `unknown`).
2. `kind=` (`allow`, `bypass`, `block`, `nodata`, `nxdomain`, `servfail`, `local`, `safesearch`, `refused`, `rewrite`) and `step=` (the decision order's step, 2–4 or 6–13).
3. The decision's own fields, each only when it has one: `reason=`, `block_page=1`, `category=<id>`, `list=<id>`, `a=<address>`, `target=`, and for a filter list's custom answer one `record=<TYPE> <value>` per record.
4. Each item: `item=<role>`, then its source's fields. Roles: `decided` (the first one is where the reason, category or list comes from), `also`, `lifted` (a category hit a bypass lifted), `spared` (a category entry whose exception spares the client), `exception` (the filter-list exception that kept the lists from blocking), `overruled` (a filter-list rule that matched but lost), `safesearch_off` (a SafeSearch host this client isn't rewritten for), `cancelled` (a filter-list rule a `$badfilter` cancelled), `turned_off` (a custom answer an exception turned off), `out_of_scope` (a custom answer from a list that isn't the household's own while `rewrite_scope` is `own`). A `cancelled` or `turned_off` item ends with `by=<list id>`: the list holding the `$badfilter` or the exception. When a custom answer decides, the rules it outranked are `overruled`. Sources:

   | Source | Fields |
   |---|---|
   | `policy.json` rule | `rule=<index in rules>`, `action=` (`deny`, `nxdomain`, `strip_https`, `bypass`), `match=suffix:<name>` / `exact:<the query name>` / `regex:<body>`, `report=`, `block_page=1`, `qtypes=A\|AAAA` |
   | Category entry | `category=<id>`, `entry=` (the name or parent in its set, or the stored pattern), `regex=1` |
   | Filter-list set entry | `list=<id>`, `version=` (of the list's files), `entry=` (the name or parent it was found under), `flags=` (1 exact, 2 allow, 4 important, 8 badfilter) |
   | Filter-list `.rules` line | `list=<id>`, `version=`, `line=` (its line in the `.rules` file; the header is line 1), `text=` (a regex rule without options: its body; any other line: the line without its `badfilter` key) |
   | Local name | `local=` (the entry as `policy.json` writes it, `*.lab.home` for a wildcard) |
   | SafeSearch | `engine=`, `host=` |

5. `truncated=<n>` when more than 24 items matched (`ExplainAnswer.MaxItems`): the items left out.

A value is UTF-8 with every byte outside `!`–`~`, and `%` itself, written as `%XX`, so a string is printable ASCII; a string over 255 bytes continues in strings that start with `+`. A name under `explain.optigate-probe.home.arpa` that isn't a question gets `v=1`, `error=bad_question`; an exception while explaining gets `v=1`, `error=failed` and a line in Technitium's log. An explain query writes no event and counts nothing.

`PolicyEngine.Explain` walks `Decide`'s steps with the same matchers, so its decision is `Decide`'s: `ExplainTests` checks that for every case of the contract fixture. `Decide` itself records nothing, so device queries pay nothing for it.

## Category sets

- **Files.** `/config/dns/sets/category-<id>.hset`, written by the controller before the policy that names them: a 32-byte header (`OGHSET01`, version, count, reserved) and sorted unique 64-bit entries (top 56 bits: the first 7 bytes of SHA-256 over the name; low 8 bits: flags, 0 for categories). The policy's category `version` must equal the header's.
- **Loading.** `PolicyStore` opens every set a policy names through its `SetCache`: memory-mapped read-only, checked for magic, size and order. An unchanged name and version is shared by the next engine. A set only the replaced engine uses is unmapped 10 s after the swap (`PolicyStore.ReleaseDelay`, checked every poll), or at the next swap if that comes first, so a set the household stopped using never lingers. A missing set, or one with another version, refuses the policy (`PolicyError`), and the store reads `policy.json` again every second until it loads.
- **Lookup.** The name and each parent are hashed once per query (`QuerySuffixes`, shared with the filter lists' step 11), only when a category or filter list needs them; each category is a binary search per candidate, then its regexes. The key `except` uses is the matched name for a set entry and the stored pattern without backslashes for a regex entry.
- **Memory.** 8 bytes per entry, in the page cache (shared and evictable).
- **status.json** lists each loaded set as `{"name": "category-<id>", "entries": <count>, "version": <version>}`.
- **Answers.** Each policy category carries `answer` (`block`, `nxdomain` or `nodata`; `CategoryRule.Answer`): a blocked service whose entries all ask for NXDOMAIN or an empty answer ([Blocked services](../features/blocked-services.md#category-answers)). The key is required; another value, or `block_page` true with an answer other than `block`, refuses the policy. These answers count under `nxdomain` / `nodata`; the event is the category block it was.

## Filter lists

- **Files.** `/config/dns/sets/filterlist-<id>.hset` holds a list's plain names, with the flags exact 1, allow 2, important 4 and badfilter 8 (an entry without the exact flag also covers the subdomains; one with the badfilter flag cancels, in every list, the entries for its name whose flags are its own without 8). `/config/dns/sets/filterlist-<id>.rules` holds every other rule: the line `# optigate filter list rules v2 id=<id> version=<version>`, then one `<A|B><!?>` TAB `<R|I|S|E>` TAB value [TAB `key=value`]... rule per line, LF or CRLF. A an exception, B a block, ! important; R a `(?i)` regex, I an answer address (IPv4 dotted or IPv6 compressed, never scoped, IPv4-mapped or one .NET writes with a dotted tail), S a name and its subdomains, E that name only. The keys, each at most once and in this order: `dnstype` (type numbers ascending, or only `~` exclusions), `denyallow` and `to` (names ascending), `client` (`device:`/`person:`/`group:` references, addresses and networks ascending, then `~` exclusions ascending), `ipaddress` (an address, `lan` or `loopback`), `rewrite` (`RCODE;TYPE;VALUE`; empty only on an exception), and `badfilter` (no value: the line cancels the identical line, everything but this key, in every list). An I line takes no `denyallow`, `to`, `ipaddress` or `rewrite`, and no line both `ipaddress` and `rewrite`. Every value has one written form; a line written any other way is left out and listed in `skipped_regex`. A v1 file (`# optigate filter list rules v1 …`, keyless R and IPv4 I lines only) still reads, until the controller compiles the list again. Both files carry the version the policy's `filter_lists` entry names; the controller writes them (`controller/filter_lists_sync.py`).
- **Loading.** `PolicyStore` reads a `.rules` file, and builds its regexes, only when a policy names a version of it the policy in force didn't (an unchanged list is reused), before opening the sets; the sets go through `SetCache` like category sets. A missing file or another version keeps the policy in force (`PolicyError`) and is retried every second.
- **Options and badfilter.** Lines with options are indexed apart: S and E lines by name, regexes built one each (few lists hold any), answer-address lines by address, `ipaddress` lines for the answer step. `$badfilter` cancellations are gathered from every list when the index is built (`HashedSetFile.EntriesWith(8)`, read once per open set and shared by every policy that names it, and each file's badfilter lines); a regex group holding a cancelled rule is built again without it, and the cancelled lines are kept only for explanations. `client` references resolve through the policy's `client_refs` at query time, so a moved device needs no new rules file.
- **Regex groups.** A list's regex rules of one kind (block, exception, each important or not) share one built regex, up to 40 to a group (`FilterListRulesFile.GroupSize`), joined as `(?:a)|(?:b)|…`; a list's verdict needs only which kinds matched, never which rule. Each group keeps its member rules, so an explanation (only) runs a matching group's members alone to name the rules that matched. A non-backtracking regex costs about 600 kB however short it is: the AdGuard DNS filter's 433 regex rules took 275 MB one by one and 38 MB grouped (the internal development log). Each rule is first parsed alone, so a line that isn't a regex never joins a group; a group the engine refuses (a construct it doesn't support, or its 10,000-node limit) is built again in halves, down to single rules.
- **Lookup and precedence.** Step 11 hashes the name and each parent once (or reuses the categories' `QuerySuffixes`) and looks them up in each list's set (an exact entry only for the name itself), then runs the list's regexes. Every list counts together: an important exception wins, then an important block, then an exception, then a block; a block names the first list, in policy order, holding a rule of the winning kind.
- **skipped_regex.** A regex the non-backtracking engine can't build is skipped and listed as `filter list <id> line <n>: <reason>`, and so is a `.rules` line that isn't a rule; the controller already drops the constructs it knows .NET refuses.
- **status.json** lists each list's set as `filterlist-<id>`, next to the category sets.

## Building and testing

From the repository root, with the .NET 10 SDK:

```bash
sh dns-plugin/tools/fetch-technitium-refs.sh   # once, and after a Technitium version change
dotnet test dns-plugin/OptiGate.Dns.sln -c Release
dotnet test dns-plugin/OptiGate.Dns.sln -c Release --filter "FullyQualifiedName~PolicyEngineTests"
```

After a change to the Python policy compiler, regenerate the fixture with `python tests/dns_contract/build_fixture.py --write` and run both `pytest tests/test_dns_contract.py` and the C# tests.

## Gotchas

- **Technitium fails open on app exceptions.** An exception thrown by a blocking handler is logged and the query is resolved unfiltered. `Decide` doesn't throw, and the adapter must still catch everything and answer SERVFAIL.
- **Scoped rules match IPv4 clients only.** `clients` lists IPv4 addresses (OptiGate tracks devices by IPv4), so a query arriving over IPv6 from a device's own IPv6 address gets only the rules for every client: no per-device deny, no quarantine. Only IPv4 DNS is redirected to Technitium today (IPv6 is out of scope); anything that sends devices to it over IPv6 must map them first.
- **Technitium's own lookups arrive as 0.0.0.0.** Block-list downloads, update checks and other apps' lookups go through the app handlers with remote address 0.0.0.0:0. They are the box and are never filtered.
- **Keep the engine pure.** Nothing in `Matching/` or `Engine/`, nor `PolicySnapshot` and the types it builds, may open a file, read a clock or use a Technitium type (hashed sets are opened by `Sets/SetCache` and handed to the engine already mapped): that is what lets the contract test run anywhere and the engine be swapped atomically. File and clock work lives in `PolicyStore`, `Spool/` and `Status/`; Technitium types only in `OptiGate.Dns.App`.
- **A set is unmapped 10 s after its last use** (`PolicyStore.ReleaseDelay`), or two swaps after it if those come sooner. A query still running on an engine that old reads a closed mapping, gets `ObjectDisposedException`, and the adapter answers SERVFAIL. Never dispose a `HashedSetFile` outside `SetCache`.
- **"First" means policy order.** Exact names are looked up before suffixes, so `RuleSet` sorts the matching rule indexes before step 6 reads the first one.
- **`default(Decision)` reads as ServFail.** `DecisionKind.ServFail` is the enum's first member on purpose, so a mistaken `new Decision()` fails closed. Always use the static members and `Decision.Block(...)`.
- **Quarantine is a deny of every name.** The controller's first rule for a quarantined device is a deny of `(?i)^.*$` with the block page, so its every lookup answers the box (section 03). Nothing special in the engine: it is an ordinary regex deny.
- **The non-backtracking engine refuses some patterns.** Lookarounds, backreferences and very large patterns throw at construction; the rule is skipped and listed rather than failing the policy, as AdGuard ignores a bad rule.
- **Never build list regexes one by one.** Each non-backtracking regex carries about 600 kB of its own; a list with hundreds of regex rules would cost hundreds of MB. Keep them grouped (`FilterListRulesFile.GroupSize`).
- **InsertLogAsync runs on Technitium's single Stats thread.** It only filters and enqueues; anything slow there delays every app's logging and Technitium's statistics.
- **Never ship Technitium's DLLs with the plugin.** With a copy of `DnsServerCore.ApplicationCommon` in the app folder, the interface types aren't the host's: the app loads with no handlers, and the host can't unbox the plugin's Tag values. The image build fails if one appears in the published output.
- **A timer callback must never throw.** An exception escaping a thread-pool callback ends Technitium's whole process; every `Start`, `Poll`, `Flush` and `Write` catches everything.
- **Locally served zones never reach the blocking handlers.** Technitium answers names like `*.home.arpa` and reverse private zones itself, before any blocking app runs (only the authoritative handler, which answers the probe, is asked first).
- **`docker compose restart` keeps a modified container.** The entrypoint reinstalls the plugin from the image on every start, so a file edited inside the container comes back on restart; recreate the container (`docker compose up -d --force-recreate technitium`) to get the image's files.
- **Both logs are the container's output.** In OptiGate's image Technitium logs to its console, so the plugin's lines (`DNS App [OptiGate]: …`) and the entrypoint's install and watchdog lines (`technitium: …`) all show in `docker logs optigate-technitium`.
- **SafeSearch answers look like lookups.** They're tagged Recursive, so Technitium counts them as recursive answers, `InsertLogAsync` records them as `resolved`, and the steps listed under Answer steps run on them.
- **The SafeSearch target lookup is the box's.** `DirectQueryAsync` reaches the plugin as 0.0.0.0, so it is never filtered and can't recurse into SafeSearch.
- **ForAsync needs the deciding engine.** A local alias is followed in the policy that made the decision; `DirectQueryAsync` lookups come from the box, which never gets local answers.
