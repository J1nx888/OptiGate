# Check a name

What the DNS server decides when a device looks up a name, and why: the decision, the step of the decision order that made it, the OptiGate rule, category entry, local name, SafeSearch host or filter-list entry behind it, the filter list's own lines, and what else matched without deciding. The dashboard asks the OptiGate DNS App itself, so the answer is the one the device gets now.

**Source:** `dns-plugin/src/OptiGate.Dns.Core/Explain/`, `PolicyEngine.Explain` (`Engine/PolicyEngine.cs`), `FilterListIndex.Explain` (`Matching/FilterListIndex.cs`), `dns-plugin/src/OptiGate.Dns.App/App.cs` (`AnswerBoxQuery`) and `ResponseFactory.cs` (`Explain`), `common/filter_lists.py` (`ListSource`, `SourceLines`), `common/dns_wire.py`, `controller/filter_lists_sync.py` (`_keep_source()`), `dashboard/services/dns_explain.py`, `dashboard/services/dns_list_check.py`, `dashboard/webapi/dns_explain.py`, `spa/src/api/endpoints/dnsExplain.ts`, `spa/src/components/CheckName.tsx`, `spa/src/pages/report/ReportTables.tsx` (Why?)
**Related:** [DNS filtering](dns-filtering.md) · [Filter lists](filter-lists.md) · [DNS plugin](../backend/dns-plugin.md#explain-query) · [Kids Dashboard](../frontend/kids-app.md)

## At a glance

- **Where.** Rules → Filters → **Check a name**, the last section. On Activity, **Why?** on a row the DNS server blocked opens the same check in a dialog, already run for that row's name and device.
- **For whom.** A device (checked at the address it holds now), any IPv4 address, or a device OptiGate doesn't know, which meets only the rules for every device.
- **What it shows.** The decision (allowed, blocked, answered with a local name, …) and the step of the [decision order](../backend/dns-plugin.md#the-decision-order) that made it. What decided it: an OptiGate rule with the feature that wrote it, a category entry, a local name, a SafeSearch host, or filter-list entries with the list lines they came from. What else matched: the exception that kept the lists from blocking and the block it beat, a category entry an exception spares, a category hit an allow rule lifts, a SafeSearch host that is off for this device.
- **Filter-list options.** A filter list's custom answer shows its records; a rule another list's `$badfilter` cancelled, a custom answer an exception turned off, and a subscribed list's custom answer that Custom answers from leaves out show under what else matched, naming the list behind them.
- **Now, not then.** The check uses the rules and lists the DNS server holds when you press Check. Why? on an older Activity row explains today's decision for that name, which can differ from the one the row logged.
- **The name, not the answer.** Filter-list address rules, IPv6 filtering and rebinding protection act on the addresses in the answer when a device looks the name up; the check doesn't resolve the name, so a name blocked by its answer shows as allowed, with a note saying so.
- **No side effects.** A check writes no Activity row, no event and no counter, and its answer has TTL 0.
- **Admin only.** The API needs the admin session. Devices can't ask the DNS server for explanations: the DNS App answers them for the box only.
- **The Kids Dashboard uses it too.** Its "Is it blocked?" check asks the same query for the child's device (`services/dns_list_check.py`) to say which category or safety filter blocks a site.

## How a check works

1. The dashboard checks the request (`ExplainRequest`): the name (a pasted web address gives its host; an international name is sent as punycode; at most 190 characters), the type (A, AAAA, HTTPS, MX or TXT; A when absent) and who asks. A device without an address right now is refused with a hint to check it as an unknown device.
2. It sends one TXT query over TCP to Technitium on `127.0.0.1:<DNS_PORT>` (`ExplainLookup`, 3 s; the dashboard is host-networked, so the query comes from the box): `<name>.<type>.<client>.explain.optigate-probe.home.arpa`, the client being the IPv4 address with dashes for dots, or `unknown`.
3. The OptiGate DNS App runs `PolicyEngine.Explain` on the policy in force: the steps of `Decide` with the same matchers, recording what matched. Its answer is one TXT record of `key=value` strings ([DNS plugin, Explain query](../backend/dns-plugin.md#explain-query)).
4. The dashboard (`ExplainView`) names the categories and lists the answer numbers, tells which feature wrote each OptiGate rule (below), and reads each filter-list item's lines from the text the controller keeps for the list.

## Which feature wrote a rule

`policy.json` rules carry no origin; each feature writes rules of its own shape (`controller/dns_rules.py`), which the dashboard reads back (`RuleFeature` in `dashboard/services/dns_explain.py`):

| Rule | Feature | Changed on |
|---|---|---|
| deny, a regex matching every name, with the block page | Quarantine: a paused or locked-out device | Devices, Schedules |
| deny, Report reason `dns_hard_deny` | Domains: a site this device isn't allowed | Domains |
| `strip_https`, a regex matching every name | Proxy inspection: HTTPS records withheld from a device the proxy decides for | Devices (SSL-Bump) |
| deny with the block page, no Report reason | An integration's names (YouTube's, while it is Curated) | Integrations |
| deny, no block page | DNS-over-HTTPS protection: a provider | built in |
| `nxdomain` | DNS-over-HTTPS protection: Firefox's canary name | built in |
| bypass for some query types, exact names | An integration's player (the Watch page's embed host) | Integrations |
| bypass for some query types, a name and its subdomains | An integration's player lifted out of a category it isn't allowed | Integrations, Categories |
| bypass for exact names | Free time: a name the filter lists block, allowed while its category isn't limiting the device | Categories, Schedules |
| bypass for a name and its subdomains, or a pattern | Always Allow | Always Allow |

A new kind of rule must get a shape of its own: `tests/test_dns_explain.py` builds every rule source over the contract household and fails when a source writes a shape `RuleFeature.of()` names as another feature's.

## The list lines

When the controller compiles a list it keeps the list's text as fetched, with the lines each set entry came from (at most 10 per entry, `SOURCE_LINES_PER_ENTRY`) and the line of each `.rules` line, in `sets/filterlist-<id>.source.gz` beside the list's other files, under the same version (`ListSource`). A list compiled before this was kept gets its text at its next update cycle without a new version. The file is removed with the list's other files.

- **Found.** The kept text is the version the DNS App has loaded: the lines are shown.
- **Changed.** The kept text is another version: the controller compiled a newer one the DNS App hasn't loaded yet (or the other way round). Checking again a minute later shows them.
- **Unavailable.** Nothing is kept: the list's text is longer than 16 MiB (`SOURCE_MAX_CHARS`), its file couldn't be written (a warning in the controller's log), or the list hasn't been compiled since.

A filter-list regex rule is shown as its pattern (`(?i)` and the body the plugin matches); the list line it came from shows what the list itself says. A rule with options (`$client`, `$dnsrewrite`, `$dnstype`, …) is shown by what it is for and what its options do ("a rule for nas.example with options: only some devices, a custom answer"); the DNS server gives it as its rules-file line, which the dashboard reads (`ExplainView._rule_text`), and the list line below it shows the option values.

## Errors

| Code | Status | When |
|---|---|---|
| `dns.explain.name_required` | 400 | No name |
| `dns.explain.bad_name` | 400 | Not a name a device can look up (field `name`) |
| `dns.explain.name_too_long` | 400 | Over 190 characters (`max`) |
| `dns.explain.bad_qtype` | 400 | Not A, AAAA, HTTPS, MX or TXT |
| `dns.explain.bad_client` | 400 | Not exactly one of a device id, an IPv4 address or `unknown` |
| `devices.not_found` | 404 | The device is gone |
| `dns.explain.device_offline` | 409 | The device has no address right now, at home or in the tunnel (`name`) |
| `dns.explain.unreachable` | 503 | Technitium didn't answer on `127.0.0.1:<DNS_PORT>` within 3 s |
| `dns.explain.not_answered` | 503 | Technitium answered without the DNS App's TXT record (the App isn't loaded) |
| `dns.explain.failed` | 503 | The DNS App failed to explain the name (its error is in Technitium's log) |

## Where to change things

| Change | Where | Also |
|---|---|---|
| What an explanation records | `PolicyEngine.Explain`, `FilterListIndex.Explain` and the matchers' explain methods | `ExplainTests` (the decision must equal `Decide`'s for every contract case) |
| The query name or the answer format | `Explain/ExplainQuestion.cs`, `Explain/ExplainAnswer.cs`; `ExplainRequest`, `ExplainLookup`, `ExplainText` in `dashboard/services/dns_explain.py` | [DNS plugin, Explain query](../backend/dns-plugin.md#explain-query); `ExplainQuestionTests`, `ExplainAnswerTests`, `ExplainQueryTests`, `tests/test_dns_explain.py` |
| Which feature a rule is shown as | `RuleFeature` in `dashboard/services/dns_explain.py` | the table above; `tests/test_dns_explain.py`; `settings.json` `check_name.feature` |
| The kept list text, its limits | `ListSource`, `SourceLines`, `SOURCE_MAX_CHARS`, `SOURCE_LINES_PER_ENTRY` in `common/filter_lists.py`; `_keep_source()` in `controller/filter_lists_sync.py` | `tests/test_filter_lists.py`, `tests/test_controller_filter_lists_sync.py` |
| The card and Activity's Why? | `spa/src/components/CheckName.tsx`; `whyStart()` in `spa/src/pages/report/whyStart.ts` | `settings.json` `check_name`, `report.json` `allow.why`; `CheckName.test.tsx`, `ActivityPage.test.tsx` |
| What the Kids Dashboard's check makes of a decision | `FilterLists.block()` in `dashboard/services/dns_list_check.py` | [Kids Dashboard](../frontend/kids-app.md); `tests/test_dns_list_check.py` |

## Gotchas

- **An unknown device is checked as `255.255.255.255`**, an address no device has: rules for every client apply, rules for listed devices don't.
- **Technitium sees the checks.** Its own query log and statistics record the box's queries for `*.explain.optigate-probe.home.arpa`; the DNS App's events and Activity don't.
- **A CNAME's target is checked on its own.** Technitium asks the DNS App about each target of a CNAME chain; Check a name explains the name you type. Check the target to see why it is blocked.
- **The step numbers are the decision order's.** Step 5 (collecting matches) never decides, so no check shows it.
- **Only the OptiGate DNS App is asked.** The check explains the decision Technitium's App makes for the device.
