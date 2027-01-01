using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>
/// One entry of policy.json's "filter_lists": a household ad or tracker list the controller compiled into
/// sets/filterlist-&lt;id&gt;.hset (its names) and sets/filterlist-&lt;id&gt;.rules (its regex and answer-address rules),
/// both carrying Version. The lists apply to every client that isn't the box, on the normal path only (decision
/// order step 11). Own marks the household's own lists (no address), whose custom answers apply in either rewrite scope.
/// </summary>
public sealed class FilterList
{
    FilterList(long id, string name, long version, bool own)
    {
        Id = id;
        Name = name;
        Version = version;
        Own = own;
    }

    public long Id { get; }

    public string Name { get; }

    /// <summary>The version both files' headers must carry.</summary>
    public long Version { get; }

    /// <summary>A list without an address: the household's own rules.</summary>
    public bool Own { get; }

    /// <summary>The two files' name without extension, e.g. filterlist-2.</summary>
    public string SetName => $"filterlist-{Id}";

    public SetReference SetReference => new(SetName, Version);

    internal static IReadOnlyList<FilterList> ParseAll(IReadOnlyList<JsonElement> items)
    {
        List<FilterList> lists = [];
        HashSet<long> ids = [];

        for (int index = 0; index < items.Count; index++)
        {
            FilterList list = Parse(new JsonFields(items[index], $"policy.filter_lists[{index}]"));

            if (!ids.Add(list.Id))
                throw new PolicyFormatException($"policy.filter_lists[{index}].id {list.Id} appears twice");

            lists.Add(list);
        }

        return lists;
    }

    static FilterList Parse(JsonFields list)
    {
        long id = list.Long("id");

        if (id <= 0)
            throw new PolicyFormatException($"{list.Location}.id must be a positive integer");

        long version = list.Long("version");

        if (version < 0)
            throw new PolicyFormatException($"{list.Location}.version must not be negative");

        return new FilterList(id, list.Text("name"), version, list.Boolean("own"));
    }
}
