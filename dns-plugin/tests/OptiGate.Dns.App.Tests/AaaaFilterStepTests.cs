using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.App.Answers;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;
using static OptiGate.Dns.App.Tests.AnswerRecords;

namespace OptiGate.Dns.App.Tests;

public sealed class AaaaFilterStepTests
{
    readonly FakeDnsServer _server = new();
    readonly PluginCounters _counters = new();
    readonly AaaaFilterStep _step;

    public AaaaFilterStepTests()
    {
        _step = new AaaaFilterStep(_server, FakeBackupUpstream.Responses(_server), _counters);
    }

    static DnsDatagram Request => Queries.For("www.example.com", DnsResourceRecordType.AAAA);

    static DnsDatagram ResolvedAaaa(DnsDatagram request) => Answered(request, Aaaa("www.example.com", "2001:db8::10"));

    void AnswerWithAnIpv4Address() =>
        _server.DirectAnswer = question => Lookup(question, DnsResponseCode.NoError, A(question.Name, "192.0.2.10"));

    static void AssertNoData(DnsDatagram? response)
    {
        Assert.NotNull(response);
        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Empty(response.Answer);
        Assert.Equal(DnsResourceRecordType.SOA, Assert.Single(response.Authority).Type);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
    }

    [Fact]
    public async Task A_device_gets_no_ipv6_address_for_a_name_that_has_an_ipv4_one()
    {
        _server.DirectAnswer = question => Lookup(question, DnsResponseCode.NoError, A(question.Name, "192.0.2.10"));
        DnsDatagram request = Queries.For("www.example.com", DnsResourceRecordType.AAAA);
        DnsDatagram resolved = Answered(request, Aaaa("www.example.com", "2001:db8::10"));

        DnsDatagram? response = await _step.ApplyAsync(Context(request, Queries.Kid, resolved, ProtectedEngine(true, false)));

        Assert.NotNull(response);
        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Empty(response.Answer);
        Assert.Equal(DnsResourceRecordType.SOA, Assert.Single(response.Authority).Type);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
        Assert.Equal(1, _counters.AaaaFiltered);

        DnsQuestionRecord asked = Assert.Single(_server.DirectQuestions);
        Assert.Equal("www.example.com", asked.Name);
        Assert.Equal(DnsResourceRecordType.A, asked.Type);
        Assert.Equal(DnsClass.IN, asked.Class);
    }

    [Theory]
    [InlineData(DnsResponseCode.NoError)]
    [InlineData(DnsResponseCode.NxDomain)]
    public async Task A_name_without_an_a_record_keeps_its_aaaa_answer(DnsResponseCode code)
    {
        _server.DirectAnswer = question => Lookup(question, code);

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, ResolvedAaaa(Request), ProtectedEngine(true, false)));

        Assert.Null(response);
        Assert.Equal(0, _counters.AaaaFiltered);
        Assert.Single(_server.DirectQuestions);
    }

    [Fact]
    public async Task A_failed_a_lookup_withholds_the_aaaa_answer()
    {
        _server.DirectAnswer = question => Lookup(question, DnsResponseCode.ServerFailure);

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, ResolvedAaaa(Request), ProtectedEngine(true, false)));

        AssertNoData(response);
        Assert.Equal(1, _counters.AaaaFiltered);
    }

    [Fact]
    public async Task A_dropped_a_lookup_withholds_the_aaaa_answer()
    {
        _server.DirectAnswer = _ => null;

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, ResolvedAaaa(Request), ProtectedEngine(true, false)));

        AssertNoData(response);
        Assert.Equal(1, _counters.AaaaFiltered);
        Assert.Single(_server.DirectQuestions);
    }

    [Fact]
    public async Task A_timed_out_a_lookup_withholds_the_aaaa_answer_without_an_exception()
    {
        _server.DirectAnswer = _ => throw new TimeoutException();

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, ResolvedAaaa(Request), ProtectedEngine(true, false)));

        AssertNoData(response);
        Assert.Equal(1, _counters.AaaaFiltered);
    }

    [Fact]
    public async Task Any_other_lookup_failure_reaches_the_pipeline()
    {
        _server.DirectAnswer = _ => throw new InvalidOperationException();

        await Assert.ThrowsAsync<InvalidOperationException>(() => _step.ApplyAsync(Context(Request, Queries.Kid, ResolvedAaaa(Request), ProtectedEngine(true, false))));

        Assert.Equal(0, _counters.AaaaFiltered);
    }

    [Fact]
    public async Task Clients_that_are_not_devices_keep_their_aaaa_answers()
    {
        AnswerWithAnIpv4Address();

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Stranger, ResolvedAaaa(Request), ProtectedEngine(true, false)));

        Assert.Null(response);
        Assert.Empty(_server.DirectQuestions);
    }

    [Fact]
    public async Task Nothing_changes_with_aaaa_filtering_off()
    {
        AnswerWithAnIpv4Address();

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, ResolvedAaaa(Request), ProtectedEngine(false, true)));

        Assert.Null(response);
        Assert.Empty(_server.DirectQuestions);
    }

    [Fact]
    public async Task Only_aaaa_answers_to_aaaa_questions_are_looked_at()
    {
        AnswerWithAnIpv4Address();
        PolicyEngine engine = ProtectedEngine(true, false);
        DnsDatagram aQuestion = Queries.For("www.example.com", DnsResourceRecordType.A);

        Assert.Null(await _step.ApplyAsync(Context(aQuestion, Queries.Kid, Answered(aQuestion, A("www.example.com", "192.0.2.10")), engine)));
        Assert.Null(await _step.ApplyAsync(Context(Request, Queries.Kid, Answered(Request, Cname("www.example.com", "cdn.example.net")), engine)));
        Assert.Null(await _step.ApplyAsync(Context(Request, Queries.Kid, Answered(Request), engine)));
        Assert.Empty(_server.DirectQuestions);
    }

    [Fact]
    public async Task Answers_the_resolver_did_not_give_are_left_alone()
    {
        AnswerWithAnIpv4Address();
        PolicyEngine engine = ProtectedEngine(true, false);

        foreach (DnsServerResponseType tag in new[] { DnsServerResponseType.Blocked, DnsServerResponseType.Authoritative, DnsServerResponseType.UpstreamBlocked })
        {
            DnsDatagram resolved = ResolvedAaaa(Request);
            resolved.Tag = tag;

            Assert.Null(await _step.ApplyAsync(Context(Request, Queries.Kid, resolved, engine)));
        }

        Assert.Empty(_server.DirectQuestions);
    }

    [Fact]
    public async Task A_cached_answer_is_filtered_like_a_fresh_one()
    {
        AnswerWithAnIpv4Address();
        DnsDatagram resolved = ResolvedAaaa(Request);
        resolved.Tag = DnsServerResponseType.Cached;

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, resolved, ProtectedEngine(true, false)));

        AssertNoData(response);
        Assert.Equal(1, _counters.AaaaFiltered);
    }
}
