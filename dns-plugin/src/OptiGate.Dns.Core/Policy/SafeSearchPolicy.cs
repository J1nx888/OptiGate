using System.Net;
using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>
/// policy.json's "safesearch": the household switch, the devices whose person has it always on or always off, and
/// the enabled engines' rewrites. A host belongs to one rewrite at most.
/// </summary>
public sealed class SafeSearchPolicy
{
    SafeSearchPolicy(bool householdDefault, IReadOnlySet<IPAddress> onClients, IReadOnlySet<IPAddress> offClients, IReadOnlyList<SafeSearchRewrite> rewrites)
    {
        Default = householdDefault;
        OnClients = onClients;
        OffClients = offClients;
        Rewrites = rewrites;
    }

    /// <summary>Nothing is rewritten for anyone (the engine before any policy loads).</summary>
    public static SafeSearchPolicy Empty { get; } = new(false, new HashSet<IPAddress>(), new HashSet<IPAddress>(), []);

    /// <summary>The household switch.</summary>
    public bool Default { get; }

    /// <summary>Devices whose person has SafeSearch always on.</summary>
    public IReadOnlySet<IPAddress> OnClients { get; }

    /// <summary>Devices whose person has SafeSearch always off.</summary>
    public IReadOnlySet<IPAddress> OffClients { get; }

    public IReadOnlyList<SafeSearchRewrite> Rewrites { get; }

    /// <summary>Decision order step 12: the person's "on" wins, then their "off", then the household switch.</summary>
    public bool AppliesTo(IPAddress client) => OnClients.Contains(client) || (!OffClients.Contains(client) && Default);

    internal static SafeSearchPolicy Parse(JsonFields safeSearch)
    {
        IReadOnlyList<JsonElement> items = safeSearch.Array("rewrites");
        List<SafeSearchRewrite> rewrites = [];
        HashSet<string> hosts = new(StringComparer.Ordinal);

        for (int index = 0; index < items.Count; index++)
        {
            SafeSearchRewrite rewrite = SafeSearchRewrite.Parse(new JsonFields(items[index], $"{safeSearch.Location}.rewrites[{index}]"));

            foreach (string host in rewrite.Hosts)
            {
                if (!hosts.Add(host))
                    throw new PolicyFormatException($"{safeSearch.Location}.rewrites[{index}].hosts \"{host}\" is listed more than once");
            }

            rewrites.Add(rewrite);
        }

        return new SafeSearchPolicy(safeSearch.Boolean("default"), safeSearch.IPv4Set("on"), safeSearch.IPv4Set("off"), rewrites);
    }
}
