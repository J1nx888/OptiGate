using System.Net;
using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>
/// policy.json schema 1, read field by field (docs/features/dns-filtering.md, "The policy file").
/// Anything outside the schema throws PolicyFormatException, so the plugin keeps the policy it has.
/// Regexes are compiled later, by the engine; the set files a policy names are opened by PolicyStore's SetCache, and its filter lists' rules files are read by PolicyStore.
/// </summary>
public sealed class PolicySnapshot
{
    public const int Schema = 1;

    static readonly string[] TopLevelKeys =
    [
        "schema", "version", "generated_at", "block_page_ip", "devices", "rules",
        "categories", "filter_lists", "rewrite_scope", "client_refs", "safesearch", "local_names", "protections",
    ];

    PolicySnapshot(
        string version,
        string generatedAt,
        IPAddress? blockPageAddress,
        IReadOnlySet<IPAddress> devices,
        IReadOnlyList<PolicyRule> rules,
        IReadOnlyList<CategoryRule> categories,
        IReadOnlyList<FilterList> filterLists,
        RewriteScope rewriteScope,
        ClientRefs clientRefs,
        SafeSearchPolicy safeSearch,
        IReadOnlyList<LocalNameEntry> localNames,
        ProtectionSettings protections,
        BackupResolver backup)
    {
        Version = version;
        GeneratedAt = generatedAt;
        BlockPageAddress = blockPageAddress;
        Devices = devices;
        Rules = rules;
        Categories = categories;
        FilterLists = filterLists;
        RewriteScope = rewriteScope;
        ClientRefs = clientRefs;
        SetReferences = [.. categories.Select(category => category.SetReference), .. filterLists.Select(list => list.SetReference)];
        SafeSearch = safeSearch;
        LocalNames = localNames;
        Protections = protections;
        Backup = backup;
    }

    public string Version { get; }

    public string GeneratedAt { get; }

    /// <summary>The address a blocked A query gets when a rule asks for the block page; null when there is none.</summary>
    public IPAddress? BlockPageAddress { get; }

    /// <summary>Every eligible device's IPv4 address (AAAA filtering applies only to these).</summary>
    public IReadOnlySet<IPAddress> Devices { get; }

    public IReadOnlyList<PolicyRule> Rules { get; }

    /// <summary>policy.json's "categories", in policy order.</summary>
    public IReadOnlyList<CategoryRule> Categories { get; }

    /// <summary>Every hashed set file this policy needs, with the version its header must carry (the categories', then the filter lists').</summary>
    public IReadOnlyList<SetReference> SetReferences { get; }

    /// <summary>policy.json's "filter_lists", in policy order: a block names the first list holding the winning rule.</summary>
    public IReadOnlyList<FilterList> FilterLists { get; }

    /// <summary>Whose filter-list custom answers apply: the household's own lists, or every list.</summary>
    public RewriteScope RewriteScope { get; }

    /// <summary>The addresses each device, person and group holds now, for filter-list rules' $client.</summary>
    public ClientRefs ClientRefs { get; }

    /// <summary>The household switch, the person overrides and the enabled engines' rewrites (decision order step 12).</summary>
    public SafeSearchPolicy SafeSearch { get; }

    /// <summary>The admin's local names, OptiGate's own hostname first, in policy order.</summary>
    public IReadOnlyList<LocalNameEntry> LocalNames { get; }

    /// <summary>AAAA filtering and rebinding protection, applied to resolved answers.</summary>
    public ProtectionSettings Protections { get; }

    /// <summary>The servers asked when Technitium's own resolution fails; off when the policy has none.</summary>
    public BackupResolver Backup { get; }

    public static PolicySnapshot Parse(string json)
    {
        using JsonDocument document = Read(json);
        JsonFields policy = new(document.RootElement, "policy");

        foreach (string key in TopLevelKeys)
            policy.Required(key);

        foreach (string key in policy.Keys)
        {
            if (!TopLevelKeys.Contains(key) && key != BackupResolver.Key)
                throw new PolicyFormatException($"{policy.Location}.{key} isn't a policy key");
        }

        int schema = policy.Integer("schema");

        if (schema != Schema)
            throw new PolicyFormatException($"policy schema is {schema}; this plugin reads schema {Schema}");

        IReadOnlyList<JsonElement> rules = policy.Array("rules");

        return new PolicySnapshot(
            policy.Text("version"),
            policy.Text("generated_at"),
            policy.NullableIPv4("block_page_ip"),
            policy.IPv4Set("devices"),
            rules.Select((rule, index) => PolicyRule.Parse(new JsonFields(rule, $"policy.rules[{index}]"))).ToList(),
            CategoryRule.ParseAll(policy.Array("categories")),
            FilterList.ParseAll(policy.Array("filter_lists")),
            RewriteScopes.Parse(policy),
            ClientRefs.Parse(policy),
            SafeSearchPolicy.Parse(policy.Object("safesearch")),
            LocalNamesOf(policy),
            ProtectionSettings.Parse(policy.Object("protections")),
            BackupResolver.Parse(policy));
    }

    static JsonDocument Read(string json)
    {
        try
        {
            // A repeated key would be read as one of its values, silently: refuse it like any other schema break.
            return JsonDocument.Parse(json, new JsonDocumentOptions { AllowDuplicateProperties = false });
        }
        catch (JsonException error)
        {
            throw new PolicyFormatException($"policy.json isn't valid JSON: {error.Message}");
        }
    }

    static IReadOnlyList<LocalNameEntry> LocalNamesOf(JsonFields policy)
    {
        return policy.Array("local_names")
            .Select((entry, index) => LocalNameEntry.Parse(new JsonFields(entry, $"policy.local_names[{index}]")))
            .ToList();
    }
}
