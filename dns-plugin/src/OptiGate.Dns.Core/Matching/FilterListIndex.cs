using System.Net;
using System.Text.RegularExpressions;

namespace OptiGate.Dns.Core;

/// <summary>
/// The household's filter lists for one policy (decision order step 11, and the answer-address check). A name is looked
/// up in each list's hashed set by itself and each parent (an exact entry only for the name itself), then matched against
/// the list's .rules lines whose options fit the client and the query type. A list's custom answers decide first: a
/// response code, then an alias, then the records of the query's type, then a block-like answer; an exception with a
/// rewrite value turns answers off, and a list that isn't the household's own gives its other custom answers only when the
/// rewrite scope is All. Otherwise AdGuard-style precedence: an important exception beats an important block, which beats
/// an exception, which beats a block, and a block names the first list, in policy order, holding a rule of the winning
/// kind. A $badfilter (a set entry with the badfilter flag, or a .rules line with the badfilter key) cancels its target in
/// every list. An answer address meets the address rules, the lines that decide on answers, and its text the same set and
/// regex lookup, because AdGuard-style filtering matches answer addresses against every rule.
/// </summary>
internal sealed class FilterListIndex
{
    public const string Reason = "dns_native_filter_deny";
    public const string RewriteReason = "dns_filter_rewrite";

    // The low byte of a set entry (docs/backend/common-library.md, "hashed_set"); a .rules line's A and ! map to the
    // same bits.
    internal const byte ExactFlag = 1;
    internal const byte AllowFlag = 2;
    internal const byte ImportantFlag = 4;
    internal const byte BadfilterFlag = 8;

    const int FlagBits = 8;

    readonly List<IndexedList> _lists = [];
    readonly List<string> _skipped = [];
    readonly RewriteScope _scope;
    readonly ClientRefs _refs;

    public FilterListIndex(
        IReadOnlyList<FilterList> lists,
        IReadOnlyDictionary<string, HashedSetFile> sets,
        IReadOnlyDictionary<string, FilterListRulesFile> rules,
        RewriteScope scope,
        ClientRefs refs)
    {
        _scope = scope;
        _refs = refs;

        List<(FilterList List, HashedSetFile Set, FilterListRulesFile File)> opened = [];

        foreach (FilterList list in lists)
        {
            if (!sets.TryGetValue(list.SetName, out HashedSetFile? set))
                throw new ArgumentException($"{list.SetName}{HashedSetFile.Extension} isn't open", nameof(sets));

            if (!rules.TryGetValue(list.SetName, out FilterListRulesFile? file))
                throw new ArgumentException($"{list.SetName}{FilterListRulesFile.Extension} isn't read", nameof(rules));

            opened.Add((list, set, file));
        }

        // What each $badfilter cancels, with the first list, in policy order, holding it (an explanation names it).
        Dictionary<ulong, long> cancelledEntries = [];
        Dictionary<string, long> cancelledLines = new(StringComparer.Ordinal);

        foreach ((FilterList list, HashedSetFile set, FilterListRulesFile file) in opened)
        {
            foreach (ulong entry in set.EntriesWith(BadfilterFlag))
                cancelledEntries.TryAdd(entry & ~(ulong)BadfilterFlag, list.Id);

            foreach (string identity in file.Badfilters)
                cancelledLines.TryAdd(identity, list.Id);
        }

        foreach ((FilterList list, HashedSetFile set, FilterListRulesFile file) in opened)
        {
            IndexedList indexed = new(_lists.Count, list, set, file, cancelledEntries, cancelledLines);
            _lists.Add(indexed);
            _skipped.AddRange(indexed.SkippedRegex);
        }
    }

    public static FilterListIndex Empty { get; } =
        new([], new Dictionary<string, HashedSetFile>(), new Dictionary<string, FilterListRulesFile>(), RewriteScope.Own, ClientRefs.None);

    /// <summary>"filter list &lt;id&gt; line &lt;n&gt;: &lt;reason&gt;" for each regex rule the engine can't build.</summary>
    public IReadOnlyList<string> SkippedRegex => _skipped;

    /// <summary>A rule's flags as a set entry's: allow 2, important 4.</summary>
    internal static byte FlagsOf(FilterListRule rule) => (byte)((rule.Allow ? AllowFlag : 0) | (rule.Important ? ImportantFlag : 0));

    /// <summary>The lists' decision on a normalized query name (lower case, no trailing dot), or null when they don't decide.</summary>
    public Decision? Decide(IPAddress client, QuerySuffixes query, QueryType type)
    {
        if (_lists.Count == 0)
            return null;

        string name = query.Name;
        NameSuffix[] suffixes = query.Value;
        Matches matches = new(_scope);
        List<byte> flags = [];

        foreach (IndexedList list in _lists)
        {
            DecideMatches sink = new(matches, list);
            list.Walk(name, suffixes, flags, ref sink);
            list.WalkLines(client, name, suffixes, type, _refs, ref sink);
        }

        return matches.Answer(type) ?? matches.Tally.Block();
    }

    /// <summary>The lists' decision on a resolved answer's addresses (IPv4 and IPv6) for this query: a block, or null.</summary>
    public Decision? DecideAddresses(IPAddress client, string name, QueryType type, IReadOnlyList<IPAddress> addresses)
    {
        if (_lists.Count == 0 || addresses.Count == 0)
            return null;

        (IPAddress Address, string Text, NameSuffix[] Suffixes)[] answers =
            [.. addresses.Select(item => (item, item.ToString(), NameSuffix.Of(item.ToString())))];
        Matches matches = new(_scope);
        List<byte> flags = [];

        // Lists outermost, so the first list that matches in policy order is the one a block names.
        foreach (IndexedList list in _lists)
        {
            foreach ((IPAddress address, string text, NameSuffix[] suffixes) in answers)
            {
                DecideMatches sink = new(matches, list);
                list.AddAddressMatches(client, name, type, address, _refs, matches.Tally);
                list.Walk(text, suffixes, flags, ref sink);
            }
        }

        return matches.Tally.Block();
    }

    /// <summary>
    /// For an explanation: the lists' decision on a normalized query name, as Decide gives it, with the set entries and
    /// .rules lines behind it. A custom answer's lines decide first, and the rules it outranked are notes. Otherwise a
    /// block's entries come first, the important ones first, and the exceptions it overrules are notes; with no block, the
    /// exceptions that matched are notes, and so are the blocks they overruled. Rules a $badfilter cancelled, and custom
    /// answers turned off or out of the rewrite scope, are notes too, naming the list behind them.
    /// </summary>
    public FilterListExplanation Explain(IPAddress client, string name, QueryType type)
    {
        if (_lists.Count == 0)
            return FilterListExplanation.None;

        NameSuffix[] suffixes = NameSuffix.Of(name);
        Matches matches = new(_scope);
        Explained explained = new();
        List<byte> flags = [];

        foreach (IndexedList list in _lists)
        {
            ExplainMatches sink = new(matches, list, explained);
            list.Walk(name, suffixes, flags, ref sink);
            list.WalkLines(client, name, suffixes, type, _refs, ref sink);
            list.AddCancelledLines(client, name, suffixes, type, _refs, ref sink);
        }

        return explained.Explanation(matches, type);
    }

    // A rule of one list that matched, for an explanation.
    readonly record struct ListMatch(byte Flags, ExplainSource Source)
    {
        public bool Allows => (Flags & AllowFlag) != 0;

        public bool Important => (Flags & ImportantFlag) != 0;
    }

    // A walk's matches into the decision only: the path every device query takes.
    readonly struct DecideMatches(Matches matches, IndexedList list) : IListMatches
    {
        public void AddEntry(byte flags, string entry) => matches.Tally.Add(flags, list.Id);

        public void AddGroup(FilterListRuleGroup group, string text) => matches.Tally.Add(group.Flags, list.Id);

        public void AddLine(FilterListRule rule) => matches.Add(rule, list);

        public void AddCancelledEntry(byte flags, string entry, long by)
        {
        }

        public void AddCancelledLine(FilterListRule rule, long by)
        {
        }
    }

    // A walk's matches into the decision and, named, into an explanation.
    readonly struct ExplainMatches(Matches matches, IndexedList list, Explained explained) : IListMatches
    {
        public void AddEntry(byte flags, string entry)
        {
            matches.Tally.Add(flags, list.Id);
            explained.Found.Add(new ListMatch(flags, new ListEntrySource(list.Id, list.Version, entry, flags)));
        }

        public void AddGroup(FilterListRuleGroup group, string text)
        {
            matches.Tally.Add(group.Flags, list.Id);

            foreach (FilterListRule rule in group.Matching(text))
                explained.Found.Add(new ListMatch(group.Flags, list.LineSource(rule)));
        }

        public void AddLine(FilterListRule rule)
        {
            matches.Add(rule, list);

            if (rule.Modifiers.Rewrite is null)
                explained.Found.Add(new ListMatch(FlagsOf(rule), list.LineSource(rule)));
            else if (rule.Allow)
                explained.TurnOffs.Add((rule, list));
        }

        public void AddCancelledEntry(byte flags, string entry, long by) =>
            explained.Notes.Add(new ExplainItem(ExplainRole.Cancelled, new ListEntrySource(list.Id, list.Version, entry, flags), by));

        public void AddCancelledLine(FilterListRule rule, long by) =>
            explained.Notes.Add(new ExplainItem(ExplainRole.Cancelled, list.LineSource(rule), by));
    }

    // What an explanation's walk found, and how it reads once every list was walked.
    sealed class Explained
    {
        public List<ListMatch> Found { get; } = [];

        public List<ExplainItem> Notes { get; } = [];

        public List<(FilterListRule Rule, IndexedList List)> TurnOffs { get; } = [];

        public FilterListExplanation Explanation(Matches matches, QueryType type)
        {
            List<ListMatch> blocks = [.. Found.Where(match => !match.Allows).OrderByDescending(match => match.Important)];
            List<ListMatch> allows = [.. Found.Where(match => match.Allows)];
            List<ExplainItem> notes = [.. AnswerNotes(matches), .. Notes];

            if (matches.Answer(type) is Decision answered)
            {
                List<ExplainItem> outranked = [.. Found.Select(match => new ExplainItem(ExplainRole.Overruled, match.Source))];

                return new FilterListExplanation(answered, [.. matches.Deciding(type).Select(offer => offer.List.LineSource(offer.Rule))], [.. outranked, .. notes]);
            }

            if (matches.Tally.Block() is not Decision blocked)
            {
                return new FilterListExplanation(null, [], [
                    .. allows.Select(match => new ExplainItem(ExplainRole.Exception, match.Source)),
                    .. blocks.Select(match => new ExplainItem(ExplainRole.Overruled, match.Source)),
                    .. notes,
                ]);
            }

            List<ExplainItem> overruled = [.. allows.Select(match => new ExplainItem(ExplainRole.Overruled, match.Source))];

            return new FilterListExplanation(blocked, [.. blocks.Select(match => match.Source)], [.. overruled, .. notes]);
        }

        // Each custom answer that didn't count: turned off (by the list of the exception that did it) or out of scope.
        IEnumerable<ExplainItem> AnswerNotes(Matches matches)
        {
            foreach (Offer offer in matches.Offers)
            {
                if (matches.TurnedOffBy(offer.Rule.Modifiers.Answer!) is long by)
                    yield return new ExplainItem(ExplainRole.TurnedOff, offer.List.LineSource(offer.Rule), by);
                else if (!matches.InScope(offer))
                    yield return new ExplainItem(ExplainRole.OutOfScope, offer.List.LineSource(offer.Rule));
            }
        }
    }

    // A block line's custom answer, from its list.
    readonly record struct Offer(FilterListRule Rule, IndexedList List)
    {
        public CustomAnswer Answer => Rule.Modifiers.Answer!;
    }

    // Every rule that matched one query, from every list: the block precedence's tally and the custom answers.
    sealed class Matches(RewriteScope scope)
    {
        // Made on the first custom answer or turn-off: most lookups meet neither, so they cost nothing.
        List<Offer>? _offers;
        Dictionary<string, long>? _turnedOff;
        long? _allOff;

        public Tally Tally { get; } = new();

        public IReadOnlyList<Offer> Offers => _offers ?? [];

        // A line without a rewrite value counts in the tally; one with a value is a custom answer, or on an exception turns
        // answers off (all of them for an empty value).
        public void Add(FilterListRule rule, IndexedList list)
        {
            string? rewrite = rule.Modifiers.Rewrite;

            if (rewrite is null)
                Tally.Add(FlagsOf(rule), list.Id);
            else if (!rule.Allow)
                (_offers ??= []).Add(new Offer(rule, list));
            else if (rewrite.Length == 0)
                _allOff ??= list.Id;
            else
                (_turnedOff ??= new Dictionary<string, long>(StringComparer.Ordinal)).TryAdd(rewrite, list.Id);
        }

        public long? TurnedOffBy(CustomAnswer answer) =>
            _allOff ?? (_turnedOff is not null && _turnedOff.TryGetValue(answer.Text, out long by) ? by : null);

        public bool InScope(Offer offer) => offer.List.Own || scope == RewriteScope.All || offer.Answer.BlocksLike;

        /// <summary>The custom answer that decides, or null when none does.</summary>
        public Decision? Answer(QueryType type)
        {
            if (_offers is null)
                return null;

            List<Offer> deciding = Deciding(type);

            if (deciding.Count == 0)
                return null;

            Offer first = deciding[0];

            if (first.Answer.BlocksLike)
                return Decision.ListAnswer(first.Answer, first.List.Id);

            if (first.Answer.Alias is string alias)
                return Decision.Rewrite(first.List.Id, alias, []);

            IReadOnlyList<AnswerRecord> records = [.. deciding.Select(offer => offer.Answer.Record!.Value).Where(record => record.Type == type).Distinct()];

            return Decision.Rewrite(first.List.Id, null, records);
        }

        /// <summary>
        /// The custom answers behind the decision: the first response code; else the first alias; else every record
        /// answer (the decision answers with those of the query's type); else the first block-like answer.
        /// </summary>
        public List<Offer> Deciding(QueryType type)
        {
            if (_offers is null)
                return [];

            // In policy order, then line order, whatever order the walk found them in.
            List<Offer> live =
            [
                .. _offers
                    .Where(offer => TurnedOffBy(offer.Answer) is null && InScope(offer))
                    .OrderBy(offer => offer.List.Position)
                    .ThenBy(offer => offer.Rule.Line),
            ];

            if (live.FirstOrDefault(offer => offer.Answer.Code != CustomAnswer.NoError) is { Rule: not null } code)
                return [code];

            if (live.FirstOrDefault(offer => offer.Answer.Alias is not null) is { Rule: not null } alias)
                return [alias];

            List<Offer> records = [.. live.Where(offer => !offer.Answer.BlocksLike)];

            if (records.Count > 0)
                return records;

            return live.Count > 0 ? [live[0]] : [];
        }
    }

    sealed class IndexedList
    {
        static readonly TimeSpan OneRuleTimeout = TimeSpan.FromMilliseconds(50);

        readonly HashedSetFile _set;
        readonly IReadOnlyList<FilterListRuleGroup> _patterns;
        readonly Dictionary<IPAddress, List<byte>> _addresses = [];
        readonly Dictionary<string, List<KeyedLine>> _named = new(StringComparer.Ordinal);
        readonly List<KeyedLine> _keyedPatterns = [];
        readonly Dictionary<IPAddress, List<FilterListRule>> _keyedAddresses = [];
        readonly List<KeyedLine> _answerLines = [];
        readonly IReadOnlyDictionary<ulong, long> _cancelledEntries;
        readonly List<(FilterListRule Rule, KeyedLine? Keyed, long By)> _cancelledLines = [];

        public IndexedList(
            int position,
            FilterList list,
            HashedSetFile set,
            FilterListRulesFile file,
            IReadOnlyDictionary<ulong, long> cancelledEntries,
            IReadOnlyDictionary<string, long> cancelledLines)
        {
            Position = position;
            Id = list.Id;
            Version = list.Version;
            Own = list.Own;
            _set = set;
            _cancelledEntries = cancelledEntries;

            List<FilterListRule> grouped = [];

            foreach (FilterListRule rule in file.GroupedRules)
            {
                if (cancelledLines.TryGetValue(rule.Identity, out long by))
                    _cancelledLines.Add((rule, null, by));
                else
                    grouped.Add(rule);
            }

            // A group holding a cancelled rule is built again without it; the file's groups are reused otherwise.
            (IReadOnlyList<FilterListRuleGroup> patterns, IReadOnlyList<string> skipped) = grouped.Count == file.GroupedRules.Count
                ? (file.Patterns, file.GroupSkipped)
                : FilterListRulesFile.Group(list.Id, grouped);
            _patterns = patterns;
            SkippedRegex = [.. file.Unread, .. skipped, .. file.KeyedSkipped];

            foreach (FilterListRule rule in file.AddressRules.Where(rule => !cancelledLines.ContainsKey(rule.Identity)))
                AddTo(_addresses, IPAddress.Parse(rule.Value), FlagsOf(rule));

            foreach (KeyedLine line in file.KeyedLines)
            {
                if (cancelledLines.TryGetValue(line.Rule.Identity, out long by))
                    _cancelledLines.Add((line.Rule, line, by));
                else
                    Index(line);
            }
        }

        /// <summary>The list's place in policy order.</summary>
        public int Position { get; }

        public long Id { get; }

        public long Version { get; }

        public bool Own { get; }

        public IReadOnlyList<string> SkippedRegex { get; }

        public ListLineSource LineSource(FilterListRule rule) =>
            new(Id, Version, rule.Line, rule.Modifiers.Keyed ? rule.Identity : rule.Value);

        // Set entries for the text and each parent (an exact entry only for the text itself), then the regex groups. An
        // entry with the badfilter flag, and an entry a badfilter entry in any list cancels, never decide. `flags` is the
        // caller's buffer, reused for every lookup of one evaluation; a struct sink costs no allocation.
        public void Walk<TMatches>(string text, NameSuffix[] suffixes, List<byte> flags, ref TMatches matches)
            where TMatches : struct, IListMatches
        {
            for (int index = 0; index < suffixes.Length; index++)
            {
                flags.Clear();
                _set.CollectFlags(suffixes[index].Hash, flags);

                foreach (byte flag in flags)
                {
                    if (index > 0 && (flag & ExactFlag) != 0)
                        continue;

                    if ((flag & BadfilterFlag) != 0)
                        continue;

                    if (_cancelledEntries.Count > 0 && _cancelledEntries.TryGetValue((suffixes[index].Hash << FlagBits) | flag, out long by))
                        matches.AddCancelledEntry(flag, suffixes[index].Name, by);
                    else
                        matches.AddEntry(flag, suffixes[index].Name);
                }
            }

            foreach (FilterListRuleGroup group in _patterns)
            {
                if (group.Pattern.IsMatch(text))
                    matches.AddGroup(group, text);
            }
        }

        // The lines with options whose pattern covers the name and whose options fit the client and the query type.
        public void WalkLines<TMatches>(IPAddress client, string name, NameSuffix[] suffixes, QueryType type, ClientRefs refs, ref TMatches matches)
            where TMatches : struct, IListMatches
        {
            if (_named.Count > 0)
            {
                for (int index = 0; index < suffixes.Length; index++)
                {
                    if (!_named.TryGetValue(suffixes[index].Name, out List<KeyedLine>? lines))
                        continue;

                    foreach (KeyedLine line in lines)
                    {
                        if ((index == 0 || line.Rule.Kind == FilterListRuleKind.Suffix) && line.Rule.Modifiers.Fits(client, name, type, refs))
                            matches.AddLine(line.Rule);
                    }
                }
            }

            foreach (KeyedLine line in _keyedPatterns)
            {
                if (line.Pattern!.IsMatch(name) && line.Rule.Modifiers.Fits(client, name, type, refs))
                    matches.AddLine(line.Rule);
            }
        }

        // For an explanation: the lines a $badfilter cancelled that would have matched this query's name.
        public void AddCancelledLines<TMatches>(IPAddress client, string name, NameSuffix[] suffixes, QueryType type, ClientRefs refs, ref TMatches matches)
            where TMatches : struct, IListMatches
        {
            foreach ((FilterListRule rule, KeyedLine? keyed, long by) in _cancelledLines)
            {
                bool matched = keyed is not null
                    ? !rule.Modifiers.OnAnswer && keyed.Covers(name, suffixes) && rule.Modifiers.Fits(client, name, type, refs)
                    : rule.Kind == FilterListRuleKind.Regex && OneRuleMatches(rule, name);

                if (matched)
                    matches.AddCancelledLine(rule, by);
            }
        }

        // An answer address: the address rules without options, those with options that fit the query, and the lines that
        // decide on answers whose pattern covers the queried name.
        public void AddAddressMatches(IPAddress client, string name, QueryType type, IPAddress address, ClientRefs refs, Tally tally)
        {
            if (_addresses.TryGetValue(address, out List<byte>? flags))
            {
                foreach (byte flag in flags)
                    tally.Add(flag, Id);
            }

            if (_keyedAddresses.TryGetValue(address, out List<FilterListRule>? rules))
            {
                foreach (FilterListRule rule in rules.Where(rule => rule.Modifiers.Fits(client, name, type, refs)))
                    tally.Add(FlagsOf(rule), Id);
            }

            if (_answerLines.Count == 0)
                return;

            NameSuffix[] suffixes = NameSuffix.Of(name);

            foreach (KeyedLine line in _answerLines)
            {
                RuleModifiers modifiers = line.Rule.Modifiers;

                if (line.Covers(name, suffixes) && modifiers.IpAddress!.Fits(address) && modifiers.Fits(client, name, type, refs))
                    tally.Add(FlagsOf(line.Rule), Id);
            }
        }

        void Index(KeyedLine line)
        {
            FilterListRule rule = line.Rule;

            if (rule.Modifiers.OnAnswer)
                _answerLines.Add(line);
            else if (rule.IsAddress)
                AddTo(_keyedAddresses, IPAddress.Parse(rule.Value), rule);
            else if (rule.Kind == FilterListRuleKind.Regex)
                _keyedPatterns.Add(line);
            else
                AddTo(_named, rule.Value, line);
        }

        static void AddTo<TKey, TValue>(Dictionary<TKey, List<TValue>> index, TKey key, TValue value)
            where TKey : notnull
        {
            if (!index.TryGetValue(key, out List<TValue>? values))
            {
                values = [];
                index[key] = values;
            }

            values.Add(value);
        }

        // Only an explanation tests a cancelled rule on its own, as FilterListRuleGroup.Matching does.
        static bool OneRuleMatches(FilterListRule rule, string name)
        {
            try
            {
                return Regex.IsMatch(name, rule.Value, RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, OneRuleTimeout);
            }
            catch (RegexMatchTimeoutException)
            {
                return true;
            }
        }
    }

    // Every rule that counts in the block precedence, from every list; a block remembers the first list that held one of
    // its kind.
    sealed class Tally
    {
        bool _importantAllow;
        bool _allow;
        long? _importantBlock;
        long? _block;

        public void Add(byte flags, long listId)
        {
            bool allows = (flags & AllowFlag) != 0;
            bool important = (flags & ImportantFlag) != 0;

            if (allows && important)
                _importantAllow = true;
            else if (important)
                _importantBlock ??= listId;
            else if (allows)
                _allow = true;
            else
                _block ??= listId;
        }

        /// <summary>The block the precedence gives, or null.</summary>
        public Decision? Block()
        {
            if (_importantAllow)
                return null;

            long? list = _importantBlock ?? (_allow ? null : _block);

            return list is long id ? Decision.Block(null, Reason, null, id) : null;
        }
    }
}
