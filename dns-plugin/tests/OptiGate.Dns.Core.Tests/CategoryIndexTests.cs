using System.Net;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.Core.Tests;

public sealed class CategoryIndexTests : IDisposable
{
    static readonly IPAddress Alex = IPAddress.Parse("192.168.1.10");
    static readonly IPAddress Sam = IPAddress.Parse("192.168.1.30");
    static readonly IPAddress Page = IPAddress.Parse(BlockPageIp);

    readonly string _directory = Directory.CreateTempSubdirectory("optigate-dns-").FullName;
    readonly SetCache _cache;

    public CategoryIndexTests()
    {
        _cache = new SetCache(_directory);
    }

    public void Dispose()
    {
        _cache.Dispose();
        Directory.Delete(_directory, recursive: true);
    }

    [Fact]
    public void A_listed_name_and_its_subdomains_are_blocked_for_the_categorys_clients_only()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com");
        PolicyEngine engine = EngineWithSets(_cache, [], [Category(3, 7, JsonList("192.168.1.10"), blockPage: true)], BlockPageIp);

        Assert.Equal(Decision.Block(Page, CategoryRule.Reason, 3, null), engine.Decide(Alex, "tiktok.com", QueryType.A));
        Assert.Equal(Decision.Block(Page, CategoryRule.Reason, 3, null), engine.Decide(Alex, "WWW.TikTok.com.", QueryType.AAAA));
        Assert.Equal(Decision.Allow, engine.Decide(Alex, "eviltiktok.com", QueryType.A));
        Assert.Equal(Decision.Allow, engine.Decide(Sam, "tiktok.com", QueryType.A));
    }

    [Fact]
    public void An_exception_spares_its_clients_from_that_entry_only()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com", "m.tiktok.com");
        string category = Category(3, 7, JsonList("192.168.1.10", "192.168.1.30"), except: $"[{Except("tiktok.com", "192.168.1.10")}]");
        PolicyEngine engine = EngineWithSets(_cache, [], [category]);

        Assert.Equal(Decision.Allow, engine.Decide(Alex, "tiktok.com", QueryType.A));
        Assert.Equal(Decision.Allow, engine.Decide(Alex, "www.tiktok.com", QueryType.A));
        Assert.Equal(DecisionKind.Block, engine.Decide(Alex, "m.tiktok.com", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Block, engine.Decide(Sam, "tiktok.com", QueryType.A).Kind);
    }

    [Fact]
    public void A_regex_entry_blocks_and_is_spared_by_its_pattern_without_backslashes()
    {
        TestSets.WriteNames(_directory, "category-3", 7);
        string category = Category(3, 7, regex: [@"[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com"], except: $"[{Except("[a-z0-9_-]*mqtt[a-z0-9_-]*.facebook.com", "192.168.1.10")}]");
        PolicyEngine engine = EngineWithSets(_cache, [], [category]);

        Assert.Equal(Decision.Block(null, CategoryRule.Reason, 3, null), engine.Decide(Sam, "edge-mqtt.facebook.com", QueryType.A));
        Assert.Equal(Decision.Allow, engine.Decide(Alex, "edge-mqtt.facebook.com", QueryType.A));
        Assert.Equal(Decision.Allow, engine.Decide(Sam, "www.facebook.com", QueryType.A));
    }

    [Fact]
    public void A_category_that_yields_is_lifted_by_a_bypass_and_one_that_does_not_is_not()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com");
        TestSets.WriteNames(_directory, "category-4", 8, "roblox.com");
        string[] bypasses = [Bypass(Suffix("tiktok.com")), Bypass(Suffix("roblox.com"))];
        PolicyEngine engine = EngineWithSets(_cache, bypasses, [Category(3, 7, yieldsToBypass: true), Category(4, 8, blockPage: true)], BlockPageIp);

        Assert.Equal(Decision.AllowBypass, engine.Decide(Sam, "tiktok.com", QueryType.A));
        Assert.Equal(Decision.Block(Page, CategoryRule.Reason, 4, null), engine.Decide(Sam, "roblox.com", QueryType.A));
    }

    [Fact]
    public void A_category_shows_the_block_page_only_when_it_and_the_policy_both_ask_for_it()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com");
        TestSets.WriteNames(_directory, "category-4", 8, "roblox.com");
        TestSets.WriteNames(_directory, "category-5", 9, "snapchat.com");
        string[] categories = [Category(3, 7, blockPage: true), Category(4, 8), Category(5, 9, yieldsToBypass: true)];
        PolicyEngine withPage = EngineWithSets(_cache, [], categories, BlockPageIp);
        PolicyEngine withoutPage = EngineWithSets(_cache, [], categories);

        Assert.Equal(Decision.Block(Page, CategoryRule.Reason, 3, null), withPage.Decide(Sam, "tiktok.com", QueryType.A));
        Assert.Equal(Decision.Block(null, CategoryRule.Reason, 4, null), withPage.Decide(Sam, "roblox.com", QueryType.A));
        Assert.Equal(Decision.Block(null, CategoryRule.Reason, 5, null), withPage.Decide(Sam, "snapchat.com", QueryType.A));
        Assert.Equal(Decision.Block(null, CategoryRule.Reason, 3, null), withoutPage.Decide(Sam, "tiktok.com", QueryType.A));
    }

    [Fact]
    public void A_category_answering_nxdomain_answers_its_hits_so_with_its_reason_and_no_page()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "mask.relay.example");
        TestSets.WriteNames(_directory, "category-4", 8, "roblox.com");
        string[] categories = [Category(3, 7, answer: "nxdomain"), Category(4, 8, yieldsToBypass: true, answer: "nodata")];
        PolicyEngine engine = EngineWithSets(_cache, [], categories, BlockPageIp);

        Assert.Equal(Decision.CategoryAnswer(DecisionKind.NxDomain, 3), engine.Decide(Sam, "mask.relay.example", QueryType.A));
        Assert.Equal(Decision.CategoryAnswer(DecisionKind.NxDomain, 3), engine.Decide(Sam, "x.mask.relay.example", QueryType.HTTPS));
        Assert.Equal(Decision.CategoryAnswer(DecisionKind.NoData, 4), engine.Decide(Sam, "roblox.com", QueryType.A));
        Assert.Equal(CategoryRule.Reason, engine.Decide(Sam, "mask.relay.example", QueryType.A).Reason);
    }

    [Fact]
    public void A_name_also_in_a_blocking_category_or_rule_keeps_the_block_and_its_page()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "mask.relay.example");
        TestSets.WriteNames(_directory, "category-4", 8, "relay.example");
        TestSets.WriteNames(_directory, "category-5", 9, "relay.example");
        PolicyEngine mixed = EngineWithSets(_cache, [], [Category(3, 7, answer: "nxdomain"), Category(4, 8, blockPage: true)], BlockPageIp);
        PolicyEngine twoAnswers = EngineWithSets(_cache, [], [Category(3, 7, answer: "nxdomain"), Category(5, 9, answer: "nodata")], BlockPageIp);
        PolicyEngine withRule = EngineWithSets(_cache, [Deny(Suffix("relay.example"), report: "dns_hard_deny")], [Category(3, 7, answer: "nxdomain")], BlockPageIp);

        Assert.Equal(Decision.Block(Page, CategoryRule.Reason, 3, null), mixed.Decide(Sam, "mask.relay.example", QueryType.A));
        Assert.Equal(Decision.Block(null, CategoryRule.Reason, 3, null), twoAnswers.Decide(Sam, "mask.relay.example", QueryType.A));
        Assert.Equal(Decision.Block(null, "dns_hard_deny", null, null), withRule.Decide(Sam, "mask.relay.example", QueryType.A));
    }

    [Fact]
    public void A_deny_rule_matching_too_keeps_its_own_reason_and_names_no_category()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com");
        PolicyEngine engine = EngineWithSets(_cache, [Deny(Suffix("tiktok.com"), report: "dns_hard_deny")], [Category(3, 7, blockPage: true)], BlockPageIp);

        Assert.Equal(Decision.Block(Page, "dns_hard_deny", null, null), engine.Decide(Sam, "tiktok.com", QueryType.A));
    }

    [Fact]
    public void A_category_regex_the_engine_cannot_build_is_skipped_and_listed()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com");
        PolicyEngine engine = EngineWithSets(_cache, [], [Category(3, 7, regex: ["(?=a)b"])]);

        Assert.StartsWith("category 3 regex 0: ", Assert.Single(engine.SkippedRegex));
        Assert.Equal(DecisionKind.Block, engine.Decide(Sam, "tiktok.com", QueryType.A).Kind);
    }
}
