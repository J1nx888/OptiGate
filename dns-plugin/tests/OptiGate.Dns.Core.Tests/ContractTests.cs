using System.Net;
using System.Text.Json.Nodes;

namespace OptiGate.Dns.Core.Tests;

/// <summary>
/// The contract fixture (tests/dns_contract/, written by build_fixture.py): this engine must give the Python
/// reference_decide() result for every case, reading the same policy.json and set files. tests/test_dns_contract.py
/// checks the same files.
/// </summary>
public sealed class ContractTests
{
    static readonly string FixtureDirectory = Path.Combine(AppContext.BaseDirectory, "dns_contract");

    [Fact]
    public void Every_contract_case_gets_the_python_reference_decision()
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(File.ReadAllText(Path.Combine(FixtureDirectory, "policy.json")));
        using SetCache sets = new(Path.Combine(FixtureDirectory, SetCache.DirectoryName));
        PolicyEngine engine = new(snapshot, sets.Open(snapshot.SetReferences), FilterListRulesFile.ReadAll(Path.Combine(FixtureDirectory, SetCache.DirectoryName), snapshot.FilterLists));
        Assert.Empty(engine.SkippedRegex);

        JsonArray cases = JsonNode.Parse(File.ReadAllText(Path.Combine(FixtureDirectory, "decisions.json")))!.AsArray();
        Assert.NotEmpty(cases);

        List<string> mismatches = [];

        foreach (JsonNode? node in cases)
        {
            JsonObject expected = node!.AsObject();
            string client = expected["client"]!.GetValue<string>();
            string name = expected["name"]!.GetValue<string>();
            string qtype = expected["qtype"]!.GetValue<string>();

            Decision decision = engine.Decide(IPAddress.Parse(client), name, ContractLine.QueryTypeOf(qtype));
            string want = ContractLine.Canonical(expected);
            string got = ContractLine.Canonical(ContractLine.Of(client, name, qtype, decision));

            if (want != got)
                mismatches.Add($"want {want}, got {got}");
        }

        Assert.Empty(mismatches);
    }

    [Fact]
    public void The_set_files_python_wrote_load_with_the_versions_and_sizes_the_policy_names()
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(File.ReadAllText(Path.Combine(FixtureDirectory, "policy.json")));
        using SetCache sets = new(Path.Combine(FixtureDirectory, SetCache.DirectoryName));
        PolicyEngine engine = new(snapshot, sets.Open(snapshot.SetReferences), FilterListRulesFile.ReadAll(Path.Combine(FixtureDirectory, SetCache.DirectoryName), snapshot.FilterLists));

        Assert.Equal(new[] { "category-1", "category-2", "category-3", "filterlist-1", "filterlist-2" }, engine.Sets.Select(set => set.Name));
        Assert.Equal(new[] { 5000000001L, 5000000002L, 5000000003L, 6000000002L, 6000000003L }, engine.Sets.Select(set => set.Version));
        Assert.Equal(new[] { 3L, 5002L, 3L, 6L, 1L }, engine.Sets.Select(set => set.Count));
    }

    [Fact]
    public void The_household_list_blocks_the_answer_address_it_names()
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(File.ReadAllText(Path.Combine(FixtureDirectory, "policy.json")));
        using SetCache sets = new(Path.Combine(FixtureDirectory, SetCache.DirectoryName));
        PolicyEngine engine = new(snapshot, sets.Open(snapshot.SetReferences), FilterListRulesFile.ReadAll(Path.Combine(FixtureDirectory, SetCache.DirectoryName), snapshot.FilterLists));

        Assert.Equal(1L, engine.DecideAddresses(IPAddress.Parse("192.168.1.30"), "ads-cdn.example", QueryType.A, [IPAddress.Parse("203.0.113.7")]).ListId);
        Assert.Equal(DecisionKind.Allow, engine.DecideAddresses(IPAddress.Parse("192.168.1.30"), "ads-cdn.example", QueryType.A, [IPAddress.Parse("203.0.113.8")]).Kind);
    }

    [Fact]
    public void The_backup_servers_python_wrote_are_read_in_order()
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(File.ReadAllText(Path.Combine(FixtureDirectory, "policy.json")));

        Assert.Equal(
            new[]
            {
                "https://cloudflare-dns.com/dns-query (1.1.1.1)",
                "https://cloudflare-dns.com/dns-query (1.0.0.1)",
                "https://dns.google/dns-query (8.8.8.8)",
                "https://dns.google/dns-query (8.8.4.4)",
            },
            snapshot.Backup.Servers);
    }

    [Fact]
    public void The_shared_lists_answer_rules_block_and_the_scope_all_lets_it_answer()
    {
        string json = File.ReadAllText(Path.Combine(FixtureDirectory, "policy.json"));
        string sets = Path.Combine(FixtureDirectory, SetCache.DirectoryName);
        using SetCache cache = new(sets);
        PolicyEngine own = TestFilterLists.Engine(json, cache, sets);
        PolicyEngine all = TestFilterLists.Engine(TestFilterLists.With(json, "rewrite_scope", "\"all\""), cache, sets);
        IPAddress teen = IPAddress.Parse("192.168.1.30");

        Assert.Equal(2L, own.DecideAddresses(teen, "cdn.example", QueryType.AAAA, [IPAddress.Parse("2001:db8::7")]).ListId);
        Assert.Equal(2L, own.DecideAddresses(teen, "www.sbs.example", QueryType.A, [IPAddress.Parse("203.0.113.9")]).ListId);
        Assert.Equal(Decision.Rewrite(2, null, [new AnswerRecord(QueryType.A, "203.0.113.50")]), all.Decide(teen, "redirect.example", QueryType.A));
        Assert.Equal(DecisionKind.Allow, all.Decide(teen, "photos.example", QueryType.A).Kind);
    }
}
