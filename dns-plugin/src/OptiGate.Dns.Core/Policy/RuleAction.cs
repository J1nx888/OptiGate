namespace OptiGate.Dns.Core;

/// <summary>What a policy rule does to the names it matches.</summary>
public enum RuleAction
{
    Deny,
    NxDomain,
    StripHttps,
    Bypass,
}
