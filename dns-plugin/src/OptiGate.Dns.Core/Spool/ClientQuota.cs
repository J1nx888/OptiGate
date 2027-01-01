using System.Collections.Concurrent;

namespace OptiGate.Dns.Core;

/// <summary>
/// How many events each client may still queue, so one device's flood of lookups can't push the others' out
/// (internal #823). Called from every lookup's thread.
/// </summary>
public sealed class ClientQuota
{
    readonly int _perClient;
    readonly ConcurrentDictionary<string, int> _taken = new();

    public ClientQuota(int perClient)
    {
        _perClient = perClient;
    }

    /// <summary>Counts one event of this client; false when it has used its share.</summary>
    public bool TryTake(string client) => _taken.AddOrUpdate(client, 1, static (_, taken) => taken + 1) <= _perClient;

    public void Reset() => _taken.Clear();
}
