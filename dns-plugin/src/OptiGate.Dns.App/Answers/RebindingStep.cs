using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;

namespace OptiGate.Dns.App.Answers;

/// <summary>
/// DNS rebinding protection: a public name may not answer with an address inside a home network. Those
/// addresses are removed, and with no address left the answer is NODATA. Local names and the admin's exceptions keep
/// theirs. Every removal is counted and becomes a Report event.
/// </summary>
internal sealed class RebindingStep : IAnswerStep
{
    public const string Reason = "dns_rebinding_deny";

    readonly ResponseFactory _responses;
    readonly EventSpool _events;
    readonly PluginCounters _counters;
    readonly TrafficCounts _traffic;
    readonly TimeProvider _clock;

    public RebindingStep(ResponseFactory responses, EventSpool events, PluginCounters counters, TrafficCounts traffic, TimeProvider clock)
    {
        _responses = responses;
        _events = events;
        _counters = counters;
        _traffic = traffic;
        _clock = clock;
    }

    public Task<DnsDatagram?> ApplyAsync(AnswerContext context)
    {
        return Task.FromResult(Apply(context));
    }

    DnsDatagram? Apply(AnswerContext context)
    {
        DnsQuestionRecord question = context.Request.Question[0];

        if (question.Type is not (DnsResourceRecordType.A or DnsResourceRecordType.AAAA) || !context.Engine.Protections.Rebinding)
            return null;

        if (!ResponseChecks.IsResolved(context.Response))
            return null;

        List<DnsResourceRecord> kept = context.Response.Answer.Where(record => !PointsInside(record)).ToList();

        if (kept.Count == context.Response.Answer.Count)
            return null;

        // Only an answer with an address inside asks for the decision: the question was decided before resolution,
        // and deciding it again for every answer cost a second full decision on each lookup (internal #463).
        string name = new QueryName(question.Name).Value;

        if (context.Decision.Kind == DecisionKind.Local || context.Engine.Protections.AllowsPrivateAnswers(name))
            return null;

        DateTimeOffset now = _clock.GetUtcNow();
        string client = context.Client.ToString();
        bool resolves = kept.Exists(IsAddress);

        _counters.CountRebindingBlocked();
        _events.Record(DnsEvent.Block(now, client, name, question.Type.ToString(), Reason, null, null));

        // For the Report's figures only an answer left without an address is a block; the rest still resolved.
        if (!resolves)
            _traffic.CountBlock(now, client, Reason, null, null);

        return resolves ? context.Response.Clone(answer: kept) : Refused(context.Request);
    }

    // The plugin's NODATA, tagged Blocked so Technitium's statistics count it with the other blocks.
    DnsDatagram Refused(DnsDatagram request)
    {
        DnsDatagram response = _responses.For(request, Decision.NoData)!;
        response.Tag = DnsServerResponseType.Blocked;

        return response;
    }

    static bool PointsInside(DnsResourceRecord record)
    {
        return record.RDATA switch
        {
            DnsARecordData a => new AnswerAddress(a.Address).IsPrivate,
            DnsAAAARecordData aaaa => new AnswerAddress(aaaa.Address).IsPrivate,
            _ => false,
        };
    }

    static bool IsAddress(DnsResourceRecord record)
    {
        return record.Type is DnsResourceRecordType.A or DnsResourceRecordType.AAAA;
    }
}
