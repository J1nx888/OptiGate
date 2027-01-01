namespace OptiGate.Dns.Core;

/// <summary>A file in sets/ a policy names (a hashed set, or a filter list's .rules file) can't be used: missing, malformed, or another version than the policy's.</summary>
public sealed class HashedSetException : Exception
{
    public HashedSetException(string message)
        : base(message)
    {
    }
}
