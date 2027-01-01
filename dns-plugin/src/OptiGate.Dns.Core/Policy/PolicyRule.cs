using System.Net;
using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>One entry of policy.json's "rules": what to do, for which names and which clients.</summary>
public sealed class PolicyRule
{
    static readonly Dictionary<string, RuleAction> Actions = new()
    {
        ["deny"] = RuleAction.Deny,
        ["nxdomain"] = RuleAction.NxDomain,
        ["strip_https"] = RuleAction.StripHttps,
        ["bypass"] = RuleAction.Bypass,
    };

    PolicyRule(RuleAction action, RuleMatch match, IReadOnlySet<IPAddress>? clients, bool blockPage, IPAddress? address, string? report, IReadOnlySet<QueryType>? coveredTypes)
    {
        Action = action;
        Match = match;
        Clients = clients;
        BlockPage = blockPage;
        Address = address;
        Report = report;
        CoveredTypes = coveredTypes;
    }

    public RuleAction Action { get; }

    public RuleMatch Match { get; }

    /// <summary>The device addresses the rule applies to; null means every client that isn't the box.</summary>
    public IReadOnlySet<IPAddress>? Clients { get; }

    /// <summary>Deny rules only: answer A queries with the block page's address.</summary>
    public bool BlockPage { get; }

    /// <summary>Block page rules only: the address to answer with in place of the policy's own; null means that one.</summary>
    public IPAddress? Address { get; }

    /// <summary>Deny rules only: the access_log reason a block is reported with; null means never reported.</summary>
    public string? Report { get; }

    /// <summary>Bypass rules only: the query types it covers; null means every type.</summary>
    public IReadOnlySet<QueryType>? CoveredTypes { get; }

    public bool AppliesTo(IPAddress client) => Clients is null || Clients.Contains(client);

    public bool Covers(QueryType type) => CoveredTypes is null || CoveredTypes.Contains(type);

    internal static PolicyRule Parse(JsonFields rule)
    {
        string name = rule.Text("action");

        if (!Actions.TryGetValue(name, out RuleAction action))
            throw new PolicyFormatException($"{rule.Location}.action \"{name}\" isn't one of deny, nxdomain, strip_https, bypass");

        RuleMatch match = RuleMatch.Parse(rule.Object("match"));
        IReadOnlySet<IPAddress>? clients = rule.NullableIPv4Set("clients");

        if (action != RuleAction.Deny)
        {
            rule.Absent("block_page", "belongs on deny rules only");
            rule.Absent("address", "belongs on deny rules only");
            rule.Absent("report", "belongs on deny rules only");
        }

        if (action != RuleAction.Bypass)
            rule.Absent("qtypes", "belongs on bypass rules only");

        bool blockPage = action == RuleAction.Deny && rule.Boolean("block_page");
        IPAddress? address = blockPage && rule.Has("address") ? rule.NullableIPv4("address") : null;
        string? report = action == RuleAction.Deny ? rule.NullableText("report") : null;
        IReadOnlySet<QueryType>? types = action == RuleAction.Bypass ? CoveredTypesOf(rule) : null;

        return new PolicyRule(action, match, clients, blockPage, address, report, types);
    }

    static IReadOnlySet<QueryType>? CoveredTypesOf(JsonFields rule)
    {
        IReadOnlyList<JsonElement>? names = rule.NullableArray("qtypes");

        if (names is null)
            return null;

        string location = $"{rule.Location}.qtypes";

        return names
            .Select(name => QueryTypes.FromPolicyName(name.ValueKind == JsonValueKind.String ? name.GetString() : name.ToString(), location))
            .ToHashSet();
    }
}
