using System.Net;

namespace OptiGate.Dns.Core;

/// <summary>
/// One entry of policy.json's "local_names": an exact name, or "*.suffix" for every name below suffix (not
/// suffix itself), answered with an IPv4 address ("a") or an alias ("cname"), exactly one of the two.
/// </summary>
public sealed class LocalNameEntry
{
    public const string WildcardPrefix = "*.";

    LocalNameEntry(string name, IPAddress? address, string? target)
    {
        Name = name;
        Address = address;
        Target = target;
    }

    /// <summary>Lower case without a trailing dot; "*.suffix" for a wildcard.</summary>
    public string Name { get; }

    /// <summary>The IPv4 answer; null for an alias.</summary>
    public IPAddress? Address { get; }

    /// <summary>The alias target; null for an address.</summary>
    public string? Target { get; }

    public bool IsWildcard => Name.StartsWith(WildcardPrefix, StringComparison.Ordinal);

    /// <summary>The name an exact entry answers, or the name a wildcard's names are below.</summary>
    public string Suffix => IsWildcard ? Name[WildcardPrefix.Length..] : Name;

    internal static LocalNameEntry Parse(JsonFields entry)
    {
        IReadOnlyList<string> keys = entry.Keys;

        if (keys.Count != 2 || !keys.Contains("name") || !(keys.Contains("a") || keys.Contains("cname")))
            throw new PolicyFormatException($"{entry.Location} must have \"name\" and exactly one of a, cname");

        string name = entry.Text("name");
        Check(name.StartsWith(WildcardPrefix, StringComparison.Ordinal) ? name[WildcardPrefix.Length..] : name, $"{entry.Location}.name");

        if (keys.Contains("a"))
        {
            IPAddress address = entry.NullableIPv4("a") ?? throw new PolicyFormatException($"{entry.Location}.a must be an IPv4 address");

            return new LocalNameEntry(name, address, null);
        }

        string target = entry.Text("cname");
        Check(target, $"{entry.Location}.cname");

        return new LocalNameEntry(name, null, target);
    }

    // common/dns_local_names.py's grammar, so the plugin accepts exactly what the controller writes: two or more labels
    // of lower-case letters, digits and inner hyphens, each 1-63 characters, 253 at most in all, and a last label with a
    // letter (a dotted number is an address, not a host). "*" only as a wildcard's first label, checked by the caller.
    static void Check(string name, string location)
    {
        string[] labels = name.Split('.');
        bool valid = name.Length is > 0 and <= 253 && labels.Length >= 2 && labels.All(IsLabel) && labels[^1].Any(char.IsAsciiLetterLower);

        if (!valid)
            throw new PolicyFormatException($"{location} \"{name}\" must be a lower-case host name of two or more labels");
    }

    static bool IsLabel(string label) =>
        label.Length is > 0 and <= 63 && label[0] != '-' && label[^1] != '-'
        && label.All(c => char.IsAsciiLetterLower(c) || char.IsAsciiDigit(c) || c == '-');
}
