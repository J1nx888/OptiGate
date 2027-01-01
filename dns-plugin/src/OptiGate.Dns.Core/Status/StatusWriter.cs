using System.Buffers;
using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>
/// Writes status.json (docs/backend/dns-plugin.md, "Files on /config/dns") every five seconds, through a temporary
/// file and a rename.
/// </summary>
public sealed class StatusWriter : IDisposable
{
    public const string FileName = "status.json";
    public static readonly TimeSpan Interval = TimeSpan.FromSeconds(5);

    readonly string _path;
    readonly string _temporaryPath;
    readonly PolicyStore _policies;
    readonly PluginCounters _counters;
    readonly EventSpool _events;
    readonly string _pluginVersion;
    readonly TimeProvider _clock;
    readonly IPluginLog _log;
    readonly DateTimeOffset _startedAt;
    readonly Lock _writing = new();
    string? _lastError;
    ITimer? _timer;

    public StatusWriter(string directory, PolicyStore policies, PluginCounters counters, EventSpool events, string pluginVersion, TimeProvider clock, IPluginLog log)
    {
        _path = Path.Combine(directory, FileName);
        _temporaryPath = _path + ".tmp";
        _policies = policies;
        _counters = counters;
        _events = events;
        _pluginVersion = pluginVersion;
        _clock = clock;
        _log = log;
        _startedAt = clock.GetUtcNow();
    }

    public void Start()
    {
        Write();
        _timer = _clock.CreateTimer(_ => Write(), null, Interval, Interval);
    }

    /// <summary>Writes status.json once; the timer calls it every five seconds. Never throws.</summary>
    public void Write()
    {
        lock (_writing)
        {
            try
            {
                File.WriteAllBytes(_temporaryPath, Render());
                File.Move(_temporaryPath, _path, overwrite: true);
                _lastError = null;
            }
            catch (Exception error)
            {
                if (error.Message != _lastError)
                    _log.Write("status.json write failed: " + error.Message, error);

                _lastError = error.Message;
            }
        }
    }

    public void Dispose() => _timer?.Dispose();

    byte[] Render()
    {
        PolicyEngine policy = _policies.Current;
        ArrayBufferWriter<byte> buffer = new();

        using (Utf8JsonWriter json = new(buffer))
        {
            json.WriteStartObject();
            json.WriteNumber("schema", 1);
            json.WriteString("at", IsoTime.Format(_clock.GetUtcNow()));
            json.WriteString("started_at", IsoTime.Format(_startedAt));
            json.WriteString("plugin_version", _pluginVersion);
            WriteNullable(json, "policy_version", policy.Version);
            WriteNullable(json, "policy_generated_at", policy.GeneratedAt);
            WriteNullable(json, "policy_error", _policies.PolicyError);
            _counters.WriteTo(json);

            json.WriteStartArray("sets");

            foreach (HashedSetFile set in policy.Sets)
            {
                json.WriteStartObject();
                json.WriteString("name", set.Name);
                json.WriteNumber("entries", set.Count);
                json.WriteNumber("version", set.Version);
                json.WriteEndObject();
            }

            json.WriteEndArray();

            json.WriteStartArray("skipped_regex");

            foreach (string skipped in policy.SkippedRegex)
                json.WriteStringValue(skipped);

            json.WriteEndArray();

            json.WriteNumber("events_written", _events.Written);
            json.WriteNumber("events_dropped", _events.Dropped);
            json.WriteEndObject();
        }

        return buffer.WrittenSpan.ToArray();
    }

    static void WriteNullable(Utf8JsonWriter json, string name, string? value)
    {
        if (value is null)
            json.WriteNull(name);
        else
            json.WriteString(name, value);
    }
}
