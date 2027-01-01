using System.Text.Json;
using System.Text.Json.Nodes;

namespace OptiGate.Dns.Core.Tests;

/// <summary>Builds schema-1 policy.json text for tests from the given rules; the blocks a test doesn't name stay empty.</summary>
internal static class TestPolicy
{
    public const string Version = "1111111111111111111111111111111111111111111111111111111111111111";
    public const string OtherVersion = "2222222222222222222222222222222222222222222222222222222222222222";
    public const string BlockPageIp = "192.168.1.200";

    public static string Json(IEnumerable<string> rules, string? blockPageIp = null, string version = Version, IEnumerable<string>? categories = null)
    {
        string blockPage = blockPageIp is null ? "null" : $"\"{blockPageIp}\"";

        return $$"""
            {
              "schema": 1,
              "version": "{{version}}",
              "generated_at": "2026-10-07T12:00:00Z",
              "block_page_ip": {{blockPage}},
              "devices": ["192.168.1.10", "192.168.1.20", "192.168.1.30"],
              "rules": [{{string.Join(", ", rules)}}],
              "categories": [{{string.Join(", ", categories ?? [])}}],
              "filter_lists": [],
              "rewrite_scope": "own",
              "client_refs": {},
              "safesearch": {"default": false, "on": [], "off": [], "rewrites": []},
              "local_names": [],
              "protections": {"aaaa_filter": false, "rebinding": false, "rebinding_allowed": []}
            }
            """;
    }

    public static PolicyEngine Engine(params string[] rules) => new(PolicySnapshot.Parse(Json(rules)));

    public static PolicyEngine EngineWithBlockPage(params string[] rules) => new(PolicySnapshot.Parse(Json(rules, BlockPageIp)));

    public static string Deny(string match, string clients = "null", bool blockPage = false, string? report = null) =>
        $$"""{"action": "deny", "match": {{match}}, "clients": {{clients}}, "block_page": {{(blockPage ? "true" : "false")}}, "report": {{Quoted(report)}}}""";

    public static string NxDomain(string match, string clients = "null") =>
        $$"""{"action": "nxdomain", "match": {{match}}, "clients": {{clients}}}""";

    public static string StripHttps(string match, string clients = "null") =>
        $$"""{"action": "strip_https", "match": {{match}}, "clients": {{clients}}}""";

    public static string Bypass(string match, string clients = "null", string qtypes = "null") =>
        $$"""{"action": "bypass", "match": {{match}}, "clients": {{clients}}, "qtypes": {{qtypes}}}""";

    public static string Suffix(string name) => $$"""{"suffix": {{Quoted(name)}}}""";

    public static string Exact(params string[] names) => $$"""{"exact": {{JsonList(names)}}}""";

    /// <summary>Json(rules, BlockPageIp) with the given local_names array.</summary>
    public static string WithLocalNames(string localNames, params string[] rules)
    {
        JsonObject policy = JsonNode.Parse(Json(rules, BlockPageIp))!.AsObject();
        policy["local_names"] = JsonNode.Parse(localNames);

        return policy.ToJsonString();
    }

    public static PolicyEngine EngineWithLocalNames(string localNames, params string[] rules) => new(PolicySnapshot.Parse(WithLocalNames(localNames, rules)));

    public static string LocalNames(params string[] entries) => "[" + string.Join(", ", entries) + "]";

    public static string LocalAddress(string name, string address) => $$"""{"name": {{Quoted(name)}}, "a": {{Quoted(address)}}}""";

    public static string LocalAlias(string name, string target) => $$"""{"name": {{Quoted(name)}}, "cname": {{Quoted(target)}}}""";

    public static string Regex(string pattern) => $$"""{"regex": {{Quoted(pattern)}}}""";

    /// <summary>One "categories" entry; regex takes stored patterns and wraps them as the controller does.</summary>
    public static string Category(long id, long version, string clients = "null", bool blockPage = false, bool yieldsToBypass = false, string[]? regex = null, string except = "[]", string answer = "block") =>
        $$"""{"id": {{id}}, "name": "Category {{id}}", "version": {{version}}, "regex": {{JsonList([.. (regex ?? []).Select(EntryBody)])}}, "clients": {{clients}}, "block_page": {{Flag(blockPage)}}, "yields_to_bypass": {{Flag(yieldsToBypass)}}, "except": {{except}}, "answer": {{Quoted(answer)}}}""";

    public static string Except(string key, params string[] clients) => $$"""{"key": {{Quoted(key)}}, "clients": {{JsonList(clients)}}}""";

    /// <summary>A stored pattern as a category regex entry: "(?i)" plus matching.domain_suffix_regex_body().</summary>
    public static string EntryBody(string pattern) => @"(?i)(?:^|\.)(?:" + pattern + ")$";

    /// <summary>A valid category entry as a JSON node, after change; for the malformed-policy cases.</summary>
    public static JsonObject CategoryNode(Action<JsonObject>? change = null)
    {
        string except = $"[{Except("app-measurement.com", "192.168.1.10")}]";
        JsonObject category = JsonNode.Parse(Category(3, 7, JsonList("192.168.1.10"), blockPage: true, regex: [@"[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com"], except: except))!.AsObject();
        change?.Invoke(category);

        return category;
    }

    /// <summary>An engine for a policy with categories, its set files opened through cache.</summary>
    public static PolicyEngine EngineWithSets(SetCache cache, IEnumerable<string> rules, IEnumerable<string> categories, string? blockPageIp = null)
    {
        PolicySnapshot snapshot = PolicySnapshot.Parse(Json(rules, blockPageIp, categories: categories));

        return new PolicyEngine(snapshot, cache.Open(snapshot.SetReferences));
    }

    public static string JsonList(params string[] values) => "[" + string.Join(", ", values.Select(value => Quoted(value))) + "]";

    /// <summary>The example policy: rules 0-4 below, with a block page.</summary>
    public static string Example => Json(
    [
        Deny(Suffix("crunchyroll.com"), JsonList("192.168.1.10"), blockPage: true, report: "dns_hard_deny"),
        NxDomain(Exact("use-application-dns.net")),
        StripHttps(Suffix("crunchyroll.com"), JsonList("192.168.1.20")),
        Bypass(Exact("www.youtube-nocookie.com"), JsonList("192.168.1.20"), JsonList("A", "AAAA")),
        Deny(Regex(@"(?i)(?:^|\.)(?:[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com)$"), JsonList("192.168.1.10")),
    ], BlockPageIp);

    /// <summary>The example policy after change; used for the malformed-policy cases.</summary>
    public static string Mutated(Action<JsonObject> change)
    {
        JsonObject policy = JsonNode.Parse(Example)!.AsObject();
        change(policy);

        return policy.ToJsonString();
    }

    public static JsonObject Rule(JsonObject policy, int index) => policy["rules"]![index]!.AsObject();

    static string Flag(bool value) => value ? "true" : "false";

    /// <summary>A "safesearch" block: the switch, the on and off devices, and rewrites for www.google.com and two YouTube hosts.</summary>
    public static string SafeSearchBlock(bool householdDefault = false, string on = "[]", string off = "[]") =>
        $$"""
        {"default": {{(householdDefault ? "true" : "false")}}, "on": {{on}}, "off": {{off}}, "rewrites": [
          {"engine": "google", "hosts": ["www.google.com"], "cname": "forcesafesearch.google.com"},
          {"engine": "youtube", "hosts": ["www.youtube-nocookie.com", "www.youtube.com"], "cname": "restrictmoderate.youtube.com"}]}
        """;

    /// <summary>A policy's text with its "safesearch" block replaced.</summary>
    public static string WithSafeSearch(string policy, string safeSearch)
    {
        JsonObject document = JsonNode.Parse(policy)!.AsObject();
        document["safesearch"] = JsonNode.Parse(safeSearch);

        return document.ToJsonString();
    }

    /// <summary>A new rewrite object for www.google.com (a JsonNode has one parent, so each use needs its own).</summary>
    public static JsonObject GoogleRewrite() => new()
    {
        ["engine"] = "google",
        ["hosts"] = new JsonArray("www.google.com"),
        ["cname"] = "forcesafesearch.google.com",
    };

    /// <summary>Example with one Google rewrite, after change.</summary>
    public static string WithGoogleRewrite(Action<JsonObject> change) => Mutated(policy =>
    {
        JsonObject rewrite = GoogleRewrite();
        change(rewrite);
        policy["safesearch"]!["rewrites"] = new JsonArray(rewrite);
    });

    static string Quoted(string? value) => value is null ? "null" : JsonSerializer.Serialize(value);
}
