using System.Globalization;
using System.Text;
using System.Threading.Channels;

namespace OptiGate.Dns.Core;

/// <summary>
/// The plugin's event spool (docs/backend/dns-plugin.md, "Files on /config/dns"). Record never blocks: a full queue
/// drops and counts the event, and so does a client with MaxQueuedPerClient events since the last write. Every two seconds one writer appends the queued events to its own
/// events/pending-&lt;id&gt;.tmp, deduplicated per (client, name, kind) for 60 s, and renames the file to
/// events/&lt;unix-nanos&gt;.jsonl; a file also closes at 500 lines. At most 2,000 files are kept.
/// </summary>
public sealed class EventSpool : IDisposable
{
    public const string DirectoryName = "events";
    public const string PendingPrefix = "pending-";
    public const string PendingExtension = ".tmp";

    /// <summary>The one pending name earlier releases shared between spools, so the spool a reload started took the
    /// replaced spool's file mid-write (internal #463). A leftover is still adopted at start.</summary>
    public const string LegacyPendingFileName = "pending.jsonl";

    public const int QueueCapacity = 4096;
    public const int MaxQueuedPerClient = 512;
    public const int MaxLinesPerFile = 500;
    public const int MaxFiles = 2000;
    public const int MaxRemembered = 100_000;
    public static readonly TimeSpan FlushInterval = TimeSpan.FromSeconds(2);
    public static readonly TimeSpan DedupeWindow = TimeSpan.FromSeconds(60);

    readonly string _directory;
    readonly string _pendingPath;
    readonly TimeProvider _clock;
    readonly IPluginLog _log;
    readonly Channel<DnsEvent> _queue;
    readonly ClientQuota _quota = new(MaxQueuedPerClient);
    readonly Dictionary<(string Client, string Name, string Kind), DateTimeOffset> _remembered = new();
    // Keys remembered for events not yet in a renamed file: forgotten again if the write fails, so a lost event isn't
    // also deduplicated for the next minute.
    readonly List<(string Client, string Name, string Kind)> _unwrittenKeys = [];
    readonly Lock _writing = new();
    StreamWriter? _pending;
    int _pendingLines;
    long _written;
    long _dropped;
    string? _lastError;
    bool _disposed;
    ITimer? _timer;

    public EventSpool(string eventsDirectory, TimeProvider clock, IPluginLog log)
    {
        _directory = eventsDirectory;
        _pendingPath = Path.Combine(eventsDirectory, $"{PendingPrefix}{Guid.NewGuid():N}{PendingExtension}");
        _clock = clock;
        _log = log;
        _queue = Channel.CreateBounded<DnsEvent>(new BoundedChannelOptions(QueueCapacity)
        {
            FullMode = BoundedChannelFullMode.Wait,
            SingleReader = true,
        });
    }

    public long Written => Interlocked.Read(ref _written);

    public long Dropped => Interlocked.Read(ref _dropped);

    public void Start()
    {
        lock (_writing)
        {
            try
            {
                Directory.CreateDirectory(_directory);
                KeepLeftovers();
            }
            catch (Exception error)
            {
                Report(error);
            }
        }

        _timer = _clock.CreateTimer(_ => Flush(), null, FlushInterval, FlushInterval);
    }

    public void Record(DnsEvent dnsEvent)
    {
        if (!_quota.TryTake(dnsEvent.Client) || !_queue.Writer.TryWrite(dnsEvent))
            Interlocked.Increment(ref _dropped);
    }

    /// <summary>Writes the queued events and renames the pending file; the timer calls it every two seconds. Never throws.</summary>
    public void Flush()
    {
        lock (_writing)
        {
            if (!_disposed)
                WriteAndRotate();
        }
    }

    public void Dispose()
    {
        _timer?.Dispose();
        _queue.Writer.TryComplete();

        lock (_writing)
        {
            if (!_disposed)
                WriteAndRotate();

            _disposed = true;
        }
    }

    void WriteAndRotate()
    {
        try
        {
            // Nothing queued, nothing to compare: skip the walk over up to MaxRemembered keys.
            if (_queue.Reader.Count > 0)
                ForgetExpired(_clock.GetUtcNow());

            while (_queue.Reader.TryRead(out DnsEvent? dnsEvent))
            {
                if (IsRepeat(dnsEvent))
                    continue;

                Append(dnsEvent);

                if (_pendingLines >= MaxLinesPerFile)
                    Rotate();
            }

            Rotate();
            _quota.Reset();
            _lastError = null;
        }
        catch (Exception error)
        {
            Abandon();
            Report(error);
        }
    }

    bool IsRepeat(DnsEvent dnsEvent)
    {
        (string, string, string) key = (dnsEvent.Client, dnsEvent.Name, dnsEvent.Kind);

        if (_remembered.TryGetValue(key, out DateTimeOffset until) && dnsEvent.Timestamp < until)
            return true;

        if (_remembered.Count >= MaxRemembered)
        {
            _remembered.Clear();
            _unwrittenKeys.Clear();
        }

        _remembered[key] = dnsEvent.Timestamp + DedupeWindow;
        _unwrittenKeys.Add(key);

        return false;
    }

    // Removing entries while enumerating is allowed for Dictionary since .NET Core 3.0.
    void ForgetExpired(DateTimeOffset now)
    {
        foreach (KeyValuePair<(string Client, string Name, string Kind), DateTimeOffset> entry in _remembered)
        {
            if (entry.Value <= now)
                _remembered.Remove(entry.Key);
        }
    }

    void Append(DnsEvent dnsEvent)
    {
        _pending ??= new StreamWriter(new FileStream(_pendingPath, FileMode.Append, FileAccess.Write, FileShare.Read), new UTF8Encoding(false));
        _pending.Write(dnsEvent.ToJsonLine());
        _pending.Write('\n');
        _pendingLines++;
        Interlocked.Increment(ref _written);
    }

    void Rotate()
    {
        if (_pending is null)
            return;

        _pending.Dispose();
        _pending = null;
        _pendingLines = 0;

        File.Move(_pendingPath, NextFilePath());
        _unwrittenKeys.Clear();
        KeepNewestFiles();
    }

    // Pending files a crash left: renamed when they hold lines, deleted when empty. Another running spool's file exists
    // only inside its own flush, which renames it.
    void KeepLeftovers()
    {
        IEnumerable<string> leftovers = Directory.GetFiles(_directory, PendingPrefix + "*" + PendingExtension)
            .Append(Path.Combine(_directory, LegacyPendingFileName));

        foreach (string path in leftovers)
        {
            FileInfo leftover = new(path);

            if (!leftover.Exists)
                continue;

            if (leftover.Length == 0)
                leftover.Delete();
            else
                File.Move(path, NextFilePath());
        }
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
        List<string> files = Directory.GetFiles(_directory, "*.jsonl")
            .Where(path => Path.GetFileName(path) != LegacyPendingFileName)
            .Order(StringComparer.Ordinal)
            .ToList();

        for (int index = 0; index < files.Count - MaxFiles; index++)
            File.Delete(files[index]);
    }

    void Abandon()
    {
        try
        {
            _pending?.Dispose();
        }
        catch (IOException)
        {
        }

        _pending = null;
        _pendingLines = 0;

        foreach ((string, string, string) key in _unwrittenKeys)
            _remembered.Remove(key);

        _unwrittenKeys.Clear();
    }

    void Report(Exception error)
    {
        if (error.Message == _lastError)
            return;

        _lastError = error.Message;
        _log.Write("event spool: " + error.Message, error);
    }
}
