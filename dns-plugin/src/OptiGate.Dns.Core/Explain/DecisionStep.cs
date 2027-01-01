namespace OptiGate.Dns.Core;

/// <summary>The step of the decision order (docs/backend/dns-plugin.md, "The decision order") that decided a query, by its number.</summary>
public enum DecisionStep
{
    Box = 2,
    NoPolicy = 3,
    NxDomain = 4,
    Hard = 6,
    Soft = 7,
    Strip = 8,
    LocalName = 9,
    Bypass = 10,
    FilterLists = 11,
    SafeSearch = 12,
    Normal = 13,
}
