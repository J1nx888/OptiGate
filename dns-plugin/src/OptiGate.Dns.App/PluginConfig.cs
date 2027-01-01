using System.Text.Json;

namespace OptiGate.Dns.App;

/// <summary>dnsApp.config: {"dir": "/config/dns"}, the optigate_dns volume. A missing or empty config means that default.</summary>
internal sealed class PluginConfig
{
    public const string DefaultDirectory = "/config/dns";

    PluginConfig(string policyDirectory)
    {
        PolicyDirectory = policyDirectory;
    }

    public string PolicyDirectory { get; }

    /// <summary>Throws JsonException for broken JSON and FormatException for a "dir" that isn't an absolute path.</summary>
    public static PluginConfig Parse(string? json)
    {
        if (string.IsNullOrWhiteSpace(json))
            return new PluginConfig(DefaultDirectory);

        using JsonDocument document = JsonDocument.Parse(json);
        JsonElement root = document.RootElement;

        if (root.ValueKind != JsonValueKind.Object)
            throw new FormatException("dnsApp.config must be a JSON object");

        if (!root.TryGetProperty("dir", out JsonElement dir))
            return new PluginConfig(DefaultDirectory);

        string? path = dir.ValueKind == JsonValueKind.String ? dir.GetString() : null;

        if (string.IsNullOrEmpty(path) || !Path.IsPathFullyQualified(path))
            throw new FormatException("dnsApp.config \"dir\" must be an absolute path");

        return new PluginConfig(path);
    }
}
