using System.Net;
using System.Text.Json;
using DnsServerCore.ApplicationCommon;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;
using static OptiGate.Dns.App.Tests.AnswerRecords;

namespace OptiGate.Dns.App.Tests;

/// <summary>Both protection steps through App.PostProcessAsync: wired into the answer pipeline, in order.</summary>
public sealed class AnswerProtectionTests : IDisposable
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

    async Task StartWith(bool aaaaFilter, bool rebinding)
    {
        File.WriteAllText(Path.Combine(_directory.FullName, "policy.json"), ProtectedPolicy(aaaaFilter, rebinding));
        await _app.InitializeAsync(_server, Config);
    }

    Task<DnsDatagram?> PostProcess(DnsDatagram request, IPEndPoint client, DnsDatagram resolved) =>
        _app.PostProcessAsync(request, client, DnsTransportProtocol.Udp, resolved);

    static (DnsDatagram Request, DnsDatagram Resolved) Ipv6Lookup()
    {
        DnsDatagram request = Queries.For("www.example.com", DnsResourceRecordType.AAAA);

        return (request, Answered(request, Aaaa("www.example.com", "2001:db8::10")));
    }

    static (DnsDatagram Request, DnsDatagram Resolved) RebindingLookup()
    {
        DnsDatagram request = Queries.For("evil.example", DnsResourceRecordType.A);

        return (request, Answered(request, A("evil.example", "10.0.0.1")));
    }

    [Fact]
    public async Task A_device_gets_no_ipv6_address_and_the_status_counts_it()
    {
        await StartWith(aaaaFilter: true, rebinding: false);
        _server.DirectAnswer = question => Lookup(question, DnsResponseCode.NoError, A(question.Name, "192.0.2.10"));
        (DnsDatagram request, DnsDatagram resolved) = Ipv6Lookup();

        DnsDatagram? response = await PostProcess(request, Queries.Kid, resolved);

        Assert.Equal(DnsResponseCode.NoError, response!.RCODE);
        Assert.Empty(response.Answer);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
        Assert.Equal(1, _app.Runtime!.Counters.AaaaFiltered);
    }

    [Fact]
    public async Task A_public_name_pointing_inside_becomes_nodata_and_an_event_line()
    {
        await StartWith(aaaaFilter: false, rebinding: true);
        (DnsDatagram request, DnsDatagram resolved) = RebindingLookup();

        DnsDatagram? response = await PostProcess(request, Stranger, resolved);

        Assert.Equal(DnsResponseCode.NoError, response!.RCODE);
        Assert.Empty(response.Answer);
        Assert.Equal(DnsServerResponseType.Blocked, response.Tag);
        Assert.Equal(1, _app.Runtime!.Counters.RebindingBlocked);

        _app.Dispose();
        string line = Assert.Single(Directory.GetFiles(Path.Combine(_directory.FullName, "events"), "*.jsonl").SelectMany(File.ReadAllLines));
        Assert.Contains("\"client\":\"192.168.1.99\"", line);
        Assert.Contains("\"reason\":\"dns_rebinding_deny\"", line);
    }

    [Fact]
    public async Task A_withheld_ipv6_answer_is_not_examined_again_for_rebinding()
    {
        await StartWith(aaaaFilter: true, rebinding: true);
        _server.DirectAnswer = question => Lookup(question, DnsResponseCode.NoError, A(question.Name, "192.0.2.10"));
        DnsDatagram request = Queries.For("www.example.com", DnsResourceRecordType.AAAA);

        DnsDatagram? response = await PostProcess(request, Queries.Kid, Answered(request, Aaaa("www.example.com", "fd00::1")));

        Assert.Empty(response!.Answer);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
        Assert.Equal(1, _app.Runtime!.Counters.AaaaFiltered);
        Assert.Equal(0, _app.Runtime!.Counters.RebindingBlocked);
    }

    [Fact]
    public async Task A_failing_step_answers_servfail_and_logs_once_a_minute()
    {
        await StartWith(aaaaFilter: true, rebinding: true);
        DnsDatagram request = Queries.For("www.example.com", DnsResourceRecordType.AAAA);
        DnsDatagram resolved = Answered(request, Aaaa("www.example.com", "2001:db8::10"));

        DnsDatagram? first = await _app.PostProcessAsync(request, Queries.Kid, DnsTransportProtocol.Udp, resolved);
        DnsDatagram? second = await _app.PostProcessAsync(request, Queries.Kid, DnsTransportProtocol.Udp, resolved);

        Assert.Equal(DnsResponseCode.ServerFailure, first!.RCODE);
        Assert.Equal(DnsResponseCode.ServerFailure, second!.RCODE);
        Assert.Single(_server.Log, line => line.Contains("query hook failed"));
    }

    [Fact]
    public async Task The_box_gets_the_response_unchanged()
    {
        await StartWith(aaaaFilter: true, rebinding: true);
        (DnsDatagram ipv6Request, DnsDatagram ipv6Resolved) = Ipv6Lookup();
        (DnsDatagram rebindingRequest, DnsDatagram rebindingResolved) = RebindingLookup();

        Assert.Same(ipv6Resolved, await PostProcess(ipv6Request, Queries.Box, ipv6Resolved));
        Assert.Same(rebindingResolved, await PostProcess(rebindingRequest, Queries.Technitium, rebindingResolved));
        Assert.Empty(_server.DirectQuestions);
    }

    [Fact]
    public async Task Switched_off_protections_change_nothing()
    {
        await StartWith(aaaaFilter: false, rebinding: false);
        (DnsDatagram ipv6Request, DnsDatagram ipv6Resolved) = Ipv6Lookup();
        (DnsDatagram rebindingRequest, DnsDatagram rebindingResolved) = RebindingLookup();

        Assert.Same(ipv6Resolved, await PostProcess(ipv6Request, Queries.Kid, ipv6Resolved));
        Assert.Same(rebindingResolved, await PostProcess(rebindingRequest, Stranger, rebindingResolved));
    }
}
