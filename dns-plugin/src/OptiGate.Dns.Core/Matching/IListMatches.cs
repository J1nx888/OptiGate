namespace OptiGate.Dns.Core;

/// <summary>
/// What one filter list's walk over a name (FilterListIndex) reports: each set entry, regex group and line with options
/// that matched, and, for an explanation, the entries and lines a $badfilter cancelled.
/// </summary>
internal interface IListMatches
{
    /// <summary>A set entry with these flags, found under entry (the name or one of its parents).</summary>
    void AddEntry(byte flags, string entry);

    /// <summary>A regex group whose pattern matched text.</summary>
    void AddGroup(FilterListRuleGroup group, string text);

    /// <summary>A line with options whose pattern covers the name and whose options fit the query.</summary>
    void AddLine(FilterListRule rule);

    /// <summary>A set entry the $badfilter of list `by` cancelled.</summary>
    void AddCancelledEntry(byte flags, string entry, long by);

    /// <summary>A line the $badfilter of list `by` cancelled.</summary>
    void AddCancelledLine(FilterListRule rule, long by);
}
