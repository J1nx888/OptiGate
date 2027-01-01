using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;

namespace OptiGate.Dns.App.Answers;

/// <summary>
/// AAAA filtering: a device in the policy gets no IPv6 address for a name that has an IPv4 one, so a
/// dual-stack device stays on IPv4, the only protocol OptiGate intercepts. A name with only IPv6 addresses keeps them.
/// </summary>
internal sealed class AaaaFilterStep : IAnswerStep
{
    static readonly Task<DnsDatagram?> Unchanged = Task.FromResult<DnsDatagram?>(null);

    readonly IDnsServer _server;
    readonly ResponseFactory _responses;
    readonly PluginCounters _counters;

    public AaaaFilterStep(IDnsServer server, ResponseFactory responses, PluginCounters counters)
    {
        _server = server;
        _responses = responses;
        _counters = counters;
    }

    public Task<DnsDatagram?> ApplyAsync(AnswerContext context)
    {
        DnsQuestionRecord question = context.Request.Question[0];

        if (question.Type != DnsResourceRecordType.AAAA || !context.Engine.Protections.AaaaFilter || !context.Engine.IsDevice(context.Client))
            return Unchanged;

        if (!ResponseChecks.IsResolved(context.Response) || !ResponseChecks.HasAnswerOfType(context.Response, DnsResourceRecordType.AAAA))
            return Unchanged;

        return WithheldAsync(context.Request, question);
    }

    // Technitium answers the A lookup as the box: never filtered, usually from its cache. Only a lookup that completed
    // without an A record keeps the IPv6 addresses; a failed one, one the server dropped (null) or one that timed out
    // says nothing about IPv4. A slow upstream is an answer, not a plugin failure to log, as in ResponseFactory.
    async Task<DnsDatagram?> WithheldAsync(DnsDatagram request, DnsQuestionRecord question)
    {
        DnsDatagram? lookup;

        try
        {
            lookup = await _server.DirectQueryAsync(new DnsQuestionRecord(question.Name, DnsResourceRecordType.A, question.Class));
        }
        catch (TimeoutException)
        {
            lookup = null;
        }

        if (lookup is not null)
        {
            bool completed = lookup.RCODE is DnsResponseCode.NoError or DnsResponseCode.NxDomain;

            if (completed && !ResponseChecks.HasAnswerOfType(lookup, DnsResourceRecordType.A))
                return null;
        }

        _counters.CountAaaaFiltered();

        return _responses.For(request, Decision.NoData);
    }
}
