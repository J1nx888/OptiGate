namespace OptiGate.Dns.Core;

/// <summary>
/// For an explanation: the policy rules that acted on one query (RuleSet.Acting), named as an explain answer writes
/// them. An exact rule names the query, the one name of its list that matched.
/// </summary>
internal sealed class RuleSources
{
    readonly IReadOnlyList<PolicyRule> _rules;
    readonly IReadOnlyList<int> _acting;
    readonly string _query;

    public RuleSources(IReadOnlyList<PolicyRule> rules, IReadOnlyList<int> acting, string query)
    {
        _rules = rules;
        _acting = acting;
        _query = query;
    }

    /// <summary>The acting rules with this action, in policy order.</summary>
    public IEnumerable<ExplainSource> With(RuleAction action)
    {
        return _acting.Where(index => _rules[index].Action == action).Select(Source);
    }

    RuleSource Source(int index)
    {
        PolicyRule rule = _rules[index];
        string? types = rule.CoveredTypes is null ? null : string.Join('|', rule.CoveredTypes.Order());

        return new RuleSource(index, ActionName(rule.Action), MatchName(rule.Match), rule.Report, rule.BlockPage, types);
    }

    string MatchName(RuleMatch match)
    {
        if (match.Suffix is string suffix)
            return "suffix:" + suffix;

        if (match.Exact is not null)
            return "exact:" + _query;

        return "regex:" + match.Pattern;
    }

    static string ActionName(RuleAction action) => action switch
    {
        RuleAction.Deny => "deny",
        RuleAction.NxDomain => "nxdomain",
        RuleAction.StripHttps => "strip_https",
        _ => "bypass",
    };
}
