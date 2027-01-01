using System.Buffers;
using System.Globalization;
using System.Text;
using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>
/// Every device lookup and block, counted per UTC hour and client for the Report's traffic figures (internal #145;
/// docs/backend/dns-plugin.md, "Files on /config/dns"). Every minute the counts go to counts/&lt;unix-nanos&gt;.jsonl
/// through a temporary file and a rename, at most MaxLinesPerFile lines a file, and start again from zero: one line
/// per (hour, client) for its allowed lookups (its lookups less its blocks, never below zero) and one per (hour,
/// client, reason, category, list) for its blocks. Past MaxBuckets keys a minute a count is dropped, and the file
/// says how many. A failed write keeps the counts for the next minute. At most MaxFiles files are kept.
/// </summary>
public sealed class TrafficCounts : IDisposable
{
    public const string DirectoryName = "counts";
    public const int MaxBuckets = 20_000;
    public const int MaxLinesPerFile = 1_000;
    public const int MaxFiles = 2_880;
    public static readonly TimeSpan FlushInterval = TimeSpan.FromMinutes(1);

    const string Lookups = "lookups";
    const string Blocked = "blocked";

    readonly string _directory;
    readonly string _temporaryPath;
    readonly TimeProvider _clock;
    readonly IPluginLog _log;
    readonly Lock _counting = new();
    readonly Lock _writing = new();
    Dictionary<Bucket, long> _buckets = new();
    long _dropped;
    string? _lastError;
    bool _disposed;
    ITimer? _timer;

    public TrafficCounts(string countsDirectory, TimeProvider clock, IPluginLog log)
    {
        _directory = countsDirectory;
        // Its own name: while Technitium reloads the app, the old instance's last write and the new one's first can
        // meet. Not .jsonl, so the dashboard never reads it.
        _temporaryPath = Path.Combine(countsDirectory, $"pending-{Guid.NewGuid():N}.tmp");
        _clock = clock;
        _log = log;
    }

    public void Start()
    {
        _timer = _clock.CreateTimer(_ => Flush(), null, FlushInterval, FlushInterval);
    }

    /// <summary>One device query, once per response Technitium sent.</summary>
    public void CountLookup(DateTimeOffset at, string client) => Add(new Bucket(HourOf(at), client, Lookups, null, null, null), 1);

    /// <summary>One block, with its Report reason (null for a block the Report doesn't show) and category or list.</summary>
    public void CountBlock(DateTimeOffset at, string client, string? reason, long? categoryId, long? listId) =>
        Add(new Bucket(HourOf(at), client, Blocked, reason, categoryId, listId), 1);

    /// <summary>Writes the counts so far and starts again from zero; the timer calls it every minute. Never throws.</summary>
    public void Flush()
    {
        lock (_writing)
        {
            if (!_disposed)
                Write();
        }
    }

    public void Dispose()
    {
        _timer?.Dispose();

        lock (_writing)
        {
            if (!_disposed)
                Write();

            _disposed = true;
        }
    }

    static long HourOf(DateTimeOffset at) => at.UtcTicks / TimeSpan.TicksPerHour;

    void Add(Bucket bucket, long count)
    {
        lock (_counting)
        {
            AddLocked(bucket, count);
        }
    }

    void AddLocked(Bucket bucket, long count)
    {
        if (_buckets.TryGetValue(bucket, out long current))
            _buckets[bucket] = current + count;
        else if (_buckets.Count < MaxBuckets)
            _buckets[bucket] = count;
        else
            _dropped += count;
    }

    void Write()
    {
        Dictionary<Bucket, long> buckets;
        long dropped;

        lock (_counting)
        {
            buckets = _buckets;
            dropped = _dropped;
            _buckets = new Dictionary<Bucket, long>();
            _dropped = 0;
        }

        List<CountLine> lines = Render(buckets, dropped);
        int written = 0;

        try
        {
            Directory.CreateDirectory(_directory);

            for (; written < lines.Count; written += MaxLinesPerFile)
            {
                File.WriteAllText(_temporaryPath, string.Concat(lines.Skip(written).Take(MaxLinesPerFile).Select(line => line.Text)), new UTF8Encoding(false));
                File.Move(_temporaryPath, NextFilePath());
            }

            _lastError = null;
        }
        catch (Exception error)
        {
            // The files already renamed are the dashboard's; the rest is counted again next minute.
            Keep(lines.Skip(written));
            Report(error);
        }

        try
        {
            if (written > 0)
                KeepNewestFiles();
        }
        catch (Exception error)
        {
            Report(error);
        }
    }

    // A line not written goes back into the counts. Allowed lookups go back as lookups, and a block with the lookup
    // it was taken from, so the next file works out the same allowed count.
    void Keep(IEnumerable<CountLine> lines)
    {
        lock (_counting)
        {
            foreach (CountLine line in lines)
            {
                if (line.Bucket is not Bucket bucket)
                {
                    _dropped += line.Count;
                    continue;
                }

                AddLocked(bucket, line.Count);

                if (bucket.Kind == Blocked)
                    AddLocked(bucket with { Kind = Lookups, Reason = null, CategoryId = null, ListId = null }, line.Count);
            }
        }
    }

    // In a stable order: hour, client, the allowed line first, then the blocks.
    static List<CountLine> Render(Dictionary<Bucket, long> buckets, long dropped)
    {
        Dictionary<(long Hour, string Client), long> blockedBy = new();

        foreach ((Bucket bucket, long count) in buckets)
        {
            if (bucket.Kind == Blocked)
                blockedBy[(bucket.Hour, bucket.Client)] = blockedBy.GetValueOrDefault((bucket.Hour, bucket.Client)) + count;
        }

        List<CountLine> lines = [];

        foreach ((Bucket bucket, long count) in buckets
            .OrderBy(entry => entry.Key.Hour)
            .ThenBy(entry => entry.Key.Client, StringComparer.Ordinal)
            .ThenBy(entry => entry.Key.Kind == Lookups ? 0 : 1)
            .ThenBy(entry => entry.Key.Reason, StringComparer.Ordinal)
            .ThenBy(entry => entry.Key.CategoryId)
            .ThenBy(entry => entry.Key.ListId))
        {
            if (bucket.Kind == Lookups)
            {
                long allowed = count - blockedBy.GetValueOrDefault((bucket.Hour, bucket.Client));

                if (allowed > 0)
                    lines.Add(new CountLine(Line(json => WriteBucket(json, "allowed", bucket, allowed)), bucket, allowed));
            }
            else
            {
                lines.Add(new CountLine(Line(json => WriteBucket(json, Blocked, bucket, count)), bucket, count));
            }
        }

        if (dropped > 0)
        {
            lines.Add(new CountLine(Line(json =>
            {
                json.WriteString("kind", "dropped");
                json.WriteNumber("count", dropped);
            }), null, dropped));
        }

        return lines;
    }

    static void WriteBucket(Utf8JsonWriter json, string kind, Bucket bucket, long count)
    {
        json.WriteString("kind", kind);
        json.WriteString("hour", new DateTime(bucket.Hour * TimeSpan.TicksPerHour, DateTimeKind.Utc).ToString("yyyy'-'MM'-'dd'T'HH", CultureInfo.InvariantCulture));
        json.WriteString("client", bucket.Client);

        if (bucket.Reason is not null)
            json.WriteString("reason", bucket.Reason);

        if (bucket.CategoryId is long category)
            json.WriteNumber("category", category);

        if (bucket.ListId is long list)
            json.WriteNumber("list", list);

        json.WriteNumber("count", count);
    }

    static string Line(Action<Utf8JsonWriter> write)
    {
        ArrayBufferWriter<byte> buffer = new();

        using (Utf8JsonWriter json = new(buffer))
        {
            json.WriteStartObject();
            write(json);
            json.WriteEndObject();
        }

        return Encoding.UTF8.GetString(buffer.WrittenSpan) + "\n";
    }

    string NextFilePath()
    {
        long nanoseconds = (_clock.GetUtcNow() - DateTimeOffset.UnixEpoch).Ticks * 100;
        string path = FilePath(nanoseconds);

        while (File.Exists(path))
            path = FilePath(++nanoseconds);

        return path;
    }

    string FilePath(long nanoseconds)
    {
        return Path.Combine(_directory, nanoseconds.ToString(CultureInfo.InvariantCulture) + ".jsonl");
    }

    // The dashboard deletes files as it reads them; File.Delete of a file it already took is a no-op.
    void KeepNewestFiles()
    {
        List<string> files = Directory.GetFiles(_directory, "*.jsonl").Order(StringComparer.Ordinal).ToList();

        for (int index = 0; index < files.Count - MaxFiles; index++)
            File.Delete(files[index]);
    }

    void Report(Exception error)
    {
        if (error.Message == _lastError)
            return;

        _lastError = error.Message;
        _log.Write("traffic counts: " + error.Message, error);
    }

    readonly record struct Bucket(long Hour, string Client, string Kind, string? Reason, long? CategoryId, long? ListId);

    // One line of a counts file and the counts it carries: an allowed line's lookups bucket, a block's bucket, or none
    // for the dropped count.
    readonly record struct CountLine(string Text, Bucket? Bucket, long Count);
}
