namespace OptiGate.Dns.Core.Tests;

public sealed class TrafficCountsTests : IDisposable
{
    static readonly DateTimeOffset T = new(2026, 10, 29, 18, 30, 0, TimeSpan.Zero);

    readonly DirectoryInfo _directory = Directory.CreateTempSubdirectory("optigate-dns-");
    readonly ManualClock _clock = new() { Now = T };
    readonly RecordingLog _log = new();

    public void Dispose() => _directory.Delete(recursive: true);

    string CountsDirectory => Path.Combine(_directory.FullName, TrafficCounts.DirectoryName);

    TrafficCounts NewCounts() => new(CountsDirectory, _clock, _log);

    string[] CountFiles() =>
        Directory.Exists(CountsDirectory)
            ? Directory.GetFiles(CountsDirectory, "*.jsonl").Order(StringComparer.Ordinal).ToArray()
            : [];

    string[] Lines() => CountFiles().SelectMany(File.ReadAllLines).ToArray();

    [Fact]
    public void Lookups_less_blocks_are_allowed_and_each_block_keeps_its_reason_category_and_list()
    {
        using TrafficCounts counts = NewCounts();

        for (int index = 0; index < 5; index++)
            counts.CountLookup(T, "192.168.1.10");

        counts.CountBlock(T, "192.168.1.10", "dns_category_deny", 3, null);
        counts.CountBlock(T, "192.168.1.10", "dns_category_deny", 3, null);
        counts.CountBlock(T, "192.168.1.10", "dns_native_filter_deny", null, 2);
        counts.CountLookup(T.AddHours(1), "192.168.1.10");
        counts.CountLookup(T, "192.168.1.9");
        counts.Flush();

        Assert.Equal(
            [
                """{"kind":"allowed","hour":"2026-10-29T18","client":"192.168.1.10","count":2}""",
                """{"kind":"blocked","hour":"2026-10-29T18","client":"192.168.1.10","reason":"dns_category_deny","category":3,"count":2}""",
                """{"kind":"blocked","hour":"2026-10-29T18","client":"192.168.1.10","reason":"dns_native_filter_deny","list":2,"count":1}""",
                """{"kind":"allowed","hour":"2026-10-29T18","client":"192.168.1.9","count":1}""",
                """{"kind":"allowed","hour":"2026-10-29T19","client":"192.168.1.10","count":1}""",
            ],
            Lines());
    }

    [Fact]
    public void Allowed_is_never_below_zero()
    {
        using TrafficCounts counts = NewCounts();

        counts.CountLookup(T, "192.168.1.10");
        counts.CountBlock(T, "192.168.1.10", null, null, null);
        counts.CountBlock(T, "192.168.1.10", null, null, null);
        counts.Flush();

        Assert.Equal(["""{"kind":"blocked","hour":"2026-10-29T18","client":"192.168.1.10","count":2}"""], Lines());
    }

    [Fact]
    public void A_flush_starts_again_from_zero_and_writes_nothing_without_counts()
    {
        using TrafficCounts counts = NewCounts();

        counts.Flush();
        Assert.Empty(CountFiles());

        counts.CountLookup(T, "192.168.1.10");
        counts.Flush();
        _clock.Now = T.AddMinutes(1);
        counts.CountLookup(T, "192.168.1.10");
        counts.Flush();

        string[] files = CountFiles();
        Assert.Equal(2, files.Length);
        Assert.All(files, path => Assert.Matches(@"^\d{19}\.jsonl$", Path.GetFileName(path)));
        Assert.All(files, path => Assert.Single(File.ReadAllLines(path)));
        Assert.Empty(Directory.GetFiles(CountsDirectory, "*.tmp"));
    }

    [Fact]
    public void Past_the_cap_a_count_is_dropped_and_the_file_says_how_many()
    {
        using TrafficCounts counts = NewCounts();

        for (int index = 0; index < TrafficCounts.MaxBuckets; index++)
            counts.CountLookup(T, $"10.0.{index / 256}.{index % 256}");

        counts.CountLookup(T, "10.0.0.0");   // a key already held still counts
        counts.CountLookup(T, "192.168.1.10");
        counts.CountBlock(T, "192.168.1.10", "dns_hard_deny", null, null);
        counts.Flush();

        string[] lines = Lines();
        Assert.Equal(TrafficCounts.MaxBuckets + 1, lines.Length);
        Assert.Contains("""{"kind":"allowed","hour":"2026-10-29T18","client":"10.0.0.0","count":2}""", lines);
        Assert.Equal("""{"kind":"dropped","count":2}""", lines[^1]);
    }

    [Fact]
    public void A_big_minute_is_split_into_files_of_at_most_max_lines_and_each_stays_small()
    {
        using TrafficCounts counts = NewCounts();

        for (int index = 0; index < TrafficCounts.MaxLinesPerFile + 10; index++)
            counts.CountBlock(T, "fd00:1234:5678:9abc:def0:1234:5678:9abc", "dns_native_filter_deny", long.MaxValue - index, long.MaxValue);

        counts.Flush();

        string[] files = CountFiles();
        Assert.Equal([TrafficCounts.MaxLinesPerFile, 10], files.Select(path => File.ReadAllLines(path).Length).ToArray());
        // The dashboard refuses a file over 1 MiB (dashboard/dns_report_sync.py MAX_FILE_BYTES).
        Assert.All(files, path => Assert.True(new FileInfo(path).Length < 1024 * 1024));
    }

    [Fact]
    public void A_failed_write_keeps_the_counts_for_the_next_minute()
    {
        using TrafficCounts counts = NewCounts();
        File.WriteAllText(CountsDirectory, "");   // a file where the directory should be: every write fails

        counts.CountLookup(T, "192.168.1.10");
        counts.CountLookup(T, "192.168.1.10");
        counts.CountBlock(T, "192.168.1.10", "dns_hard_deny", null, null);
        counts.Flush();

        Assert.Contains(_log.Lines, line => line.StartsWith("traffic counts: ", StringComparison.Ordinal));

        File.Delete(CountsDirectory);
        counts.CountLookup(T, "192.168.1.10");
        counts.Flush();

        Assert.Equal(
            [
                """{"kind":"allowed","hour":"2026-10-29T18","client":"192.168.1.10","count":2}""",
                """{"kind":"blocked","hour":"2026-10-29T18","client":"192.168.1.10","reason":"dns_hard_deny","count":1}""",
            ],
            Lines());
    }

    [Fact]
    public void Only_the_newest_max_files_are_kept()
    {
        Directory.CreateDirectory(CountsDirectory);

        for (int index = 0; index < TrafficCounts.MaxFiles; index++)
            File.WriteAllText(Path.Combine(CountsDirectory, $"{1_000_000_000_000_000_000L + index}.jsonl"), "");

        using TrafficCounts counts = NewCounts();
        counts.CountLookup(T, "192.168.1.10");
        counts.Flush();

        string[] files = CountFiles();
        Assert.Equal(TrafficCounts.MaxFiles, files.Length);
        Assert.DoesNotContain(files, path => Path.GetFileName(path) == "1000000000000000000.jsonl");
        Assert.Single(File.ReadAllLines(files[^1]));
    }

    [Fact]
    public void Dispose_writes_what_is_left_and_nothing_after()
    {
        TrafficCounts counts = NewCounts();
        counts.Start();
        counts.CountLookup(T, "192.168.1.10");
        counts.Dispose();
        counts.CountLookup(T, "192.168.1.10");
        counts.Flush();

        Assert.Equal(["""{"kind":"allowed","hour":"2026-10-29T18","client":"192.168.1.10","count":1}"""], Lines());
    }
}
