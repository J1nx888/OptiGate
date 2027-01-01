using System.Net;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.Core.Tests;

public sealed class PolicyEngineTests
{
    static readonly IPAddress Kid = IPAddress.Parse("192.168.1.10");
    static readonly IPAddress Teen = IPAddress.Parse("192.168.1.30");
    static readonly IPAddress Stranger = IPAddress.Parse("192.168.1.99");
    static readonly IPAddress BlockPage = IPAddress.Parse(BlockPageIp);

    [Fact]
    public void A_suffix_rule_matches_the_name_and_its_subdomains_only()
    {
        PolicyEngine engine = Engine(Deny(Suffix("crunchyroll.com")));

        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "crunchyroll.com", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "www.crunchyroll.com", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "WWW.CrunchyRoll.com.", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Kid, "evilcrunchyroll.com", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Kid, "crunchyroll.com.evil", QueryType.A).Kind);
    }

    [Fact]
    public void An_exact_rule_does_not_cover_subdomains()
    {
        PolicyEngine engine = Engine(Deny(Exact("youtube.com")));

        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "youtube.com", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Kid, "music.youtube.com", QueryType.A).Kind);
    }

    [Fact]
    public void A_regex_rule_matches_with_the_non_backtracking_engine()
    {
        PolicyEngine engine = Engine(Deny(Regex(@"(?i)(?:^|\.)(?:[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com)$")));

        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "edge-mqtt.facebook.com", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "EDGE-MQTT.facebook.com", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Kid, "facebook.com", QueryType.A).Kind);
    }

    [Fact]
    public void A_scoped_rule_only_applies_to_its_clients()
    {
        PolicyEngine engine = Engine(Deny(Suffix("tiktok.com"), JsonList("192.168.1.10")));

        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "tiktok.com", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "tiktok.com", QueryType.A).Kind);
    }

    [Fact]
    public void An_unknown_client_only_gets_the_rules_for_every_client()
    {
        PolicyEngine engine = Engine(Deny(Suffix("tiktok.com"), JsonList("192.168.1.10")), Deny(Suffix("dns.google")));

        Assert.Equal(DecisionKind.Allow, engine.Decide(Stranger, "tiktok.com", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Block, engine.Decide(Stranger, "dns.google", QueryType.A).Kind);
    }

    [Fact]
    public void A_deny_beats_a_bypass()
    {
        PolicyEngine engine = Engine(
            Bypass(Suffix("example.com"), JsonList("192.168.1.10")), Deny(Suffix("example.com"), JsonList("192.168.1.10")));

        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "example.com", QueryType.A).Kind);
    }

    [Fact]
    public void The_https_strip_only_affects_https_queries()
    {
        PolicyEngine engine = Engine(StripHttps(Suffix("crunchyroll.com")));

        Assert.Equal(DecisionKind.Allow, engine.Decide(Kid, "crunchyroll.com", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Kid, "crunchyroll.com", QueryType.AAAA).Kind);
        Assert.Equal(Decision.NoData, engine.Decide(Kid, "crunchyroll.com", QueryType.HTTPS));
    }

    [Fact]
    public void A_deny_beats_the_https_strip()
    {
        PolicyEngine engine = Engine(StripHttps(Suffix("crunchyroll.com")), Deny(Suffix("crunchyroll.com")));

        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "crunchyroll.com", QueryType.HTTPS).Kind);
    }

    [Fact]
    public void A_bypass_honours_its_query_types()
    {
        PolicyEngine engine = Engine(
            Bypass(Exact("www.youtube-nocookie.com"), qtypes: JsonList("A", "AAAA")), Bypass(Exact("any.example")));

        Assert.Equal(DecisionKind.AllowBypass, engine.Decide(Kid, "www.youtube-nocookie.com", QueryType.A).Kind);
        Assert.Equal(DecisionKind.AllowBypass, engine.Decide(Kid, "www.youtube-nocookie.com", QueryType.AAAA).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Kid, "www.youtube-nocookie.com", QueryType.HTTPS).Kind);
        Assert.Equal(DecisionKind.AllowBypass, engine.Decide(Kid, "any.example", QueryType.HTTPS).Kind);
    }

    [Fact]
    public void The_block_page_needs_an_address_in_the_policy()
    {
        string[] rules = [Deny(Suffix("crunchyroll.com"), blockPage: true), Deny(Suffix("example.com"))];

        Decision withoutAddress = Engine(rules).Decide(Kid, "crunchyroll.com", QueryType.A);
        Assert.Equal(DecisionKind.Block, withoutAddress.Kind);
        Assert.False(withoutAddress.BlockPage);
        Assert.Null(withoutAddress.Address);

        PolicyEngine withAddress = EngineWithBlockPage(rules);
        Assert.Equal(Decision.Block(BlockPage, null, null, null), withAddress.Decide(Kid, "crunchyroll.com", QueryType.A));
        Assert.Equal(Decision.Block(null, null, null, null), withAddress.Decide(Kid, "example.com", QueryType.A));
    }

    [Fact]
    public void The_block_page_is_shown_when_any_matching_deny_asks_for_it()
    {
        PolicyEngine engine = EngineWithBlockPage(Deny(Suffix("example.com")), Deny(Exact("www.example.com"), blockPage: true));

        Decision decision = engine.Decide(Kid, "www.example.com", QueryType.A);
        Assert.True(decision.BlockPage);
        Assert.Equal(BlockPage, decision.Address);
    }

    [Fact]
    public void The_reason_comes_from_the_first_matching_deny_in_policy_order()
    {
        PolicyEngine suffixFirst = Engine(Deny(Suffix("example.com")), Deny(Exact("www.example.com"), report: "dns_hard_deny"));
        PolicyEngine exactFirst = Engine(Deny(Exact("www.example.com"), report: "dns_hard_deny"), Deny(Suffix("example.com")));

        Assert.Null(suffixFirst.Decide(Kid, "www.example.com", QueryType.A).Reason);
        Assert.Equal("dns_hard_deny", exactFirst.Decide(Kid, "www.example.com", QueryType.A).Reason);
    }

    [Fact]
    public void An_nxdomain_rule_wins_even_over_a_bypass()
    {
        PolicyEngine engine = Engine(Bypass(Exact("use-application-dns.net")), NxDomain(Exact("use-application-dns.net")));

        Assert.Equal(Decision.NxDomain, engine.Decide(Kid, "use-application-dns.net", QueryType.A));
    }

    [Fact]
    public void An_nxdomain_rule_wins_over_a_deny()
    {
        // A quarantined device's deny of every name meets Firefox's canary: step 4 comes before step 6.
        PolicyEngine engine = EngineWithBlockPage(
            Deny(Regex("(?i)^.+$"), JsonList("192.168.1.10"), blockPage: true), NxDomain(Exact("use-application-dns.net")));

        Assert.Equal(Decision.NxDomain, engine.Decide(Kid, "use-application-dns.net", QueryType.A));
        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "example.org", QueryType.A).Kind);
    }

    [Fact]
    public void An_nxdomain_rule_only_applies_to_its_clients()
    {
        PolicyEngine engine = Engine(NxDomain(Exact("use-application-dns.net"), JsonList("192.168.1.10")));

        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "use-application-dns.net", QueryType.A).Kind);
        Assert.Equal(DecisionKind.NxDomain, engine.Decide(Kid, "use-application-dns.net", QueryType.A).Kind);
    }

    [Fact]
    public void The_box_is_never_filtered()
    {
        PolicyEngine engine = Engine(Deny(Suffix("crunchyroll.com")));

        foreach (string box in new[] { "127.0.0.1", "127.0.0.53", "::1", "0.0.0.0", "::", "::ffff:127.0.0.1" })
            Assert.Equal(Decision.AllowBypass, engine.Decide(IPAddress.Parse(box), "crunchyroll.com", QueryType.A));
    }

    [Fact]
    public void Without_a_policy_the_box_resolves_and_everyone_else_gets_servfail()
    {
        PolicyEngine engine = PolicyEngine.NoPolicy;

        Assert.Equal(Decision.ServFail, engine.Decide(Kid, "example.com", QueryType.A));
        Assert.Equal(Decision.AllowBypass, engine.Decide(IPAddress.Loopback, "example.com", QueryType.A));
        Assert.False(engine.HasPolicy);
        Assert.Null(engine.Version);
        Assert.Null(engine.GeneratedAt);
        Assert.Empty(engine.SkippedRegex);
    }

    [Fact]
    public void An_ipv4_mapped_client_is_the_same_client_as_its_ipv4_address()
    {
        PolicyEngine engine = Engine(Deny(Suffix("tiktok.com"), JsonList("192.168.1.10")));

        Assert.Equal(DecisionKind.Block, engine.Decide(IPAddress.Parse("::ffff:192.168.1.10"), "tiktok.com", QueryType.A).Kind);
    }

    [Fact]
    public void A_regex_dotnet_cannot_run_in_linear_time_is_skipped_and_listed()
    {
        PolicyEngine engine = Engine(Deny(Regex("(?<=x)y")), Deny(Regex("([a-z")), Deny(Suffix("tiktok.com")));

        Assert.Equal(2, engine.SkippedRegex.Count);
        Assert.StartsWith("rule 0: ", engine.SkippedRegex[0]);
        Assert.StartsWith("rule 1: ", engine.SkippedRegex[1]);
        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "tiktok.com", QueryType.A).Kind);
    }

    [Fact]
    public void Nothing_matching_means_allow()
    {
        PolicyEngine engine = Engine(Deny(Suffix("tiktok.com")));

        Assert.Equal(Decision.Allow, engine.Decide(Kid, "example.org", QueryType.A));
    }

    [Fact]
    public void SafeSearch_is_decided_for_every_query_type_of_a_host()
    {
        PolicyEngine engine = new(PolicySnapshot.Parse(WithSafeSearch(Json([]), SafeSearchBlock(on: JsonList("192.168.1.10")))));
        Decision expected = Decision.SafeSearch("forcesafesearch.google.com");

        foreach (QueryType type in new[] { QueryType.A, QueryType.AAAA, QueryType.HTTPS, QueryType.TXT, QueryType.Other })
            Assert.Equal(expected, engine.Decide(Kid, "WWW.Google.com.", type));

        Assert.Equal(Decision.Allow, engine.Decide(Teen, "www.google.com", QueryType.A));
    }

    [Fact]
    public void A_bypass_a_deny_and_the_https_strip_come_before_safesearch()
    {
        string rules = Json(
        [
            Bypass(Exact("www.youtube-nocookie.com"), JsonList("192.168.1.10"), JsonList("A", "AAAA")),
            StripHttps(Exact("www.youtube-nocookie.com"), JsonList("192.168.1.10")),
            Deny(Exact("www.youtube.com"), JsonList("192.168.1.10")),
        ]);
        PolicyEngine engine = new(PolicySnapshot.Parse(WithSafeSearch(rules, SafeSearchBlock(on: JsonList("192.168.1.10")))));

        Assert.Equal(Decision.AllowBypass, engine.Decide(Kid, "www.youtube-nocookie.com", QueryType.A));
        Assert.Equal(Decision.NoData, engine.Decide(Kid, "www.youtube-nocookie.com", QueryType.HTTPS));
        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "www.youtube.com", QueryType.A).Kind);
    }

    [Fact]
    public void Before_a_policy_loads_protections_are_off_and_nobody_is_a_device()
    {
        Assert.False(PolicyEngine.NoPolicy.Protections.AaaaFilter);
        Assert.False(PolicyEngine.NoPolicy.Protections.Rebinding);
        Assert.False(PolicyEngine.NoPolicy.IsDevice(IPAddress.Parse("192.168.1.10")));
    }

    [Fact]
    public void Only_the_policys_devices_are_devices()
    {
        PolicyEngine engine = new(PolicySnapshot.Parse(Example));

        Assert.True(engine.IsDevice(IPAddress.Parse("192.168.1.10")));
        Assert.True(engine.IsDevice(IPAddress.Parse("::ffff:192.168.1.10")));
        Assert.False(engine.IsDevice(IPAddress.Parse("192.168.1.99")));
        Assert.False(engine.IsDevice(IPAddress.Parse("127.0.0.1")));
    }
}
