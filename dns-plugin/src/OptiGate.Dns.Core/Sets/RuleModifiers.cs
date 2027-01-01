using System.Globalization;
using System.Net;

namespace OptiGate.Dns.Core;

/// <summary>
/// A .rules line's options, read as strictly as common/filter_lists.py's RuleLine writes them: known keys in the order
/// dnstype, denyallow, to, client, ipaddress, rewrite, badfilter, each at most once, every value in its one canonical
/// form. Anything else makes the line, and so the policy, refused.
/// </summary>
public sealed class RuleModifiers
{
    static readonly string[] Keys = ["dnstype", "denyallow", "to", "client", "ipaddress", "rewrite", "badfilter"];

    // An answer-address line decides on the answer whatever the name, so it takes none of these.
    static readonly string[] NameOnlyKeys = ["denyallow", "to", "ipaddress", "rewrite"];

    const string Badfilter = "badfilter";
    const int MaxType = 65535;

    RuleModifiers()
    {
    }

    /// <summary>A line without options.</summary>
    public static RuleModifiers None { get; } = new();

    /// <summary>The query types the line is for (or, with ExcludingTypes, against); empty: every type.</summary>
    internal IReadOnlySet<QueryType> DnsTypes { get; private init; } = new HashSet<QueryType>();

    internal bool ExcludingTypes { get; private init; }

    internal IReadOnlyList<string> DenyAllow { get; private init; } = [];

    internal IReadOnlyList<string> To { get; private init; } = [];

    internal ClientCondition? Client { get; private init; }

    internal AddressCondition? IpAddress { get; private init; }

    /// <summary>The rewrite value as written: null without one, "" on an exception that turns off every custom answer.</summary>
    public string? Rewrite { get; private init; }

    /// <summary>A block line's custom answer.</summary>
    public CustomAnswer? Answer { get; private init; }

    /// <summary>The line cancels the identical line (everything but this key) in every list.</summary>
    public bool IsBadfilter { get; private init; }

    /// <summary>Whether the line decides on a resolved answer's addresses (an ipaddress value).</summary>
    public bool OnAnswer => IpAddress is not null;

    /// <summary>Whether the line has an option other than badfilter.</summary>
    public bool Keyed { get; private init; }

    /// <summary>Whether the line's name conditions (type, spared and narrowed names, client) fit the query.</summary>
    internal bool Fits(IPAddress client, string name, QueryType type, ClientRefs refs)
    {
        if (DnsTypes.Count > 0 && DnsTypes.Contains(type) == ExcludingTypes)
            return false;

        if (DenyAllow.Any(spared => RuleNames.IsUnder(name, spared)))
            return false;

        if (To.Count > 0 && !To.Any(target => RuleNames.IsUnder(name, target)))
            return false;

        return Client is null || Client.Fits(client, refs);
    }

    /// <summary>The fields after a line's value, or null when they aren't written exactly as the controller writes them.</summary>
    internal static RuleModifiers? Parse(ReadOnlySpan<string> fields, FilterListRuleKind kind, bool allow)
    {
        if (fields.Length == 0)
            return None;

        Dictionary<string, string> values = new(StringComparer.Ordinal);
        int last = -1;

        foreach (string field in fields)
        {
            (string key, string value) = Split(field);
            int position = Array.IndexOf(Keys, key);

            if (position <= last)
                return null;

            last = position;
            values[key] = value;
        }

        if (values.ContainsKey("ipaddress") && values.ContainsKey("rewrite"))
            return null;

        if (kind == FilterListRuleKind.Address && NameOnlyKeys.Any(values.ContainsKey))
            return null;

        return Read(values, allow);
    }

    // "key=value", or the bare "badfilter"; ("", "") for anything else, which no key matches.
    static (string Key, string Value) Split(string field)
    {
        if (field == Badfilter)
            return (Badfilter, "");

        int equals = field.IndexOf('=');

        return equals < 0 || field[..equals] == Badfilter ? ("", "") : (field[..equals], field[(equals + 1)..]);
    }

    static RuleModifiers? Read(Dictionary<string, string> values, bool allow)
    {
        TypeList? types = values.TryGetValue("dnstype", out string? dnstype) ? TypeList.Parse(dnstype) : TypeList.Every;
        IReadOnlyList<string>? denyAllow = values.TryGetValue("denyallow", out string? spared) ? RuleNames.List(spared) : [];
        IReadOnlyList<string>? to = values.TryGetValue("to", out string? targets) ? RuleNames.List(targets) : [];
        ClientCondition? client = values.TryGetValue("client", out string? clients) ? ClientCondition.Parse(clients) : null;
        AddressCondition? address = values.TryGetValue("ipaddress", out string? ipaddress) ? AddressCondition.Parse(ipaddress) : null;
        string? rewrite = values.GetValueOrDefault("rewrite");
        CustomAnswer? answer = string.IsNullOrEmpty(rewrite) ? null : CustomAnswer.Parse(rewrite);

        bool broken = types is null || denyAllow is null || to is null
            || (clients is not null && client is null)
            || (ipaddress is not null && address is null)
            || (rewrite is not null && (rewrite.Length == 0 ? !allow : answer is null));

        if (broken)
            return null;

        return new RuleModifiers
        {
            DnsTypes = types!.Types,
            ExcludingTypes = types.Excluding,
            DenyAllow = denyAllow!,
            To = to!,
            Client = client,
            IpAddress = address,
            Rewrite = rewrite,
            Answer = answer,
            IsBadfilter = values.ContainsKey(Badfilter),
            Keyed = values.Keys.Any(key => key != Badfilter),
        };
    }

    // A dnstype value: "1|28" or "~16|~65", numbers 1-65535 without leading zeros, ascending; all listed or all excluded.
    sealed record TypeList(IReadOnlySet<QueryType> Types, bool Excluding)
    {
        public static TypeList Every { get; } = new(new HashSet<QueryType>(), false);

        public static TypeList? Parse(string value)
        {
            string[] items = value.Split('|');
            bool excluding = items[0].StartsWith('~');
            List<int> numbers = [];

            foreach (string item in items)
            {
                if (item.StartsWith('~') != excluding)
                    return null;

                string digits = excluding ? item[1..] : item;

                if (!int.TryParse(digits, NumberStyles.None, CultureInfo.InvariantCulture, out int number)
                    || number is < 1 or > MaxType
                    || number.ToString(CultureInfo.InvariantCulture) != digits)
                    return null;

                numbers.Add(number);
            }

            if (numbers.Zip(numbers.Skip(1)).Any(pair => pair.First >= pair.Second))
                return null;

            return new TypeList(numbers.Select(number => (QueryType)number).ToHashSet(), excluding);
        }
    }
}
