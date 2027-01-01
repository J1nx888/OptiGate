using System.Net;

namespace OptiGate.Dns.Core;

/// <summary>
/// SafeSearch hosts by exact name (decision order step 12): the CNAME target a client's query for a host is answered
/// with when SafeSearch applies to that client. A host's subdomains are never rewritten.
/// </summary>
internal sealed class SafeSearchIndex
{
    readonly SafeSearchPolicy _policy;
    readonly Dictionary<string, string> _targets = new(StringComparer.Ordinal);

    public SafeSearchIndex(SafeSearchPolicy policy)
    {
        _policy = policy;

        foreach (SafeSearchRewrite rewrite in policy.Rewrites)
        {
            foreach (string host in rewrite.Hosts)
                _targets.Add(host, rewrite.Target);
        }
    }

    public static SafeSearchIndex Empty { get; } = new(SafeSearchPolicy.Empty);

    /// <summary>The target for name when SafeSearch applies to client; null otherwise.</summary>
    public string? TargetFor(IPAddress client, string name)
    {
        if (!_targets.TryGetValue(name, out string? target))
            return null;

        return _policy.AppliesTo(client) ? target : null;
    }

    /// <summary>For an explanation: the rewrite whose hosts include name, whoever asks; null when name isn't a SafeSearch host.</summary>
    public SafeSearchRewrite? RewriteFor(string name)
    {
        return _policy.Rewrites.FirstOrDefault(rewrite => rewrite.Hosts.Contains(name));
    }
}
