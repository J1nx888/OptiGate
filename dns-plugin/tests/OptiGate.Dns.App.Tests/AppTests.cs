using System.Net;
using System.Text.Json;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;
using OptiGate.Dns.Core.Tests;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.App.Tests;

public sealed class AppTests : IDisposable
{
    readonly DirectoryInfo _directory = Directory.CreateTempSubdirectory("optigate-dns-");
    readonly FakeDnsServer _server = new();
    readonly App _app = new();

    public void Dispose()
    {
        _app.Dispose();
        _directory.Delete(recursive: true);
    }

    string Config => JsonSerializer.Serialize(new { dir = _directory.FullName });

    string PolicyPath => Path.Combine(_directory.FullName, "policy.json");

    void WritePolicy(params string[] rules) => File.WriteAllText(PolicyPath, Json(rules, BlockPageIp));

    void WriteSafeSearchPolicy() =>
        File.WriteAllText(PolicyPath, WithSafeSearch(Json([], BlockPageIp), SafeSearchBlock(on: JsonList("192.168.1.10"))));

    Task<DnsDatagram?> Probe(string name, DnsResourceRecordType type, IPEndPoint from) =>
        ((IDnsAuthoritativeRequestHandler)_app).ProcessRequestAsync(Queries.For(name, type), from, DnsTransportProtocol.Udp, true);

    string[] EventLines() =>
        Directory.GetFiles(Path.Combine(_directory.FullName, "events"), "*.jsonl")
            .SelectMany(path => File.ReadAllLines(path))
            .ToArray();

    static string TextOf(DnsDatagram? response) => ((DnsTXTRecordData)Assert.Single(response!.Answer).RDATA).GetText();

    [Fact]
    public async Task The_backup_step_runs_first_so_the_protections_examine_a_backup_answer()
    {
        WritePolicy();
        await _app.InitializeAsync(_server, Config);

        Assert.Equal(
            new[] { typeof(Answers.BackupStep), typeof(Answers.FilterListAddressStep), typeof(Answers.AaaaFilterStep), typeof(Answers.RebindingStep) },
            _app.Runtime!.Answers.Steps.Select(step => step.GetType()));
    }

    [Fact]
    public async Task The_box_is_always_allowed_and_never_answered()
    {
        WritePolicy(Deny(Suffix("crunchyroll.com")));
        await _app.InitializeAsync(_server, Config);

        Assert.True(await _app.IsAllowedAsync(Queries.For("crunchyroll.com", DnsResourceRecordType.A), Queries.Box));
        Assert.True(await _app.IsAllowedAsync(Queries.For("crunchyroll.com", DnsResourceRecordType.A), Queries.Technitium));
        Assert.Null(await _app.ProcessRequestAsync(Queries.For("crunchyroll.com", DnsResourceRecordType.A), Queries.Box));
    }

    [Fact]
    public async Task A_bypass_rule_lets_its_client_skip_technitiums_blocking()
    {
        WritePolicy(Bypass(Exact("www.youtube-nocookie.com"), JsonList("192.168.1.20"), JsonList("A", "AAAA")));
        await _app.InitializeAsync(_server, Config);

        Assert.True(await _app.IsAllowedAsync(Queries.For("www.youtube-nocookie.com", DnsResourceRecordType.A), Queries.Bumped));
        Assert.False(await _app.IsAllowedAsync(Queries.For("www.youtube-nocookie.com", DnsResourceRecordType.HTTPS), Queries.Bumped));
        Assert.False(await _app.IsAllowedAsync(Queries.For("www.youtube-nocookie.com", DnsResourceRecordType.A), Queries.Kid));
    }

    [Fact]
    public async Task A_denied_name_gets_the_block_page_answer()
    {
        WritePolicy(Deny(Suffix("crunchyroll.com"), JsonList("192.168.1.10"), blockPage: true, report: "dns_hard_deny"));
        await _app.InitializeAsync(_server, Config);

        DnsDatagram? response = await _app.ProcessRequestAsync(Queries.For("www.crunchyroll.com", DnsResourceRecordType.A), Queries.Kid);

        Assert.Equal(IPAddress.Parse(BlockPageIp), ((DnsARecordData)Assert.Single(response!.Answer).RDATA).Address);
    }

    [Fact]
    public async Task Without_a_policy_every_device_gets_servfail()
    {
        await _app.InitializeAsync(_server, Config);

        DnsDatagram? response = await _app.ProcessRequestAsync(Queries.For("example.com", DnsResourceRecordType.A), Queries.Kid);

        Assert.Equal(DnsResponseCode.ServerFailure, response!.RCODE);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
        Assert.False(await _app.IsAllowedAsync(Queries.For("example.com", DnsResourceRecordType.A), Queries.Kid));
    }

    [Fact]
    public async Task An_exception_while_deciding_answers_servfail_and_logs_once_a_minute()
    {
        WritePolicy(Deny(Suffix("crunchyroll.com")));
        await _app.InitializeAsync(_server, Config);

        DnsDatagram? first = await _app.ProcessRequestAsync(Queries.WithoutQuestion(), Queries.Kid);
        DnsDatagram? second = await _app.ProcessRequestAsync(Queries.WithoutQuestion(), Queries.Kid);

        Assert.Equal(DnsResponseCode.ServerFailure, first!.RCODE);
        Assert.Equal(DnsResponseCode.ServerFailure, second!.RCODE);
        Assert.False(await _app.IsAllowedAsync(Queries.WithoutQuestion(), Queries.Kid));
        Assert.Single(_server.Log, line => line.Contains("query hook failed"));
    }

    [Fact]
    public async Task The_probe_answers_only_the_box_with_the_policy_version()
    {
        WritePolicy(Deny(Suffix("crunchyroll.com")));
        await _app.InitializeAsync(_server, Config);

        Assert.Equal("policy=" + TestPolicy.Version, TextOf(await Probe(App.ProbeName, DnsResourceRecordType.TXT, Queries.Box)));
        Assert.Null(await Probe(App.ProbeName, DnsResourceRecordType.TXT, Queries.Kid));
        Assert.Null(await Probe(App.ProbeName, DnsResourceRecordType.A, Queries.Box));
        Assert.Null(await Probe("other.example", DnsResourceRecordType.TXT, Queries.Box));
    }

    [Fact]
    public async Task The_probe_handler_never_throws()
    {
        WritePolicy(Deny(Suffix("crunchyroll.com")));
        await _app.InitializeAsync(_server, Config);

        DnsDatagram? response = await ((IDnsAuthoritativeRequestHandler)_app).ProcessRequestAsync(Queries.WithoutQuestion(), Queries.Box, DnsTransportProtocol.Udp, true);

        Assert.Null(response);
        Assert.Single(_server.Log, line => line.Contains("query hook failed"));
    }

    [Fact]
    public async Task The_probe_says_none_before_a_policy_loads()
    {
        await _app.InitializeAsync(_server, Config);

        Assert.Equal("policy=none", TextOf(await Probe(App.ProbeName, DnsResourceRecordType.TXT, Queries.Box)));
    }

    [Fact]
    public async Task A_new_policy_file_is_applied_without_a_restart()
    {
        WritePolicy(Deny(Suffix("a.example")));
        await _app.InitializeAsync(_server, Config);

        File.WriteAllText(PolicyPath, Json([Deny(Suffix("a.example")), Deny(Suffix("b.example"))], BlockPageIp, OtherVersion));

        DnsDatagram? answer = null;

        for (DateTime deadline = DateTime.UtcNow.AddSeconds(5); answer is null && DateTime.UtcNow < deadline;)
        {
            answer = await _app.ProcessRequestAsync(Queries.For("b.example", DnsResourceRecordType.A), Queries.Kid);

            if (answer is null)
                await Task.Delay(100, TestContext.Current.CancellationToken);
        }

        Assert.NotNull(answer);
        Assert.Equal("policy=" + OtherVersion, TextOf(await Probe(App.ProbeName, DnsResourceRecordType.TXT, Queries.Box)));
    }

    [Fact]
    public async Task Blocks_and_resolved_lookups_become_event_lines()
    {
        WritePolicy(Deny(Suffix("crunchyroll.com"), JsonList("192.168.1.10"), blockPage: true, report: "dns_hard_deny"));
        await _app.InitializeAsync(_server, Config);

        await _app.ProcessRequestAsync(Queries.For("www.crunchyroll.com", DnsResourceRecordType.A), Queries.Kid);
        DnsDatagram lookup = Queries.For("static.cdn.example.org", DnsResourceRecordType.A);
        await _app.InsertLogAsync(DateTime.UtcNow, lookup, Queries.Teen, DnsTransportProtocol.Udp, Queries.Resolved(lookup, "192.0.2.10"));
        _app.Dispose();

        string[] lines = EventLines();

        Assert.Equal(2, lines.Length);
        Assert.Contains(lines, line => line.Contains("\"client\":\"192.168.1.10\"") && line.Contains("\"name\":\"www.crunchyroll.com\"") && line.Contains("\"kind\":\"block\"") && line.Contains("\"reason\":\"dns_hard_deny\""));
        Assert.Contains(lines, line => line.Contains("\"client\":\"192.168.1.30\"") && line.Contains("\"kind\":\"resolved\""));
    }

    [Fact]
    public async Task Every_device_lookup_and_block_is_counted_once_for_the_report()
    {
        WritePolicy(
            Deny(Suffix("crunchyroll.com"), JsonList("192.168.1.10"), blockPage: true, report: "dns_hard_deny"),
            NxDomain(Exact("use-application-dns.net")),
            StripHttps(Exact("ech.example")));
        await _app.InitializeAsync(_server, Config);
        DnsDatagram[] blockedQueries =
        [
            Queries.For("www.crunchyroll.com", DnsResourceRecordType.A),
            Queries.For("use-application-dns.net", DnsResourceRecordType.A),
            Queries.For("ech.example", DnsResourceRecordType.HTTPS),
        ];
        DnsDatagram lookup = Queries.For("static.cdn.example.org", DnsResourceRecordType.A);

        foreach (DnsDatagram query in blockedQueries)
        {
            DnsDatagram? answer = await _app.ProcessRequestAsync(query, Queries.Kid);
            await _app.InsertLogAsync(DateTime.UtcNow, query, Queries.Kid, DnsTransportProtocol.Udp, answer!);
        }

        await _app.InsertLogAsync(DateTime.UtcNow, lookup, Queries.Kid, DnsTransportProtocol.Udp, Queries.Resolved(lookup, "192.0.2.10"));
        await _app.InsertLogAsync(DateTime.UtcNow, lookup, Queries.Kid, DnsTransportProtocol.Udp, Queries.Resolved(lookup, "192.0.2.10"));
        // A CNAME re-check isn't a lookup of its own, and the box is never counted.
        await _app.IsAllowedAsync(lookup, Queries.Teen);
        await _app.InsertLogAsync(DateTime.UtcNow, lookup, Queries.Teen, DnsTransportProtocol.Udp, Queries.Resolved(lookup, "192.0.2.10"));
        await _app.InsertLogAsync(DateTime.UtcNow, lookup, Queries.Box, DnsTransportProtocol.Udp, Queries.Resolved(lookup, "192.0.2.10"));
        _app.Dispose();

        string[] lines = Directory.GetFiles(Path.Combine(_directory.FullName, TrafficCounts.DirectoryName), "*.jsonl")
            .SelectMany(path => File.ReadAllLines(path))
            .Select(line => System.Text.RegularExpressions.Regex.Replace(line, "\"hour\":\"[^\"]*\",", ""))
            .ToArray();

        // Of the first device's five lookups two are blocks; the HTTPS-record strip is a lookup that was answered.
        Assert.Equal(
            [
                """{"kind":"allowed","client":"192.168.1.10","count":3}""",
                """{"kind":"blocked","client":"192.168.1.10","count":1}""",
                """{"kind":"blocked","client":"192.168.1.10","reason":"dns_hard_deny","count":1}""",
                """{"kind":"allowed","client":"192.168.1.30","count":1}""",
            ],
            lines);
    }

    [Fact]
    public async Task A_blocked_response_is_not_a_resolved_lookup()
    {
        WritePolicy(Deny(Suffix("crunchyroll.com")));
        await _app.InitializeAsync(_server, Config);
        DnsDatagram lookup = Queries.For("static.cdn.example.org", DnsResourceRecordType.A);

        DnsDatagram blocked = Queries.Resolved(lookup, "192.0.2.10");
        blocked.Tag = DnsServerResponseType.Blocked;
        DnsDatagram authoritative = Queries.Resolved(lookup, "192.0.2.10");
        authoritative.Tag = DnsServerResponseType.Authoritative;

        await _app.InsertLogAsync(DateTime.UtcNow, lookup, Queries.Teen, DnsTransportProtocol.Udp, blocked);
        await _app.InsertLogAsync(DateTime.UtcNow, lookup, Queries.Teen, DnsTransportProtocol.Udp, authoritative);
        await _app.InsertLogAsync(DateTime.UtcNow, lookup, Queries.Box, DnsTransportProtocol.Udp, Queries.Resolved(lookup, "192.0.2.10"));
        _app.Dispose();

        Assert.Empty(EventLines());
    }

    [Fact]
    public async Task Initializing_again_with_the_same_directory_keeps_the_running_state()
    {
        WritePolicy(Deny(Suffix("crunchyroll.com")));
        await _app.InitializeAsync(_server, Config);
        PluginRuntime? before = _app.Runtime;

        await _app.InitializeAsync(_server, Config);

        Assert.Same(before, _app.Runtime);
    }

    [Fact]
    public async Task Initializing_with_a_new_directory_switches_to_it()
    {
        WritePolicy(Deny(Suffix("a.example")));
        DirectoryInfo second = _directory.CreateSubdirectory("second");
        File.WriteAllText(Path.Combine(second.FullName, "policy.json"), Json([Deny(Suffix("b.example"))], BlockPageIp, OtherVersion));
        await _app.InitializeAsync(_server, Config);

        await _app.InitializeAsync(_server, JsonSerializer.Serialize(new { dir = second.FullName }));

        Assert.Equal(second.FullName, _app.Runtime!.PolicyDirectory);
        DnsDatagram? response = await _app.ProcessRequestAsync(Queries.For("b.example", DnsResourceRecordType.A), Queries.Kid);
        Assert.Equal(IPAddress.Any, ((DnsARecordData)Assert.Single(response!.Answer).RDATA).Address);
    }

    [Fact]
    public async Task Status_json_is_written_as_soon_as_the_plugin_starts()
    {
        WritePolicy(Deny(Suffix("crunchyroll.com")));
        await _app.InitializeAsync(_server, Config);

        using JsonDocument status = JsonDocument.Parse(File.ReadAllText(Path.Combine(_directory.FullName, "status.json")));
        JsonElement root = status.RootElement;

        Assert.Equal(1, root.GetProperty("schema").GetInt32());
        Assert.Equal("1.0.0", root.GetProperty("plugin_version").GetString());
        Assert.Equal(TestPolicy.Version, root.GetProperty("policy_version").GetString());
        Assert.Equal(0, root.GetProperty("counters").GetProperty("queries").GetInt64());
    }

    [Fact]
    public async Task A_refused_config_leaves_devices_failing_closed()
    {
        await Assert.ThrowsAsync<FormatException>(() => _app.InitializeAsync(_server, "{\"dir\": \"relative/path\"}"));

        DnsDatagram? response = await _app.ProcessRequestAsync(Queries.For("example.com", DnsResourceRecordType.A), Queries.Kid);

        Assert.Equal(DnsResponseCode.ServerFailure, response!.RCODE);
        Assert.False(await _app.IsAllowedAsync(Queries.For("example.com", DnsResourceRecordType.A), Queries.Kid));
        Assert.True(await _app.IsAllowedAsync(Queries.For("example.com", DnsResourceRecordType.A), Queries.Box));
        Assert.Null(await Probe(App.ProbeName, DnsResourceRecordType.TXT, Queries.Box));
    }

    [Fact]
    public void The_plugin_runs_before_other_blocking_apps()
    {
        Assert.Equal(10, _app.Preference);
        Assert.False(string.IsNullOrEmpty(_app.Description));
    }

    // A policy with one household list (own) holding these lines, and the local name printer.home.
    async Task OwnListPolicyAsync(params string[] lines)
    {
        string sets = Directory.CreateDirectory(Path.Combine(_directory.FullName, "sets")).FullName;
        TestFilterLists.Write(sets, 2, 9, [], lines);
        string policy = WithLocalNames(LocalNames(LocalAddress("printer.home", "192.168.1.50")));
        File.WriteAllText(PolicyPath, TestFilterLists.WithLists(policy, TestFilterLists.Entry(2, 9, own: true)));
        await _app.InitializeAsync(_server, Config);
    }

    async Task<DnsDatagram> ListedAnswerPolicyAsync(string name)
    {
        string sets = Directory.CreateDirectory(Path.Combine(_directory.FullName, "sets")).FullName;
        TestFilterLists.Write(sets, 2, 9, [], "B	I	203.0.113.7");
        File.WriteAllText(PolicyPath, TestFilterLists.WithLists(Json([], BlockPageIp), TestFilterLists.Entry(2, 9)));
        await _app.InitializeAsync(_server, Config);

        return Queries.For(name, DnsResourceRecordType.A);
    }

    [Fact]
    public async Task A_resolved_answer_holding_a_listed_address_becomes_a_block_after_resolution()
    {
        DnsDatagram request = await ListedAnswerPolicyAsync("ads-cdn.example");

        DnsDatagram? response = await _app.PostProcessAsync(request, Queries.Teen, DnsTransportProtocol.Udp, Queries.Resolved(request, "203.0.113.7"));

        Assert.NotNull(response);
        Assert.Equal(IPAddress.Any, ((DnsARecordData)Assert.Single(response.Answer).RDATA).Address);
        Assert.Equal(DnsServerResponseType.Blocked, response.Tag);
        Assert.Equal(1, _app.Runtime!.Counters.Blocked);

        _app.Dispose();
        string events = Path.Combine(_directory.FullName, "events");
        Assert.Contains(Directory.GetFiles(events, "*.jsonl").SelectMany(File.ReadAllLines), line => line.Contains("\"list\":2"));
    }

    [Fact]
    public async Task The_box_and_blocked_answers_leave_post_processing_unchanged()
    {
        DnsDatagram request = await ListedAnswerPolicyAsync("ads-cdn.example");

        DnsDatagram fromBox = Queries.Resolved(request, "203.0.113.7");
        Assert.Same(fromBox, await _app.PostProcessAsync(request, Queries.Box, DnsTransportProtocol.Udp, fromBox));

        DnsDatagram blocked = Queries.Resolved(request, "203.0.113.7");
        blocked.Tag = DnsServerResponseType.Blocked;
        Assert.Same(blocked, await _app.PostProcessAsync(request, Queries.Teen, DnsTransportProtocol.Udp, blocked));
    }

    [Fact]
    public async Task SafeSearch_follows_the_persons_choice_and_counts_as_a_rewrite()
    {
        WriteSafeSearchPolicy();
        _server.DirectAnswer = question => Queries.Answer(question, "192.0.2.80", 120);
        await _app.InitializeAsync(_server, Config);

        DnsDatagram? kid = await _app.ProcessRequestAsync(Queries.For("www.google.com", DnsResourceRecordType.A), Queries.Kid);
        DnsDatagram? teen = await _app.ProcessRequestAsync(Queries.For("www.google.com", DnsResourceRecordType.A), Queries.Teen);

        Assert.Equal("forcesafesearch.google.com", ((DnsCNAMERecordData)kid!.Answer[0].RDATA).Domain);
        Assert.Null(teen);
        Assert.False(await _app.IsAllowedAsync(Queries.For("www.google.com", DnsResourceRecordType.A), Queries.Kid));
        Assert.Equal(1, _app.Runtime!.Counters.Rewritten);
    }

    [Fact]
    public async Task A_failed_safesearch_lookup_counts_as_servfail()
    {
        WriteSafeSearchPolicy();
        _server.DirectAnswer = question => Queries.Failed(question);
        await _app.InitializeAsync(_server, Config);

        DnsDatagram? kid = await _app.ProcessRequestAsync(Queries.For("www.google.com", DnsResourceRecordType.A), Queries.Kid);

        Assert.Equal(DnsResponseCode.ServerFailure, kid!.RCODE);
        Assert.Equal((1L, 0L), (_app.Runtime!.Counters.ServFail, _app.Runtime.Counters.Rewritten));
    }

    [Fact]
    public async Task A_safesearch_answer_is_logged_as_a_resolved_lookup()
    {
        WriteSafeSearchPolicy();
        _server.DirectAnswer = question => Queries.Answer(question, "192.0.2.80", 120);
        await _app.InitializeAsync(_server, Config);

        DnsDatagram request = Queries.For("www.google.com", DnsResourceRecordType.A);
        DnsDatagram? kid = await _app.ProcessRequestAsync(request, Queries.Kid);
        await _app.InsertLogAsync(DateTime.UtcNow, request, Queries.Kid, DnsTransportProtocol.Udp, kid!);
        _app.Dispose();

        string line = Assert.Single(EventLines());
        Assert.Contains("\"client\":\"192.168.1.10\"", line);
        Assert.Contains("\"name\":\"www.google.com\"", line);
        Assert.Contains("\"kind\":\"resolved\"", line);
    }

    [Fact]
    public async Task A_device_gets_a_local_name_and_the_local_counter_counts_it()
    {
        File.WriteAllText(PolicyPath, WithLocalNames(LocalNames(LocalAddress("printer.home", "192.168.1.50"))));
        await _app.InitializeAsync(_server, Config);

        DnsDatagram request = Queries.For("printer.home", DnsResourceRecordType.A);
        Assert.False(await _app.IsAllowedAsync(request, Queries.Teen));
        DnsDatagram? response = await _app.ProcessRequestAsync(request, Queries.Teen);

        Assert.Equal(IPAddress.Parse("192.168.1.50"), ((DnsARecordData)Assert.Single(response!.Answer).RDATA).Address);
        Assert.Equal(1, _app.Runtime!.Counters.Local);
    }

    [Fact]
    public async Task A_local_alias_is_followed_in_the_policy_that_decided()
    {
        File.WriteAllText(PolicyPath, WithLocalNames(LocalNames(LocalAlias("scanner.home", "printer.home"), LocalAddress("printer.home", "192.168.1.50"))));
        await _app.InitializeAsync(_server, Config);

        DnsDatagram? response = await _app.ProcessRequestAsync(Queries.For("scanner.home", DnsResourceRecordType.A), Queries.Teen);

        Assert.Equal(new[] { DnsResourceRecordType.CNAME, DnsResourceRecordType.A }, response!.Answer.Select(record => record.Type));
        Assert.Equal(IPAddress.Parse("192.168.1.50"), ((DnsARecordData)response.Answer[1].RDATA).Address);
        Assert.Empty(_server.DirectQuestions);
    }

    [Fact]
    public async Task A_custom_answer_is_a_rewrite_event_and_counts_as_rewritten()
    {
        await OwnListPolicyAsync("B\tS\tnas.example\trewrite=NOERROR;A;192.168.1.60");

        DnsDatagram? response = await _app.ProcessRequestAsync(Queries.For("nas.example", DnsResourceRecordType.A), Queries.Teen);
        long rewritten = _app.Runtime!.Counters.Rewritten;
        _app.Dispose();

        Assert.Equal(IPAddress.Parse("192.168.1.60"), ((DnsARecordData)Assert.Single(response!.Answer).RDATA).Address);
        Assert.Equal(1, rewritten);
        string line = Assert.Single(EventLines());
        Assert.Contains("\"kind\":\"rewrite\",\"reason\":\"dns_filter_rewrite\",\"list\":2", line);
    }

    [Fact]
    public async Task A_lists_refused_answer_counts_as_refused_and_as_a_block_in_the_traffic_counts()
    {
        await OwnListPolicyAsync("B\tS\trefuse.example\trewrite=REFUSED;;");

        DnsDatagram? response = await _app.ProcessRequestAsync(Queries.For("refuse.example", DnsResourceRecordType.A), Queries.Teen);
        long refused = _app.Runtime!.Counters.Refused;
        _app.Dispose();

        string[] counts = Directory.GetFiles(Path.Combine(_directory.FullName, TrafficCounts.DirectoryName), "*.jsonl")
            .SelectMany(path => File.ReadAllLines(path))
            .ToArray();
        Assert.Equal((DnsResponseCode.Refused, 1L), (response!.RCODE, refused));
        Assert.Contains(counts, line => line.Contains("\"kind\":\"blocked\"") && line.Contains("\"list\":2"));
    }

    [Fact]
    public async Task A_category_answering_nxdomain_goes_out_as_nxdomain_and_counts_under_nxdomain()
    {
        string sets = Directory.CreateDirectory(Path.Combine(_directory.FullName, "sets")).FullName;
        TestSets.WriteNames(sets, "category-3", 7, "mask.relay.example");
        File.WriteAllText(PolicyPath, Json([], BlockPageIp, categories: [Category(3, 7, answer: "nxdomain")]));
        await _app.InitializeAsync(_server, Config);

        DnsDatagram? response = await _app.ProcessRequestAsync(Queries.For("mask.relay.example", DnsResourceRecordType.A), Queries.Teen);
        (long nxDomain, long blocked) = (_app.Runtime!.Counters.NxDomain, _app.Runtime.Counters.Blocked);
        _app.Dispose();

        Assert.Equal(DnsResponseCode.NxDomain, response!.RCODE);
        Assert.Empty(response.Answer);
        Assert.Equal((1L, 0L), (nxDomain, blocked));
        string line = Assert.Single(EventLines());
        // The Report row is the category block it was.
        Assert.Contains("\"kind\":\"block\",\"reason\":\"dns_category_deny\",\"category\":3", line);
    }

    [Fact]
    public async Task A_custom_alias_to_a_local_name_answers_with_the_local_names_address()
    {
        await OwnListPolicyAsync("B\tS\tscan.example\trewrite=NOERROR;CNAME;printer.home");

        DnsDatagram request = Queries.For("scan.example", DnsResourceRecordType.A);
        Assert.False(await _app.IsAllowedAsync(request, Queries.Teen));
        DnsDatagram? response = await _app.ProcessRequestAsync(request, Queries.Teen);

        Assert.Equal("printer.home", ((DnsCNAMERecordData)response!.Answer[0].RDATA).Domain);
        Assert.Equal(IPAddress.Parse("192.168.1.50"), ((DnsARecordData)response.Answer[1].RDATA).Address);
    }
}
