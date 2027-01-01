namespace OptiGate.Dns.Core;

/// <summary>A query name as the policy compares it: lower case, without the root dot.</summary>
public readonly record struct QueryName
{
    public QueryName(string name)
    {
        string lower = name.ToLowerInvariant();
        Value = lower.EndsWith('.') ? lower[..^1] : lower;
    }

    public string Value { get; }

    public override string ToString() => Value;
}
