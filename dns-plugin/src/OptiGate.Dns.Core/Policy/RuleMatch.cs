using System.Text.Json;
using System.Text.RegularExpressions;

namespace OptiGate.Dns.Core;

/// <summary>Which names a rule covers: exactly one of a suffix (the name and every subdomain), exact names, or a regex.</summary>
public sealed class RuleMatch
{
    // Labels of lower-case letters, digits, '_' and '-', joined by dots: what controller/dns_rules.py writes and what a
    // normalized query can be. Anything else could never match, so it is refused rather than silently ignored.
    static readonly Regex NameForm = new(@"^[a-z0-9_-]+(?:\.[a-z0-9_-]+)*$", RegexOptions.CultureInvariant);

    RuleMatch(string? suffix, IReadOnlyList<string>? exact, string? pattern)
    {
        Suffix = suffix;
        Exact = exact;
        Pattern = pattern;
    }

    public string? Suffix { get; }

    public IReadOnlyList<string>? Exact { get; }

    /// <summary>A .NET regex body that already carries (?i); the engine compiles it.</summary>
    public string? Pattern { get; }

    internal static RuleMatch Parse(JsonFields match)
    {
        IReadOnlyList<string> keys = match.Keys;

        if (keys.Count != 1)
            throw new PolicyFormatException($"{match.Location} must have exactly one of suffix, exact, regex");

        return keys[0] switch
        {
            "suffix" => new RuleMatch(Name(match.Text("suffix"), $"{match.Location}.suffix"), null, null),
            "exact" => new RuleMatch(null, Names(match.Array("exact"), $"{match.Location}.exact"), null),
            "regex" => new RuleMatch(null, null, match.Text("regex")),
            _ => throw new PolicyFormatException($"{match.Location}.{keys[0]} isn't one of suffix, exact, regex"),
        };
    }

    static IReadOnlyList<string> Names(IReadOnlyList<JsonElement> items, string location)
    {
        if (items.Count == 0)
            throw new PolicyFormatException($"{location} must list at least one name");

        return items.Select(item => Name(item.ValueKind == JsonValueKind.String ? item.GetString() : null, location)).ToList();
    }

    /// <summary>The policy's rule for every name: non-empty, lower case, no trailing dot.</summary>
    internal static string Name(string? name, string location)
    {
        if (name is null || !NameForm.IsMatch(name))
            throw new PolicyFormatException($"{location} \"{name}\" must be a lower-case name without a trailing dot");

        return name;
    }
}
