using System.Text.RegularExpressions;

namespace OptiGate.Dns.Core;

/// <summary>
/// One filter list's .rules file (docs/backend/dns-plugin.md, "Filter lists"), read whole: a header naming the list
/// and its version, then one rule per line. The list's plain names are in its .hset file; this file holds every other
/// rule, with its options. Version 2 files hold all four kinds and options; a version 1 file (a list compiled before
/// options, until the controller compiles it again) holds only plain regex and IPv4 answer-address rules. Its regexes
/// are built once, when it is read; PolicyStore reuses a file whose name and version are unchanged, so a new policy
/// rebuilds only the lists that changed.
/// </summary>
public sealed class FilterListRulesFile
{
    public const string Extension = ".rules";

    /// <summary>
    /// At most this many regex rules of one kind share a built regex. A non-backtracking regex costs about 600 kB however
    /// short it is: the AdGuard DNS filter's 433 regex rules took 275 MB built one by one, and 38 MB grouped 40 to a regex,
    /// which also matched about 6 times faster. A group the engine finds too large is built again in halves.
    /// </summary>
    internal const int GroupSize = 40;

    const string Header = "# optigate filter list rules v2 id={0} version={1}";
    const string HeaderV1 = "# optigate filter list rules v1 id={0} version={1}";

    FilterListRulesFile(FilterList list, IReadOnlyList<FilterListRule> rules, IReadOnlyList<string> unread)
    {
        Name = list.SetName;
        Version = list.Version;
        Rules = rules;

        List<string> skipped = [];
        List<KeyedLine> keyed = [];

        foreach (FilterListRule rule in rules.Where(rule => rule.Modifiers.Keyed && !rule.Modifiers.IsBadfilter))
        {
            Regex? pattern = rule.Kind == FilterListRuleKind.Regex ? Built(list.Id, rule, skipped) : null;

            if (rule.Kind != FilterListRuleKind.Regex || pattern is not null)
                keyed.Add(new KeyedLine(rule, pattern));
        }

        GroupedRules = [.. rules.Where(rule => rule.Kind == FilterListRuleKind.Regex && rule.Modifiers == RuleModifiers.None)];
        AddressRules = [.. rules.Where(rule => rule.IsAddress && rule.Modifiers == RuleModifiers.None)];
        KeyedLines = keyed;
        Badfilters = [.. rules.Where(rule => rule.Modifiers.IsBadfilter).Select(rule => rule.Identity)];
        (Patterns, GroupSkipped) = Group(list.Id, GroupedRules);
        KeyedSkipped = skipped;
        Unread = unread;
        SkippedRegex = [.. Unread, .. GroupSkipped, .. KeyedSkipped];
    }

    /// <summary>The file name without ".rules", e.g. filterlist-2.</summary>
    public string Name { get; }

    /// <summary>The list version the file was read at; the tests check it (the plugin compares headers instead).</summary>
    internal long Version { get; }

    /// <summary>Every rule read, in file order; the tests check it (the plugin uses the kinds below).</summary>
    internal IReadOnlyList<FilterListRule> Rules { get; }

    /// <summary>"filter list &lt;id&gt; line &lt;n&gt;: &lt;reason&gt;" for each line that isn't a rule and each regex rule the engine can't build.</summary>
    public IReadOnlyList<string> SkippedRegex { get; }

    /// <summary>The regex rules without options, built in groups of one kind (GroupSize), each with its kind's flags (allow 2, important 4).</summary>
    internal IReadOnlyList<FilterListRuleGroup> Patterns { get; }

    /// <summary>The regex rules without options the engine couldn't build into Patterns.</summary>
    internal IReadOnlyList<string> GroupSkipped { get; }

    /// <summary>The lines that aren't rules.</summary>
    internal IReadOnlyList<string> Unread { get; }

    /// <summary>The regex rules with options the engine couldn't build.</summary>
    internal IReadOnlyList<string> KeyedSkipped { get; }

    /// <summary>The rules Patterns was built from: a group holding one a $badfilter cancels is built again without it.</summary>
    internal IReadOnlyList<FilterListRule> GroupedRules { get; }

    /// <summary>The answer-address rules without options.</summary>
    internal IReadOnlyList<FilterListRule> AddressRules { get; }

    /// <summary>The rules with options, each regex one built alone; a regex the engine can't build is left out (SkippedRegex).</summary>
    internal IReadOnlyList<KeyedLine> KeyedLines { get; }

    /// <summary>The identities of the lines with the badfilter key: they cancel the same lines in every list.</summary>
    internal IReadOnlyList<string> Badfilters { get; }

    /// <summary>Every list's rules file, keyed by its set name, the way PolicyEngine takes them: for the tests (PolicyStore reads them one at a time and caches them).</summary>
    internal static IReadOnlyDictionary<string, FilterListRulesFile> ReadAll(string directory, IReadOnlyList<FilterList> lists)
    {
        Dictionary<string, FilterListRulesFile> files = new(StringComparer.Ordinal);

        foreach (FilterList list in lists)
            files[list.SetName] = Read(directory, list);

        return files;
    }

    /// <summary>
    /// One list's file in `directory` (the sets directory); throws HashedSetException for a missing file or a header
    /// that isn't this list's at this version. A line that isn't a rule is left out and listed: one bad line never costs
    /// the whole policy (internal #823). LF and CRLF line ends both read.
    /// </summary>
    public static FilterListRulesFile Read(string directory, FilterList list)
    {
        string fileName = list.SetName + Extension;
        string[] lines = ReadLines(Path.Combine(directory, fileName), fileName);
        string header = string.Format(System.Globalization.CultureInfo.InvariantCulture, Header, list.Id, list.Version);
        string headerV1 = string.Format(System.Globalization.CultureInfo.InvariantCulture, HeaderV1, list.Id, list.Version);
        bool keyed = lines.Length > 0 && lines[0] == header;

        if (lines.Length == 0 || (!keyed && lines[0] != headerV1))
            throw new HashedSetException($"{fileName} doesn't start with \"{header}\"");

        List<FilterListRule> rules = [];
        List<string> unread = [];

        for (int line = 2; line <= lines.Length; line++)
        {
            if (FilterListRule.Parse(lines[line - 1], line, keyed) is FilterListRule rule)
                rules.Add(rule);
            else
                unread.Add($"filter list {list.Id} line {line}: not a filter-list rule");
        }

        return new FilterListRulesFile(list, rules, unread);
    }

    /// <summary>
    /// Regex rules without options built into groups of one kind (GroupSize), each meaning "any of them", with the rules
    /// the engine can't build listed. A rule that isn't a regex at all is skipped before grouping, so every grouped rule is
    /// one balanced expression.
    /// </summary>
    internal static (IReadOnlyList<FilterListRuleGroup> Patterns, IReadOnlyList<string> Skipped) Group(long listId, IEnumerable<FilterListRule> rules)
    {
        List<(byte Flags, FilterListRule Rule)> regexRules = [];
        List<string> skipped = [];

        foreach (FilterListRule rule in rules)
        {
            try
            {
                _ = new Regex(rule.Value, RegexOptions.CultureInvariant);
                regexRules.Add((FilterListIndex.FlagsOf(rule), rule));
            }
            catch (ArgumentException error)
            {
                skipped.Add($"filter list {listId} line {rule.Line}: {error.Message}");
            }
        }

        List<FilterListRuleGroup> patterns = [];

        // A list's verdict needs only which kinds of rule matched, never which rule, so rules of one kind share a regex.
        foreach (IGrouping<byte, (byte Flags, FilterListRule Rule)> kind in regexRules.GroupBy(rule => rule.Flags))
        {
            foreach ((byte Flags, FilterListRule Rule)[] group in kind.Chunk(GroupSize))
                AddGroup(listId, kind.Key, [.. group.Select(member => member.Rule)], patterns, skipped);
        }

        return (patterns, skipped);
    }

    // One regex matching any of `group`'s rules, with RuleSet's options. A group the non-backtracking engine can't build
    // (one rule it doesn't support, or over its size limit) is built again as two halves, down to single rules; a single
    // rule it can't build is listed, not fatal, as RuleSet does.
    static void AddGroup(long listId, byte flags, FilterListRule[] group, List<FilterListRuleGroup> patterns, List<string> skipped)
    {
        string pattern = group.Length == 1 ? group[0].Value : string.Join('|', group.Select(rule => $"(?:{rule.Value})"));

        try
        {
            patterns.Add(new FilterListRuleGroup(flags, new Regex(pattern, RuleSet.PatternOptions), group));
        }
        catch (Exception error) when (error is ArgumentException or NotSupportedException)
        {
            if (group.Length == 1)
            {
                skipped.Add($"filter list {listId} line {group[0].Line}: {error.Message}");
                return;
            }

            int half = group.Length / 2;
            AddGroup(listId, flags, group[..half], patterns, skipped);
            AddGroup(listId, flags, group[half..], patterns, skipped);
        }
    }

    // A keyed regex rule built alone, or null (listed in `skipped`) when the engine can't build it.
    static Regex? Built(long listId, FilterListRule rule, List<string> skipped)
    {
        try
        {
            return new Regex(rule.Value, RuleSet.PatternOptions);
        }
        catch (Exception error) when (error is ArgumentException or NotSupportedException)
        {
            skipped.Add($"filter list {listId} line {rule.Line}: {error.Message}");
            return null;
        }
    }

    static string[] ReadLines(string path, string fileName)
    {
        try
        {
            return File.ReadAllLines(path);
        }
        catch (Exception error) when (error is FileNotFoundException or DirectoryNotFoundException)
        {
            throw new HashedSetException($"{fileName} not found");
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            throw new HashedSetException($"{fileName} couldn't be read: {error.Message}");
        }
    }
}

/// <summary>A .rules line with options, with its regex built when it is one.</summary>
internal sealed record KeyedLine(FilterListRule Rule, Regex? Pattern)
{
    /// <summary>Whether the line's pattern covers the name (an exact line only the name itself); an answer-address line covers none.</summary>
    public bool Covers(string name, NameSuffix[] suffixes) => Rule.Kind switch
    {
        FilterListRuleKind.Exact => Rule.Value == name,
        FilterListRuleKind.Suffix => suffixes.Any(suffix => suffix.Name == Rule.Value),
        FilterListRuleKind.Regex => Pattern!.IsMatch(name),
        _ => false,
    };
}
