namespace OptiGate.Dns.Core.Tests;

public sealed class EventSpoolTests : IDisposable
{
    static readonly DateTimeOffset T = new(2026, 10, 7, 12, 0, 0, TimeSpan.Zero);

    readonly DirectoryInfo _directory = Directory.CreateTempSubdirectory("optigate-dns-");
    readonly ManualClock _clock = new() { Now = T };
    readonly RecordingLog _log = new();

    public void Dispose() => _directory.Delete(recursive: true);

    string EventsDirectory => Path.Combine(_directory.FullName, EventSpool.DirectoryName);

    EventSpool NewSpool(string? eventsDirectory = null) => new(eventsDirectory ?? EventsDirectory, _clock, _log);

    string[] EventFiles(string? eventsDirectory = null) =>
        Directory.GetFiles(eventsDirectory ?? EventsDirectory, "*.jsonl").Order(StringComparer.Ordinal).ToArray();

    static DnsEvent Resolved(string name, DateTimeOffset? at = null, string client = "192.168.1.30") =>
        DnsEvent.Resolved(at ?? T, client, name, "A");

    static bool IsSpoolFileName(string path) => System.Text.RegularExpressions.Regex.IsMatch(Path.GetFileName(path), @"^\d{19}\.jsonl$");

    [Fact]
    public void Block_and_resolved_events_are_written_as_contract_lines()
    {
        using EventSpool spool = NewSpool();
        spool.Start();

        spool.Record(DnsEvent.Block(T, "192.168.1.10", "tiktok.com", "A", "dns_category_deny", 3, null));
        spool.Record(DnsEvent.Resolved(T, "192.168.1.30", "static.cdn.example.org", "AAAA"));
        spool.Flush();

        string[] lines = File.ReadAllLines(Assert.Single(EventFiles()));
        Assert.Equal(
            [
                """{"ts":"2026-10-07T12:00:00Z","client":"192.168.1.10","name":"tiktok.com","qtype":"A","kind":"block","reason":"dns_category_deny","category":3}""",
                """{"ts":"2026-10-07T12:00:00Z","client":"192.168.1.30","name":"static.cdn.example.org","qtype":"AAAA","kind":"resolved"}""",
            ],
            lines);
        Assert.Equal(2, spool.Written);
    }

    [Fact]
    public void The_same_client_name_and_kind_is_written_once_a_minute()
    {
        using EventSpool spool = NewSpool();
        spool.Start();

        spool.Record(Resolved("example.org", T));
        spool.Record(Resolved("example.org", T.AddSeconds(30)));
        spool.Record(Resolved("example.org", T.AddSeconds(61)));
        spool.Flush();

        Assert.Equal(2, EventFiles().Sum(path => File.ReadAllLines(path).Length));
    }

    [Fact]
    public void An_event_lost_to_a_failed_write_is_not_deduplicated_afterwards()
    {
        using EventSpool spool = NewSpool();
        spool.Start();
        Directory.Delete(EventsDirectory);
        File.WriteAllText(EventsDirectory, "");   // a file where the directory should be: every write fails

        spool.Record(Resolved("example.org", T));
        spool.Flush();

        Assert.Equal(0, spool.Written);
        Assert.Contains(_log.Lines, line => line.StartsWith("event spool: ", StringComparison.Ordinal));

        File.Delete(EventsDirectory);
        Directory.CreateDirectory(EventsDirectory);
        spool.Record(Resolved("example.org", T.AddSeconds(5)));
        spool.Flush();

        Assert.Equal(1, spool.Written);
        Assert.Single(File.ReadAllLines(Assert.Single(EventFiles())));
    }

    [Fact]
    public void A_flush_renames_pending_to_a_nanosecond_file()
    {
        using EventSpool spool = NewSpool();
        spool.Start();

        spool.Record(Resolved("example.org"));
        spool.Flush();

        Assert.True(IsSpoolFileName(Assert.Single(EventFiles())));
        Assert.Empty(Directory.GetFiles(EventsDirectory, EventSpool.PendingPrefix + "*"));
    }

    // A reload starts the new spool before the old one is disposed: each writes its own pending file (internal #463).
    [Fact]
    public void Two_spools_on_one_directory_keep_every_event()
    {
        EventSpool replaced = NewSpool();
        replaced.Start();
        replaced.Record(Resolved("old.example"));

        using EventSpool current = NewSpool();
        current.Start();
        current.Record(Resolved("new.example"));
        current.Flush();
        replaced.Dispose();

        string[] lines = EventFiles().SelectMany(File.ReadAllLines).ToArray();
        Assert.Equal(2, lines.Length);
        Assert.Contains(lines, line => line.Contains("old.example", StringComparison.Ordinal));
        Assert.Contains(lines, line => line.Contains("new.example", StringComparison.Ordinal));
        Assert.DoesNotContain(_log.Lines, line => line.StartsWith("event spool: ", StringComparison.Ordinal));
    }

    [Fact]
    public void Five_hundred_lines_start_a_new_file()
    {
        using EventSpool spool = NewSpool();
        spool.Start();

        for (int index = 0; index < 600; index++)
            spool.Record(Resolved($"e{index}.example", client: $"192.168.1.{index % 2}"));

        spool.Flush();

        Assert.Equal([500, 100], EventFiles().Select(path => File.ReadAllLines(path).Length).ToArray());
    }

    [Fact]
    public void A_crashed_spools_pending_file_is_kept()
    {
        const string line = """{"ts":"2026-10-07T11:59:59Z","client":"192.168.1.30","name":"example.org","qtype":"A","kind":"resolved"}""";
        Directory.CreateDirectory(EventsDirectory);
        File.WriteAllText(Path.Combine(EventsDirectory, EventSpool.PendingPrefix + "0123" + EventSpool.PendingExtension), line + "\n");

        using (EventSpool spool = NewSpool())
            spool.Start();

        string file = Assert.Single(Directory.GetFiles(EventsDirectory));
        Assert.True(IsSpoolFileName(file));
        Assert.Equal([line], File.ReadAllLines(file));
    }

    [Fact]
    public void A_leftover_pending_file_is_kept_and_an_empty_one_removed()
    {
        const string line = """{"ts":"2026-10-07T11:59:59Z","client":"192.168.1.30","name":"example.org","qtype":"A","kind":"resolved"}""";
        Directory.CreateDirectory(EventsDirectory);
        File.WriteAllText(Path.Combine(EventsDirectory, EventSpool.LegacyPendingFileName), line + "\n");
        string other = Path.Combine(_directory.FullName, "other-events");
        Directory.CreateDirectory(other);
        File.WriteAllText(Path.Combine(other, EventSpool.LegacyPendingFileName), "");

        using (EventSpool kept = NewSpool())
            kept.Start();

        using (EventSpool removed = NewSpool(other))
            removed.Start();

        Assert.False(File.Exists(Path.Combine(EventsDirectory, EventSpool.LegacyPendingFileName)));
        string file = Assert.Single(EventFiles());
        Assert.True(IsSpoolFileName(file));
        Assert.Equal([line], File.ReadAllLines(file));
        Assert.Empty(Directory.GetFileSystemEntries(other));
    }

    [Fact]
    public void At_most_two_thousand_files_are_kept()
    {
        Directory.CreateDirectory(EventsDirectory);

        for (long index = 0; index < 2000; index++)
            File.WriteAllText(Path.Combine(EventsDirectory, $"{1000000000000000000 + index}.jsonl"), "");

        using EventSpool spool = NewSpool();
        spool.Start();
        spool.Record(Resolved("example.org"));
        spool.Flush();

        Assert.Equal(2000, EventFiles().Length);
        Assert.False(File.Exists(Path.Combine(EventsDirectory, "1000000000000000000.jsonl")));
    }

    [Fact]
    public void A_full_queue_drops_and_counts_instead_of_waiting()
    {
        using EventSpool spool = NewSpool();
        spool.Start();

        for (int index = 0; index <= EventSpool.QueueCapacity; index++)
            spool.Record(Resolved($"e{index}.example", client: $"192.168.1.{index / EventSpool.MaxQueuedPerClient}"));

        Assert.Equal(1, spool.Dropped);

        spool.Flush();

        Assert.Equal(EventSpool.QueueCapacity, spool.Written);
    }

    [Fact]
    public void One_devices_flood_leaves_the_others_events_in()
    {
        using EventSpool spool = NewSpool();
        spool.Start();

        for (int index = 0; index < 2 * EventSpool.QueueCapacity; index++)
            spool.Record(Resolved($"e{index}.example", client: "192.168.1.66"));

        spool.Record(Resolved("homework.example"));
        spool.Flush();

        string[] lines = EventFiles().SelectMany(File.ReadAllLines).ToArray();
        Assert.Equal(EventSpool.MaxQueuedPerClient, lines.Count(line => line.Contains("\"192.168.1.66\"")));
        Assert.Single(lines, line => line.Contains("\"homework.example\""));
        Assert.Equal(2 * EventSpool.QueueCapacity - EventSpool.MaxQueuedPerClient, spool.Dropped);
    }

    [Fact]
    public void A_device_over_its_share_is_recorded_again_after_the_next_write()
    {
        using EventSpool spool = NewSpool();
        spool.Start();

        for (int index = 0; index <= EventSpool.MaxQueuedPerClient; index++)
            spool.Record(Resolved($"e{index}.example"));

        spool.Flush();
        spool.Record(Resolved("later.example"));
        spool.Flush();

        Assert.Equal(EventSpool.MaxQueuedPerClient + 1, spool.Written);
        Assert.Equal(1, spool.Dropped);
    }

    [Fact]
    public void Dispose_writes_what_is_still_queued()
    {
        EventSpool spool = NewSpool();
        spool.Start();
        spool.Record(Resolved("first.example"));

        spool.Dispose();
        spool.Record(Resolved("second.example"));

        string line = Assert.Single(File.ReadAllLines(Assert.Single(EventFiles())));
        Assert.Contains("\"name\":\"first.example\"", line);
        Assert.Equal(1, spool.Dropped);
    }
}
