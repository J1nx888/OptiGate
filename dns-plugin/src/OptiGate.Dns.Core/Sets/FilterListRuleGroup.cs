using System.Text.RegularExpressions;

namespace OptiGate.Dns.Core;

/// <summary>
/// Regex rules of one kind (Flags: allow 2, important 4) built into one Pattern that matches any of them
/// (FilterListRulesFile.GroupSize), with the rules it was built from, so an explanation can name the lines that matched.
/// </summary>
internal sealed record FilterListRuleGroup(byte Flags, Regex Pattern, IReadOnlyList<FilterListRule> Rules)
{
    // Only an explanation tests rules one by one; the backtracking engine builds a rule cheaply, and the timeout keeps a
    // whole group (GroupSize rules) inside the dashboard's wait for an answer.
    const RegexOptions OneRuleOptions = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;

    static readonly TimeSpan OneRuleTimeout = TimeSpan.FromMilliseconds(50);

    /// <summary>
    /// The group's rules that match text on their own, in file order; Pattern matched text. A rule that runs out of time
    /// counts as matching, and when no rule matches on its own every rule is named, so a match always names its lines.
    /// </summary>
    public IReadOnlyList<FilterListRule> Matching(string text)
    {
        List<FilterListRule> matching = [.. Rules.Where(rule => Matches(rule, text))];

        return matching.Count > 0 ? matching : Rules;
    }

    static bool Matches(FilterListRule rule, string text)
    {
        try
        {
            return Regex.IsMatch(text, rule.Value, OneRuleOptions, OneRuleTimeout);
        }
        catch (RegexMatchTimeoutException)
        {
            return true;
        }
    }
}
