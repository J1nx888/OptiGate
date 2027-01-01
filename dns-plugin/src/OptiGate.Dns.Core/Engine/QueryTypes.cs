namespace OptiGate.Dns.Core;

/// <summary>Turns wire values and policy.json names into QueryType.</summary>
public static class QueryTypes
{
    /// <summary>The wire number as a QueryType, named or not.</summary>
    public static QueryType FromValue(ushort value) => (QueryType)value;

    internal static QueryType FromPolicyName(string? name, string location)
    {
        return name switch
        {
            "A" => QueryType.A,
            "AAAA" => QueryType.AAAA,
            "HTTPS" => QueryType.HTTPS,
            _ => throw new PolicyFormatException($"{location} \"{name}\" isn't one of A, AAAA, HTTPS"),
        };
    }
}
