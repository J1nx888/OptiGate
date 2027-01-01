using System.Net;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.Core.Tests;

public sealed class FilterListIndexTests : IDisposable
{
    static readonly IPAddress Kid = IPAddress.Parse("192.168.1.10");
    static readonly IPAddress Teen = IPAddress.Parse("192.168.1.30");
    static readonly IPAddress Stranger = IPAddress.Parse("192.168.1.99");

    readonly string _directory = Directory.CreateTempSubdirectory("optigate-dns-").FullName;
    readonly SetCache _cache;

    public FilterListIndexTests()
    {
        _cache = new SetCache(_directory);
    }

    public void Dispose()
    {
        _cache.Dispose();
        Directory.Delete(_directory, recursive: true);
    }

    PolicyEngine Lists(string policy) => TestFilterLists.Engine(policy, _cache, _directory);

    [Fact]
    public void A_suffix_entry_blocks_the_name_and_its_subdomains_with_no_page_and_names_its_list()
    {
        TestFilterLists.Write(_directory, 2, 9, [TestSets.Entry("ads.example")]);
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([], BlockPageIp), TestFilterLists.Entry(2, 9)));

        Decision decision = engine.Decide(Teen, "www.ads.example", QueryType.A);

        Assert.Equal(DecisionKind.Block, decision.Kind);
        Assert.False(decision.BlockPage);
        Assert.Equal("dns_native_filter_deny", decision.Reason);
        Assert.Null(decision.CategoryId);
        Assert.Equal(2L, decision.ListId);
        Assert.Equal(DecisionKind.Block, engine.Decide(Stranger, "ads.example", QueryType.HTTPS).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "badads.example", QueryType.A).Kind);
    }

    [Fact]
    public void Across_lists_an_important_exception_beats_an_important_block_which_beats_an_exception_which_beats_a_block()
    {
        TestFilterLists.Write(_directory, 1, 7,
            [TestSets.Entry("ads.example"), TestSets.Entry("tracker.example", TestFilterLists.Important), TestSets.Entry("cdn.example", TestFilterLists.Important)]);
        TestFilterLists.Write(_directory, 2, 8,
            [TestSets.Entry("ok.ads.example", TestFilterLists.Allow), TestSets.Entry("tracker.example", TestFilterLists.Allow), TestSets.Entry("cdn.example", TestFilterLists.Allow | TestFilterLists.Important)]);
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(1, 7), TestFilterLists.Entry(2, 8)));

        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "ok.ads.example", QueryType.A).Kind);
        Assert.Equal(1L, engine.Decide(Teen, "www.ads.example", QueryType.A).ListId);
        Assert.Equal(1L, engine.Decide(Teen, "tracker.example", QueryType.A).ListId);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "cdn.example", QueryType.A).Kind);
    }

    [Fact]
    public void An_exact_entry_blocks_the_name_only()
    {
        TestFilterLists.Write(_directory, 2, 9, [TestSets.Entry("exact.example", TestFilterLists.Exact)]);
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));

        Decision decision = engine.Decide(Teen, "exact.example", QueryType.A);

        Assert.Equal(DecisionKind.Block, decision.Kind);
        Assert.Equal(2L, decision.ListId);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "www.exact.example", QueryType.A).Kind);
    }

    [Fact]
    public void The_deciding_list_is_the_first_in_policy_order_holding_the_winning_kind()
    {
        TestFilterLists.Write(_directory, 3, 7, [TestSets.Entry("plain.example"), TestSets.Entry("imp.example")]);
        TestFilterLists.Write(_directory, 4, 8, [TestSets.Entry("plain.example"), TestSets.Entry("imp.example", TestFilterLists.Important)]);

        PolicyEngine threeFirst = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(3, 7), TestFilterLists.Entry(4, 8)));
        PolicyEngine fourFirst = Lists(TestFilterLists.WithLists(Json([], version: OtherVersion), TestFilterLists.Entry(4, 8), TestFilterLists.Entry(3, 7)));

        Assert.Equal(3L, threeFirst.Decide(Teen, "plain.example", QueryType.A).ListId);
        Assert.Equal(4L, threeFirst.Decide(Teen, "imp.example", QueryType.A).ListId);
        Assert.Equal(4L, fourFirst.Decide(Teen, "plain.example", QueryType.A).ListId);
    }

    [Fact]
    public void A_regex_rule_blocks_the_names_it_matches_and_an_exception_regex_lifts_one()
    {
        TestFilterLists.Write(_directory, 2, 9, [], "B\tR\t(?i)^promo[0-9]+\\.example$", "A\tR\t(?i)^promo7\\.example$");
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));

        Decision decision = engine.Decide(Teen, "promo1.example", QueryType.A);

        Assert.Equal(DecisionKind.Block, decision.Kind);
        Assert.Equal(2L, decision.ListId);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "promo7.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "promo.example", QueryType.A).Kind);
    }

    [Fact]
    public void A_regex_the_engine_cannot_build_is_skipped_and_listed()
    {
        TestFilterLists.Write(_directory, 2, 9, [], "B\tR\t(?i)(?=x)promo\\.example", "B\tR\t(?i)^ok\\.example$");
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));

        Assert.StartsWith("filter list 2 line 2:", Assert.Single(engine.SkippedRegex), StringComparison.Ordinal);
        Assert.Equal(DecisionKind.Block, engine.Decide(Teen, "ok.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "promo.example", QueryType.A).Kind);
    }

    [Fact]
    public void An_answer_address_rule_or_a_regex_on_the_address_blocks_an_answer()
    {
        TestFilterLists.Write(_directory, 2, 9, [], "B\tI\t203.0.113.7", "B\tR\t(?i)^198\\.51\\.100\\.[12]$");
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));

        Decision decision = engine.DecideAddresses(Teen, "ads-cdn.example", QueryType.A, [IPAddress.Parse("192.0.2.1"), IPAddress.Parse("203.0.113.7")]);

        Assert.Equal(DecisionKind.Block, decision.Kind);
        Assert.False(decision.BlockPage);
        Assert.Equal("dns_native_filter_deny", decision.Reason);
        Assert.Equal(2L, decision.ListId);
        Assert.Equal(DecisionKind.Block, engine.DecideAddresses(Teen, "ads-cdn.example", QueryType.A, [IPAddress.Parse("198.51.100.2")]).Kind);
        Assert.Equal(DecisionKind.Allow, engine.DecideAddresses(Teen, "ads-cdn.example", QueryType.A, [IPAddress.Parse("192.0.2.1")]).Kind);
        Assert.Equal(DecisionKind.Allow, engine.DecideAddresses(Teen, "ads-cdn.example", QueryType.A, []).Kind);
    }

    [Fact]
    public void An_exception_for_an_address_lifts_another_lists_block()
    {
        TestFilterLists.Write(_directory, 2, 9, [], "B\tI\t203.0.113.7");
        TestFilterLists.Write(_directory, 3, 4, [], "A\tI\t203.0.113.7");
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9), TestFilterLists.Entry(3, 4)));

        Assert.Equal(DecisionKind.Allow, engine.DecideAddresses(Teen, "ads-cdn.example", QueryType.A, [IPAddress.Parse("203.0.113.7")]).Kind);
    }

    [Fact]
    public void Filter_lists_come_after_a_deny_a_bypass_and_the_https_strip()
    {
        TestFilterLists.Write(_directory, 2, 9, [TestSets.Entry("ads.example")]);
        string policy = Json([
            Deny(Exact("deny.ads.example"), report: "dns_hard_deny"),
            Bypass(Suffix("free.ads.example"), JsonList("192.168.1.30")),
            StripHttps(Suffix("strip.ads.example")),
        ]);
        PolicyEngine engine = Lists(TestFilterLists.WithLists(policy, TestFilterLists.Entry(2, 9)));

        Decision denied = engine.Decide(Teen, "deny.ads.example", QueryType.A);
        Assert.Equal(DecisionKind.Block, denied.Kind);
        Assert.Equal("dns_hard_deny", denied.Reason);
        Assert.Null(denied.ListId);
        Assert.Equal(DecisionKind.AllowBypass, engine.Decide(Teen, "free.ads.example", QueryType.A).Kind);
        Assert.Equal(2L, engine.Decide(Kid, "free.ads.example", QueryType.A).ListId);
        Assert.Equal(DecisionKind.NoData, engine.Decide(Teen, "strip.ads.example", QueryType.HTTPS).Kind);
        Assert.Equal(2L, engine.Decide(Teen, "strip.ads.example", QueryType.A).ListId);
    }

    [Fact]
    public void The_box_and_no_policy_never_reach_the_lists()
    {
        TestFilterLists.Write(_directory, 2, 9, [TestSets.Entry("ads.example")]);
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));

        Assert.Equal(DecisionKind.AllowBypass, engine.Decide(IPAddress.Loopback, "ads.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.ServFail, PolicyEngine.NoPolicy.Decide(Teen, "ads.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, PolicyEngine.NoPolicy.DecideAddresses(Teen, "ads-cdn.example", QueryType.A, [IPAddress.Parse("203.0.113.7")]).Kind);
    }

    [Fact]
    public void A_policy_naming_a_list_needs_its_rules_file()
    {
        TestFilterLists.Write(_directory, 2, 9, [TestSets.Entry("ads.example")]);
        File.Delete(Path.Combine(_directory, "filterlist-2" + FilterListRulesFile.Extension));
        PolicySnapshot snapshot = PolicySnapshot.Parse(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));

        Assert.Throws<ArgumentException>(() => new PolicyEngine(snapshot, _cache.Open(snapshot.SetReferences)));
        HashedSetException error = Assert.Throws<HashedSetException>(() => FilterListRulesFile.ReadAll(_directory, snapshot.FilterLists));
        Assert.Contains("filterlist-2.rules not found", error.Message);
    }

    [Fact]
    public void A_badfilter_entry_cancels_the_same_entry_in_every_list_but_not_other_flags()
    {
        TestFilterLists.Write(_directory, 1, 7, [TestSets.Entry("ads.example"), TestSets.Entry("tracker.example", TestFilterLists.Exact)]);
        TestFilterLists.Write(_directory, 2, 8, [TestSets.Entry("ads.example", TestFilterLists.Badfilter), TestSets.Entry("tracker.example", TestFilterLists.Badfilter)]);
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(1, 7), TestFilterLists.Entry(2, 8)));

        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "www.ads.example", QueryType.A).Kind);
        Assert.Equal(1L, engine.Decide(Teen, "tracker.example", QueryType.A).ListId);   // exact: other flags
    }

    [Fact]
    public void A_badfilter_line_cancels_the_identical_line_in_every_list()
    {
        TestFilterLists.Write(_directory, 1, 7, [], "B\tR\t(?i)^promo", "B\tS\tchat.example\tdnstype=1", "B\tS\tvideo.example\tdnstype=1");
        TestFilterLists.Write(_directory, 2, 8, [], "B\tR\t(?i)^promo\tbadfilter", "B\tS\tchat.example\tdnstype=1\tbadfilter");
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(1, 7), TestFilterLists.Entry(2, 8)));

        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "promo.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "chat.example", QueryType.A).Kind);
        Assert.Equal(1L, engine.Decide(Teen, "video.example", QueryType.A).ListId);
    }

    [Fact]
    public void A_dnstype_line_applies_to_its_types_or_to_all_but_the_excluded_ones()
    {
        TestFilterLists.Write(_directory, 2, 9, [], "B\tS\tv6.example\tdnstype=28", "B\tS\tnotxt.example\tdnstype=~16|~65");
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));

        Assert.Equal(DecisionKind.Block, engine.Decide(Teen, "v6.example", QueryType.AAAA).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "v6.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Block, engine.Decide(Teen, "www.notxt.example", QueryTypes.FromValue(64)).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "notxt.example", QueryType.TXT).Kind);
    }

    [Fact]
    public void Denyallow_spares_names_and_to_narrows_a_rule_to_its_names()
    {
        TestFilterLists.Write(_directory, 2, 9, [], "B\tS\tlock.example\tdenyallow=open.lock.example", "B\tR\t(?i).\tto=a.example|b.example");
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));

        Assert.Equal(DecisionKind.Block, engine.Decide(Teen, "www.lock.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "x.open.lock.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Block, engine.Decide(Teen, "cdn.b.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "c.example", QueryType.A).Kind);
    }

    [Fact]
    public void A_client_line_follows_references_addresses_networks_and_exclusions_and_a_moved_device()
    {
        TestFilterLists.Write(_directory, 2, 9, [],
            "B\tS\tkid.example\tclient=person:1",
            "B\tS\tlan.example\tclient=192.168.1.0/28",
            "B\tS\tnotteen.example\tclient=~192.168.1.30");
        string policy = TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9));
        PolicyEngine engine = Lists(TestFilterLists.With(policy, "client_refs", """{"person:1": ["192.168.1.10"]}"""));
        PolicyEngine moved = Lists(TestFilterLists.With(policy, "client_refs", """{"person:1": ["192.168.1.30"]}"""));

        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "kid.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "kid.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Block, moved.Decide(Teen, "kid.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "lan.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "lan.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Block, engine.Decide(Stranger, "notteen.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "notteen.example", QueryType.A).Kind);
    }

    [Fact]
    public void Custom_answers_come_before_blocks_a_code_then_an_alias_then_records_then_a_block_like_answer()
    {
        TestFilterLists.Write(_directory, 1, 7, [TestSets.Entry("nas.example", TestFilterLists.Important)],
            "B\tS\tnas.example\trewrite=NOERROR;A;192.168.1.60",
            "B\tE\tnas.example\trewrite=NOERROR;AAAA;fd00::60",
            "B\tS\tnas.example\trewrite=NOERROR;A;192.168.1.60",
            "B\tS\talias.example\trewrite=NOERROR;A;192.168.1.61",
            "B\tS\talias.example\trewrite=NOERROR;CNAME;nas.example",
            "B\tS\tgone.example\trewrite=NOERROR;CNAME;nas.example",
            "B\tS\tgone.example\trewrite=NXDOMAIN;;",
            "B\tS\tempty.example\trewrite=NOERROR;;");
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(1, 7, own: true)));

        Assert.Equal(Decision.Rewrite(1, null, [new AnswerRecord(QueryType.A, "192.168.1.60")]), engine.Decide(Teen, "nas.example", QueryType.A));
        Assert.Equal(Decision.Rewrite(1, null, []), engine.Decide(Teen, "nas.example", QueryType.MX));
        Assert.Equal(Decision.Rewrite(1, null, []), engine.Decide(Teen, "www.nas.example", QueryType.AAAA));   // E: the name only
        Assert.Equal(Decision.Rewrite(1, "nas.example", []), engine.Decide(Teen, "alias.example", QueryType.A));
        Assert.Equal(DecisionKind.NxDomain, engine.Decide(Teen, "gone.example", QueryType.A).Kind);
        Decision empty = engine.Decide(Teen, "empty.example", QueryType.A);
        Assert.Equal((DecisionKind.NoData, "dns_native_filter_deny", 1L), (empty.Kind, empty.Reason, empty.ListId));
    }

    [Fact]
    public void An_exception_turns_off_custom_answers_by_value_or_all_but_a_plain_exception_does_not()
    {
        TestFilterLists.Write(_directory, 1, 7, [TestSets.Entry("one.example", TestFilterLists.Allow)],
            "B\tS\tone.example\trewrite=NOERROR;A;192.168.1.60",
            "B\tS\tone.example\trewrite=NOERROR;A;192.168.1.61",
            "A\tS\tone.example\trewrite=NOERROR;A;192.168.1.60",
            "B\tS\tall.example\trewrite=NOERROR;A;192.168.1.62",
            "A\tE\tall.example\trewrite=");
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(1, 7, own: true)));

        Assert.Equal(Decision.Rewrite(1, null, [new AnswerRecord(QueryType.A, "192.168.1.61")]), engine.Decide(Teen, "one.example", QueryType.A));
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "all.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Rewrite, engine.Decide(Teen, "www.all.example", QueryType.A).Kind);
    }

    [Fact]
    public void A_fetched_lists_answers_wait_for_the_scope_all_but_its_block_like_answers_apply_anyway()
    {
        TestFilterLists.Write(_directory, 2, 9, [],
            "B\tS\tredirect.example\trewrite=NOERROR;A;203.0.113.50",
            "B\tS\trefuse.example\trewrite=REFUSED;;",
            "B\tS\tsink.example\trewrite=NOERROR;AAAA;::");
        string policy = TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9));
        PolicyEngine own = Lists(policy);
        PolicyEngine all = Lists(TestFilterLists.With(policy, "rewrite_scope", "\"all\""));

        Assert.Equal(DecisionKind.Allow, own.Decide(Teen, "redirect.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Rewrite, all.Decide(Teen, "redirect.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Refused, own.Decide(Teen, "refuse.example", QueryType.A).Kind);
        Assert.Equal(DecisionKind.Block, own.Decide(Teen, "sink.example", QueryType.AAAA).Kind);
    }

    [Fact]
    public void An_ipv6_answer_rule_and_an_ipaddress_line_block_answers_only_where_they_apply()
    {
        TestFilterLists.Write(_directory, 2, 9, [],
            "B\tI\t2001:db8::7",
            "B\tS\tsbs.example\tipaddress=203.0.113.9",
            "B\tS\tpublic.example\tipaddress=lan");
        PolicyEngine engine = Lists(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));

        Assert.Equal(DecisionKind.Block, engine.DecideAddresses(Teen, "cdn.example", QueryType.AAAA, [IPAddress.Parse("2001:db8::7")]).Kind);
        Assert.Equal(DecisionKind.Block, engine.DecideAddresses(Teen, "www.sbs.example", QueryType.A, [IPAddress.Parse("203.0.113.9")]).Kind);
        Assert.Equal(DecisionKind.Allow, engine.DecideAddresses(Teen, "other.example", QueryType.A, [IPAddress.Parse("203.0.113.9")]).Kind);
        Assert.Equal(DecisionKind.Block, engine.DecideAddresses(Teen, "public.example", QueryType.A, [IPAddress.Parse("10.0.0.5")]).Kind);
        Assert.Equal(DecisionKind.Allow, engine.DecideAddresses(Teen, "public.example", QueryType.A, [IPAddress.Parse("198.51.100.5")]).Kind);
        Assert.Equal(DecisionKind.Allow, engine.Decide(Teen, "sbs.example", QueryType.A).Kind);   // a line on answers never decides a name
    }
}
