using System.Globalization;

namespace OptiGate.Dns.Core;

/// <summary>
/// Where an explanation's item came from (docs/backend/dns-plugin.md, "Explain query"). Each kind writes its own
/// key=value fields into the explain answer, in a fixed order.
/// </summary>
public abstract record ExplainSource
{
    /// <summary>The fields in the explain answer, in order.</summary>
    internal abstract IEnumerable<KeyValuePair<string, string>> Fields();

    protected static KeyValuePair<string, string> Field(string key, long value) => KeyValuePair.Create(key, value.ToString(CultureInfo.InvariantCulture));

    protected static KeyValuePair<string, string> Field(string key, string value) => KeyValuePair.Create(key, value);
}

/// <summary>
/// A policy.json rule: its index in "rules", its action (deny, nxdomain, strip_https, bypass), what it matched
/// ("suffix:&lt;name&gt;", "exact:&lt;the query name&gt;" or "regex:&lt;body&gt;"), and, on a deny, its Report reason and block
/// page, on a bypass the query types it covers (null: every type).
/// </summary>
public sealed record RuleSource(int Index, string Action, string Match, string? Report, bool BlockPage, string? QueryTypes) : ExplainSource
{
    internal override IEnumerable<KeyValuePair<string, string>> Fields()
    {
        yield return Field("rule", Index);
        yield return Field("action", Action);
        yield return Field("match", Match);

        if (Report is not null)
            yield return Field("report", Report);

        if (BlockPage)
            yield return Field("block_page", "1");

        if (QueryTypes is not null)
            yield return Field("qtypes", QueryTypes);
    }
}

/// <summary>A category entry: the name or parent its set holds, or, for a regex entry (Regex), the entry's key.</summary>
public sealed record CategorySource(long CategoryId, string Entry, bool Regex) : ExplainSource
{
    internal override IEnumerable<KeyValuePair<string, string>> Fields()
    {
        yield return Field("category", CategoryId);
        yield return Field("entry", Entry);

        if (Regex)
            yield return Field("regex", "1");
    }
}

/// <summary>A filter list's set entry, at the list's version: the name or parent it was found under, and its flags (1 exact, 2 allow, 4 important).</summary>
public sealed record ListEntrySource(long ListId, long Version, string Entry, int Flags) : ExplainSource
{
    internal override IEnumerable<KeyValuePair<string, string>> Fields()
    {
        yield return Field("list", ListId);
        yield return Field("version", Version);
        yield return Field("entry", Entry);
        yield return Field("flags", Flags);
    }
}

/// <summary>A filter list's .rules line, at the list's version: its number in the file and its rule (a regex body).</summary>
public sealed record ListLineSource(long ListId, long Version, int Line, string Text) : ExplainSource
{
    internal override IEnumerable<KeyValuePair<string, string>> Fields()
    {
        yield return Field("list", ListId);
        yield return Field("version", Version);
        yield return Field("line", Line);
        yield return Field("text", Text);
    }
}

/// <summary>A local_names entry, as policy.json writes its name ("printer.home", "*.lab.home").</summary>
public sealed record LocalNameSource(string Entry) : ExplainSource
{
    internal override IEnumerable<KeyValuePair<string, string>> Fields()
    {
        yield return Field("local", Entry);
    }
}

/// <summary>A SafeSearch rewrite: its engine and the host it rewrites.</summary>
public sealed record SafeSearchSource(string Engine, string Host) : ExplainSource
{
    internal override IEnumerable<KeyValuePair<string, string>> Fields()
    {
        yield return Field("engine", Engine);
        yield return Field("host", Host);
    }
}
