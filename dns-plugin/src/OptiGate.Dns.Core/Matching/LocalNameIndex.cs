namespace OptiGate.Dns.Core;

/// <summary>
/// Decision order step 9, the admin's local names. An exact entry answers its own name; a "*.suffix" entry
/// answers every name below suffix (not suffix itself), and the nearest one wins. When a name is listed twice
/// the first entry wins, so OptiGate's own hostname, first in policy.json, can't be replaced.
/// </summary>
internal sealed class LocalNameIndex
{
    readonly Dictionary<string, Decision> _exact = new(StringComparer.Ordinal);
    readonly Dictionary<string, Decision> _below = new(StringComparer.Ordinal);
    // Looks parents up by span, so a query costs no string per label.
    readonly Dictionary<string, Decision>.AlternateLookup<ReadOnlySpan<char>> _belowBySpan;

    public LocalNameIndex(IReadOnlyList<LocalNameEntry> entries)
    {
        foreach (LocalNameEntry entry in entries)
        {
            Decision answer = entry.Address is not null ? Decision.Local(entry.Address) : Decision.Local(entry.Target!);

            (entry.IsWildcard ? _below : _exact).TryAdd(entry.Suffix, answer);
        }

        _belowBySpan = _below.GetAlternateLookup<ReadOnlySpan<char>>();
    }

    public static LocalNameIndex Empty { get; } = new([]);

    /// <summary>The local answer for a normalized name (lower case, no trailing dot), or null.</summary>
    public Decision? Find(string name)
    {
        if (_exact.TryGetValue(name, out Decision exact))
            return exact;

        if (_below.Count == 0)
            return null;

        for (int dot = name.IndexOf('.'); dot >= 0; dot = name.IndexOf('.', dot + 1))
        {
            if (_belowBySpan.TryGetValue(name.AsSpan(dot + 1), out Decision wildcard))
                return wildcard;
        }

        return null;
    }

    /// <summary>For an explanation: the entry Find answers name from, as policy.json writes it ("printer.home", "*.lab.home"), or null.</summary>
    public string? EntryFor(string name)
    {
        if (_exact.ContainsKey(name))
            return name;

        for (int dot = name.IndexOf('.'); dot >= 0; dot = name.IndexOf('.', dot + 1))
        {
            string parent = name[(dot + 1)..];

            if (_below.ContainsKey(parent))
                return LocalNameEntry.WildcardPrefix + parent;
        }

        return null;
    }
}
