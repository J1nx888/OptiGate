using System.Text.Json;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.Core.Tests;

public sealed class StatusWriterTests : IDisposable
{
    readonly DirectoryInfo _directory = Directory.CreateTempSubdirectory("optigate-dns-");
    readonly ManualClock _clock = new();
    readonly RecordingLog _log = new();
    readonly PolicyStore _store;
    readonly EventSpool _spool;
    readonly PluginCounters _counters = new();

    public StatusWriterTests()
    {
        File.WriteAllText(Path.Combine(_directory.FullName, PolicyStore.FileName), Json([Deny(Suffix("a.example"))]));
        _store = new PolicyStore(_directory.FullName, _clock, _log);
        _store.Start();
        _spool = new EventSpool(Path.Combine(_directory.FullName, EventSpool.DirectoryName), _clock, _log);
    }

    public void Dispose()
    {
        _spool.Dispose();
        _store.Dispose();
        _directory.Delete(recursive: true);
    }

    StatusWriter NewWriter() => new(_directory.FullName, _store, _counters, _spool, "1.0.0", _clock, _log);

    [Fact]
    public void Status_json_has_every_contract_field()
    {
        _counters.CountQuery(true);

        NewWriter().Write();

        using JsonDocument status = JsonDocument.Parse(File.ReadAllText(Path.Combine(_directory.FullName, StatusWriter.FileName)));
        JsonElement root = status.RootElement;
        Assert.Equal(
            ["schema", "at", "started_at", "plugin_version", "policy_version", "policy_generated_at", "policy_error", "counters", "sets", "skipped_regex", "events_written", "events_dropped"],
            root.EnumerateObject().Select(property => property.Name).ToArray());
        Assert.Equal(
            ["queries", "blocked", "nodata", "nxdomain", "servfail", "refused", "local", "rewritten", "bypassed", "aaaa_filtered", "rebinding_blocked", "backup_answered", "backup_failed"],
            root.GetProperty("counters").EnumerateObject().Select(property => property.Name).ToArray());
        Assert.Equal(1, root.GetProperty("schema").GetInt32());
        Assert.Equal("2026-10-07T12:00:00Z", root.GetProperty("at").GetString());
        Assert.Equal("1.0.0", root.GetProperty("plugin_version").GetString());
        Assert.Equal(TestPolicy.Version, root.GetProperty("policy_version").GetString());
        Assert.Equal("2026-10-07T12:00:00Z", root.GetProperty("policy_generated_at").GetString());
        Assert.Equal(JsonValueKind.Null, root.GetProperty("policy_error").ValueKind);
        Assert.Equal(1, root.GetProperty("counters").GetProperty("queries").GetInt64());
        Assert.Equal(1, root.GetProperty("counters").GetProperty("bypassed").GetInt64());
        Assert.Empty(root.GetProperty("sets").EnumerateArray());
        Assert.Empty(root.GetProperty("skipped_regex").EnumerateArray());
    }

    [Fact]
    public void Status_json_is_replaced_without_leaving_a_temporary_file()
    {
        StatusWriter writer = NewWriter();

        writer.Write();
        writer.Write();

        Assert.True(File.Exists(Path.Combine(_directory.FullName, StatusWriter.FileName)));
        Assert.False(File.Exists(Path.Combine(_directory.FullName, StatusWriter.FileName + ".tmp")));
    }

    [Fact]
    public void Status_json_lists_each_set_the_policy_in_force_uses()
    {
        string sets = Directory.CreateDirectory(Path.Combine(_directory.FullName, SetCache.DirectoryName)).FullName;
        TestSets.WriteNames(sets, "category-3", 7, "tiktok.com", "roblox.com");
        File.WriteAllText(Path.Combine(_directory.FullName, PolicyStore.FileName), Json([], version: OtherVersion, categories: [Category(3, 7)]));
        _store.Poll();

        NewWriter().Write();

        using JsonDocument status = JsonDocument.Parse(File.ReadAllText(Path.Combine(_directory.FullName, StatusWriter.FileName)));
        Assert.Equal("""[{"name":"category-3","entries":2,"version":7}]""", status.RootElement.GetProperty("sets").GetRawText());
    }
}
