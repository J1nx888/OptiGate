namespace OptiGate.Dns.Core;

/// <summary>One candidate of a hashed-set lookup: the query name or one of its parent domains, with its Hash56.</summary>
internal readonly record struct NameSuffix(string Name, ulong Hash)
{
    /// <summary>
    /// The name and each parent domain, longest first, down to the last label
    /// (docs/backend/dns-plugin.md, "Category sets").
    /// </summary>
    public static NameSuffix[] Of(string name)
    {
        List<NameSuffix> suffixes = [];

        for (int start = 0; start < name.Length; start = NextLabel(name, start))
        {
            string suffix = name[start..];
            suffixes.Add(new NameSuffix(suffix, NameHash.Hash56(suffix)));
        }

        return [.. suffixes];
    }

    // The start of the next label, or the name's length when there is none.
    static int NextLabel(string name, int start)
    {
        int dot = name.IndexOf('.', start);

        return dot < 0 ? name.Length : dot + 1;
    }
}
