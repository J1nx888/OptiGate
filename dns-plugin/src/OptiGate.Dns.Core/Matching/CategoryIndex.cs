using System.Net;
using System.Text.RegularExpressions;

namespace OptiGate.Dns.Core;

/// <summary>
/// The categories of one policy (decision order step 5). A category hits when one of its entries covers the name and
/// doesn't spare the client: plain entries are looked up in its hashed set by the name and each parent, then its regex
/// entries run. The first entry that doesn't spare the client decides; a hit is hard, or soft for a category that
/// yields to a bypass. Clients a category doesn't apply to cost nothing.
/// </summary>
internal sealed class CategoryIndex
{
    readonly List<IndexedCategory> _categories = [];
    readonly List<string> _skipped = [];

    public CategoryIndex(IReadOnlyList<CategoryRule> categories, IReadOnlyDictionary<string, HashedSetFile> sets)
    {
        foreach (CategoryRule category in categories)
        {
            if (!sets.TryGetValue(category.SetName, out HashedSetFile? set))
                throw new ArgumentException($"{category.SetName} isn't open", nameof(sets));

            _categories.Add(new IndexedCategory(category, set, Compile(category)));
        }
    }

    public static CategoryIndex Empty { get; } = new([], new Dictionary<string, HashedSetFile>());

    /// <summary>"category &lt;id&gt; regex &lt;index&gt;: &lt;reason&gt;" for each regex the engine can't build.</summary>
    public IReadOnlyList<string> SkippedRegex => _skipped;

    public void Collect(IPAddress client, QuerySuffixes query, QueryMatches matches)
    {
        foreach (IndexedCategory category in _categories)
        {
            if (!category.Rule.AppliesTo(client))
                continue;

            if (!category.Hits(client, query.Name, query.Value))
                continue;

            // HardBlock adds the page's address only when the policy has one; SoftBlock never does.
            BlockMatch match = new(category.Rule.BlockPage, CategoryRule.Reason, category.Rule.Id, category.Rule.Answer);

            if (category.Rule.YieldsToBypass)
                matches.AddSoft(match);
            else
                matches.AddHard(match);
        }
    }

    /// <summary>
    /// For an explanation: each category that applies to client and has an entry covering name, in policy order, with
    /// the entry that makes it hit, or, when every covering entry's exception spares client, the first of those.
    /// </summary>
    public IReadOnlyList<CategoryHit> Explain(IPAddress client, string name)
    {
        NameSuffix[]? suffixes = null;
        List<CategoryHit> hits = [];

        foreach (IndexedCategory category in _categories)
        {
            if (!category.Rule.AppliesTo(client))
                continue;

            suffixes ??= NameSuffix.Of(name);

            if (category.Explain(client, name, suffixes) is CategoryHit hit)
                hits.Add(hit);
        }

        return hits;
    }

    // RuleSet's options and skip rule: a pattern the non-backtracking engine can't build is listed, not fatal.
    List<(string Key, Regex Pattern)> Compile(CategoryRule category)
    {
        List<(string Key, Regex Pattern)> patterns = [];

        for (int index = 0; index < category.Patterns.Count; index++)
        {
            try
            {
                patterns.Add((category.PatternKeys[index], new Regex(category.Patterns[index], RuleSet.PatternOptions)));
            }
            catch (Exception error) when (error is ArgumentException or NotSupportedException)
            {
                _skipped.Add($"category {category.Id} regex {index}: {error.Message}");
            }
        }

        return patterns;
    }

    sealed class IndexedCategory
    {
        readonly HashedSetFile _set;
        readonly IReadOnlyList<(string Key, Regex Pattern)> _patterns;

        public IndexedCategory(CategoryRule rule, HashedSetFile set, IReadOnlyList<(string Key, Regex Pattern)> patterns)
        {
            Rule = rule;
            _set = set;
            _patterns = patterns;
        }

        public CategoryRule Rule { get; }

        public bool Hits(IPAddress client, string name, NameSuffix[] suffixes)
        {
            foreach (NameSuffix suffix in suffixes)
            {
                if (_set.Contains(suffix.Hash) && !Rule.Spares(suffix.Name, client))
                    return true;
            }

            foreach ((string key, Regex pattern) in _patterns)
            {
                if (pattern.IsMatch(name) && !Rule.Spares(key, client))
                    return true;
            }

            return false;
        }

        // Hits' walk, naming the entry: the first one that doesn't spare client, or else the first one that does.
        public CategoryHit? Explain(IPAddress client, string name, NameSuffix[] suffixes)
        {
            CategoryHit? spared = null;

            foreach (NameSuffix suffix in suffixes)
            {
                if (!_set.Contains(suffix.Hash))
                    continue;

                CategoryHit hit = HitOn(suffix.Name, false, client);

                if (!hit.Spared)
                    return hit;

                spared ??= hit;
            }

            foreach ((string key, Regex pattern) in _patterns)
            {
                if (!pattern.IsMatch(name))
                    continue;

                CategoryHit hit = HitOn(key, true, client);

                if (!hit.Spared)
                    return hit;

                spared ??= hit;
            }

            return spared;
        }

        CategoryHit HitOn(string entry, bool regex, IPAddress client)
        {
            return new CategoryHit(new CategorySource(Rule.Id, entry, regex), Rule.YieldsToBypass, Rule.Spares(entry, client));
        }
    }
}
