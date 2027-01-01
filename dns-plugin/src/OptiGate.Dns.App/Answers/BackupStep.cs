using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;

namespace OptiGate.Dns.App.Answers;

/// <summary>
/// The backup resolver: when Technitium's own resolution failed (SERVFAIL), the policy's backup servers are asked the
/// same question, and their answer replaces the failure. Nothing else reaches them. AnswerPipeline runs it first and
/// for the box too, so the steps after it examine a backup answer as they would Technitium's. The question was
/// decided before resolution; the answer's CNAME targets are decided here, as Technitium re-checks them.
/// </summary>
internal sealed class BackupStep : IAnswerStep
{
    static readonly Task<DnsDatagram?> Unchanged = Task.FromResult<DnsDatagram?>(null);

    readonly BackupLookup _backup;
    readonly ResponseFactory _responses;
    readonly EventSpool _events;
    readonly PluginCounters _counters;
    readonly TrafficCounts _traffic;
    readonly TimeProvider _clock;

    public BackupStep(BackupLookup backup, ResponseFactory responses, EventSpool events, PluginCounters counters, TrafficCounts traffic, TimeProvider clock)
    {
        _backup = backup;
        _responses = responses;
        _events = events;
        _counters = counters;
        _traffic = traffic;
        _clock = clock;
    }

    public Task<DnsDatagram?> ApplyAsync(AnswerContext context)
    {
        if (!context.Engine.Backup.IsOn || context.Response.RCODE != DnsResponseCode.ServerFailure || !ResponseChecks.IsResolved(context.Response))
            return Unchanged;

        return AnsweredAsync(context);
    }

    async Task<DnsDatagram?> AnsweredAsync(AnswerContext context)
    {
        DnsDatagram? resolved = await _backup.AnswerAsync(context.Engine.Backup, context.Request.Question[0]);

        if (resolved is null)
            return null;

        return BlockedAlias(context, resolved) ?? _responses.Resolved(context.Request, resolved);
    }

    // The bypass path skips the re-check, as Technitium does; the box decides as the bypass path.
    DnsDatagram? BlockedAlias(AnswerContext context, DnsDatagram resolved)
    {
        if (context.Decision.Kind == DecisionKind.AllowBypass)
            return null;

        DnsQuestionRecord question = context.Request.Question[0];
        QueryType type = QueryTypes.FromValue((ushort)question.Type);

        foreach (DnsResourceRecord record in resolved.Answer)
        {
            if (record.RDATA is not DnsCNAMERecordData alias)
                continue;

            Decision decision = context.Engine.Decide(context.Client, alias.Domain, type);

            // A filter list's REFUSED or SERVFAIL answer for the target blocks it too; its custom answer is for names a
            // device asks, so the backup answer stays.
            if (decision.Kind is DecisionKind.Block or DecisionKind.NxDomain or DecisionKind.NoData or DecisionKind.Refused
                || (decision.Kind == DecisionKind.ServFail && decision.Reason is not null))
                return Blocked(context, decision);
        }

        return null;
    }

    // Counted and reported like the decision's own answer (App.AnswerDeviceAsync), tagged Blocked so later steps leave it.
    DnsDatagram Blocked(AnswerContext context, Decision decision)
    {
        DnsQuestionRecord question = context.Request.Question[0];
        DateTimeOffset now = _clock.GetUtcNow();
        string client = context.Client.ToString();
        DnsDatagram blocked = _responses.For(context.Request, decision)!;

        blocked.Tag = DnsServerResponseType.Blocked;
        _counters.CountAnswer(decision.Kind);
        _traffic.CountBlock(now, client, decision.Reason, decision.CategoryId, decision.ListId);

        if (decision.Reason is string reason)
            _events.Record(DnsEvent.Block(now, client, new QueryName(question.Name).Value, question.Type.ToString(), reason, decision.CategoryId, decision.ListId));

        return blocked;
    }
}
