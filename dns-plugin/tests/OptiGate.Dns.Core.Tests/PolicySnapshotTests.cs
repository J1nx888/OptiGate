using System.Net;
using System.Text.Json.Nodes;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.Core.Tests;

public sealed class PolicySnapshotTests
{
    [Fact]
    public void A_valid_policy_is_read_field_by_field()
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(Example);

        Assert.Equal(TestPolicy.Version, snapshot.Version);
        Assert.Equal("2026-10-07T12:00:00Z", snapshot.GeneratedAt);
        Assert.Equal(IPAddress.Parse(BlockPageIp), snapshot.BlockPageAddress);
        Assert.Contains(IPAddress.Parse("192.168.1.20"), snapshot.Devices);
        Assert.Equal(5, snapshot.Rules.Count);

        PolicyRule deny = snapshot.Rules[0];
        Assert.Equal(RuleAction.Deny, deny.Action);
        Assert.Equal("crunchyroll.com", deny.Match.Suffix);
        Assert.True(deny.BlockPage);
        Assert.Equal("dns_hard_deny", deny.Report);
        Assert.Equal(IPAddress.Parse("192.168.1.10"), Assert.Single(deny.Clients!));

        PolicyRule bypass = snapshot.Rules[3];
        Assert.Equal(RuleAction.Bypass, bypass.Action);
        Assert.Equal("www.youtube-nocookie.com", Assert.Single(bypass.Match.Exact!));
        Assert.True(bypass.Covers(QueryType.AAAA));
        Assert.False(bypass.Covers(QueryType.HTTPS));

        Assert.Null(snapshot.Rules[1].Clients);
        Assert.Equal(@"(?i)(?:^|\.)(?:[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com)$", snapshot.Rules[4].Match.Pattern);
    }

    [Theory]
    [InlineData("schema")]
    [InlineData("version")]
    [InlineData("generated_at")]
    [InlineData("block_page_ip")]
    [InlineData("devices")]
    [InlineData("rules")]
    [InlineData("categories")]
    [InlineData("filter_lists")]
    [InlineData("rewrite_scope")]
    [InlineData("client_refs")]
    [InlineData("safesearch")]
    [InlineData("local_names")]
    [InlineData("protections")]
    public void Every_top_level_key_must_be_present(string key)
    {
        string json = Mutated(policy => policy.Remove(key));

        PolicyFormatException error = Assert.Throws<PolicyFormatException>(() => PolicySnapshot.Parse(json));
        Assert.Contains(key, error.Message);
    }

    // Rule indexes refer to Example: 0 deny suffix, 1 nxdomain, 2 strip, 3 bypass, 4 deny regex.
    public static TheoryData<string, string> MalformedPolicies => new()
    {
        { "not JSON", "{" },
        { "an array at the top", "[]" },
        { "another schema", Mutated(policy => policy["schema"] = 2) },
        { "the schema as text", Mutated(policy => policy["schema"] = "1") },
        { "an empty version", Mutated(policy => policy["version"] = "") },
        { "no generated_at value", Mutated(policy => policy["generated_at"] = null) },
        { "an IPv6 block page", Mutated(policy => policy["block_page_ip"] = "::1") },
        { "a short block page address", Mutated(policy => policy["block_page_ip"] = "192.168.1") },
        { "a device that isn't an address", Mutated(policy => policy["devices"] = new JsonArray("not-an-ip")) },
        { "devices set to null", Mutated(policy => policy["devices"] = null) },
        { "rules as an object", Mutated(policy => policy["rules"] = new JsonObject()) },
        { "an unknown action", Mutated(policy => Rule(policy, 0)["action"] = "allow") },
        { "a match with two keys", Mutated(policy => Rule(policy, 0)["match"] = new JsonObject { ["suffix"] = "a.example", ["exact"] = new JsonArray("a.example") }) },
        { "a match with no key", Mutated(policy => Rule(policy, 0)["match"] = new JsonObject()) },
        { "an unknown match key", Mutated(policy => Rule(policy, 0)["match"] = new JsonObject { ["wildcard"] = "*.example" }) },
        { "an upper-case suffix", Mutated(policy => Rule(policy, 0)["match"] = new JsonObject { ["suffix"] = "CrunchyRoll.com" }) },
        { "a wildcard suffix", Mutated(policy => Rule(policy, 0)["match"] = new JsonObject { ["suffix"] = "*.example.com" }) },
        { "an empty label", Mutated(policy => Rule(policy, 0)["match"] = new JsonObject { ["suffix"] = "a..example.com" }) },
        { "a repeated key", Example.Replace("\"clients\": [\"192.168.1.10\"]", "\"clients\": null, \"clients\": [\"192.168.1.10\"]") },
        { "a suffix with the root dot", Mutated(policy => Rule(policy, 0)["match"] = new JsonObject { ["suffix"] = "crunchyroll.com." }) },
        { "an empty exact list", Mutated(policy => Rule(policy, 1)["match"] = new JsonObject { ["exact"] = new JsonArray() }) },
        { "an exact name with the root dot", Mutated(policy => Rule(policy, 1)["match"] = new JsonObject { ["exact"] = new JsonArray("use-application-dns.net.") }) },
        { "an empty regex", Mutated(policy => Rule(policy, 4)["match"] = new JsonObject { ["regex"] = "" }) },
        { "a client that isn't an address", Mutated(policy => Rule(policy, 0)["clients"] = new JsonArray("not-an-ip")) },
        { "an IPv4-mapped client", Mutated(policy => Rule(policy, 0)["clients"] = new JsonArray("::ffff:192.168.1.10")) },
        { "clients as text", Mutated(policy => Rule(policy, 0)["clients"] = "192.168.1.10") },
        { "a query type outside A, AAAA, HTTPS", Mutated(policy => Rule(policy, 3)["qtypes"] = new JsonArray("MX")) },
        { "qtypes on a deny rule", Mutated(policy => Rule(policy, 0)["qtypes"] = new JsonArray("A")) },
        { "a deny rule without block_page", Mutated(policy => Rule(policy, 0).Remove("block_page")) },
        { "a deny rule without report", Mutated(policy => Rule(policy, 0).Remove("report")) },
        { "an empty report", Mutated(policy => Rule(policy, 0)["report"] = "") },
        { "an address that isn't one", Mutated(policy => { Rule(policy, 0)["block_page"] = true; Rule(policy, 0)["address"] = "nowhere"; }) },
        { "an address on a bypass rule", Mutated(policy => Rule(policy, 3)["address"] = "192.0.2.1") },
        { "block_page on a bypass rule", Mutated(policy => Rule(policy, 3)["block_page"] = false) },
        { "a category without a name", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => c.Remove("name")))) },
        { "a category id of 0", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => c["id"] = 0))) },
        { "a negative category version", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => c["version"] = -1))) },
        { "a category version as text", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => c["version"] = "7"))) },
        { "two categories with one id", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(), CategoryNode())) },
        { "a category regex that isn't an entry body", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => c["regex"] = new JsonArray("(?i)tiktok")))) },
        { "a category without answer", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => c.Remove("answer")))) },
        { "a category answer that isn't block, nxdomain or nodata", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => c["answer"] = "refused"))) },
        { "a block page on a category answered nxdomain", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => c["answer"] = "nxdomain"))) },
        { "a block page on a category that yields", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => { c["block_page"] = true; c["yields_to_bypass"] = true; }))) },
        { "an exception with an empty key", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => c["except"] = new JsonArray(new JsonObject { ["key"] = "", ["clients"] = new JsonArray("192.168.1.10") })))) },
        { "two exceptions with one key", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => c["except"] = new JsonArray(new JsonObject { ["key"] = "a.example", ["clients"] = new JsonArray("192.168.1.10") }, new JsonObject { ["key"] = "a.example", ["clients"] = new JsonArray("192.168.1.20") })))) },
        { "an exception client that isn't an address", Mutated(policy => policy["categories"] = new JsonArray(CategoryNode(c => c["except"] = new JsonArray(new JsonObject { ["key"] = "a.example", ["clients"] = new JsonArray("not-an-ip") })))) },
        { "a filter list without a name", Mutated(policy => policy["filter_lists"] = new JsonArray(new JsonObject { ["id"] = 2, ["version"] = 9 })) },
        { "a filter list id of 0", Mutated(policy => policy["filter_lists"] = new JsonArray(new JsonObject { ["id"] = 0, ["name"] = "Ads", ["version"] = 9 })) },
        { "a negative filter list version", Mutated(policy => policy["filter_lists"] = new JsonArray(new JsonObject { ["id"] = 2, ["name"] = "Ads", ["version"] = -1 })) },
        { "a filter list version as text", Mutated(policy => policy["filter_lists"] = new JsonArray(new JsonObject { ["id"] = 2, ["name"] = "Ads", ["version"] = "9" })) },
        { "two filter lists with one id", Mutated(policy => policy["filter_lists"] = new JsonArray(new JsonObject { ["id"] = 2, ["name"] = "Ads", ["version"] = 9, ["own"] = false }, new JsonObject { ["id"] = 2, ["name"] = "More", ["version"] = 3, ["own"] = false })) },
        { "a filter list without own", Mutated(policy => policy["filter_lists"] = new JsonArray(new JsonObject { ["id"] = 2, ["name"] = "Ads", ["version"] = 9 })) },
        { "a filter list's own as text", Mutated(policy => policy["filter_lists"] = new JsonArray(new JsonObject { ["id"] = 2, ["name"] = "Ads", ["version"] = 9, ["own"] = "yes" })) },
        { "a rewrite scope that isn't own or all", Mutated(policy => policy["rewrite_scope"] = "every") },
        { "a rewrite scope as a number", Mutated(policy => policy["rewrite_scope"] = 1) },
        { "client refs as an array", Mutated(policy => policy["client_refs"] = new JsonArray()) },
        { "a client ref that isn't a device, person or group", Mutated(policy => policy["client_refs"] = new JsonObject { ["user:1"] = new JsonArray() }) },
        { "a client ref address that isn't IPv4", Mutated(policy => policy["client_refs"] = new JsonObject { ["device:1"] = new JsonArray("fd00::1") }) },
        { "a local name with both answers", Mutated(policy => policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "nas.home", ["a"] = "192.168.1.60", ["cname"] = "nas.example" })) },
        { "a local name with no answer", Mutated(policy => policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "nas.home" })) },
        { "a local name with an IPv6 address", Mutated(policy => policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "nas.home", ["a"] = "fd00::60" })) },
        { "a local name with a null address", Mutated(policy => policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "nas.home", ["a"] = null })) },
        { "a local name in upper case", Mutated(policy => policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "NAS.home", ["a"] = "192.168.1.60" })) },
        { "a local alias with the root dot", Mutated(policy => policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "nas.home", ["cname"] = "nas.example." })) },
        { "a single-label local name", Mutated(policy => policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "printer", ["a"] = "192.168.1.50" })) },
        { "a local name with an underscore", Mutated(policy => policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "my_printer.home", ["a"] = "192.168.1.50" })) },
        { "a local name whose last label is a number", Mutated(policy => policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "nas.home", ["cname"] = "192.168.001.050" })) },
        { "a wildcard below the first label", Mutated(policy => policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "lab.*.home", ["a"] = "192.168.1.60" })) },
        { "an unknown local-name key", Mutated(policy => policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "nas.home", ["a"] = "192.168.1.60", ["ttl"] = 60 })) },
        { "local names as an object", Mutated(policy => policy["local_names"] = new JsonObject()) },
        { "a local name that isn't an object", Mutated(policy => policy["local_names"] = new JsonArray("nas.home")) },
        { "a SafeSearch rewrite without hosts or a cname", Mutated(policy => policy["safesearch"]!["rewrites"] = new JsonArray(new JsonObject { ["engine"] = "google" })) },
        { "safesearch as an array", Mutated(policy => policy["safesearch"] = new JsonArray()) },
        { "protections set to null", Mutated(policy => policy["protections"] = null) },
        { "a SafeSearch rewrite to an address", WithGoogleRewrite(rewrite => { rewrite.Remove("cname"); rewrite["a"] = "216.239.38.120"; }) },
        { "a SafeSearch rewrite with an address besides its cname", WithGoogleRewrite(rewrite => rewrite["a"] = "216.239.38.120") },
        { "a SafeSearch rewrite with a key this build doesn't know", WithGoogleRewrite(rewrite => rewrite["aaaa"] = "2001:4860:4802:32::78") },
        { "an empty SafeSearch host list", WithGoogleRewrite(rewrite => rewrite["hosts"] = new JsonArray()) },
        { "an upper-case SafeSearch host", WithGoogleRewrite(rewrite => rewrite["hosts"] = new JsonArray("WWW.google.com")) },
        { "a SafeSearch cname with the root dot", WithGoogleRewrite(rewrite => rewrite["cname"] = "forcesafesearch.google.com.") },
        { "a SafeSearch rewrite without an engine", WithGoogleRewrite(rewrite => rewrite.Remove("engine")) },
        { "a SafeSearch host in two rewrites", Mutated(policy => policy["safesearch"]!["rewrites"] = new JsonArray(GoogleRewrite(), GoogleRewrite())) },
        { "a SafeSearch client that isn't an address", Mutated(policy => policy["safesearch"]!["on"] = new JsonArray("not-an-ip")) },
        { "the SafeSearch switch as text", Mutated(policy => policy["safesearch"]!["default"] = "true") },
        { "SafeSearch off set to null", Mutated(policy => policy["safesearch"]!["off"] = null) },
        { "aaaa_filter as text", Mutated(policy => policy["protections"]!["aaaa_filter"] = "true") },
        { "protections without rebinding", Mutated(policy => policy["protections"]!.AsObject().Remove("rebinding")) },
        { "an unknown protections key", Mutated(policy => policy["protections"]!["ipv6"] = true) },
        { "an unknown top-level key", Mutated(policy => policy["upstream"] = "192.168.1.1") },
        { "rebinding_allowed set to null", Mutated(policy => policy["protections"]!["rebinding_allowed"] = null) },
        { "an upper-case rebinding exception", Mutated(policy => policy["protections"]!["rebinding_allowed"] = new JsonArray("Plex.Direct")) },
        { "a rebinding exception with the root dot", Mutated(policy => policy["protections"]!["rebinding_allowed"] = new JsonArray("plex.direct.")) },
        { "a rebinding exception that isn't text", Mutated(policy => policy["protections"]!["rebinding_allowed"] = new JsonArray(3)) },
        { "an empty rebinding exception", Mutated(policy => policy["protections"]!["rebinding_allowed"] = new JsonArray("")) },
        { "backup_resolver set to null", Mutated(policy => policy["backup_resolver"] = null) },
        { "backup_resolver as text", Mutated(policy => policy["backup_resolver"] = "https://dns.google/dns-query (8.8.8.8)") },
        { "a plain-DNS backup server", Mutated(policy => policy["backup_resolver"] = new JsonArray("8.8.8.8")) },
        { "a backup server over TLS", Mutated(policy => policy["backup_resolver"] = new JsonArray("tls://dns.google:853 (8.8.8.8)")) },
        { "a backup server that is only the scheme", Mutated(policy => policy["backup_resolver"] = new JsonArray("https://")) },
        { "a backup server that isn't text", Mutated(policy => policy["backup_resolver"] = new JsonArray(8)) },
    };

    [Theory]
    [MemberData(nameof(MalformedPolicies))]
    public void A_malformed_policy_is_refused(string problem, string json)
    {
        Exception? error = Record.Exception(() => PolicySnapshot.Parse(json));

        Assert.True(error is PolicyFormatException, $"{problem}: expected PolicyFormatException, got {error?.GetType().Name ?? "no exception"}");
    }

    [Fact]
    public void A_refusal_names_the_field_it_found()
    {
        string json = Mutated(policy => Rule(policy, 3)["qtypes"] = new JsonArray("MX"));

        PolicyFormatException error = Assert.Throws<PolicyFormatException>(() => PolicySnapshot.Parse(json));
        Assert.Contains("rules[3].qtypes", error.Message);
    }

    [Fact]
    public void A_policy_written_before_the_backup_resolver_existed_loads_with_the_backup_off()
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(Example);

        Assert.False(snapshot.Backup.IsOn);
        Assert.Empty(snapshot.Backup.Servers);
    }

    [Fact]
    public void An_empty_backup_resolver_turns_the_backup_off()
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(Mutated(policy => policy["backup_resolver"] = new JsonArray()));

        Assert.False(snapshot.Backup.IsOn);
    }

    [Fact]
    public void The_backup_servers_are_read_in_policy_order()
    {
        string[] servers = ["https://dns.google/dns-query (8.8.8.8)", "https://dns.google/dns-query (8.8.4.4)"];

        PolicySnapshot snapshot = PolicySnapshot.Parse(Mutated(policy => policy["backup_resolver"] = new JsonArray(servers[0], servers[1])));

        Assert.True(snapshot.Backup.IsOn);
        Assert.Equal(servers, snapshot.Backup.Servers);
    }

    [Fact]
    public void A_category_is_read_with_its_set_reference_regex_keys_and_exceptions()
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(Mutated(policy => policy["categories"] = new JsonArray(CategoryNode())));
        CategoryRule category = Assert.Single(snapshot.Categories);

        Assert.Equal((3L, "Category 3", 7L, true, false), (category.Id, category.Name, category.Version, category.BlockPage, category.YieldsToBypass));
        Assert.Equal(new SetReference("category-3", 7), Assert.Single(snapshot.SetReferences));
        Assert.Equal(new[] { "[a-z0-9_-]*mqtt[a-z0-9_-]*.facebook.com" }, category.PatternKeys);
        Assert.True(category.AppliesTo(IPAddress.Parse("192.168.1.10")));
        Assert.False(category.AppliesTo(IPAddress.Parse("192.168.1.30")));
        Assert.True(category.Spares("app-measurement.com", IPAddress.Parse("192.168.1.10")));
        Assert.False(category.Spares("app-measurement.com", IPAddress.Parse("192.168.1.20")));
    }

    [Fact]
    public void Filter_lists_are_read_in_policy_order_and_their_sets_follow_the_categories()
    {
        string json = TestFilterLists.WithLists(Json([], categories: [Category(3, 7)]), TestFilterLists.Entry(5, 11), TestFilterLists.Entry(2, 9));

        PolicySnapshot snapshot = PolicySnapshot.Parse(json);

        Assert.Equal(new long[] { 5, 2 }, snapshot.FilterLists.Select(list => list.Id));
        Assert.Equal(new[] { new SetReference("category-3", 7), new SetReference("filterlist-5", 11), new SetReference("filterlist-2", 9) }, snapshot.SetReferences);
    }

    [Fact]
    public void SafeSearch_is_read_field_by_field()
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(WithSafeSearch(Example, SafeSearchBlock(householdDefault: true, on: JsonList("192.168.1.10"), off: JsonList("192.168.1.30"))));
        SafeSearchPolicy safeSearch = snapshot.SafeSearch;

        Assert.True(safeSearch.Default);
        Assert.Equal(IPAddress.Parse("192.168.1.10"), Assert.Single(safeSearch.OnClients));
        Assert.Equal(IPAddress.Parse("192.168.1.30"), Assert.Single(safeSearch.OffClients));
        Assert.Equal(2, safeSearch.Rewrites.Count);
        Assert.Equal("google", safeSearch.Rewrites[0].Engine);
        Assert.Equal("www.google.com", Assert.Single(safeSearch.Rewrites[0].Hosts));
        Assert.Equal("forcesafesearch.google.com", safeSearch.Rewrites[0].Target);
    }

    [Fact]
    public void Local_names_are_read_in_policy_order()
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(WithLocalNames(LocalNames(LocalAddress("optigate.home", BlockPageIp), LocalAlias("*.lab.home", "nas.home"))));

        Assert.Equal(2, snapshot.LocalNames.Count);
        LocalNameEntry first = snapshot.LocalNames[0];
        LocalNameEntry second = snapshot.LocalNames[1];
        Assert.Equal(("optigate.home", IPAddress.Parse(BlockPageIp), (string?)null, false), (first.Name, first.Address, first.Target, first.IsWildcard));
        Assert.Equal(("lab.home", (IPAddress?)null, "nas.home", true), (second.Suffix, second.Address, second.Target, second.IsWildcard));
    }

    [Fact]
    public void Own_the_rewrite_scope_and_the_client_refs_are_read()
    {
        string json = Mutated(policy =>
        {
            policy["filter_lists"] = new JsonArray(new JsonObject { ["id"] = 2, ["name"] = "Ads", ["version"] = 9, ["own"] = true });
            policy["rewrite_scope"] = "all";
            policy["client_refs"] = new JsonObject { ["person:1"] = new JsonArray("192.168.1.10") };
        });

        PolicySnapshot snapshot = PolicySnapshot.Parse(json);

        Assert.True(snapshot.FilterLists[0].Own);
        Assert.Equal(RewriteScope.All, snapshot.RewriteScope);
        Assert.True(snapshot.ClientRefs.Holds("person:1", System.Net.IPAddress.Parse("192.168.1.10")));
        Assert.False(snapshot.ClientRefs.Holds("person:2", System.Net.IPAddress.Parse("192.168.1.10")));
    }
}
