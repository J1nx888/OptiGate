using System.Text.RegularExpressions;

namespace OptiGate.Dns.Core;

/// <summary>
/// Host names as a .rules file writes them (common/filterlist_parser.py, Names): lower case, labels of letters, digits,
/// "_" and inner "-"; and the "|"-separated lists of names $denyallow and $to keep.
/// </summary>
internal static partial class RuleNames
{
    [GeneratedRegex(@"^[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?(?:\.[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?)*\z", RegexOptions.CultureInvariant)]
    private static partial Regex Name();

    public static bool IsName(string value) => Name().IsMatch(value);

    /// <summary>The names of a denyallow or to value: two labels or more each, ascending, no repeats; null for anything else.</summary>
    public static string[]? List(string value)
    {
        string[] names = value.Split('|');

        bool canonical = names.All(name => IsName(name) && name.Contains('.'))
            && names.Zip(names.Skip(1)).All(pair => string.CompareOrdinal(pair.First, pair.Second) < 0);

        return canonical ? names : null;
    }

    /// <summary>Whether name is parent or below it.</summary>
    public static bool IsUnder(string name, string parent) =>
        name.Length == parent.Length ? name == parent : name.EndsWith(parent, StringComparison.Ordinal) && name[^(parent.Length + 1)] == '.';
}
