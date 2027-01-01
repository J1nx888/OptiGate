using System.Net;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.App.Tests;

/// <summary>The Local case of ResponseFactory.ForAsync: addresses, aliases through local names, and aliases to outside names.</summary>
public sealed class LocalAnswerTests
{
    static readonly IPAddress Teen = IPAddress.Parse("192.168.1.30");

    static readonly PolicyEngine Household = EngineWithLocalNames(LocalNames(
        LocalAddress("printer.home", "192.168.1.50"),
        LocalAlias("*.lab.home", "nas.home"),
        LocalAddress("nas.home", "192.168.1.60"),
        LocalAlias("media.home", "cdn.example.net"),
        LocalAlias("a.home", "b.home"), LocalAlias("b.home", "c.home"), LocalAlias("c.home", "d.home"), LocalAddress("d.home", "192.168.1.70"),
        LocalAlias("w.home", "x.home"), LocalAlias("x.home", "y.home"), LocalAlias("y.home", "z.home"), LocalAlias("z.home", "v.home"), LocalAddress("v.home", "192.168.1.71"),
        LocalAlias("loop1.home", "loop2.home"), LocalAlias("loop2.home", "loop1.home")));

    readonly FakeDnsServer _server = new();
    readonly ResponseFactory _responses;

    public LocalAnswerTests()
    {
        _responses = FakeBackupUpstream.Responses(_server);
    }

    [Fact]
    public async Task A_local_address_answers_an_a_query_for_a_minute()
    {
        DnsDatagram response = (await Answer("printer.home", DnsResourceRecordType.A))!;

        DnsResourceRecord record = Assert.Single(response.Answer);
        Assert.Equal(IPAddress.Parse("192.168.1.50"), ((DnsARecordData)record.RDATA).Address);
        Assert.Equal(60u, record.TTL);
        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
        Assert.Empty(_server.DirectQuestions);
    }

    [Theory]
    [InlineData(DnsResourceRecordType.AAAA)]
    [InlineData(DnsResourceRecordType.HTTPS)]
    [InlineData(DnsResourceRecordType.MX)]
    public async Task A_local_address_leaves_other_types_empty(DnsResourceRecordType type)
    {
        DnsDatagram response = (await Answer("printer.home", type))!;

        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Empty(response.Answer);
        Assert.Equal(DnsResourceRecordType.SOA, Assert.Single(response.Authority).Type);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
    }

    [Fact]
    public async Task An_alias_to_a_local_name_is_followed_without_asking_technitium()
    {
        DnsDatagram response = (await Answer("x.lab.home", DnsResourceRecordType.A))!;

        Assert.Collection(response.Answer,
            record => Assert.Equal(("x.lab.home", "nas.home", ResponseFactory.LocalTtl), (record.Name, ((DnsCNAMERecordData)record.RDATA).Domain, record.TTL)),
            record => Assert.Equal(("nas.home", IPAddress.Parse("192.168.1.60")), (record.Name, ((DnsARecordData)record.RDATA).Address)));
        Assert.Empty(_server.DirectQuestions);
    }

    [Fact]
    public async Task An_alias_answers_other_types_with_its_chain_and_no_address()
    {
        DnsDatagram response = (await Answer("x.lab.home", DnsResourceRecordType.AAAA))!;

        Assert.Equal(DnsResourceRecordType.CNAME, Assert.Single(response.Answer).Type);
        Assert.Equal("nas.home", Assert.Single(response.Authority).Name);
    }

    [Fact]
    public async Task Three_further_local_names_are_followed()
    {
        DnsDatagram response = (await Answer("a.home", DnsResourceRecordType.A))!;

        Assert.Equal(new[] { "a.home", "b.home", "c.home", "d.home" }, response.Answer.Select(record => record.Name));
        Assert.Equal(IPAddress.Parse("192.168.1.70"), ((DnsARecordData)response.Answer[^1].RDATA).Address);
    }

    [Fact]
    public async Task A_fourth_local_name_or_a_loop_is_servfail()
    {
        Assert.Equal(DnsResponseCode.ServerFailure, (await Answer("w.home", DnsResourceRecordType.A))!.RCODE);
        Assert.Equal(DnsResponseCode.ServerFailure, (await Answer("loop1.home", DnsResourceRecordType.A))!.RCODE);
        Assert.Empty(_server.DirectQuestions);
    }

    [Fact]
    public async Task An_alias_to_an_outside_name_adds_technitiums_records()
    {
        _server.DirectAnswer = question => Resolved(question, DnsResponseCode.NoError, Address(question, "192.0.2.80"));

        DnsDatagram response = (await Answer("media.home", DnsResourceRecordType.A))!;

        DnsQuestionRecord asked = Assert.Single(_server.DirectQuestions);
        Assert.Equal(("cdn.example.net", DnsResourceRecordType.A, DnsClass.IN), (asked.Name, asked.Type, asked.Class));
        Assert.Collection(response.Answer,
            record => Assert.Equal(("media.home", "cdn.example.net", ResponseFactory.LocalTtl), (record.Name, ((DnsCNAMERecordData)record.RDATA).Domain, record.TTL)),
            record => Assert.Equal(("cdn.example.net", 300u), (record.Name, record.TTL)));
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
    }

    [Fact]
    public async Task An_outside_alias_keeps_nxdomain_and_the_targets_soa()
    {
        DnsResourceRecord soa = new("example.net", DnsResourceRecordType.SOA, DnsClass.IN, 900, new DnsSOARecordData("ns.example.net", "hostmaster.example.net", 1, 7200, 3600, 1209600, 900));
        _server.DirectAnswer = question => new DnsDatagram(0, true, DnsOpcode.StandardQuery, false, false, true, true, false, false, DnsResponseCode.NxDomain, [question], [], [soa]);

        DnsDatagram response = (await Answer("media.home", DnsResourceRecordType.A))!;

        Assert.Equal(DnsResponseCode.NxDomain, response.RCODE);
        Assert.Equal(DnsResourceRecordType.CNAME, Assert.Single(response.Answer).Type);
        Assert.Same(soa, Assert.Single(response.Authority));
    }

    [Fact]
    public async Task An_outside_alias_that_fails_is_servfail()
    {
        _server.DirectAnswer = question => Resolved(question, DnsResponseCode.ServerFailure);

        Assert.Equal(DnsResponseCode.ServerFailure, (await Answer("media.home", DnsResourceRecordType.A))!.RCODE);
    }

    [Fact]
    public async Task An_outside_alias_whose_lookup_times_out_is_servfail_not_an_exception()
    {
        _server.DirectAnswer = _ => throw new TimeoutException();

        DnsDatagram response = (await Answer("media.home", DnsResourceRecordType.A))!;

        Assert.Equal(DnsResponseCode.ServerFailure, response.RCODE);
        Assert.Empty(response.Answer);
    }

    [Fact]
    public async Task An_outside_alias_whose_lookup_the_server_drops_is_servfail()
    {
        _server.DirectAnswer = _ => null;

        DnsDatagram response = (await Answer("media.home", DnsResourceRecordType.A))!;

        Assert.Equal(DnsResponseCode.ServerFailure, response.RCODE);
        Assert.Empty(response.Answer);
        Assert.Single(_server.DirectQuestions);
    }

    [Fact]
    public async Task Every_local_answer_can_be_written_to_the_wire()
    {
        _server.DirectAnswer = question => Resolved(question, DnsResponseCode.NoError, Address(question, "192.0.2.80"));

        foreach ((string name, DnsResourceRecordType type) in new[] { ("printer.home", DnsResourceRecordType.A), ("printer.home", DnsResourceRecordType.AAAA), ("x.lab.home", DnsResourceRecordType.A), ("x.lab.home", DnsResourceRecordType.AAAA), ("media.home", DnsResourceRecordType.A) })
        {
            using MemoryStream stream = new();
            (await Answer(name, type))!.WriteTo(stream);

            Assert.True(stream.Length > 12, $"{name} {type}");
        }
    }

    Task<DnsDatagram?> Answer(string name, DnsResourceRecordType type)
    {
        Decision decision = Household.Decide(Teen, name, QueryTypes.FromValue((ushort)type));

        return _responses.ForAsync(Queries.For(name, type), decision, Household);
    }

    static DnsResourceRecord Address(DnsQuestionRecord question, string address) =>
        new(question.Name, DnsResourceRecordType.A, DnsClass.IN, 300, new DnsARecordData(IPAddress.Parse(address)));

    static DnsDatagram Resolved(DnsQuestionRecord question, DnsResponseCode code, params DnsResourceRecord[] answer) =>
        new(0, true, DnsOpcode.StandardQuery, false, false, true, true, false, false, code, [question], answer);
}
