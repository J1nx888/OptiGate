using System.Net;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;

namespace OptiGate.Dns.App.Tests;

public sealed class ResponseFactoryTests
{
    static readonly IPAddress BlockPage = IPAddress.Parse("192.168.1.200");

    readonly ResponseFactory _responses = FakeBackupUpstream.Responses(new FakeDnsServer());

    static DnsDatagram Crunchyroll(DnsResourceRecordType type, bool edns = false) => Queries.For("www.crunchyroll.com", type, edns);

    static Decision BlockWithPage => Decision.Block(BlockPage, null, null, null);

    static Decision BlockWithoutPage => Decision.Block(null, null, null, null);

    static DnsSOARecordData SoaOwnedBy(DnsDatagram response, string owner)
    {
        DnsResourceRecord soa = Assert.Single(response.Authority);
        Assert.Equal(DnsResourceRecordType.SOA, soa.Type);
        Assert.Equal(owner, soa.Name);
        return (DnsSOARecordData)soa.RDATA;
    }

    [Fact]
    public void A_blocked_A_query_gets_the_block_page_address_or_0_0_0_0()
    {
        DnsDatagram withPage = _responses.For(Queries.For("www.crunchyroll.com", DnsResourceRecordType.A), Decision.Block(BlockPage, null, null, null))!;
        DnsDatagram withoutPage = _responses.For(Queries.For("www.crunchyroll.com", DnsResourceRecordType.A), Decision.Block(null, null, null, null))!;

        Assert.Equal(BlockPage, ((DnsARecordData)Assert.Single(withPage.Answer).RDATA).Address);
        Assert.Equal(IPAddress.Any, ((DnsARecordData)Assert.Single(withoutPage.Answer).RDATA).Address);
    }

    [Fact]
    public void A_blocked_AAAA_query_gets_unspecified_or_nothing_with_a_block_page()
    {
        DnsDatagram withoutPage = _responses.For(Crunchyroll(DnsResourceRecordType.AAAA), BlockWithoutPage)!;
        DnsDatagram withPage = _responses.For(Crunchyroll(DnsResourceRecordType.AAAA), BlockWithPage)!;

        DnsResourceRecord record = Assert.Single(withoutPage.Answer);
        Assert.Equal(DnsResourceRecordType.AAAA, record.Type);
        Assert.Equal(IPAddress.IPv6Any, ((DnsAAAARecordData)record.RDATA).Address);
        Assert.Empty(withPage.Answer);
        SoaOwnedBy(withPage, "www.crunchyroll.com");
    }

    [Theory]
    [InlineData(DnsResourceRecordType.HTTPS)]
    [InlineData(DnsResourceRecordType.TXT)]
    [InlineData(DnsResourceRecordType.MX)]
    public void A_blocked_query_of_another_type_gets_an_empty_answer_and_the_soa(DnsResourceRecordType type)
    {
        DnsDatagram response = _responses.For(Crunchyroll(type), BlockWithPage)!;

        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Empty(response.Answer);
        Assert.Equal(ResponseFactory.AnswerTtl, Assert.Single(response.Authority).TTL);
        DnsSOARecordData soa = SoaOwnedBy(response, "www.crunchyroll.com");
        Assert.Equal(10u, soa.Minimum);
        Assert.Equal("dns.test", soa.PrimaryNameServer);
    }

    [Fact]
    public void Block_answers_last_ten_seconds_and_leave_the_tag_to_technitium()
    {
        DnsDatagram response = _responses.For(Crunchyroll(DnsResourceRecordType.A), BlockWithPage)!;

        Assert.Equal(10u, Assert.Single(response.Answer).TTL);
        Assert.Null(response.Tag);
        Assert.True(response.IsResponse);
        Assert.True(response.RecursionAvailable);
        Assert.True(response.RecursionDesired);
        Assert.False(response.AuthoritativeAnswer);
        Assert.Equal(0x1234, response.Identifier);
        Assert.Equal("www.crunchyroll.com", response.Question[0].Name);
    }

    [Fact]
    public void Nodata_is_an_empty_noerror_answer_tagged_authoritative()
    {
        DnsDatagram response = _responses.For(Crunchyroll(DnsResourceRecordType.HTTPS), Decision.NoData)!;

        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Empty(response.Answer);
        SoaOwnedBy(response, "www.crunchyroll.com");
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
    }

    [Fact]
    public void Nxdomain_carries_the_parents_soa_and_leaves_the_tag_to_technitium()
    {
        DnsDatagram response = _responses.For(Queries.For("www.example.com", DnsResourceRecordType.A), Decision.NxDomain)!;

        Assert.Equal(DnsResponseCode.NxDomain, response.RCODE);
        SoaOwnedBy(response, "example.com");
        Assert.Null(response.Tag);
    }

    [Fact]
    public void Servfail_is_tagged_authoritative_and_has_no_records()
    {
        DnsDatagram response = _responses.For(Crunchyroll(DnsResourceRecordType.A, edns: true), Decision.ServFail)!;

        Assert.Equal(DnsResponseCode.ServerFailure, response.RCODE);
        Assert.Empty(response.Answer);
        Assert.Empty(response.Authority);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
        Assert.Null(response.EDNS);
    }

    [Fact]
    public void Allow_and_bypass_get_no_answer_from_the_plugin()
    {
        Assert.Null(_responses.For(Crunchyroll(DnsResourceRecordType.A), Decision.Allow));
        Assert.Null(_responses.For(Crunchyroll(DnsResourceRecordType.A), Decision.AllowBypass));
    }

    [Fact]
    public void An_edns_query_gets_an_edns_answer_and_a_plain_one_does_not()
    {
        DnsDatagram withEdns = _responses.For(Crunchyroll(DnsResourceRecordType.A, edns: true), BlockWithPage)!;
        DnsDatagram plain = _responses.For(Crunchyroll(DnsResourceRecordType.A), BlockWithPage)!;

        Assert.NotNull(withEdns.EDNS);
        Assert.Equal(FakeDnsServer.PayloadSize, withEdns.EDNS.UdpPayloadSize);
        Assert.Equal(EDnsHeaderFlags.None, withEdns.EDNS.Flags);
        Assert.Null(plain.EDNS);
    }

    [Fact]
    public void Every_answer_can_be_written_to_the_wire()
    {
        DnsDatagram[] answers =
        [
            _responses.For(Crunchyroll(DnsResourceRecordType.A), BlockWithPage)!,
            _responses.For(Crunchyroll(DnsResourceRecordType.AAAA), BlockWithoutPage)!,
            _responses.For(Crunchyroll(DnsResourceRecordType.HTTPS), BlockWithPage)!,
            _responses.For(Crunchyroll(DnsResourceRecordType.HTTPS), Decision.NoData)!,
            _responses.For(Crunchyroll(DnsResourceRecordType.A), Decision.NxDomain)!,
            ResponseFactory.ServFail(Crunchyroll(DnsResourceRecordType.A)),
            _responses.Probe(Queries.For(App.ProbeName, DnsResourceRecordType.TXT), Core.Tests.TestPolicy.Version),
        ];

        foreach (DnsDatagram answer in answers)
        {
            using MemoryStream wire = new();
            answer.WriteTo(wire);
            Assert.True(wire.Length > 12, $"{answer.RCODE} wrote {wire.Length} bytes");
        }
    }

    [Fact]
    public void The_probe_answer_is_a_txt_with_the_policy_version()
    {
        DnsDatagram request = Queries.For(App.ProbeName, DnsResourceRecordType.TXT);

        DnsDatagram loaded = _responses.Probe(request, Core.Tests.TestPolicy.Version);
        DnsDatagram none = _responses.Probe(request, null);

        DnsResourceRecord text = Assert.Single(loaded.Answer);
        Assert.Equal("policy=" + Core.Tests.TestPolicy.Version, ((DnsTXTRecordData)text.RDATA).GetText());
        Assert.Equal(0u, text.TTL);
        Assert.True(loaded.AuthoritativeAnswer);
        Assert.Equal(DnsServerResponseType.Authoritative, loaded.Tag);
        Assert.Equal("policy=none", ((DnsTXTRecordData)Assert.Single(none.Answer).RDATA).GetText());
    }

    [Fact]
    public void A_filter_lists_refused_answer_is_refused_with_no_records()
    {
        DnsDatagram response = _responses.For(Crunchyroll(DnsResourceRecordType.A), Decision.ListAnswer(CustomAnswer.Parse("REFUSED;;")!, 2))!;

        Assert.Equal(DnsResponseCode.Refused, response.RCODE);
        Assert.Empty(response.Answer);
    }

    [Theory]
    [InlineData(QueryType.A, DnsResourceRecordType.A, "192.168.1.60")]
    [InlineData(QueryType.AAAA, DnsResourceRecordType.AAAA, "fd00::60")]
    [InlineData(QueryType.MX, DnsResourceRecordType.MX, "10 mx.example")]
    [InlineData(QueryType.TXT, DnsResourceRecordType.TXT, "v=spf1 -all")]
    [InlineData(QueryType.PTR, DnsResourceRecordType.PTR, "nas.example")]
    [InlineData(QueryType.SRV, DnsResourceRecordType.SRV, "10 60 5060 sip.example")]
    public async Task A_custom_answer_answers_with_its_records_for_ten_seconds(QueryType type, DnsResourceRecordType wire, string value)
    {
        Decision rewrite = Decision.Rewrite(1, null, [new AnswerRecord(type, value), new AnswerRecord(type, value)]);

        DnsDatagram response = (await _responses.ForAsync(Queries.For("nas.example", wire), rewrite, PolicyEngine.NoPolicy))!;

        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Equal(2, response.Answer.Count);
        Assert.All(response.Answer, record => Assert.Equal((wire, ResponseFactory.AnswerTtl, "nas.example"), (record.Type, record.TTL, record.Name)));
        Assert.Equal(ResponseFactory.RecordData(new AnswerRecord(type, value)), response.Answer[0].RDATA);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
    }

    [Fact]
    public async Task A_custom_answer_with_no_record_of_the_querys_type_is_empty()
    {
        DnsDatagram response = (await _responses.ForAsync(Queries.For("nas.example", DnsResourceRecordType.AAAA), Decision.Rewrite(1, null, []), PolicyEngine.NoPolicy))!;

        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Empty(response.Answer);
        SoaOwnedBy(response, "nas.example");
    }

    [Fact]
    public async Task A_custom_alias_is_the_cname_then_the_targets_own_answer()
    {
        FakeDnsServer server = new() { DirectAnswer = question => Queries.Answer(question, "192.0.2.80", 120) };
        ResponseFactory responses = FakeBackupUpstream.Responses(server);

        DnsDatagram response = (await responses.ForAsync(Queries.For("nas.example", DnsResourceRecordType.A), Decision.Rewrite(1, "storage.example", []), PolicyEngine.NoPolicy))!;

        Assert.Equal(2, response.Answer.Count);
        Assert.Equal("storage.example", ((DnsCNAMERecordData)response.Answer[0].RDATA).Domain);
        Assert.Equal(IPAddress.Parse("192.0.2.80"), ((DnsARecordData)response.Answer[1].RDATA).Address);
    }
}
