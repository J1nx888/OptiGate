using System.Net;
using System.Text.RegularExpressions;

namespace OptiGate.Dns.Core;

/// <summary>
/// The policy's rules indexed by name: exact names, suffixes (a name and each of its parents) and regexes.
/// A regex the non-backtracking engine can't build is skipped and listed in SkippedRegex.
/// </summary>
internal sealed class RuleSet
{
    internal const RegexOptions PatternOptions = RegexOptions.NonBacktracking | RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;

    readonly IReadOnlyList<PolicyRule> _rules;
    readonly Dictionary<string, List<int>> _exact = new(StringComparer.Ordinal);
    readonly Dictionary<string, List<int>> _suffixes = new(StringComparer.Ordinal);
    readonly List<(int Rule, Regex Pattern)> _patterns = [];
    readonly List<string> _skipped = [];

    public RuleSet(IReadOnlyList<PolicyRule> rules)
    {
        _rules = rules;

        for (int rule = 0; rule < rules.Count; rule++)
            Index(rule, rules[rule].Match);
    }

    public static RuleSet Empty { get; } = new([]);

    public IReadOnlyList<string> SkippedRegex => _skipped;

    /// <summary>Adds every rule that covers name and applies to client to matches, in policy order (steps 4 and 5).</summary>
    public void Collect(IPAddress client, string name, QueryType type, QueryMatches matches)
    {
        foreach (int index in Covering(client, name))
        {
            PolicyRule rule = _rules[index];

            if (!Acts(rule, type))
                continue;

            switch (rule.Action)
            {
                case RuleAction.NxDomain:
                    matches.AddNxDomain();
                    break;

                case RuleAction.Deny:
                    matches.AddHard(new BlockMatch(rule.BlockPage, rule.Report, null, Address: rule.Address));
                    break;

                case RuleAction.StripHttps:
                    matches.AddStrip();
                    break;

                case RuleAction.Bypass:
                    matches.AddBypass();
                    break;
            }
        }
    }

    /// <summary>The indexes of the rules that cover name, apply to client and act on type, in policy order.</summary>
    public IReadOnlyList<int> Acting(IPAddress client, string name, QueryType type)
    {
        return Covering(client, name).Where(index => Acts(_rules[index], type)).ToList();
    }

    // An nxdomain or deny rule always acts, an HTTPS-record strip only on HTTPS, a bypass only on the types it covers.
    static bool Acts(PolicyRule rule, QueryType type)
    {
        return rule.Action switch
        {
            RuleAction.StripHttps => type == QueryType.HTTPS,
            RuleAction.Bypass => rule.Covers(type),
            _ => true,
        };
    }

    List<int> Covering(IPAddress client, string name)
    {
        List<int> found = [];

        AddApplicable(found, _exact, name, client);

        string candidate = name;

        while (true)
        {
            AddApplicable(found, _suffixes, candidate, client);

            int dot = candidate.IndexOf('.');

            if (dot < 0)
                break;

            candidate = candidate[(dot + 1)..];
        }

        foreach ((int rule, Regex pattern) in _patterns)
        {
            if (_rules[rule].AppliesTo(client) && pattern.IsMatch(name))
                found.Add(rule);
        }

        found.Sort();

        return found;
    }

    void AddApplicable(List<int> found, Dictionary<string, List<int>> index, string key, IPAddress client)
    {
        if (!index.TryGetValue(key, out List<int>? rules))
            return;

        foreach (int rule in rules)
        {
            if (_rules[rule].AppliesTo(client))
                found.Add(rule);
        }
    }

    void Index(int rule, RuleMatch match)
    {
        if (match.Suffix is not null)
        {
            Add(_suffixes, match.Suffix, rule);
        }
        else if (match.Exact is not null)
        {
            foreach (string name in match.Exact)
                Add(_exact, name, rule);
        }
        else
        {
            Compile(rule, match.Pattern!);
        }
    }

    // RegexParseException (an ArgumentException) for bad syntax; NotSupportedException for lookarounds,
    // backreferences and patterns over the non-backtracking engine's size limit.
    void Compile(int rule, string pattern)
    {
        try
        {
            _patterns.Add((rule, new Regex(pattern, PatternOptions)));
        }
        catch (Exception error) when (error is ArgumentException or NotSupportedException)
        {
            _skipped.Add($"rule {rule}: {error.Message}");
        }
    }

    static void Add(Dictionary<string, List<int>> index, string name, int rule)
    {
        if (!index.TryGetValue(name, out List<int>? rules))
        {
            rules = [];
            index.Add(name, rules);
        }

        if (rules.Count == 0 || rules[^1] != rule)
            rules.Add(rule);
    }
}
