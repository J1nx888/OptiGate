using System.Net;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.App.Answers;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;

namespace OptiGate.Dns.App.Tests;

public sealed class SafeSearchAnswerTests
{
    const string Google = "forcesafesearch.google.com";

    readonly FakeDnsServer _server = new();
    readonly ResponseFactory _responses;

    public SafeSearchAnswerTests()
    {
        _responses = FakeBackupUpstream.Responses(_server);
    }

    Task<DnsDatagram?> Answer(string name, DnsResourceRecordType type, string target = Google, bool edns = false) =>
        _responses.ForAsync(Queries.For(name, type, edns), Decision.SafeSearch(target), PolicyEngine.NoPolicy);

    static DnsDatagram TargetAnswer(DnsQuestionRecord question, params DnsResourceRecord[] answer) =>
        new(0, true, DnsOpcode.StandardQuery, false, false, true, true, false, false, DnsResponseCode.NoError, [question], answer);

    [Fact]
    public async Task A_failed_target_lookup_is_answered_by_the_backup_servers()
    {
        _server.DirectAnswer = question => AnswerRecords.Lookup(question, DnsResponseCode.ServerFailure);
        FakeBackupUpstream upstream = new() { Answer = question => Queries.Answer(question, "192.0.2.80", 120) };
        PluginCounters counters = new();
        ResponseFactory responses = new(_server, new BackupLookup(upstream, counters));
        string policy = Core.Tests.TestPolicy.Mutated(policy => policy["backup_resolver"] = new System.Text.Json.Nodes.JsonArray("https://dns.google/dns-query (8.8.8.8)"));

        DnsDatagram response = (await responses.ForAsync(Queries.For("www.google.com", DnsResourceRecordType.A), Decision.SafeSearch(Google), new PolicyEngine(PolicySnapshot.Parse(policy))))!;

        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Equal(IPAddress.Parse("192.0.2.80"), ((DnsARecordData)response.Answer[1].RDATA).Address);
        Assert.Equal((Google, DnsResourceRecordType.A), (Assert.Single(upstream.Asked).Question.Name, upstream.Asked[0].Question.Type));
        Assert.Equal(1, counters.BackupAnswered);
    }

    [Fact]
    public async Task An_A_query_is_answered_with_the_alias_and_the_targets_records()
    {
        _server.DirectAnswer = question => Queries.Answer(question, "192.0.2.80", 120);

        DnsDatagram response = (await Answer("www.google.com", DnsResourceRecordType.A))!;

        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Equal(2, response.Answer.Count);
        Assert.Equal(("www.google.com", DnsResourceRecordType.CNAME, 120u), (response.Answer[0].Name, response.Answer[0].Type, response.Answer[0].TTL));
        Assert.Equal(Google, ((DnsCNAMERecordData)response.Answer[0].RDATA).Domain);
        Assert.Equal(IPAddress.Parse("192.0.2.80"), ((DnsARecordData)response.Answer[1].RDATA).Address);
        Assert.Equal(DnsServerResponseType.Recursive, response.Tag);
        Assert.False(response.AuthoritativeAnswer);

        DnsQuestionRecord asked = Assert.Single(_server.DirectQuestions);
        Assert.Equal((Google, DnsResourceRecordType.A), (asked.Name, asked.Type));
    }

    [Fact]
    public async Task An_AAAA_query_looks_up_the_targets_AAAA()
    {
        _server.DirectAnswer = question => Queries.Answer(question, "2001:db8::80", 60);

        DnsDatagram response = (await Answer("www.youtube.com", DnsResourceRecordType.AAAA, "restrictmoderate.youtube.com"))!;

        Assert.Equal(("www.youtube.com", DnsResourceRecordType.CNAME, 60u), (response.Answer[0].Name, response.Answer[0].Type, response.Answer[0].TTL));
        Assert.Equal("restrictmoderate.youtube.com", ((DnsCNAMERecordData)response.Answer[0].RDATA).Domain);
        Assert.Equal(IPAddress.Parse("2001:db8::80"), ((DnsAAAARecordData)response.Answer[1].RDATA).Address);

        DnsQuestionRecord asked = Assert.Single(_server.DirectQuestions);
        Assert.Equal(("restrictmoderate.youtube.com", DnsResourceRecordType.AAAA), (asked.Name, asked.Type));
    }

    [Theory]
    [InlineData(DnsResourceRecordType.HTTPS)]
    [InlineData(DnsResourceRecordType.TXT)]
    [InlineData(DnsResourceRecordType.MX)]
    public async Task Other_types_get_an_empty_answer_without_a_lookup(DnsResourceRecordType type)
    {
        DnsDatagram response = (await Answer("www.google.com", type))!;

        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Empty(response.Answer);
        Assert.Equal(DnsResourceRecordType.SOA, Assert.Single(response.Authority).Type);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
        Assert.Empty(_server.DirectQuestions);
    }

    [Theory]
    [InlineData("timeout")]
    [InlineData("servfail")]
    [InlineData("nothing")]
    public async Task A_failed_target_lookup_answers_servfail(string failure)
    {
        _server.DirectAnswer = failure switch
        {
            "timeout" => _ => throw new TimeoutException(),
            "servfail" => question => Queries.Failed(question),
            _ => _ => null,
        };

        DnsDatagram response = (await Answer("www.google.com", DnsResourceRecordType.A))!;

        Assert.Equal(DnsResponseCode.ServerFailure, response.RCODE);
        Assert.Empty(response.Answer);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
    }

    [Fact]
    public async Task The_alias_lasts_at_most_five_minutes_and_never_longer_than_the_target()
    {
        List<uint> ttls = [];

        foreach (uint ttl in new uint[] { 3600, 120, 0 })
        {
            _server.DirectAnswer = question => Queries.Answer(question, "192.0.2.80", ttl);
            ttls.Add((await Answer("www.google.com", DnsResourceRecordType.A))!.Answer[0].TTL);
        }

        Assert.Equal([300u, 120u, 1u], ttls);
    }

    [Fact]
    public async Task A_chain_the_target_resolves_through_follows_the_alias()
    {
        _server.DirectAnswer = question => TargetAnswer(question,
            new DnsResourceRecord("strict.bing.com", DnsResourceRecordType.CNAME, DnsClass.IN, 50, new DnsCNAMERecordData("strict.example.net")),
            new DnsResourceRecord("strict.example.net", DnsResourceRecordType.A, DnsClass.IN, 200, new DnsARecordData(IPAddress.Parse("192.0.2.81"))));

        DnsDatagram response = (await Answer("www.bing.com", DnsResourceRecordType.A, "strict.bing.com"))!;

        Assert.Equal(3, response.Answer.Count);
        Assert.Equal(("www.bing.com", DnsResourceRecordType.CNAME, 50u), (response.Answer[0].Name, response.Answer[0].Type, response.Answer[0].TTL));
        Assert.Equal("strict.bing.com", ((DnsCNAMERecordData)response.Answer[0].RDATA).Domain);
        Assert.Equal(("strict.bing.com", "strict.example.net"), (response.Answer[1].Name, ((DnsCNAMERecordData)response.Answer[1].RDATA).Domain));
        Assert.Equal(("strict.example.net", IPAddress.Parse("192.0.2.81")), (response.Answer[2].Name, ((DnsARecordData)response.Answer[2].RDATA).Address));
    }

    [Fact]
    public async Task An_empty_target_answer_keeps_the_alias_for_ten_seconds()
    {
        _server.DirectAnswer = question => TargetAnswer(question);

        DnsDatagram response = (await Answer("www.google.com", DnsResourceRecordType.AAAA))!;

        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        DnsResourceRecord alias = Assert.Single(response.Answer);
        Assert.Equal((DnsResourceRecordType.CNAME, ResponseFactory.AnswerTtl), (alias.Type, alias.TTL));
    }

    [Fact]
    public async Task Every_other_decision_is_answered_as_For_answers_it()
    {
        DnsDatagram block = (await _responses.ForAsync(Queries.For("www.crunchyroll.com", DnsResourceRecordType.A), Decision.Block(null, null, null, null), PolicyEngine.NoPolicy))!;
        DnsDatagram? allow = await _responses.ForAsync(Queries.For("www.crunchyroll.com", DnsResourceRecordType.A), Decision.Allow, PolicyEngine.NoPolicy);

        Assert.Equal(IPAddress.Any, ((DnsARecordData)Assert.Single(block.Answer).RDATA).Address);
        Assert.Null(block.Tag);
        Assert.Null(allow);
        Assert.Empty(_server.DirectQuestions);
    }

    [Fact]
    public async Task A_safesearch_answer_can_be_written_to_the_wire()
    {
        _server.DirectAnswer = question => Queries.Answer(question, "192.0.2.80", 120);

        DnsDatagram response = (await Answer("www.google.com", DnsResourceRecordType.A, edns: true))!;
        using MemoryStream stream = new();
        response.WriteTo(stream);

        Assert.Equal(FakeDnsServer.PayloadSize, response.EDNS.UdpPayloadSize);
        Assert.True(stream.Length > 12);
    }
}
