using System.Net;
using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>
/// One entry of policy.json's "categories": a category list and the clients it blocks. Plain-domain entries are in the
/// hashed set file category-&lt;id&gt;.hset, whose header carries Version; Patterns holds the other entries. An entry
/// spares the clients "except" lists under its key: the matched name for a plain entry, the stored pattern without
/// backslashes for a regex entry. Answer is how a hit is answered: Block, or the NxDomain or NoData a blocked service's
/// entries all ask for, which replaces the block and so never shows the block page.
/// </summary>
public sealed class CategoryRule
{
    /// <summary>The access_log reason of every category block (decision order steps 6 and 7).</summary>
    public const string Reason = "dns_category_deny";

    // "(?i)" plus matching.domain_suffix_regex_body()'s wrapper around a stored pattern.
    const string PatternPrefix = @"(?i)(?:^|\.)(?:";
    const string PatternSuffix = ")$";

    // policy.json's "answer" values.
    static readonly IReadOnlyDictionary<string, DecisionKind> Answers = new Dictionary<string, DecisionKind>(StringComparer.Ordinal)
    {
        ["block"] = DecisionKind.Block,
        ["nxdomain"] = DecisionKind.NxDomain,
        ["nodata"] = DecisionKind.NoData,
    };

    readonly IReadOnlyDictionary<string, IReadOnlySet<IPAddress>> _except;

    CategoryRule(
        long id,
        string name,
        long version,
        IReadOnlyList<string> patterns,
        IReadOnlyList<string> patternKeys,
        IReadOnlySet<IPAddress>? clients,
        bool blockPage,
        bool yieldsToBypass,
        IReadOnlyDictionary<string, IReadOnlySet<IPAddress>> except,
        DecisionKind answer)
    {
        Id = id;
        Name = name;
        Version = version;
        Patterns = patterns;
        PatternKeys = patternKeys;
        Clients = clients;
        BlockPage = blockPage;
        YieldsToBypass = yieldsToBypass;
        _except = except;
        Answer = answer;
    }

    public long Id { get; }

    public string Name { get; }

    /// <summary>The version the set file's header must carry.</summary>
    public long Version { get; }

    /// <summary>The regex entries, each carrying (?i).</summary>
    public IReadOnlyList<string> Patterns { get; }

    /// <summary>Parallel to Patterns: each regex entry's key in "except".</summary>
    public IReadOnlyList<string> PatternKeys { get; }

    /// <summary>The device addresses the category blocks; null means every client that isn't the box.</summary>
    public IReadOnlySet<IPAddress>? Clients { get; }

    public bool BlockPage { get; }

    /// <summary>A big category: any matching bypass lifts its block (decision order step 7).</summary>
    public bool YieldsToBypass { get; }

    /// <summary>How a hit is answered: Block, NxDomain or NoData (decision order steps 6 and 7).</summary>
    public DecisionKind Answer { get; }

    public string SetName => $"category-{Id}";

    public SetReference SetReference => new(SetName, Version);

    public bool AppliesTo(IPAddress client) => Clients is null || Clients.Contains(client);

    public bool Spares(string key, IPAddress client) => _except.TryGetValue(key, out IReadOnlySet<IPAddress>? clients) && clients.Contains(client);

    internal static IReadOnlyList<CategoryRule> ParseAll(IReadOnlyList<JsonElement> items)
    {
        List<CategoryRule> categories = [];
        HashSet<long> ids = [];

        for (int index = 0; index < items.Count; index++)
        {
            CategoryRule category = Parse(new JsonFields(items[index], $"policy.categories[{index}]"));

            if (!ids.Add(category.Id))
                throw new PolicyFormatException($"policy.categories[{index}].id {category.Id} appears twice");

            categories.Add(category);
        }

        return categories;
    }

    static CategoryRule Parse(JsonFields category)
    {
        long id = category.Long("id");

        if (id <= 0)
            throw new PolicyFormatException($"{category.Location}.id must be a positive integer");

        long version = category.Long("version");

        if (version < 0)
            throw new PolicyFormatException($"{category.Location}.version must not be negative");

        bool blockPage = category.Boolean("block_page");
        bool yieldsToBypass = category.Boolean("yields_to_bypass");

        if (blockPage && yieldsToBypass)
            throw new PolicyFormatException($"{category.Location}.block_page must be false when yields_to_bypass is true");

        string answerText = category.Text("answer");

        if (!Answers.TryGetValue(answerText, out DecisionKind answer))
            throw new PolicyFormatException($"{category.Location}.answer \"{answerText}\" is not block, nxdomain or nodata");

        if (blockPage && answer != DecisionKind.Block)
            throw new PolicyFormatException($"{category.Location}.block_page must be false when answer isn't block");

        List<string> patterns = [];
        List<string> keys = [];
        IReadOnlyList<JsonElement> regex = category.Array("regex");

        for (int index = 0; index < regex.Count; index++)
        {
            string pattern = regex[index].ValueKind == JsonValueKind.String ? regex[index].GetString() ?? "" : "";

            keys.Add(KeyOf(pattern, $"{category.Location}.regex[{index}]"));
            patterns.Add(pattern);
        }

        return new CategoryRule(
            id,
            category.Text("name"),
            version,
            patterns,
            keys,
            category.NullableIPv4Set("clients"),
            blockPage,
            yieldsToBypass,
            ExceptOf(category),
            answer);
    }

    static string KeyOf(string pattern, string location)
    {
        bool wrapped = pattern.StartsWith(PatternPrefix, StringComparison.Ordinal)
            && pattern.EndsWith(PatternSuffix, StringComparison.Ordinal)
            && pattern.Length > PatternPrefix.Length + PatternSuffix.Length;

        if (!wrapped)
            throw new PolicyFormatException($"{location} isn't a category entry wrapped as {PatternPrefix}<pattern>{PatternSuffix}");

        return pattern[PatternPrefix.Length..^PatternSuffix.Length].Replace("\\", "", StringComparison.Ordinal);
    }

    static IReadOnlyDictionary<string, IReadOnlySet<IPAddress>> ExceptOf(JsonFields category)
    {
        Dictionary<string, IReadOnlySet<IPAddress>> except = new(StringComparer.Ordinal);
        IReadOnlyList<JsonElement> entries = category.Array("except");

        for (int index = 0; index < entries.Count; index++)
        {
            JsonFields entry = new(entries[index], $"{category.Location}.except[{index}]");
            string key = entry.Text("key");

            if (!except.TryAdd(key, entry.IPv4Set("clients")))
                throw new PolicyFormatException($"{entry.Location}.key \"{key}\" appears twice");
        }

        return except;
    }
}
