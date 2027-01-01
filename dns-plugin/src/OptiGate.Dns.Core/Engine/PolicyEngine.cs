using System.Net;

namespace OptiGate.Dns.Core;

/// <summary>
/// One policy compiled for lookups. Decide applies the decision order in docs/backend/dns-plugin.md. An engine
/// never changes after construction, so any number of queries may share one and a new policy is a new engine.
/// The hashed set files it reads are opened and owned by the caller (PolicyStore's SetCache), which also reads the filter lists' rules files.
/// </summary>
public sealed class PolicyEngine
{
    static readonly IReadOnlyDictionary<string, HashedSetFile> NoSets = new Dictionary<string, HashedSetFile>();
    static readonly IReadOnlyDictionary<string, FilterListRulesFile> NoRulesFiles = new Dictionary<string, FilterListRulesFile>();

    readonly PolicySnapshot? _snapshot;
    readonly RuleSet _rules;
    readonly CategoryIndex _categories;
    readonly FilterListIndex _filterLists;
    readonly SafeSearchIndex _safeSearch;
    readonly LocalNameIndex _localNames;

    PolicyEngine()
    {
        _rules = RuleSet.Empty;
        _categories = CategoryIndex.Empty;
        _filterLists = FilterListIndex.Empty;
        _safeSearch = SafeSearchIndex.Empty;
        _localNames = LocalNameIndex.Empty;
        Sets = [];
        SkippedRegex = [];
    }

    /// <summary>A policy that names no hashed set files.</summary>
    public PolicyEngine(PolicySnapshot snapshot)
        : this(snapshot, NoSets)
    {
    }

    /// <summary>A policy that names no filter lists, its hashed set files open in `sets`.</summary>
    public PolicyEngine(PolicySnapshot snapshot, IReadOnlyDictionary<string, HashedSetFile> sets)
        : this(snapshot, sets, NoRulesFiles)
    {
    }

    /// <summary>
    /// A policy whose hashed set files are open in `sets`, keyed by name (SetCache.Open(snapshot.SetReferences)), and whose
    /// filter lists' rules files are read in `rules`, keyed the same way (FilterListRulesFile.ReadAll).
    /// </summary>
    public PolicyEngine(PolicySnapshot snapshot, IReadOnlyDictionary<string, HashedSetFile> sets, IReadOnlyDictionary<string, FilterListRulesFile> rules)
    {
        _snapshot = snapshot;
        _rules = new RuleSet(snapshot.Rules);
        _categories = new CategoryIndex(snapshot.Categories, sets);
        _filterLists = new FilterListIndex(snapshot.FilterLists, sets, rules, snapshot.RewriteScope, snapshot.ClientRefs);
        _safeSearch = new SafeSearchIndex(snapshot.SafeSearch);
        _localNames = new LocalNameIndex(snapshot.LocalNames);
        Sets = [.. sets.Values.OrderBy(set => set.Name, StringComparer.Ordinal)];
        SkippedRegex = [.. _rules.SkippedRegex, .. _categories.SkippedRegex, .. _filterLists.SkippedRegex];
    }

    /// <summary>Before any policy has loaded: the box resolves, every other client gets SERVFAIL.</summary>
    public static PolicyEngine NoPolicy { get; } = new();

    public bool HasPolicy => _snapshot is not null;

    public string? Version => _snapshot?.Version;

    public string? GeneratedAt => _snapshot?.GeneratedAt;

    /// <summary>"rule &lt;index&gt;: &lt;reason&gt;", then "category &lt;id&gt; regex &lt;index&gt;: &lt;reason&gt;", then "filter list &lt;id&gt; line &lt;n&gt;: &lt;reason&gt;".</summary>
    public IReadOnlyList<string> SkippedRegex { get; }

    /// <summary>
    /// The local-name answer for a name, step 9's lookup without a client, or null when the name isn't local.
    /// The adapter follows a local alias through it, in the policy that made the decision.
    /// </summary>
    public Decision? LocalName(string name) => _localNames.Find(new QueryName(name).Value);

    /// <summary>The hashed set files this engine reads, by name: status.json's "sets".</summary>
    public IReadOnlyList<HashedSetFile> Sets { get; }

    /// <summary>The policy's protections, applied to resolved answers; all off before a policy loads.</summary>
    public ProtectionSettings Protections => _snapshot?.Protections ?? ProtectionSettings.Off;

    /// <summary>The policy's backup servers; off before a policy loads.</summary>
    public BackupResolver Backup => _snapshot?.Backup ?? BackupResolver.Off;

    /// <summary>Whether a client is one of the policy's devices, the only clients AAAA filtering applies to.</summary>
    public bool IsDevice(IPAddress client)
    {
        return _snapshot is not null && _snapshot.Devices.Contains(new ClientAddress(client).Address);
    }

    public Decision Decide(IPAddress client, string name, QueryType type)
    {
        // 1. Normalize.
        ClientAddress address = new(client);
        string query = new QueryName(name).Value;

        // 2. The box is never filtered.
        if (address.IsBox)
            return Decision.AllowBypass;

        // 3. No policy.
        if (_snapshot is null)
            return Decision.ServFail;

        // 4-5. Collect what applies to this client; an applicable nxdomain rule wins first.
        QueryMatches matches = new();
        _rules.Collect(address.Address, query, type, matches);

        if (matches.NxDomain)
            return Decision.NxDomain;

        // 5. Categories, after the rules: a deny rule matching too keeps the reason and drops the category. The name's
        // suffixes are worked out once, for the categories and the filter lists both.
        QuerySuffixes suffixes = new(query);
        _categories.Collect(address.Address, suffixes, matches);

        // 6. Hard matches block.
        if (matches.HasHard)
            return matches.HardBlock(_snapshot.BlockPageAddress);

        // 7. Soft matches block unless a bypass matches.
        if (matches.HasSoft && !matches.Bypass)
            return matches.SoftBlock();

        // 8. The HTTPS-record strip.
        if (matches.Strip)
            return Decision.NoData;

        // 9. The admin's local names, OptiGate's own hostname among them.
        if (_localNames.Find(query) is Decision local)
            return local;

        // 10. The bypass path.
        if (matches.Bypass)
            return Decision.AllowBypass;

        // 11. Filter lists, on the normal path only: a custom answer, or the block precedence.
        if (_filterLists.Decide(address.Address, suffixes, type) is Decision listed)
            return listed;

        // 12. SafeSearch, on the normal path only.
        if (_safeSearch.TargetFor(address.Address, query) is string safeSearchTarget)
            return Decision.SafeSearch(safeSearchTarget);

        // 13. The normal path.
        return Decision.Allow;
    }

    /// <summary>
    /// Decide's decision with what made it (docs/backend/dns-plugin.md, "Explain query"): the step of the decision order
    /// that decided, the rules, category entries and filter-list entries or lines behind it, and what matched without
    /// deciding. It walks Decide's steps with the same matchers; Decide records nothing, so it stays as fast as it was.
    /// </summary>
    public Explanation Explain(IPAddress client, string name, QueryType type)
    {
        // 1. Normalize.
        ClientAddress address = new(client);
        string query = new QueryName(name).Value;

        // 2. The box is never filtered.
        if (address.IsBox)
            return new Explanation(Decision.AllowBypass, DecisionStep.Box, []);

        // 3. No policy.
        if (_snapshot is null)
            return new Explanation(Decision.ServFail, DecisionStep.NoPolicy, []);

        // 4-5. Decide's matches, and the rules that made them.
        QueryMatches matches = new();
        _rules.Collect(address.Address, query, type, matches);
        RuleSources rules = new(_snapshot.Rules, _rules.Acting(address.Address, query, type), query);

        if (matches.NxDomain)
            return Explanation.Of(Decision.NxDomain, DecisionStep.NxDomain, rules.With(RuleAction.NxDomain), []);

        // 5. Categories: the entries that hit, and the ones whose exception spares this client.
        _categories.Collect(address.Address, new QuerySuffixes(query), matches);
        IReadOnlyList<CategoryHit> categories = _categories.Explain(address.Address, query);
        List<ExplainItem> notes = [.. categories.Where(hit => hit.Spared).Select(hit => new ExplainItem(ExplainRole.Spared, hit.Source))];
        IEnumerable<ExplainSource> hard = categories.Where(hit => !hit.Spared && !hit.Soft).Select(hit => hit.Source);
        IEnumerable<ExplainSource> soft = categories.Where(hit => !hit.Spared && hit.Soft).Select(hit => hit.Source);

        // 6. Hard matches block: the deny rules, then the categories, the order QueryMatches keeps them in.
        if (matches.HasHard)
            return Explanation.Of(matches.HardBlock(_snapshot.BlockPageAddress), DecisionStep.Hard, [.. rules.With(RuleAction.Deny), .. hard], notes);

        // 7. Soft matches block unless a bypass matches, which lifts them.
        if (matches.HasSoft && !matches.Bypass)
            return Explanation.Of(matches.SoftBlock(), DecisionStep.Soft, soft, notes);

        notes.AddRange(soft.Select(source => new ExplainItem(ExplainRole.Lifted, source)));

        // 8. The HTTPS-record strip.
        if (matches.Strip)
            return Explanation.Of(Decision.NoData, DecisionStep.Strip, rules.With(RuleAction.StripHttps), notes);

        // 9. The admin's local names.
        if (_localNames.Find(query) is Decision local)
            return Explanation.Of(local, DecisionStep.LocalName, [new LocalNameSource(_localNames.EntryFor(query)!)], notes);

        // 10. The bypass path.
        if (matches.Bypass)
            return Explanation.Of(Decision.AllowBypass, DecisionStep.Bypass, rules.With(RuleAction.Bypass), notes);

        // 11. Filter lists: their decision, or what they matched without deciding.
        FilterListExplanation lists = _filterLists.Explain(address.Address, query, type);
        notes.AddRange(lists.Notes);

        if (lists.Decision is Decision listed)
            return Explanation.Of(listed, DecisionStep.FilterLists, lists.Deciding, notes);

        // 12. SafeSearch, or a SafeSearch host this client isn't rewritten for.
        SafeSearchRewrite? rewrite = _safeSearch.RewriteFor(query);

        if (_safeSearch.TargetFor(address.Address, query) is string safeSearchTarget)
            return Explanation.Of(Decision.SafeSearch(safeSearchTarget), DecisionStep.SafeSearch, [new SafeSearchSource(rewrite!.Engine, query)], notes);

        if (rewrite is not null)
            notes.Add(new ExplainItem(ExplainRole.SafeSearchOff, new SafeSearchSource(rewrite.Engine, query)));

        // 13. The normal path.
        return Explanation.Of(Decision.Allow, DecisionStep.Normal, [], notes);
    }

    /// <summary>
    /// The filter lists' verdict on a resolved answer's IPv4 and IPv6 addresses for a query (FilterListAddressStep, normal
    /// path only): Block with no block page, reason dns_native_filter_deny and the deciding list, or Allow.
    /// </summary>
    public Decision DecideAddresses(IPAddress client, string name, QueryType type, IReadOnlyList<IPAddress> addresses)
    {
        ClientAddress address = new(client);

        return _filterLists.DecideAddresses(address.Address, new QueryName(name).Value, type, addresses) ?? Decision.Allow;
    }
}
