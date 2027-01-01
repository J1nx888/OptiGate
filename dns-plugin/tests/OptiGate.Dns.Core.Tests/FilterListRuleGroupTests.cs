using System.Text.RegularExpressions;

namespace OptiGate.Dns.Core.Tests;

public sealed class FilterListRuleGroupTests
{
    static FilterListRule Block(int line, string value) => new(line, false, false, FilterListRuleKind.Regex, value, RuleModifiers.None, $"B	R	{value}");

    [Fact]
    public void Only_the_rules_that_match_on_their_own_are_named()
    {
        FilterListRuleGroup group = new(0, new Regex("(?i)ads|tracker"), [Block(2, "(?i)ads"), Block(3, "(?i)tracker"), Block(4, "(?i)ADS\\.")]);

        Assert.Equal([2, 4], group.Matching("ads.example").Select(rule => rule.Line));
    }

    [Fact]
    public void A_group_whose_rules_match_nothing_on_their_own_names_every_rule()
    {
        FilterListRuleGroup group = new(0, new Regex("(?i)example"), [Block(2, "(?i)^nothing$"), Block(3, "(?i)^none$")]);

        Assert.Equal([2, 3], group.Matching("ads.example").Select(rule => rule.Line));
    }
}
