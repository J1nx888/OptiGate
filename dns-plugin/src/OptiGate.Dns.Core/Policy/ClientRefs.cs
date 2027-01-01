using System.Net;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace OptiGate.Dns.Core;

/// <summary>
/// policy.json's "client_refs": the IPv4 addresses each device, person and group holds now ("device:3", "person:1",
/// "group:2"), which a filter-list rule's $client names. Compiled with every policy, so a device that moves keeps its
/// rules without its list compiling again.
/// </summary>
public sealed partial class ClientRefs
{
    readonly IReadOnlyDictionary<string, IReadOnlySet<IPAddress>> _refs;

    ClientRefs(IReadOnlyDictionary<string, IReadOnlySet<IPAddress>> refs)
    {
        _refs = refs;
    }

    public static ClientRefs None { get; } = new(new Dictionary<string, IReadOnlySet<IPAddress>>());

    [GeneratedRegex(@"^(?:device|person|group):[1-9][0-9]*\z", RegexOptions.CultureInvariant)]
    internal static partial Regex Reference();

    /// <summary>Whether the reference holds the address. A reference the policy doesn't name holds none.</summary>
    public bool Holds(string reference, IPAddress address) =>
        _refs.TryGetValue(reference, out IReadOnlySet<IPAddress>? addresses) && addresses.Contains(address);

    internal static ClientRefs Parse(JsonFields policy)
    {
        JsonFields refs = policy.Object("client_refs");
        Dictionary<string, IReadOnlySet<IPAddress>> parsed = new(StringComparer.Ordinal);

        foreach (string key in refs.Keys)
        {
            if (!Reference().IsMatch(key))
                throw new PolicyFormatException($"policy.client_refs \"{key}\" isn't a device:, person: or group: reference");

            parsed[key] = refs.IPv4Set(key);
        }

        return new ClientRefs(parsed);
    }
}
