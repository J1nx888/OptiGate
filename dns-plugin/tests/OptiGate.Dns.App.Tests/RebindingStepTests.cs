using System.Net;
using System.Text.Json.Nodes;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.App.Answers;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;
using static OptiGate.Dns.App.Tests.AnswerRecords;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.App.Tests;

public sealed class RebindingStepTests : IDisposable
{
    readonly DirectoryInfo _directory = Directory.CreateTempSubdirectory("optigate-dns-");
    readonly FakeDnsServer _server = new();
    readonly PluginCounters _counters = new();
    readonly EventSpool _events;
    readonly TrafficCounts _traffic;
    readonly RebindingStep _step;

    public RebindingStepTests()
    {
        _events = new EventSpool(Path.Combine(_directory.FullName, EventSpool.DirectoryName), TimeProvider.System, new ServerLog(_server, TimeProvider.System));
        _events.Start();
        _traffic = new TrafficCounts(Path.Combine(_directory.FullName, TrafficCounts.DirectoryName), TimeProvider.System, new ServerLog(_server, TimeProvider.System));
        _step = new RebindingStep(FakeBackupUpstream.Responses(_server), _events, _counters, _traffic, TimeProvider.System);
    }

    public void Dispose()
    {
        _events.Dispose();
        _traffic.Dispose();
        _directory.Delete(recursive: true);
    }

    // The traffic counts written so far, without their hour (the steps take the system clock).
    string[] CountLines()
    {
        _traffic.Flush();

        return Directory.GetFiles(Path.Combine(_directory.FullName, TrafficCounts.DirectoryName), "*.jsonl")
            .SelectMany(path => File.ReadAllLines(path))
            .Select(line => System.Text.RegularExpressions.Regex.Replace(line, "\"hour\":\"[^\"]*\",", ""))
            .ToArray();
    }

    string[] EventLines()
    {
        _events.Flush();

        return Directory.GetFiles(Path.Combine(_directory.FullName, EventSpool.DirectoryName), "*.jsonl")
            .SelectMany(path => File.ReadAllLines(path))
            .ToArray();
    }

    static void AssertRefused(DnsDatagram? response)
    {
        Assert.NotNull(response);
        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Empty(response.Answer);
        Assert.Equal(DnsResourceRecordType.SOA, Assert.Single(response.Authority).Type);
        Assert.Equal(DnsServerResponseType.Blocked, response.Tag);
    }

    Task<DnsDatagram?> AnswerA(string name, string address, PolicyEngine engine, IPEndPoint? client = null)
    {
        DnsDatagram request = Queries.For(name, DnsResourceRecordType.A);

        return _step.ApplyAsync(Context(request, client ?? Stranger, Answered(request, A(name, address)), engine));
    }

    [Fact]
    public async Task A_public_name_pointing_inside_gets_nodata_and_one_report_event()
    {
        DnsDatagram request = Queries.For("evil.example", DnsResourceRecordType.A);
        DnsDatagram resolved = Answered(request, A("evil.example", "10.0.0.1"));

        DnsDatagram? response = await _step.ApplyAsync(Context(request, Stranger, resolved, ProtectedEngine(false, true)));

        Assert.NotNull(response);
        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Empty(response.Answer);
        Assert.Equal(DnsResourceRecordType.SOA, Assert.Single(response.Authority).Type);
        Assert.Equal(DnsServerResponseType.Blocked, response.Tag);
        Assert.Equal(1, _counters.RebindingBlocked);

        string line = Assert.Single(EventLines());
        Assert.Contains("\"client\":\"192.168.1.99\"", line);
        Assert.Contains("\"name\":\"evil.example\"", line);
        Assert.Contains("\"qtype\":\"A\"", line);
        Assert.Contains("\"kind\":\"block\"", line);
        Assert.Contains("\"reason\":\"dns_rebinding_deny\"", line);
        Assert.DoesNotContain("\"category\"", line);
        Assert.Equal(["""{"kind":"blocked","client":"192.168.1.99","reason":"dns_rebinding_deny","count":1}"""], CountLines());
        Assert.DoesNotContain("\"list\"", line);
    }

    [Fact]
    public async Task Inside_addresses_are_removed_and_the_rest_of_the_answer_kept()
    {
        DnsDatagram request = Queries.For("www.evil.example", DnsResourceRecordType.A);
        DnsDatagram resolved = Answered(request,
            Cname("www.evil.example", "cdn.evil.example"), A("cdn.evil.example", "192.0.2.10"), A("cdn.evil.example", "192.168.1.5"));

        DnsDatagram? response = await _step.ApplyAsync(Context(request, Queries.Kid, resolved, ProtectedEngine(false, true)));

        Assert.NotNull(response);
        Assert.Equal([DnsResourceRecordType.CNAME, DnsResourceRecordType.A], response.Answer.Select(record => record.Type));
        Assert.Equal(IPAddress.Parse("192.0.2.10"), ((DnsARecordData)response.Answer[1].RDATA).Address);
        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Null(response.Tag);
        Assert.Equal(1, _counters.RebindingBlocked);
        Assert.Single(EventLines());
        Assert.Empty(CountLines());   // it still resolved: not a block in the Report's figures
    }

    [Theory]
    [InlineData("fd00::1")]
    [InlineData("fe80::1")]
    [InlineData("::1")]
    [InlineData("::ffff:10.0.0.1")]
    public async Task An_ipv6_address_inside_is_removed_too(string address)
    {
        DnsDatagram request = Queries.For("evil.example", DnsResourceRecordType.AAAA);
        DnsDatagram resolved = Answered(request, Aaaa("evil.example", address));

        DnsDatagram? response = await _step.ApplyAsync(Context(request, Stranger, resolved, ProtectedEngine(false, true)));

        AssertRefused(response);
        Assert.Contains("\"qtype\":\"AAAA\"", Assert.Single(EventLines()));
    }

    [Fact]
    public async Task A_listed_exception_covers_its_name_and_the_names_under_it_only()
    {
        PolicyEngine engine = ProtectedEngine(false, true, "plex.direct");

        Assert.Null(await AnswerA("plex.direct", "192.168.1.5", engine));
        Assert.Null(await AnswerA("x-1.abc.plex.direct", "192.168.1.5", engine));
        AssertRefused(await AnswerA("notplex.direct", "192.168.1.5", engine));
        Assert.Equal(1, _counters.RebindingBlocked);
    }

    [Fact]
    public async Task A_local_name_keeps_its_private_answer()
    {
        PolicyEngine engine = new(PolicySnapshot.Parse(Mutated(policy =>
        {
            policy["protections"] = new JsonObject { ["aaaa_filter"] = false, ["rebinding"] = true, ["rebinding_allowed"] = new JsonArray() };
            policy["local_names"] = new JsonArray(new JsonObject { ["name"] = "nas.home", ["a"] = "192.168.1.50" });
        })));
        DnsDatagram request = Queries.For("nas.home", DnsResourceRecordType.A);
        AnswerContext context = Context(request, Queries.Kid, Answered(request, A("nas.home", "192.168.1.50")), engine);

        Assert.Equal(DecisionKind.Local, context.Decision.Kind);
        Assert.Null(await _step.ApplyAsync(context));
        Assert.Equal(0, _counters.RebindingBlocked);
    }

    [Fact]
    public async Task Nothing_changes_with_rebinding_protection_off()
    {
        Assert.Null(await AnswerA("evil.example", "10.0.0.1", ProtectedEngine(true, false)));
        Assert.Equal(0, _counters.RebindingBlocked);
        Assert.Empty(EventLines());
    }

    [Fact]
    public async Task Public_answers_are_left_alone()
    {
        Assert.Null(await AnswerA("www.example.com", "192.0.2.10", ProtectedEngine(false, true)));
        Assert.Equal(0, _counters.RebindingBlocked);
    }

    [Fact]
    public async Task Answers_the_resolver_did_not_give_are_left_alone()
    {
        PolicyEngine engine = ProtectedEngine(false, true);
        DnsDatagram request = Queries.For("evil.example", DnsResourceRecordType.A);

        foreach ((string address, DnsServerResponseType tag) in new[]
        {
            ("0.0.0.0", DnsServerResponseType.Blocked),
            ("192.168.1.200", DnsServerResponseType.Authoritative),
            ("0.0.0.0", DnsServerResponseType.UpstreamBlocked),
        })
        {
            DnsDatagram resolved = Answered(request, A("evil.example", address));
            resolved.Tag = tag;

            Assert.Null(await _step.ApplyAsync(Context(request, Stranger, resolved, engine)));
        }

        Assert.Equal(0, _counters.RebindingBlocked);
        Assert.Empty(EventLines());
    }

    [Fact]
    public async Task Only_a_and_aaaa_questions_are_examined()
    {
        DnsDatagram request = Queries.For("evil.example", DnsResourceRecordType.TXT);

        Assert.Null(await _step.ApplyAsync(Context(request, Stranger, Answered(request, A("evil.example", "10.0.0.1")), ProtectedEngine(false, true))));
    }
}
