namespace OptiGate.Dns.Core;

/// <summary>
/// A normalized query name with its suffixes (NameSuffix.Of), worked out the first time a matcher needs them and
/// shared by the rest of one decision: the categories and the filter lists both walk them.
/// </summary>
internal sealed class QuerySuffixes
{
    NameSuffix[]? _suffixes;

    public QuerySuffixes(string name)
    {
        Name = name;
    }

    public string Name { get; }

    public NameSuffix[] Value => _suffixes ??= NameSuffix.Of(Name);
}
