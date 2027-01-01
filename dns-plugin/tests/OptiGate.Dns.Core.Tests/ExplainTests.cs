using System.Net;
using System.Text.Json.Nodes;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.Core.Tests;

public sealed class ExplainTests : IDisposable
{
    static readonly IPAddress Kid = IPAddress.Parse("192.168.1.10");
    static readonly IPAddress Teen = IPAddress.Parse("192.168.1.30");
    static readonly IPAddress Box = IPAddress.Loopback;
    static readonly IPAddress Page = IPAddress.Parse(BlockPageIp);
    static readonly string FixtureDirectory = Path.Combine(AppContext.BaseDirectory, "dns_contract");

    readonly string _directory = Directory.CreateTempSubdirectory("optigate-dns-").FullName;
    readonly SetCache _cache;

    public ExplainTests()
    {
        _cache = new SetCache(_directory);
    }

    public void Dispose()
    {
        _cache.Dispose();
        Directory.Delete(_directory, recursive: true);
    }

    [Fact]
    public void Every_contract_case_is_explained_with_the_decision_decide_gives()
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(File.ReadAllText(Path.Combine(FixtureDirectory, "policy.json")));
        using SetCache sets = new(Path.Combine(FixtureDirectory, SetCache.DirectoryName));
        PolicyEngine engine = new(snapshot, sets.Open(snapshot.SetReferences), FilterListRulesFile.ReadAll(Path.Combine(FixtureDirectory, SetCache.DirectoryName), snapshot.FilterLists));
        JsonArray cases = JsonNode.Parse(File.ReadAllText(Path.Combine(FixtureDirectory, "decisions.json")))!.AsArray();
        List<string> mismatches = [];

        foreach (JsonNode? node in cases)
        {
            IPAddress client = IPAddress.Parse(node!["client"]!.GetValue<string>());
            string name = node["name"]!.GetValue<string>();
            QueryType type = ContractLine.QueryTypeOf(node["qtype"]!.GetValue<string>());
            Explanation explanation = engine.Explain(client, name, type);

            if (explanation.Decision != engine.Decide(client, name, type))
                mismatches.Add($"{client} {name} {type}: explained {explanation.Decision}");

            if (explanation.Decision.Kind is DecisionKind.Block && explanation.Items.FirstOrDefault()?.Role != ExplainRole.Decided)
                mismatches.Add($"{client} {name} {type}: a block without its deciding source");
        }

        Assert.NotEmpty(cases);
        Assert.Empty(mismatches);
    }

    [Fact]
    public void The_box_and_no_policy_name_their_step_and_nothing_else()
    {
        Explanation box = Engine(Deny(Suffix("example.com"))).Explain(Box, "example.com", QueryType.A);

        Assert.Equal(Decision.AllowBypass, box.Decision);
        Assert.Equal(DecisionStep.Box, box.Step);
        Assert.Empty(box.Items);

        Explanation none = PolicyEngine.NoPolicy.Explain(Kid, "example.com", QueryType.A);

        Assert.Equal(Decision.ServFail, none.Decision);
        Assert.Equal(DecisionStep.NoPolicy, none.Step);
    }

    [Fact]
    public void A_deny_names_its_rule_and_an_exact_rule_names_the_query()
    {
        PolicyEngine engine = EngineWithBlockPage(Bypass(Suffix("example.com")), Deny(Exact("a.example", "b.example"), blockPage: true, report: "dns_hard_deny"));

        Explanation explanation = engine.Explain(Kid, "B.Example.", QueryType.A);

        Assert.Equal(DecisionStep.Hard, explanation.Step);
        Assert.Equal(Decision.Block(Page, "dns_hard_deny", null, null), explanation.Decision);
        Assert.Equal([new ExplainItem(ExplainRole.Decided, new RuleSource(1, "deny", "exact:b.example", "dns_hard_deny", true, null))], explanation.Items);
    }

    [Fact]
    public void An_nxdomain_rule_decides_first()
    {
        Explanation explanation = Engine(Deny(Suffix("example.com")), NxDomain(Suffix("use-application-dns.net"))).Explain(Kid, "use-application-dns.net", QueryType.A);

        Assert.Equal(DecisionStep.NxDomain, explanation.Step);
        Assert.Equal(new RuleSource(1, "nxdomain", "suffix:use-application-dns.net", null, false, null), explanation.Items.Single().Source);
    }

    [Fact]
    public void A_bypass_names_its_rule_and_its_query_types_and_strip_names_its_rule()
    {
        PolicyEngine engine = Engine(Bypass(Suffix("ok.example"), qtypes: JsonList("A", "AAAA")), StripHttps(Suffix("strip.example")));

        Explanation bypass = engine.Explain(Kid, "www.ok.example", QueryType.AAAA);
        Explanation strip = engine.Explain(Kid, "strip.example", QueryType.HTTPS);

        Assert.Equal(DecisionStep.Bypass, bypass.Step);
        Assert.Equal(new RuleSource(0, "bypass", "suffix:ok.example", null, false, "A|AAAA"), bypass.Items.Single().Source);
        Assert.Equal(DecisionStep.Strip, strip.Step);
        Assert.Equal("strip_https", ((RuleSource)strip.Items.Single().Source).Action);
        Assert.Equal(DecisionStep.Normal, engine.Explain(Kid, "strip.example", QueryType.A).Step);
    }

    [Fact]
    public void A_bypass_that_does_not_cover_the_query_type_is_not_named()
    {
        PolicyEngine engine = Engine(Bypass(Suffix("ok.example"), qtypes: JsonList("A")), Bypass(Suffix("www.ok.example")));

        Explanation explanation = engine.Explain(Kid, "www.ok.example", QueryType.AAAA);

        Assert.Equal(new RuleSource(1, "bypass", "suffix:www.ok.example", null, false, null), explanation.Items.Single().Source);
    }

    [Fact]
    public void A_category_names_the_entry_that_hits_before_one_that_spares()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com", "m.tiktok.com");
        string category = Category(3, 7, except: $"[{Except("tiktok.com", "192.168.1.10")}]");
        PolicyEngine engine = EngineWithSets(_cache, [], [category]);

        Explanation explanation = engine.Explain(Kid, "m.tiktok.com", QueryType.A);

        Assert.Equal(new ExplainItem(ExplainRole.Decided, new CategorySource(3, "m.tiktok.com", false)), explanation.Items.Single());
    }

    [Fact]
    public void A_regex_category_entry_is_named_by_its_key()
    {
        const string key = @"[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com";
        TestSets.WriteNames(_directory, "category-3", 7);
        PolicyEngine engine = EngineWithSets(_cache, [], [Category(3, 7, regex: [key])]);

        Explanation explanation = engine.Explain(Kid, "edge-mqtt.facebook.com", QueryType.A);

        Assert.True(((CategorySource)explanation.Items.Single().Source).Regex);
    }

    [Fact]
    public void A_category_names_its_entry_a_spared_entry_is_a_note_and_a_bypass_lifts_a_yielding_category()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com");
        TestSets.WriteNames(_directory, "category-4", 8, "games.example");
        string spared = Category(3, 7, JsonList("192.168.1.10", "192.168.1.30"), blockPage: true, except: $"[{Except("tiktok.com", "192.168.1.10")}]");
        string yielding = Category(4, 8, yieldsToBypass: true);
        PolicyEngine engine = EngineWithSets(_cache, [Bypass(Suffix("ok.games.example"))], [spared, yielding], BlockPageIp);

        Explanation blocked = engine.Explain(Teen, "www.tiktok.com", QueryType.A);
        Explanation sparedFor = engine.Explain(Kid, "www.tiktok.com", QueryType.A);
        Explanation lifted = engine.Explain(Kid, "ok.games.example", QueryType.A);

        Assert.Equal(DecisionStep.Hard, blocked.Step);
        Assert.Equal(new ExplainItem(ExplainRole.Decided, new CategorySource(3, "tiktok.com", false)), blocked.Items.Single());
        Assert.Equal(DecisionStep.Normal, sparedFor.Step);
        Assert.Equal(new ExplainItem(ExplainRole.Spared, new CategorySource(3, "tiktok.com", false)), sparedFor.Items.Single());
        Assert.Equal(DecisionStep.Bypass, lifted.Step);
        Assert.Contains(new ExplainItem(ExplainRole.Lifted, new CategorySource(4, "games.example", false)), lifted.Items);
        Assert.Equal(DecisionStep.Soft, engine.Explain(Kid, "games.example", QueryType.A).Step);
    }

    [Fact]
    public void A_local_name_names_its_entry_exact_or_wildcard()
    {
        PolicyEngine engine = EngineWithLocalNames(LocalNames(LocalAddress("printer.home", "192.168.1.50"), LocalAlias("*.lab.home", "printer.home")));

        Assert.Equal(new LocalNameSource("printer.home"), engine.Explain(Kid, "printer.home", QueryType.A).Items.Single().Source);
        Assert.Equal(new LocalNameSource("*.lab.home"), engine.Explain(Kid, "x.y.lab.home", QueryType.A).Items.Single().Source);
        Assert.Equal(DecisionStep.LocalName, engine.Explain(Kid, "x.lab.home", QueryType.A).Step);
    }

    [Fact]
    public void Safesearch_names_its_engine_and_a_client_it_is_off_for_gets_a_note()
    {
        string policy = WithSafeSearch(Json([]), SafeSearchBlock(householdDefault: true, off: JsonList("192.168.1.30")));
        PolicyEngine engine = new(PolicySnapshot.Parse(policy));

        Explanation on = engine.Explain(Kid, "www.google.com", QueryType.A);
        Explanation off = engine.Explain(Teen, "www.google.com", QueryType.A);

        Assert.Equal(DecisionStep.SafeSearch, on.Step);
        Assert.Equal(new ExplainItem(ExplainRole.Decided, new SafeSearchSource("google", "www.google.com")), on.Items.Single());
        Assert.Equal(DecisionStep.Normal, off.Step);
        Assert.Equal(new ExplainItem(ExplainRole.SafeSearchOff, new SafeSearchSource("google", "www.google.com")), off.Items.Single());
    }

    [Fact]
    public void A_filter_list_block_names_its_entries_important_first_and_the_exceptions_it_overrules()
    {
        TestFilterLists.Write(_directory, 1, 7, [TestSets.Entry("ads.example"), TestSets.Entry("tracker.example", TestFilterLists.Important)]);
        TestFilterLists.Write(_directory, 2, 8, [TestSets.Entry("tracker.example", TestFilterLists.Allow)], "B\tR\t(?i)tracker");
        PolicyEngine engine = TestFilterLists.Engine(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(1, 7), TestFilterLists.Entry(2, 8)), _cache, _directory);

        Explanation explanation = engine.Explain(Teen, "tracker.example", QueryType.A);

        Assert.Equal(DecisionStep.FilterLists, explanation.Step);
        Assert.Equal(1L, explanation.Decision.ListId);
        Assert.Equal(
            [
                new ExplainItem(ExplainRole.Decided, new ListEntrySource(1, 7, "tracker.example", TestFilterLists.Important)),
                new ExplainItem(ExplainRole.Also, new ListLineSource(2, 8, 2, "(?i)tracker")),
                new ExplainItem(ExplainRole.Overruled, new ListEntrySource(2, 8, "tracker.example", TestFilterLists.Allow)),
            ],
            explanation.Items);
    }

    [Fact]
    public void An_exception_that_wins_is_a_note_with_the_blocks_it_overruled()
    {
        TestFilterLists.Write(_directory, 1, 7, [TestSets.Entry("ads.example")]);
        TestFilterLists.Write(_directory, 2, 8, [TestSets.Entry("ok.ads.example", TestFilterLists.Allow | TestFilterLists.Exact)]);
        PolicyEngine engine = TestFilterLists.Engine(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(1, 7), TestFilterLists.Entry(2, 8)), _cache, _directory);

        Explanation explanation = engine.Explain(Teen, "ok.ads.example", QueryType.A);

        Assert.Equal(DecisionStep.Normal, explanation.Step);
        Assert.Equal(
            [
                new ExplainItem(ExplainRole.Exception, new ListEntrySource(2, 8, "ok.ads.example", TestFilterLists.Allow | TestFilterLists.Exact)),
                new ExplainItem(ExplainRole.Overruled, new ListEntrySource(1, 7, "ads.example", 0)),
            ],
            explanation.Items);
        Assert.Equal(
            [new ExplainItem(ExplainRole.Decided, new ListEntrySource(1, 7, "ads.example", 0))],
            engine.Explain(Teen, "www.ok.ads.example", QueryType.A).Items);
    }

    [Fact]
    public void An_important_block_of_a_later_list_is_named_before_a_plain_one()
    {
        TestFilterLists.Write(_directory, 1, 7, [TestSets.Entry("ads.example")]);
        TestFilterLists.Write(_directory, 2, 8, [TestSets.Entry("ads.example", TestFilterLists.Important)]);
        PolicyEngine engine = TestFilterLists.Engine(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(1, 7), TestFilterLists.Entry(2, 8)), _cache, _directory);

        Explanation explanation = engine.Explain(Teen, "ads.example", QueryType.A);

        Assert.Equal(2L, explanation.Decision.ListId);
        Assert.Equal(
            [
                new ExplainItem(ExplainRole.Decided, new ListEntrySource(2, 8, "ads.example", TestFilterLists.Important)),
                new ExplainItem(ExplainRole.Also, new ListEntrySource(1, 7, "ads.example", 0)),
            ],
            explanation.Items);
    }

    [Fact]
    public void A_regex_group_names_only_the_rules_that_matched()
    {
        TestFilterLists.Write(_directory, 1, 7, [], "B\tR\t(?i)^ads\\.", "B\tR\t(?i)tracker", "B\tR\t(?i)\\.example$");
        PolicyEngine engine = TestFilterLists.Engine(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(1, 7)), _cache, _directory);

        Explanation explanation = engine.Explain(Teen, "ads.example", QueryType.A);

        Assert.Equal([2, 4], explanation.Items.Select(item => ((ListLineSource)item.Source).Line));
    }

    [Fact]
    public void A_cancelled_entry_and_line_name_the_list_whose_badfilter_cancelled_them()
    {
        TestFilterLists.Write(_directory, 1, 7, [TestSets.Entry("ads.example")], "B\tS\tads.example\tdnstype=1");
        TestFilterLists.Write(_directory, 2, 8, [TestSets.Entry("ads.example", TestFilterLists.Badfilter)], "B\tS\tads.example\tdnstype=1\tbadfilter");
        PolicyEngine engine = TestFilterLists.Engine(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(1, 7), TestFilterLists.Entry(2, 8)), _cache, _directory);

        Explanation explanation = engine.Explain(Teen, "ads.example", QueryType.A);

        Assert.Equal(DecisionKind.Allow, explanation.Decision.Kind);
        Assert.Equal(
            [
                new ExplainItem(ExplainRole.Cancelled, new ListEntrySource(1, 7, "ads.example", 0), 2),
                new ExplainItem(ExplainRole.Cancelled, new ListLineSource(1, 7, 2, "B\tS\tads.example\tdnstype=1"), 2),
            ],
            explanation.Items);
    }

    [Fact]
    public void A_custom_answer_decides_with_its_line_and_one_turned_off_names_the_exceptions_list()
    {
        TestFilterLists.Write(_directory, 1, 7, [TestSets.Entry("nas.example")],
            "B\tS\tnas.example\trewrite=NOERROR;A;192.168.1.60", "B\tS\tnas.example\trewrite=NOERROR;A;192.168.1.61");
        TestFilterLists.Write(_directory, 2, 8, [], "A\tS\tnas.example\trewrite=NOERROR;A;192.168.1.61");
        PolicyEngine engine = TestFilterLists.Engine(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(1, 7, own: true), TestFilterLists.Entry(2, 8)), _cache, _directory);

        Explanation explanation = engine.Explain(Teen, "nas.example", QueryType.A);

        Assert.Equal(Decision.Rewrite(1, null, [new AnswerRecord(QueryType.A, "192.168.1.60")]), explanation.Decision);
        Assert.Equal(
            [
                new ExplainItem(ExplainRole.Decided, new ListLineSource(1, 7, 2, "B\tS\tnas.example\trewrite=NOERROR;A;192.168.1.60")),
                new ExplainItem(ExplainRole.Overruled, new ListEntrySource(1, 7, "nas.example", 0)),
                new ExplainItem(ExplainRole.TurnedOff, new ListLineSource(1, 7, 3, "B\tS\tnas.example\trewrite=NOERROR;A;192.168.1.61"), 2),
            ],
            explanation.Items);
    }

    [Fact]
    public void A_fetched_lists_answer_out_of_scope_is_a_note()
    {
        TestFilterLists.Write(_directory, 2, 8, [], "B\tS\tredirect.example\trewrite=NOERROR;A;203.0.113.50");
        PolicyEngine engine = TestFilterLists.Engine(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 8)), _cache, _directory);

        Explanation explanation = engine.Explain(Teen, "redirect.example", QueryType.A);

        Assert.Equal((DecisionKind.Allow, DecisionStep.Normal), (explanation.Decision.Kind, explanation.Step));
        Assert.Equal(
            [new ExplainItem(ExplainRole.OutOfScope, new ListLineSource(2, 8, 2, "B\tS\tredirect.example\trewrite=NOERROR;A;203.0.113.50"))],
            explanation.Items);
    }
}
