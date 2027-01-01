namespace OptiGate.Dns.Core;

/// <summary>
/// policy.json's "rewrite_scope": whose filter-list custom answers apply. Own: only the household's own lists (a list
/// without an address); All: every list. Block-like answers apply from every list either way.
/// </summary>
public enum RewriteScope
{
    Own,
    All,
}

/// <summary>Reads RewriteScope from policy.json.</summary>
internal static class RewriteScopes
{
    public static RewriteScope Parse(JsonFields policy) => policy.Text("rewrite_scope") switch
    {
        "own" => RewriteScope.Own,
        "all" => RewriteScope.All,
        string other => throw new PolicyFormatException($"policy.rewrite_scope \"{other}\" isn't one of own, all"),
    };
}
