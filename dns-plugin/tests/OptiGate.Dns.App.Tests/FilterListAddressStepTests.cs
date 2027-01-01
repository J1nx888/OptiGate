using System.Net;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.App.Answers;
using OptiGate.Dns.Core;
using OptiGate.Dns.Core.Tests;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;
using static OptiGate.Dns.App.Tests.AnswerRecords;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.App.Tests;

public sealed class FilterListAddressStepTests : IDisposable
{
    readonly DirectoryInfo _directory = Directory.CreateTempSubdirectory("optigate-dns-");
    readonly FakeDnsServer _server = new();
    readonly PluginCounters _counters = new();
    readonly SetCache _cache;
    readonly PolicyEngine _engine;
    readonly EventSpool _events;
    readonly TrafficCounts _traffic;
    readonly FilterListAddressStep _step;

    public FilterListAddressStepTests()
    {
        string sets = Directory.CreateDirectory(Path.Combine(_directory.FullName, SetCache.DirectoryName)).FullName;
        TestFilterLists.Write(sets, 2, 9, [], "B\tI\t203.0.113.7", "B\tI\t203.0.113.8", "B\tI\t2001:db8::7", "B\tS\tsbs.example\tipaddress=203.0.113.9");
        TestFilterLists.Write(sets, 3, 4, [], "A\tI\t203.0.113.8");
        _cache = new SetCache(sets);

        string policy = TestFilterLists.WithLists(Json([Bypass(Suffix("free.example"), JsonList("192.168.1.30"))]), TestFilterLists.Entry(2, 9), TestFilterLists.Entry(3, 4));
        _engine = TestFilterLists.Engine(policy, _cache, sets);

        _events = new EventSpool(Path.Combine(_directory.FullName, EventSpool.DirectoryName), TimeProvider.System, new ServerLog(_server, TimeProvider.System));
        _events.Start();
        _traffic = new TrafficCounts(Path.Combine(_directory.FullName, TrafficCounts.DirectoryName), TimeProvider.System, new ServerLog(_server, TimeProvider.System));
        _step = new FilterListAddressStep(FakeBackupUpstream.Responses(_server), _events, _counters, _traffic, TimeProvider.System);
    }

    public void Dispose()
    {
        _events.Dispose();
        _traffic.Dispose();
        _cache.Dispose();
        _directory.Delete(recursive: true);
    }

    AnswerContext Context(DnsDatagram request, string client, DnsDatagram response)
    {
        return new AnswerContext(request, IPAddress.Parse(client), response, _engine);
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

    [Fact]
    public async Task An_answer_holding_a_listed_address_becomes_that_lists_block_with_one_report_event()
    {
        DnsDatagram request = Queries.For("ads-cdn.example", DnsResourceRecordType.A);

        DnsDatagram? response = await _step.ApplyAsync(Context(request, "192.168.1.30", Queries.Resolved(request, "203.0.113.7")));

        Assert.NotNull(response);
        Assert.Equal(IPAddress.Any, ((DnsARecordData)Assert.Single(response.Answer).RDATA).Address);
        Assert.Equal(DnsServerResponseType.Blocked, response.Tag);
        Assert.Equal(1, _counters.Blocked);

        string line = Assert.Single(EventLines());
        Assert.Contains("\"client\":\"192.168.1.30\"", line);
        Assert.Contains("\"name\":\"ads-cdn.example\"", line);
        Assert.Contains("\"reason\":\"dns_native_filter_deny\"", line);
        Assert.Contains("\"list\":2", line);
        Assert.Equal(["""{"kind":"blocked","client":"192.168.1.30","reason":"dns_native_filter_deny","list":2,"count":1}"""], CountLines());
    }

    [Fact]
    public async Task An_exception_in_another_list_leaves_the_answer()
    {
        DnsDatagram request = Queries.For("img.example", DnsResourceRecordType.A);

        DnsDatagram? response = await _step.ApplyAsync(Context(request, "192.168.1.30", Queries.Resolved(request, "203.0.113.8")));

        Assert.Null(response);
        Assert.Empty(CountLines());
        Assert.Equal(0, _counters.Blocked);
        Assert.Empty(EventLines());
    }

    [Fact]
    public async Task A_bypassed_name_is_left_alone_and_the_same_answer_blocks_for_another_client()
    {
        DnsDatagram request = Queries.For("www.free.example", DnsResourceRecordType.A);

        Assert.Null(await _step.ApplyAsync(Context(request, "192.168.1.30", Queries.Resolved(request, "203.0.113.7"))));

        DnsDatagram? other = await _step.ApplyAsync(Context(request, "192.168.1.10", Queries.Resolved(request, "203.0.113.7")));
        Assert.NotNull(other);
        Assert.Equal(DnsServerResponseType.Blocked, other.Tag);
    }

    [Fact]
    public async Task A_cname_chain_ending_at_a_listed_address_is_blocked_under_the_queried_name()
    {
        DnsDatagram request = Queries.For("www.shop.example", DnsResourceRecordType.A);
        DnsDatagram resolved = Answered(request,
            new DnsResourceRecord("www.shop.example", DnsResourceRecordType.CNAME, DnsClass.IN, 60, new DnsCNAMERecordData("cdn.shop.example")),
            new DnsResourceRecord("cdn.shop.example", DnsResourceRecordType.A, DnsClass.IN, 60, new DnsARecordData(IPAddress.Parse("203.0.113.7"))));

        DnsDatagram? response = await _step.ApplyAsync(Context(request, "192.168.1.30", resolved));

        Assert.NotNull(response);
        Assert.Equal(DnsServerResponseType.Blocked, response.Tag);
        Assert.Contains("\"name\":\"www.shop.example\"", Assert.Single(EventLines()));
    }

    [Fact]
    public async Task Answers_without_a_listed_a_record_are_left_alone()
    {
        DnsDatagram plain = Queries.For("www.example.com", DnsResourceRecordType.A);
        DnsDatagram text = Queries.For("ads-cdn.example", DnsResourceRecordType.TXT);

        Assert.Null(await _step.ApplyAsync(Context(plain, "192.168.1.30", Queries.Resolved(plain, "192.0.2.10"))));
        Assert.Null(await _step.ApplyAsync(Context(text, "192.168.1.30", Answered(text))));
    }

    [Fact]
    public async Task An_aaaa_answer_holding_a_listed_ipv6_address_becomes_that_lists_block()
    {
        DnsDatagram request = Queries.For("v6-cdn.example", DnsResourceRecordType.AAAA);

        DnsDatagram? response = await _step.ApplyAsync(Context(request, "192.168.1.30", Queries.Answer(request.Question[0], "2001:db8::7", 60)));

        Assert.NotNull(response);
        Assert.Equal(IPAddress.IPv6Any, ((DnsAAAARecordData)Assert.Single(response.Answer).RDATA).Address);
        Assert.Contains("\"list\":2", Assert.Single(EventLines()));
    }

    [Fact]
    public async Task An_ipaddress_rule_blocks_the_answer_only_for_its_names()
    {
        DnsDatagram listed = Queries.For("www.sbs.example", DnsResourceRecordType.A);
        DnsDatagram other = Queries.For("other.example", DnsResourceRecordType.A);

        Assert.NotNull(await _step.ApplyAsync(Context(listed, "192.168.1.30", Queries.Resolved(listed, "203.0.113.9"))));
        Assert.Null(await _step.ApplyAsync(Context(other, "192.168.1.30", Queries.Resolved(other, "203.0.113.9"))));
    }
}
