namespace OptiGate.Dns.Core;

/// <summary>What a .rules line matches: a regex (R), an answer address (I), a name and its subdomains (S) or that name only (E).</summary>
public enum FilterListRuleKind
{
    Regex,
    Address,
    Suffix,
    Exact,
}
