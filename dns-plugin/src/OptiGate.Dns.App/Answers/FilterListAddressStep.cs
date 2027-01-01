using System.Net;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;

namespace OptiGate.Dns.App.Answers;

/// <summary>
/// The filter lists on answer addresses: on the normal path, an answer holding an A or AAAA record a list blocks (a rule
/// like ||203.0.113.7^ or ||2001:db8::7^, a regex matching the address, or a line deciding on answers for the queried
/// name, $ipaddress) becomes that list's block, 0.0.0.0 for A and :: for AAAA, tagged Blocked, with a Report event naming
/// the list. Names and CNAME targets were already checked at decision step 11.
/// </summary>
internal sealed class FilterListAddressStep : IAnswerStep
{
    static readonly Task<DnsDatagram?> Unchanged = Task.FromResult<DnsDatagram?>(null);

    readonly ResponseFactory _responses;
    readonly EventSpool _events;
    readonly PluginCounters _counters;
    readonly TrafficCounts _traffic;
    readonly TimeProvider _clock;

    public FilterListAddressStep(ResponseFactory responses, EventSpool events, PluginCounters counters, TrafficCounts traffic, TimeProvider clock)
    {
        _responses = responses;
        _events = events;
        _counters = counters;
        _traffic = traffic;
        _clock = clock;
    }

    public Task<DnsDatagram?> ApplyAsync(AnswerContext context)
    {
        List<IPAddress> addresses = [];

        foreach (DnsResourceRecord record in context.Response.Answer)
        {
            if (record.RDATA is DnsARecordData a)
                addresses.Add(a.Address);
            else if (record.RDATA is DnsAAAARecordData aaaa)
                addresses.Add(aaaa.Address);
        }

        if (addresses.Count == 0)
            return Unchanged;

        DnsQuestionRecord question = context.Request.Question[0];
        Decision block = context.Engine.DecideAddresses(context.Client, question.Name, QueryTypes.FromValue((ushort)question.Type), addresses);

        // The addresses first, so the question's decision is computed only for the few answers a list blocks. A bypass
        // skips the lists, as an AdGuard-style @@ exception does; a SafeSearch rewrite is the normal path.
        if (block.Kind != DecisionKind.Block || context.Decision.Kind is not (DecisionKind.Allow or DecisionKind.SafeSearch))
            return Unchanged;

        DnsDatagram blocked = _responses.For(context.Request, block)!;

        // It ends resolution: later steps leave it alone, and Technitium's statistics count it as a block.
        blocked.Tag = DnsServerResponseType.Blocked;

        DateTimeOffset now = _clock.GetUtcNow();
        string client = context.Client.ToString();

        _counters.CountAnswer(DecisionKind.Block);
        _traffic.CountBlock(now, client, block.Reason, null, block.ListId);
        _events.Record(DnsEvent.Block(now, client, new QueryName(question.Name).Value, question.Type.ToString(), block.Reason!, null, block.ListId));

        return Task.FromResult<DnsDatagram?>(blocked);
    }
}
