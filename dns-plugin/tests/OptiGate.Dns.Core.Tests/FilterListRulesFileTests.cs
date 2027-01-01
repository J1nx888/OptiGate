using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.Core.Tests;

public sealed class FilterListRulesFileTests : IDisposable
{
    readonly string _directory = Directory.CreateTempSubdirectory("optigate-dns-").FullName;

    public void Dispose() => Directory.Delete(_directory, recursive: true);

    static FilterList List => PolicySnapshot.Parse(TestFilterLists.WithLists(Json([]), TestFilterLists.Entry(2, 9))).FilterLists[0];

    string RulesPath => Path.Combine(_directory, "filterlist-2" + FilterListRulesFile.Extension);

    static readonly FilterListRule[] TwoRules =
    [
        new FilterListRule(2, false, true, FilterListRuleKind.Regex, @"(?i)^a\.example$", RuleModifiers.None, "B!\tR\t(?i)^a\\.example$"),
        new FilterListRule(3, true, false, FilterListRuleKind.Address, "203.0.113.7", RuleModifiers.None, "A	I	203.0.113.7"),
    ];

    [Fact]
    public void A_rules_file_reads_each_rule_with_its_line_number()
    {
        TestFilterLists.Write(_directory, 2, 9, [], "B!\tR\t(?i)^a\\.example$", "A\tI\t203.0.113.7");

        FilterListRulesFile file = FilterListRulesFile.Read(_directory, List);

        Assert.Equal("filterlist-2", file.Name);
        Assert.Equal(9L, file.Version);
        Assert.Equal(TwoRules, file.Rules);
    }

    [Fact]
    public void A_missing_file_or_a_header_for_another_list_or_version_is_refused()
    {
        HashedSetException missing = Assert.Throws<HashedSetException>(() => FilterListRulesFile.Read(_directory, List));
        Assert.Contains("filterlist-2.rules not found", missing.Message);

        File.WriteAllText(RulesPath, "# optigate filter list rules v1 id=2 version=8\n");
        Assert.Contains("doesn't start with", Assert.Throws<HashedSetException>(() => FilterListRulesFile.Read(_directory, List)).Message);

        File.WriteAllText(RulesPath, "# optigate filter list rules v1 id=3 version=9\n");
        Assert.Contains("doesn't start with", Assert.Throws<HashedSetException>(() => FilterListRulesFile.Read(_directory, List)).Message);
    }

    [Theory]
    [InlineData("B\tX\t(?i)a")]
    [InlineData("C\tR\t(?i)a")]
    [InlineData("B\tR\ta")]
    [InlineData("B\tI\t1.2.3")]
    [InlineData("B\tI\t2001:db8::1")]
    [InlineData("B\tI\t01.2.3.4")]
    [InlineData("B\tR")]
    [InlineData("")]
    public void A_line_that_is_not_a_rule_is_left_out_and_listed(string line)
    {
        File.WriteAllText(RulesPath, "# optigate filter list rules v1 id=2 version=9\n" + line + "\nB\tR\t(?i)^kept\\.example$\n");

        AssertOnlyLineTwoIsLeftOut(FilterListRulesFile.Read(_directory, List));
    }

    static void AssertOnlyLineTwoIsLeftOut(FilterListRulesFile file)
    {
        Assert.Equal("filter list 2 line 2: not a filter-list rule", Assert.Single(file.SkippedRegex));
        Assert.Equal(3, Assert.Single(file.Rules).Line);
        Assert.True(Matches(file, 0, "kept.example"));
    }

    static bool Matches(FilterListRulesFile file, byte flags, string name) =>
        file.Patterns.Any(pattern => pattern.Flags == flags && pattern.Pattern.IsMatch(name));

    [Fact]
    public void Regex_rules_of_one_kind_share_a_regex_forty_at_a_time()
    {
        string[] lines =
        [
            .. Enumerable.Range(0, 100).Select(i => $"B\tR\t(?i)^promo{i}\\.example$"),
            .. Enumerable.Range(0, 3).Select(i => $"A\tR\t(?i)^ok{i}\\.example$"),
            "B!\tR\t(?i)^must\\.example$",
        ];
        TestFilterLists.Write(_directory, 2, 9, [], lines);

        FilterListRulesFile file = FilterListRulesFile.Read(_directory, List);

        Assert.Equal([0, 0, 0, TestFilterLists.Allow, TestFilterLists.Important], file.Patterns.Select(pattern => (int)pattern.Flags).Order());
        Assert.Empty(file.SkippedRegex);
        Assert.All(Enumerable.Range(0, 100), i => Assert.True(Matches(file, 0, $"promo{i}.example")));
        Assert.False(Matches(file, 0, "promo100.example"));
        Assert.False(Matches(file, 0, "ok1.example"));
        Assert.True(Matches(file, TestFilterLists.Allow, "ok2.example"));
        Assert.True(Matches(file, TestFilterLists.Important, "must.example"));
    }

    [Fact]
    public void A_group_over_the_engines_size_limit_is_built_again_in_halves()
    {
        // Forty of these exceed the non-backtracking engine's 10,000-node limit together; twenty don't.
        TestFilterLists.Write(_directory, 2, 9, [], [.. Enumerable.Range(0, 40).Select(i => $"B\tR\t(?i)^[a-z]{{1,60}}big{i}\\.example$")]);

        FilterListRulesFile file = FilterListRulesFile.Read(_directory, List);

        Assert.Equal(2, file.Patterns.Count);
        Assert.Empty(file.SkippedRegex);
        Assert.All(Enumerable.Range(0, 40), i => Assert.True(Matches(file, 0, $"xbig{i}.example")));
    }

    [Fact]
    public void A_rule_that_breaks_its_group_is_skipped_or_built_alone_and_the_rest_still_match()
    {
        string[] lines = [.. Enumerable.Range(0, 45).Select(i => $"B\tR\t(?i)^promo{i}\\.example$")];
        lines[10] = "B\tR\t(?i)(?=x)lookahead\\.example";   // valid, but not for the non-backtracking engine
        lines[20] = "B\tR\t(?i)(unclosed";                   // not a regex
        lines[30] = "B\tR\t(?i)(?x)^commented # to the end"; // its comment would swallow the rest of a group
        TestFilterLists.Write(_directory, 2, 9, [], lines);

        FilterListRulesFile file = FilterListRulesFile.Read(_directory, List);

        Assert.Equal(["filter list 2 line 12:", "filter list 2 line 22:"], file.SkippedRegex.Select(reason => reason[..22]).Order());
        Assert.True(Matches(file, 0, "commented"));
        Assert.All(Enumerable.Range(0, 45).Where(i => i is not (10 or 20 or 30)), i => Assert.True(Matches(file, 0, $"promo{i}.example")));
        Assert.False(Matches(file, 0, "unclosed"));
    }

    [Fact]
    public void Two_rules_that_are_not_regexes_never_join_into_one_that_is()
    {
        // Joined, these read (?:(?i)abc\)|(?:(?i)x))(?:y): a valid regex for "abc)y" or "xy", which neither rule says.
        TestFilterLists.Write(_directory, 2, 9, [], "B\tR\t(?i)abc\\", "B\tR\t(?i)x))(?:y");

        FilterListRulesFile file = FilterListRulesFile.Read(_directory, List);

        Assert.Equal(2, file.SkippedRegex.Count);
        Assert.Empty(file.Patterns);
    }

    [Fact]
    public void Crlf_line_ends_read_like_lf()
    {
        File.WriteAllText(RulesPath, "# optigate filter list rules v1 id=2 version=9\r\nB!\tR\t(?i)^a\\.example$\r\nA\tI\t203.0.113.7\r\n");

        Assert.Equal(TwoRules, FilterListRulesFile.Read(_directory, List).Rules);
    }

    [Fact]
    public void A_version_2_file_reads_every_kind_with_its_options_and_a_version_1_file_only_its_own()
    {
        TestFilterLists.Write(_directory, 2, 9, [], "B\tS\tnas.example\trewrite=NOERROR;A;192.168.1.60", "A\tI\t2001:db8::7", "B\tE\ta.example\tbadfilter");

        FilterListRulesFile file = FilterListRulesFile.Read(_directory, List);

        Assert.Equal(
            new[] { (FilterListRuleKind.Suffix, "nas.example"), (FilterListRuleKind.Address, "2001:db8::7"), (FilterListRuleKind.Exact, "a.example") },
            file.Rules.Select(rule => (rule.Kind, rule.Value)));
        Assert.Equal("NOERROR;A;192.168.1.60", file.Rules[0].Modifiers.Answer!.Text);
        Assert.Equal(("B\tE\ta.example", true), (file.Rules[2].Identity, file.Rules[2].Modifiers.IsBadfilter));

        TestFilterLists.Write(_directory, 2, 9, 1, [], "B\tI\t203.0.113.7");
        Assert.Single(FilterListRulesFile.Read(_directory, List).Rules);
        TestFilterLists.Write(_directory, 2, 9, 1, [], "B\tS\tnas.example");
        Assert.Empty(FilterListRulesFile.Read(_directory, List).Rules);
    }

    [Theory]
    [InlineData("B\tS\ta.example\tclient=person:1\tdnstype=1")]           // out of order
    [InlineData("B\tS\ta.example\tdnstype=1\tdnstype=28")]                // twice
    [InlineData("B\tS\ta.example\tcolor=red")]                            // unknown
    [InlineData("B\tS\ta.example\tdnstype=28|1")]                         // not ascending
    [InlineData("B\tS\ta.example\tdnstype=1|~28")]                        // listed and excluded together
    [InlineData("B\tS\ta.example\tdenyallow=B.example")]                  // not lower case
    [InlineData("B\tS\ta.example\tclient=~device:4|person:1")]            // an exclusion before an item
    [InlineData("B\tS\ta.example\tclient=192.168.1.5/24")]                // a network not written canonically
    [InlineData("B\tS\ta.example\tclient=::102:300/120")]                // .NET writes it ::1.2.3.0/120
    [InlineData("B\tS\ta.example\tipaddress=lan\trewrite=NOERROR;A;192.168.1.60")]
    [InlineData("B\tS\ta.example\trewrite=")]                             // turns answers off only on an exception
    public void A_line_whose_options_the_controller_would_not_write_is_left_out_and_listed(string line)
    {
        TestFilterLists.Write(_directory, 2, 9, [], line, "B\tR\t(?i)^kept\\.example$");

        AssertOnlyLineTwoIsLeftOut(FilterListRulesFile.Read(_directory, List));
    }
}
