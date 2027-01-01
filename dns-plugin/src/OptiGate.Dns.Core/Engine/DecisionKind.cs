namespace OptiGate.Dns.Core;

/// <summary>What the plugin does with one query (docs/backend/dns-plugin.md, "The decision order").</summary>
public enum DecisionKind
{
    ServFail,
    Allow,
    AllowBypass,
    Block,
    NoData,
    NxDomain,
    Local,
    SafeSearch,
    Refused,
    Rewrite,
}
