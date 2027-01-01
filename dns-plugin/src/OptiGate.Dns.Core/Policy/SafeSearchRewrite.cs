using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>One engine's SafeSearch rewrite: queries for its exact hosts are answered as a CNAME to Target.</summary>
public sealed class SafeSearchRewrite
{
    SafeSearchRewrite(string engine, IReadOnlyList<string> hosts, string target)
    {
        Engine = engine;
        Hosts = hosts;
        Target = target;
    }

    public string Engine { get; }

    /// <summary>Whole names, lower case, without the root dot; never their subdomains.</summary>
    public IReadOnlyList<string> Hosts { get; }

    /// <summary>The policy's "cname": the safe name the hosts are answered with.</summary>
    public string Target { get; }

    internal static SafeSearchRewrite Parse(JsonFields rewrite)
    {
        rewrite.Absent("a", "isn't supported: this plugin answers SafeSearch with a cname only");

        // A target kind a later controller adds would be half-enforced if ignored: refuse the policy instead.
        foreach (string key in rewrite.Keys)
        {
            if (key is not ("engine" or "hosts" or "cname"))
                throw new PolicyFormatException($"{rewrite.Location}.{key} isn't supported by this plugin version");
        }

        IReadOnlyList<JsonElement> hosts = rewrite.Array("hosts");

        if (hosts.Count == 0)
            throw new PolicyFormatException($"{rewrite.Location}.hosts must list at least one name");

        string hostsLocation = $"{rewrite.Location}.hosts";

        return new SafeSearchRewrite(
            rewrite.Text("engine"),
            hosts.Select(host => RuleMatch.Name(host.ValueKind == JsonValueKind.String ? host.GetString() : null, hostsLocation)).ToList(),
            RuleMatch.Name(rewrite.Text("cname"), $"{rewrite.Location}.cname"));
    }
}
