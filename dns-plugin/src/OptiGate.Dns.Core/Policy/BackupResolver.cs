using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>
/// policy.json's "backup_resolver": the DNS-over-HTTPS servers asked, for every client and the box, only when
/// Technitium's own resolution failed. Each is in Technitium's form, "https://host/path (IPv4)". Empty turns the
/// backup off. The key is optional, so a policy written before it existed still loads.
/// </summary>
public sealed class BackupResolver
{
    public const string Key = "backup_resolver";

    const string Scheme = "https://";

    BackupResolver(IReadOnlyList<string> servers)
    {
        Servers = servers;
    }

    /// <summary>No backup: before a policy loads, or when the admin turned it off.</summary>
    public static BackupResolver Off { get; } = new([]);

    public IReadOnlyList<string> Servers { get; }

    public bool IsOn => Servers.Count > 0;

    internal static BackupResolver Parse(JsonFields policy)
    {
        if (!policy.Has(Key))
            return Off;

        string location = $"{policy.Location}.{Key}";

        List<string> servers = policy.Array(Key)
            .Select(item => Server(item, location))
            .ToList();

        return servers.Count == 0 ? Off : new BackupResolver(servers);
    }

    static string Server(JsonElement item, string location)
    {
        string? text = item.ValueKind == JsonValueKind.String ? item.GetString() : null;

        if (text is null || !text.StartsWith(Scheme, StringComparison.Ordinal) || text.Length == Scheme.Length)
            throw new PolicyFormatException($"{location} must list DNS-over-HTTPS servers (https://...)");

        return text;
    }
}
