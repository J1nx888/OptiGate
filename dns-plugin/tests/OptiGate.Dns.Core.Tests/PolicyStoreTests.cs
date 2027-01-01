using System.Net;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.Core.Tests;

public sealed class PolicyStoreTests : IDisposable
{
    readonly DirectoryInfo _directory = Directory.CreateTempSubdirectory("optigate-dns-");
    readonly RecordingLog _log = new();

    public void Dispose() => _directory.Delete(recursive: true);

    string PolicyPath => Path.Combine(_directory.FullName, PolicyStore.FileName);

    static string OneRule => Json([Deny(Suffix("a.example"))]);

    // Always a different length from OneRule: the store compares modification time and size.
    static string TwoRules => Json([Deny(Suffix("a.example")), Deny(Suffix("b.example"))], version: OtherVersion);

    PolicyStore NewStore() => new(_directory.FullName, new ManualClock(), _log);

    void WritePolicy(string json) => File.WriteAllText(PolicyPath, json);

    // The store's set directory, created on first use: the controller writes sets there.
    string SetsPath => Directory.CreateDirectory(Path.Combine(_directory.FullName, SetCache.DirectoryName)).FullName;

    [Fact]
    public void The_policy_on_disk_is_in_force_as_soon_as_the_store_starts()
    {
        WritePolicy(OneRule);
        using PolicyStore store = NewStore();

        store.Start();

        Assert.Equal(TestPolicy.Version, store.Current.Version);
        Assert.Null(store.PolicyError);
        Assert.Contains(_log.Lines, line => line.StartsWith("policy 1111", StringComparison.Ordinal) && line.Contains("loaded: 1 rules"));
    }

    [Fact]
    public void A_missing_file_means_no_policy_and_says_why()
    {
        using PolicyStore store = NewStore();

        store.Start();
        store.Poll();

        Assert.Same(PolicyEngine.NoPolicy, store.Current);
        Assert.Equal("policy.json not found", store.PolicyError);
        Assert.Single(_log.Lines, line => line.Contains("not found"));
    }

    [Fact]
    public void A_changed_file_is_swapped_in_on_the_next_poll()
    {
        WritePolicy(OneRule);
        using PolicyStore store = NewStore();
        store.Start();

        WritePolicy(TwoRules);
        store.Poll();

        Assert.Equal(OtherVersion, store.Current.Version);
        Assert.Equal(DecisionKind.Block, store.Current.Decide(IPAddress.Parse("192.168.1.10"), "b.example", QueryType.A).Kind);
    }

    [Fact]
    public void A_refused_file_keeps_the_policy_in_force_and_records_why()
    {
        WritePolicy(OneRule);
        using PolicyStore store = NewStore();
        store.Start();

        WritePolicy("{ broken");
        store.Poll();

        Assert.Equal(TestPolicy.Version, store.Current.Version);
        Assert.StartsWith("policy.json refused, keeping the policy in force:", store.PolicyError);
    }

    [Fact]
    public void Rewriting_the_same_version_keeps_the_same_engine()
    {
        WritePolicy(OneRule);
        using PolicyStore store = NewStore();
        store.Start();
        PolicyEngine before = store.Current;

        WritePolicy(OneRule + "\n");
        store.Poll();

        Assert.Same(before, store.Current);
    }

    [Fact]
    public void A_file_restored_unchanged_clears_the_not_found_error()
    {
        WritePolicy(OneRule);
        using PolicyStore store = NewStore();
        store.Start();
        string aside = PolicyPath + ".aside";

        File.Move(PolicyPath, aside);
        store.Poll();
        Assert.Equal("policy.json not found", store.PolicyError);

        // File.Move keeps the modification time and the size: the file looks exactly as it did before.
        File.Move(aside, PolicyPath);
        store.Poll();

        Assert.Null(store.PolicyError);
        Assert.Equal(TestPolicy.Version, store.Current.Version);
    }

    [Fact]
    public void A_fixed_file_clears_the_error()
    {
        WritePolicy(OneRule);
        using PolicyStore store = NewStore();
        store.Start();
        WritePolicy("{ broken");
        store.Poll();

        WritePolicy(TwoRules);
        store.Poll();

        Assert.Null(store.PolicyError);
        Assert.Equal(OtherVersion, store.Current.Version);
    }

    [Fact]
    public void A_policy_whose_set_is_missing_keeps_the_policy_in_force_and_is_retried_every_poll()
    {
        WritePolicy(OneRule);
        using PolicyStore store = NewStore();
        store.Start();

        WritePolicy(Json([], version: OtherVersion, categories: [Category(3, 7)]));
        store.Poll();

        Assert.Equal(TestPolicy.Version, store.Current.Version);
        Assert.Contains("category-3.hset not found", store.PolicyError);

        // policy.json itself doesn't change: the next poll reads it again because its set was missing.
        TestSets.WriteNames(SetsPath, "category-3", 7, "tiktok.com");
        store.Poll();

        Assert.Equal(OtherVersion, store.Current.Version);
        Assert.Null(store.PolicyError);
        Assert.Equal(DecisionKind.Block, store.Current.Decide(IPAddress.Parse("192.168.1.10"), "tiktok.com", QueryType.A).Kind);
    }

    [Fact]
    public void A_set_with_another_version_is_refused()
    {
        TestSets.WriteNames(SetsPath, "category-3", 8, "tiktok.com");
        WritePolicy(OneRule);
        using PolicyStore store = NewStore();
        store.Start();

        WritePolicy(Json([], version: OtherVersion, categories: [Category(3, 7)]));
        store.Poll();

        Assert.Equal(TestPolicy.Version, store.Current.Version);
        Assert.StartsWith("policy.json refused, keeping the policy in force:", store.PolicyError);
        Assert.Contains("has version 8; the policy names 7", store.PolicyError);
    }

    [Fact]
    public void An_unchanged_set_is_shared_and_unmapped_only_two_swaps_after_its_last_use()
    {
        TestSets.WriteNames(SetsPath, "category-3", 7, "tiktok.com");
        WritePolicy(Json([], categories: [Category(3, 7)]));
        using PolicyStore store = NewStore();
        store.Start();
        HashedSetFile set = store.Current.Sets[0];

        WritePolicy(Json([Deny(Suffix("b.example"))], version: OtherVersion, categories: [Category(3, 7)]));
        store.Poll();
        Assert.Same(set, store.Current.Sets[0]);

        WritePolicy(Json([Deny(Suffix("c.example")), Deny(Suffix("cc.example"))], version: new string('3', 64)));
        store.Poll();
        Assert.Empty(store.Current.Sets);
        Assert.True(set.Contains(NameHash.Hash56("tiktok.com")));

        WritePolicy(Json([Deny(Suffix("d.example")), Deny(Suffix("dd.example")), Deny(Suffix("ddd.example"))], version: new string('4', 64)));
        store.Poll();
        Assert.Throws<ObjectDisposedException>(() => set.Contains(NameHash.Hash56("tiktok.com")));
    }

    [Fact]
    public void A_set_no_policy_uses_any_more_is_unmapped_a_short_while_after_the_swap_without_another_one()
    {
        TestSets.WriteNames(SetsPath, "category-3", 7, "tiktok.com");
        WritePolicy(Json([], categories: [Category(3, 7)]));
        ManualClock clock = new();
        using PolicyStore store = new(_directory.FullName, clock, _log);
        store.Start();
        HashedSetFile set = store.Current.Sets[0];

        WritePolicy(Json([Deny(Suffix("b.example"))], version: OtherVersion));
        store.Poll();

        // Queries that started on the replaced engine may still read it for a while.
        clock.Now += PolicyStore.ReleaseDelay - TimeSpan.FromSeconds(1);
        store.Poll();
        Assert.True(set.Contains(NameHash.Hash56("tiktok.com")));

        // policy.json doesn't change again, yet the set is unmapped.
        clock.Now += TimeSpan.FromSeconds(1);
        store.Poll();
        Assert.Throws<ObjectDisposedException>(() => set.Contains(NameHash.Hash56("tiktok.com")));
        Assert.Equal(OtherVersion, store.Current.Version);
    }

    [Fact]
    public void A_policy_with_filter_lists_reads_their_rules_files()
    {
        TestFilterLists.Write(SetsPath, 2, 9, [TestSets.Entry("ads.example")], "B\tR\t(?i)^promo[0-9]+\\.example$");
        WritePolicy(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));
        using PolicyStore store = NewStore();

        store.Start();

        Assert.Null(store.PolicyError);
        Assert.Equal(2L, store.Current.Decide(IPAddress.Parse("192.168.1.30"), "promo1.example", QueryType.A).ListId);
        Assert.Equal(2L, store.Current.Decide(IPAddress.Parse("192.168.1.30"), "www.ads.example", QueryType.A).ListId);
        Assert.Contains(_log.Lines, line => line.Contains("1 filter lists, 0 rules skipped"));
    }

    [Fact]
    public void A_line_that_is_not_a_rule_never_costs_the_policy()
    {
        TestFilterLists.Write(SetsPath, 2, 9, [], "B\tS\ta.example\tclient=::102:300/120", "B\tR\t(?i)^promo[0-9]+\\.example$");
        WritePolicy(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));
        using PolicyStore store = NewStore();

        store.Start();

        Assert.Null(store.PolicyError);
        Assert.Equal("filter list 2 line 2: not a filter-list rule", Assert.Single(store.Current.SkippedRegex));
        Assert.Equal(2L, store.Current.Decide(IPAddress.Parse("192.168.1.30"), "promo1.example", QueryType.A).ListId);
    }

    [Fact]
    public void A_policy_whose_rules_file_is_missing_or_older_keeps_the_policy_in_force_and_is_retried_every_poll()
    {
        WritePolicy(OneRule);
        using PolicyStore store = NewStore();
        store.Start();

        TestSets.Write(SetsPath, "filterlist-2", 9);
        WritePolicy(TestFilterLists.WithLists(Json([], version: OtherVersion), TestFilterLists.Entry(2, 9)));
        store.Poll();

        Assert.Equal(TestPolicy.Version, store.Current.Version);
        Assert.Contains("filterlist-2.rules not found", store.PolicyError);

        string rules = Path.Combine(SetsPath, "filterlist-2" + FilterListRulesFile.Extension);
        File.WriteAllText(rules, "# optigate filter list rules v1 id=2 version=8\n");
        store.Poll();

        Assert.Equal(TestPolicy.Version, store.Current.Version);
        Assert.Contains("doesn't start with", store.PolicyError);

        File.WriteAllText(rules, "# optigate filter list rules v1 id=2 version=9\n");
        store.Poll();

        Assert.Equal(OtherVersion, store.Current.Version);
        Assert.Null(store.PolicyError);
    }

    // A policy waiting for a set is retried every poll: its rules files are read once, not every second (internal #463).
    [Fact]
    public void A_policy_waiting_for_a_set_reads_its_rules_files_once()
    {
        WritePolicy(OneRule);
        using PolicyStore store = NewStore();
        store.Start();

        TestFilterLists.Write(SetsPath, 2, 9, [], "B\tR\t(?i)^promo[0-9]+\\.example$");
        WritePolicy(TestFilterLists.WithLists(Json([], version: OtherVersion, categories: [Category(3, 7)]), TestFilterLists.Entry(2, 9)));
        store.Poll();

        Assert.Contains("category-3.hset not found", store.PolicyError);

        File.Delete(Path.Combine(SetsPath, "filterlist-2" + FilterListRulesFile.Extension));
        TestSets.WriteNames(SetsPath, "category-3", 7, "tiktok.com");
        store.Poll();

        Assert.Equal(OtherVersion, store.Current.Version);
        Assert.Null(store.PolicyError);
        Assert.Equal(2L, store.Current.Decide(IPAddress.Parse("192.168.1.30"), "promo1.example", QueryType.A).ListId);
    }

    [Fact]
    public void An_unchanged_rules_file_is_reused_by_the_next_policy_and_a_new_version_is_read()
    {
        TestFilterLists.Write(SetsPath, 2, 9, [], "B\tR\t(?i)^promo[0-9]+\\.example$");
        WritePolicy(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9)));
        using PolicyStore store = NewStore();
        store.Start();

        // The same list version in a new policy: the file isn't read again, so its absence doesn't matter.
        string rules = Path.Combine(SetsPath, "filterlist-2" + FilterListRulesFile.Extension);
        File.Delete(rules);
        WritePolicy(TestFilterLists.WithLists(Json([Deny(Suffix("a.example"))], version: OtherVersion), TestFilterLists.Entry(2, 9)));
        store.Poll();

        Assert.Equal(OtherVersion, store.Current.Version);
        Assert.Null(store.PolicyError);
        Assert.Equal(2L, store.Current.Decide(IPAddress.Parse("192.168.1.30"), "promo1.example", QueryType.A).ListId);

        // A list version the policy in force doesn't name is read from disk: here it is missing, so the policy is refused.
        TestSets.Write(SetsPath, "filterlist-3", 10);
        WritePolicy(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9), TestFilterLists.Entry(3, 10)));
        store.Poll();

        Assert.Equal(OtherVersion, store.Current.Version);
        Assert.Contains("filterlist-3.rules not found", store.PolicyError);
    }
}
