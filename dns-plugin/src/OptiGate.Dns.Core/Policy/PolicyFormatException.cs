namespace OptiGate.Dns.Core;

/// <summary>policy.json broke the schema. The plugin keeps the policy it already has.</summary>
public sealed class PolicyFormatException : Exception
{
    public PolicyFormatException(string message)
        : base(message)
    {
    }
}
