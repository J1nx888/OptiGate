using System.Text.Json.Nodes;

namespace OptiGate.Dns.Core.Tests;

/// <summary>Filter lists for tests: "filter_lists" entries, their two files written as common/filter_lists.py writes them, engines.</summary>
internal static class TestFilterLists
{
    public const byte Exact = 0x01;
    public const byte Allow = 0x02;
    public const byte Important = 0x04;
    public const byte Badfilter = 0x08;

    /// <summary>One "filter_lists" entry, named "List &lt;id&gt;": a fetched list unless own.</summary>
    public static string Entry(long id, long version, bool own = false) =>
        $$"""{"id": {{id}}, "name": "List {{id}}", "version": {{version}}, "own": {{(own ? "true" : "false")}}}""";

    /// <summary>The policy with one top-level key set to this JSON value.</summary>
    public static string With(string policy, string key, string json)
    {
        JsonObject node = JsonNode.Parse(policy)!.AsObject();
        node[key] = JsonNode.Parse(json);

        return node.ToJsonString();
    }

    /// <summary>The policy with its "filter_lists" replaced by these entries, in this order.</summary>
    public static string WithLists(string policy, params string[] entries)
    {
        JsonObject node = JsonNode.Parse(policy)!.AsObject();
        node["filter_lists"] = JsonNode.Parse("[" + string.Join(", ", entries) + "]");

        return node.ToJsonString();
    }

    /// <summary>Writes filterlist-&lt;id&gt;.hset with `entries`, and filterlist-&lt;id&gt;.rules with `ruleLines` after its v2 header, LF-ended.</summary>
    public static void Write(string setsDirectory, long id, long version, ulong[] entries, params string[] ruleLines) =>
        Write(setsDirectory, id, version, 2, entries, ruleLines);

    /// <summary>Write with the header of a format version (1 for a list compiled before rule options).</summary>
    public static void Write(string setsDirectory, long id, long version, int format, ulong[] entries, params string[] ruleLines)
    {
        TestSets.Write(setsDirectory, $"filterlist-{id}", version, entries);

        string header = $"# optigate filter list rules v{format} id={id} version={version}";
        File.WriteAllText(
            Path.Combine(setsDirectory, $"filterlist-{id}{FilterListRulesFile.Extension}"),
            string.Concat(ruleLines.Prepend(header).Select(line => line + "\n")));
    }

    /// <summary>An engine for the policy: its sets opened through `cache`, its rules files read from `setsDirectory`.</summary>
    public static PolicyEngine Engine(string policy, SetCache cache, string setsDirectory)
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(policy);

        return new PolicyEngine(snapshot, cache.Open(snapshot.SetReferences), FilterListRulesFile.ReadAll(setsDirectory, snapshot.FilterLists));
    }
}
