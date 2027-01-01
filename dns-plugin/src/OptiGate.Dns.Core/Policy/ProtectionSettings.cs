using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>
/// policy.json's "protections": AAAA filtering for the policy's devices, and DNS rebinding protection
/// with the admin's exceptions. Applied to resolved answers, never by Decide.
/// </summary>
public sealed class ProtectionSettings
{
    static readonly string[] KnownKeys = ["aaaa_filter", "rebinding", "rebinding_allowed"];

    readonly IReadOnlyList<string> _rebindingAllowed;

    ProtectionSettings(bool aaaaFilter, bool rebinding, IReadOnlyList<string> rebindingAllowed)
    {
        AaaaFilter = aaaaFilter;
        Rebinding = rebinding;
        _rebindingAllowed = rebindingAllowed;
    }

    /// <summary>Before a policy loads: nothing is changed after resolution.</summary>
    public static ProtectionSettings Off { get; } = new(false, false, []);

    public bool AaaaFilter { get; }

    public bool Rebinding { get; }

    /// <summary>Whether an exception covers the name: it is a listed name, or ends with "." and a listed name.</summary>
    public bool AllowsPrivateAnswers(string name)
    {
        foreach (string allowed in _rebindingAllowed)
        {
            if (name == allowed || name.EndsWith("." + allowed, StringComparison.Ordinal))
                return true;
        }

        return false;
    }

    internal static ProtectionSettings Parse(JsonFields protections)
    {
        foreach (string key in protections.Keys)
        {
            if (!KnownKeys.Contains(key))
                throw new PolicyFormatException($"{protections.Location}.{key} isn't one of {string.Join(", ", KnownKeys)}");
        }

        string location = $"{protections.Location}.rebinding_allowed";

        List<string> allowed = protections.Array("rebinding_allowed")
            .Select(item => RuleMatch.Name(item.ValueKind == JsonValueKind.String ? item.GetString() : null, location))
            .ToList();

        return new ProtectionSettings(protections.Boolean("aaaa_filter"), protections.Boolean("rebinding"), allowed);
    }
}
