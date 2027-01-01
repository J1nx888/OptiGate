# Filter lists

The household's ad and tracker lists: the AdGuard DNS filter and the uBlock Origin lists the household had before the move from AdGuard, plus any the admin adds. OptiGate fetches and compiles them; the OptiGate DNS App applies them to every device after OptiGate's own rules, with AdGuard-style precedence.

**Source:** `common/filterlist_preprocess.py`, `common/filterlist_parser.py`, `common/filter_lists.py`, `common/client_refs.py`, `controller/filter_lists_sync.py`, `controller/dns_policy.py` (`_filter_lists()`), `dns-plugin/src/OptiGate.Dns.Core/Matching/FilterListIndex.cs`, `dns-plugin/src/OptiGate.Dns.Core/Sets/RuleModifiers.cs`, `dns-plugin/src/OptiGate.Dns.Core/Matching/CustomAnswer.cs`, `dns-plugin/src/OptiGate.Dns.App/Answers/FilterListAddressStep.cs`, `dns-plugin/src/OptiGate.Dns.App/ResponseFactory.cs` (`RewriteAsync`), `dashboard/services/filter_lists.py`, `dashboard/webapi/filter_lists.py`, `spa/src/pages/settings/FilterListsCard.tsx`, `defaults/seed_defaults.py` (`DEFAULT_FILTER_LISTS`), `dashboard/services/dns_explain.py`

## At a glance

- **Who.** Every client that isn't the box, devices and unknown clients alike. A bypass (Always Allow, the native frees of internal #38, the YouTube embed exemption) skips the lists.
- **When.** Decision order step 11: after OptiGate's denies, categories, the HTTPS strip, local names and bypasses; before SafeSearch. CNAME targets are checked the same way (Technitium asks the plugin about each), and a resolved answer's IPv4 and IPv6 addresses once more (the answer step).
- **Answer.** `0.0.0.0` for A, `::` for AAAA, an empty answer for other types, TTL 10. Never the block page. A rule's custom answer instead gives its own answer ([Custom answers](#custom-answers)).
- **Report.** `dns_native_filter_deny`, named after the list ("Filter list" when the list is gone). Hidden by default behind Activity's toggle for these rows. A custom answer is an allowed row, `dns_filter_rewrite`, named after its list and hidden with the routine rows.
- **Updates.** At controller start, every 24 hours (`--filter-list-interval`), and within a minute of Update now or any change on the card. A list whose rules didn't change keeps its files, so nothing reloads.
- **Built-ins.** AdGuard DNS filter, uBO - filters, uBO - Badware, uBO - Privacy, uBO - Resource abuse, uBO - Unbreak (exceptions), and Custom rules, the household's own (no address, empty until written in: [Custom rules](#custom-rules)): turned on by default, can be turned off, never removed.

## Where to change things

| Change | Where | Also |
|---|---|---|
| Add, remove or rename a built-in list | `DEFAULT_FILTER_LISTS` in `defaults/seed_defaults.py` | `docs/backend/seed-data.md` |
| Support more adblock syntax, or add a skip reason | `common/filterlist_parser.py` | `tests/test_filterlist_parser.py`; the syntax and skip-reason tables below; a new reason also needs its label (`filter_lists.skip_reasons` in `spa/src/i18n/locales/en/settings.json`) and its place in `SKIP_REASONS` in `spa/src/api/endpoints/filterLists.ts` |
| Change how includes and `!#if` conditions are read | `common/filterlist_preprocess.py` | `tests/test_filterlist_preprocess.py`; "Includes and conditions" below |
| Change the compiled files | `common/filter_lists.py` and `Sets/FilterListRulesFile.cs` together | the format in `docs/backend/dns-plugin.md` (Filter lists); `tests/test_filter_lists.py`, `FilterListRulesFileTests` |
| Change precedence or where the lists apply | `Matching/FilterListIndex.cs`, `PolicyEngine.Decide` step 11, `ListStep` in `tests/dns_contract/build_fixture.py` | regenerate the contract fixture; `FilterListIndex.Explain` and `ExplainTests` change with it |
| Add a rule option, or change one's values | `OptionReader` in `common/filterlist_parser.py`, `RuleKeys` in `common/filter_lists.py`, `Sets/RuleModifiers.cs` together | the rules file format in `docs/backend/dns-plugin.md`; the shared refusal cases in `tests/test_filter_lists.py` and `FilterListRulesFileTests` |
| Change how custom answers decide or answer | `Matches` in `Matching/FilterListIndex.cs`, `ResponseFactory.RewriteAsync`, `ListStep._answer` | [Custom answers](#custom-answers) |
| Change the update cadence | `--filter-list-interval` | `docs/backend/controller.md` |
| Change the Custom rules editor (its bounds, its check) | `LocalRulesEditor`, `LocalRules`, `RulesText` in `dashboard/services/filter_lists.py`; `CustomRulesCard.tsx` | [Custom rules](#custom-rules); `tests/test_api_filter_lists.py`, `CustomRulesCard.test.tsx` |
| Change what the kept list text holds | `ListSource`, `SourceLines` in `common/filter_lists.py`; `_keep_source()` in `controller/filter_lists_sync.py` | [Check a name](check-a-name.md#the-list-lines); `tests/test_filter_lists.py`, `tests/test_controller_filter_lists_sync.py` |

## Supported syntax

| Rule | Meaning | Compiled to |
|---|---|---|
| `\|\|host^` (or `\|\|host`) | host and every subdomain | set entry |
| `\|host^`, `host` | exactly host | set entry, exact flag |
| `0.0.0.0 host …` (also `127.0.0.1`, `::`, `::1`) | exactly each host | set entry, exact flag |
| `.host^` | the subdomains of host, not host | regex |
| `\|\|a*b.example^` | a wildcard host | regex |
| `/regex/` with no `/` inside | names, and answer addresses, the regex matches | regex |
| `\|\|1.2.3.4^`, `\|\|2001:db8::7^` | answers holding that address (an IPv4-mapped one is written as IPv4) | address rule |
| `1.2.3.4 host …`, `2001:db8::60 host …` | exactly each host, answered with that address | rules line, `rewrite` |
| `@@…` | the same, as an exception | allow flag |
| `$important` | outranks a plain exception; `@@…$important` outranks everything | important flag |
| `$badfilter` | cancels the rule it names, in every enabled list | set entry, badfilter flag; or rules line, `badfilter` |
| `$dnstype=AAAA`, `$dnstype=~HTTPS` | only those query types, or all but those | rules line, `dnstype` |
| `$denyallow=a.example\|b.example`, `$to=~a.example` | spares those names and their subdomains | rules line, `denyallow` |
| `$to=a.example` on a pattern that doesn't cover it | narrows the rule to those names | rules line, `to` |
| `$client=…` | only some devices, people, groups or addresses ([Rules for some devices](#rules-for-some-devices)) | rules line, `client` |
| `$ipaddress=203.0.113.9`, `lan`, `loopback` | the rule decides on the answer: blocks the name's answers holding that address (or a home, or a loopback, address) | rules line, `ipaddress` |
| `$dnsrewrite=…`, `$empty` | a custom answer ([Custom answers](#custom-answers)) | rules line, `rewrite` |
| `$all`, `$doc`, `$document` (uBlock Origin), also with other types (`$doc,popup`) | the whole name, for every request: a browser blocks the page, the DNS server the name | as the rule without them |
| `*$to=a.example\|b.example`, `\|\|shop.$to=shop.example\|shop.test` | each listed name and its subdomains | set entries |
| `$reason=…`, `$match-case`, `$_` | annotations, ignored | — |
| **Exception list** (the card's checkbox; AdGuard's allowlists) | every rule is an exception | allow flag |

`!#include` and `!#if` are applied before the rules are read ([Includes and conditions](#includes-and-conditions)). Every other line that isn't a comment is skipped and counted under one reason ([Skipped rules](#skipped-rules)).

## Includes and conditions

uBlock Origin's lists are built from several files and hold blocks meant for one browser or device. OptiGate reads them as uBlock Origin on a desktop Chromium browser does, before parsing (`common/filterlist_preprocess.py`):

- **`!#include file.txt`** reads that file in place of the line. The path must be relative and stay in the list's own directory or below it (no `..`, no `%`), on the list's scheme, host and port; the file is fetched like the list (public-only redirects, 20 s). Includes nest at most 3 deep below the list, and the list with its includes holds at most 64 MiB. A file included twice is read once. A path outside the directory, a cycle, a list over a limit or a failed fetch fails the whole update: the card shows the error and the list's previous rules stay in force. A local list (one without an address) has nothing to resolve a path against, so its `!#include` lines are skipped as `include_local`.
- **`!#if condition` … `!#else` … `!#endif`** keeps the lines of the branch whose condition holds. `ext_ublock` and `env_chromium` are true; every other name (`env_firefox`, `env_mobile`, `env_safari`, `env_mv3`, `ext_ubol`, `cap_html_filtering`, `cap_user_stylesheet`, `false`, `adguard`, `adguard_…`, any unknown name) is false. `!`, `&&`, `||` and parentheses work, `&&` binding tighter than `||`. Blocks nest, and an included file's own blocks apply inside it. A condition that doesn't parse leaves out its whole block, both branches; a second `!#else` leaves out the rest of its block; a block without `!#endif` ends with its file; a stray `!#else` or `!#endif` is a comment. An `!#include` in a left-out branch isn't read.
- Lines a condition leaves out are neither rules nor skips; the card shows their number with the skips ("Lines left out by !#if conditions").

## Skipped rules

Each line that is neither a comment nor a rule the DNS server applies counts under one reason: the first in this table's order that applies. The card's Skipped count opens the list's counts by reason (`filter_lists.skipped_by`; `skipped_count` is their sum). Comments (`!`, `#`, `[…]`), `!#if`/`!#else`/`!#endif` lines and hosts-file noise (`127.0.0.1 localhost`) are never counted, and neither is a rule a `$badfilter` cancels in its own list. `FilterListParser(diagnostics=True).parse(text)` lists each skipped or left-out line with its number and reason.

| Reason | What | Examples |
|---|---|---|
| `cosmetic` | page styling, scriptlets and HTML filters, and exceptions that only turn those off | `example.com##.ad`, `###banner`, `example.com##+js(…)`, `example.org$$script`, `$generichide`, `$elemhide`, `$specifichide`, `$genericblock`, `$content`, `$jsinject`, `$extension` |
| `url_path` | matches web addresses or parts of them, not a whole name | `\|\|example.org/ads.js`, prefixes `\|\|abc.` and `\|\|abc-`, `*` or `$doc` with no name, a `/regex/` with a `/` in it, a `$to` scoping a URL pattern (`.com/c/*?s1=$doc,to=com`) |
| `page_context` | depends on the page that makes the request | `$domain`, `$from`, `$1p`, `$3p`, `$first-party`, `$third-party`, `$strict1p`, `$strict3p`, `$top`, `$method`, `$header`, `$app`, `$stealth`, `$urlblock` |
| `resource_type` | depends on the kind of request, and the page isn't one of the kinds | `$script`, `$image`, `$css`, `$xhr`, `$frame`, `$media`, `$font`, `$object`, `$ping`, `$websocket`, `$webrtc`, `$other`, `$popup`, `$popunder`, `$inline-script`, `$inline-font`, `$network`, a negated type (`$~script`, `$~doc`) |
| `response_modifier` | changes a web response | `$redirect`, `$redirect-rule`, `$removeparam`, `$csp`, `$permissions`, `$replace`, `$urlskip`, `$uritransform`, `$mp4`, `$cookie`, `$removeheader`, `$hls`, `$jsonprune` |
| `client_tag` | device tags | `$ctag` |
| `cname_scope` | uBlock Origin's CNAME exception | `$cname` |
| `unknown_modifier` | an option OptiGate doesn't know | |
| `bad_modifier` | a DNS option whose value the DNS server can't use | `$dnstype=BOGUS`, `$dnsrewrite` with an HTTPS or SVCB record, `$empty` with `$dnsrewrite`, `$ipaddress` with `$dnsrewrite`, `$ipaddress=192.168.*` or a `/regex/`, an option twice or negated, an unclosed quote in `$client`, `name.*` entities and `/regex/` targets in `$to`, a top-level domain alone (`to=com`, which would block every name under it), a hosts line with a scoped or IPv4-mapped address, an IPv6 address the DNS server writes differently (IPv4-compatible `::1.2.3.4`, IPv4-translated `::ffff:0:1.2.3.4`), a subscribed list's custom answer with a home-network address |
| `bad_regex` | a `/regex/` that doesn't compile, or holds a tab | `/a(/` |
| `engine_regex` | a regex construct the DNS server's engine refuses | a lookaround, backreference, atomic group, conditional or `(?P…)` group |
| `include_local` | `!#include` in a local list | |
| `unknown_client` | a `$client` name no device, person or group has (even after `~`) | `$client=nobody`, `$client=group:nobody` |

## Precedence

A $badfilter rule in any enabled list cancels the same rule in every list first: a plain one cancels set entries with the same name and the same flags, one with options the line with the same text. A rule's custom answer comes before everything below ([Custom answers](#custom-answers)). Every enabled list counts together, AdGuard-style: an important exception wins, then an important block, then an exception, then a block. A block is named after the first list (lowest id) holding a rule of the winning kind. Example: the AdGuard DNS filter blocks `ads.example`, and an added exception list holds `@@||ok.ads.example^`: `ok.ads.example` resolves, `www.ads.example` is blocked and named "AdGuard DNS filter".

## Rule options

A rule's options narrow when it applies. `$dnstype` takes record type names (`A`, `AAAA`, `MX`, `TXT`, `HTTPS`, …, or `TYPE<n>`); a listed type wins over exclusions (`$dnstype=~A|AAAA` is `AAAA`). `$denyallow` and uBlock Origin's `$to=~name` spare those names and their subdomains; on `*` the rule covers every other name. `$to=name` on a pattern that doesn't take in its names narrows the rule to them; when the pattern does (`*`, or `||prefix.` with names starting `prefix.`) the names simply become the rules, as before. `$ipaddress` makes a rule decide on the answer instead of the name: only for its pattern's names, and only when the answer holds that address (`lan`: a private, shared, link-local or loopback address, the ranges rebinding protection uses; `loopback`: 127.0.0.0/8 or `::1`). `*$ipaddress=203.0.113.9` with no other option is the address rule `||203.0.113.9^`.

## Rules for some devices

`$client` limits a rule to some clients: `|`-separated items, `~` before an item excludes it, `'…'` or `"…"` quote a name with spaces or `|`. An item is an IPv4 or IPv6 address, a network (`192.168.1.0/24`), a device's label (the name set on the Devices page; a device with no label is named by its address instead), `person:<username or display name>`, or `group:<name>`; names compare without regard to case, and a name several devices share names them all. Names are looked up when the list compiles (`common/client_refs.ClientDirectory`), and every policy carries the IPv4 addresses each device, person and group holds now (`client_refs`), so a device that moves keeps its rules within seconds. A rule naming a client nobody has is skipped (`unknown_client`) rather than guessed at. A device OptiGate bypasses entirely (an ignored device or group) isn't in `client_refs`, so a `$client` rule never names it. `$ctag` and AdGuard ClientIDs stay skipped (`client_tag`).

## Custom answers

`$dnsrewrite` gives a name an answer of the rule's choosing: a short form (`$dnsrewrite=192.168.1.60`, `=nas.example` for an alias, `=NXDOMAIN`, `=REFUSED`) or the full `RCODE;TYPE;VALUE` (`NOERROR;MX;10 mx.example`, `NOERROR;TXT;v=spf1 -all`, `NOERROR;SRV;10 60 5060 sip.example`, `NOERROR;PTR;nas.example`, `NOERROR;;` for an empty answer, `SERVFAIL;;`). `$empty` is an empty answer, and a hosts line with a real address (`192.168.1.60 nas.example`) answers that name with it. Record types A, AAAA, CNAME, MX, TXT, PTR and SRV work; anything else is skipped (`bad_modifier`).

- **Order.** Custom answers come before the block precedence, as in AdGuard Home: a response code first, then an alias, then the records of the query's type from every matching rule (each record once, in list then line order), then an answer that blocks. A name with records of other types only gets an empty answer for this type.
- **Turning one off.** `@@||name^$dnsrewrite=VALUE` turns off the answers with exactly that value, `@@||name^$dnsrewrite` every one, from any list. A plain `@@` exception or `$important` doesn't touch custom answers.
- **Custom answers from** (Rules → Filters → Filter lists). *Your own lists* (the default): only lists without an address, the ones written on this box, give custom answers. *Every list*: a subscribed list's answers apply too. The choice rides in the next policy (`rewrite_scope`, within a few seconds); no list compiles again.
- **Answers that block** (NXDOMAIN, REFUSED, SERVFAIL, an empty answer, `0.0.0.0`, `::`) apply from every list whatever the choice. They are list blocks: `dns_native_filter_deny` on Activity, named after the list, and Health counts them under blocked, NXDOMAIN, REFUSED, SERVFAIL or the empty answers.
- **Every other answer** is answered by the plugin itself: the records (TTL 10), or for an alias the CNAME followed by the target's answer, as a local name's alias is answered (through the local names first, then Technitium's lookup for the box; TTL 60; a failed lookup is SERVFAIL). The alias's target isn't checked against the filters again: an alias is the list's own choice of answer.
- **Never into the home network from a subscribed list.** A custom answer in a list with an address that gives a home-network address (the ranges rebinding protection uses: private, shared, loopback, link-local, multicast) is skipped when the list compiles (`bad_modifier`), whatever Custom answers from says; plugin answers skip rebinding protection, so this is where it applies. The household's own lists can answer with home addresses (`nas.example` → `192.168.1.60`). It shows on Activity as `dns_filter_rewrite`, and Health counts it under rewrites.

## Custom rules

Rules → Filters → **Custom rules**, right under the Filter lists card, is where the household writes its own rules, in the same syntax as the lists (blocks, `@@` exceptions, `$client`, `$dnsrewrite`, hosts lines; [Supported syntax](#supported-syntax)). It edits every list without an address: the built-in **Custom rules** list first, then any other (a box that kept the list its one-time import made from AdGuard Home's custom rules has that one too), with a **List** choice when there is more than one.

- **The list.** Custom rules is the built-in filter list without an address (`common/filter_lists.CustomRulesList`). The seed adds it at every proxy start when it is missing, and so does a restore of a backup from before it existed; it is named "Custom rules", or "Custom rules (2)" when a list the admin added already has that name. It can be turned off on the Filter lists card, never removed. Its custom answers apply under either **Custom answers from** choice: it is the household's own.
- **Check.** Reads the text exactly as the controller compiles it (`!#if` blocks applied; nothing fetched, so an `!#include` is an `include_local` skip; `$client` names looked up among today's devices, people and groups) and shows how many rules the DNS server applies, how many lines it can't apply and how many an `!#if` left out, then each such line with the Filter lists card's reason. The first 1,000 lines are listed; the count says how many there are. Check changes nothing.
- **Save.** Stores the text as typed and asks the controller to update the lists within a minute, then shows the saved text's check. Lines the DNS server can't apply are kept and skipped, not refused: a rule naming a device added tomorrow starts working at the list's next update.
- **Bounds.** At most 2,048 KiB and 50,000 lines per list (`RULES_MAX_KIB`, `RULES_MAX_LINES`), so one check takes about a second on the box. A longer imported list still compiles; the editor saves it only once it is shorter.
- **The hint** links the DNS filtering syntax reference the lists follow, and explains OptiGate's parts: device names as the Devices page shows them, `person:`, `group:`.

## Differences from AdGuard Home, which OptiGate ran before

The same as in AdGuard Home: the rule shapes of its DNS syntax (`||host^`, `|host^`, plain names, hosts lines with a null address, `/regex/`, `||1.2.3.4^`), exception lists, and the precedence of `@@` and `$important` ([Precedence](#precedence)).

Where OptiGate reads more of a list (AdGuard Home treated every line starting with `!` as a comment and skipped any rule with an option it doesn't apply to DNS):
- `!#include` files are read and `!#if` blocks applied ([Includes and conditions](#includes-and-conditions)); AdGuard Home read only a list's top file and kept every branch's rules.
- uBlock Origin's `$all`, `$doc` and `$document` block the whole name, `$to` lists or spares its names, and `$ipaddress` decides on answers; AdGuard Home skipped these rules. On 2026-10-08 that took uBlock Origin's Badware list from 56 applied rules to 3,010.
- `$badfilter` cancels its rule in every list, as uBlock Origin does: uBlock Origin's Unbreak list holds such lines for other lists' rules.
- Every skipped line is counted under its reason, cosmetic rules included.

Where it still differs:
- `$client` names OptiGate's devices, people and groups (AdGuard Home's names were its own clients); `$ctag` skips the rule (`client_tag`).
- A subscribed list's custom answers apply only when Custom answers from is set to Every list; AdGuard Home applied every list's.
- A rule naming a client nobody has is skipped (`unknown_client`); AdGuard Home matched it to nobody.
- `$all` and `$doc` block the name for every request, not only the page: a list that blocks a site's pages also blocks its images and scripts.
- A `/regex/` with a `/` in it describes URLs and is skipped (`url_path`); AdGuard Home kept it, and it never matched a name.
- OptiGate's own denies and categories come first, and name the block after themselves.
- An exception for a name doesn't stop the checks of its CNAME targets or its answer addresses (in AdGuard Home it does). An Always Allow entry for the name does stop them.
- A regex with a construct .NET's non-backtracking engine refuses (lookaround, backreference, atomic group, conditional, `(?P…)`) is counted as `engine_regex` when the list is compiled. Anything else the plugin can't build is skipped by the plugin and listed in `status.json`'s `skipped_regex`, which Health shows as a warning.
- Lists update daily; AdGuard Home's were weekly.

## From the card to the plugin

1. The card changes a `filter_lists` row and sets `filter_lists_run_now_requested_at`.
2. Within a minute `controller/filter_lists_sync.py` fetches each enabled list (`category_fetch._fetch`: public-only redirects, 20 s for each wait and 5 minutes in all, 64 MiB) or reads `rules_text` for a local one, reads its includes and applies its conditions, parses it (its `$client` names looked up among the household's devices, people and groups, once per update), and compares the compiled rules' digest with `last_hash`. The row gets the rule count, the skips by reason (`skipped_by`, summed in `skipped_count`) and the lines left out (`excluded_count`).
3. A changed list (or one whose files don't carry `rules_version`) gets a new random version: `sets/filterlist-<id>.hset` (plain names, 8 bytes each), then `sets/filterlist-<id>.rules` (every other rule, with its options), then the row. The list's text, includes in place, is kept beside them with the line each rule came from, in `sets/filterlist-<id>.source.gz` under the same version, for [Check a name](check-a-name.md) (none for a text over 16 MiB). A failed fetch (of the list or of one of its includes), an include the list can't have, or an answer with no rules for a list that had some, leaves the last files in force and shows on the card. Files of lists no longer enabled are deleted.
4. The policy compiler names each enabled list whose two files carry one version, with `own` (no address), and adds `rewrite_scope` and `client_refs`.
5. The plugin reads the `.rules` file and maps the `.hset` (shared with the next policy when unchanged); a missing file or another version keeps the policy in force until the files are there.

## Gotchas

- **The controller does the work.** Updates, and the files the plugin needs, happen only while the controller runs (the interception profile); the card's notice says so.
- **Restoring a backup asks for an update.** Until the controller recompiles, the compiled files on the box may still be another list's.
- **Check a name shows a list's lines only for the version the DNS server has loaded.** Right after an update they read "changed" for up to a minute.
- **No block page.** A list block answers `0.0.0.0`, so an HTTPS page fails to load rather than showing why; approving Activity row (an Always Allow entry) lifts it.
- **Unbreak takes names back from the other lists.** Its `$badfilter` lines cancel the same rules in every enabled list, the AdGuard DNS filter included; that is what uBlock Origin does. A household that wants those blocks kept turns Unbreak off.
- **A renamed device keeps its rules; a deleted one's stay until the list updates.** A list's rules file holds device, person and group ids; a deleted device's id matches no address until the next daily update or Update now.
- **A `$client` name for a device added later waits for the next update.** Names are looked up when a list compiles, so a rule naming a device, person or group that didn't exist then stays skipped (`unknown_client`) until the next daily update; press Update now after adding one.
- **Check counts lines as the compile does.** A form feed, vertical tab or Unicode line separator in pasted text starts a new line for the DNS server and the check, though the text box shows it on the same line; the check's line numbers then run ahead of the box's.
- **Every Save on the Custom rules card updates every list.** As every Filter lists card change does: each list is fetched again within a minute, and a list whose rules didn't change keeps its files.
- **Big Skipped numbers are normal for uBlock Origin's lists.** Most of their lines style pages or match URL paths, which a DNS server never sees. Open the count to see the reasons.
