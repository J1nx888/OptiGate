using System.Net;

namespace OptiGate.Dns.Core;

/// <summary>
/// A .rules line's client value: references (resolved through the policy's ClientRefs when a query arrives), addresses
/// and networks, ascending, then the "~" exclusions, ascending. A client fits when no exclusion holds it and, if there
/// are inclusions, one of them does.
/// </summary>
internal sealed class ClientCondition
{
    readonly IReadOnlyList<ClientItem> _included;
    readonly IReadOnlyList<ClientItem> _excluded;

    ClientCondition(IReadOnlyList<ClientItem> included, IReadOnlyList<ClientItem> excluded)
    {
        _included = included;
        _excluded = excluded;
    }

    public bool Fits(IPAddress client, ClientRefs refs)
    {
        if (_excluded.Any(item => item.Holds(client, refs)))
            return false;

        return _included.Count == 0 || _included.Any(item => item.Holds(client, refs));
    }

    /// <summary>The condition, or null for a value not written the canonical way.</summary>
    public static ClientCondition? Parse(string value)
    {
        string[] items = value.Split('|');
        string[] included = [.. items.TakeWhile(item => !item.StartsWith('~'))];
        string[] excluded = [.. items.Skip(included.Length).Select(item => item.StartsWith('~') ? item[1..] : "")];

        if (!Ascending(included) || !Ascending(excluded))
            return null;

        List<ClientItem> includedItems = [];
        List<ClientItem> excludedItems = [];

        foreach ((string[] texts, List<ClientItem> into) in new[] { (included, includedItems), (excluded, excludedItems) })
        {
            foreach (string text in texts)
            {
                if (ClientItem.Parse(text) is not ClientItem item)
                    return null;

                into.Add(item);
            }
        }

        return new ClientCondition(includedItems, excludedItems);
    }

    static bool Ascending(string[] texts) => texts.Zip(texts.Skip(1)).All(pair => string.CompareOrdinal(pair.First, pair.Second) < 0);

    // One reference, address or network.
    sealed class ClientItem
    {
        readonly string? _reference;
        readonly IPAddress? _address;
        readonly IPNetwork? _network;

        ClientItem(string? reference, IPAddress? address, IPNetwork? network)
        {
            _reference = reference;
            _address = address;
            _network = network;
        }

        public bool Holds(IPAddress client, ClientRefs refs)
        {
            if (_reference is not null)
                return refs.Holds(_reference, client);

            return _address is not null ? _address.Equals(client) : _network!.Value.Contains(client);
        }

        public static ClientItem? Parse(string text)
        {
            if (ClientRefs.Reference().IsMatch(text))
                return new ClientItem(text, null, null);

            if (WrittenAddress.Parse(text) is IPAddress address)
                return new ClientItem(null, address, null);

            return WrittenAddress.Network(text) is IPNetwork network ? new ClientItem(null, null, network) : null;
        }
    }
}
