using System.Net;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.App.Answers;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;

namespace OptiGate.Dns.App;

/// <summary>
/// Builds every answer the plugin gives itself, shaped like Technitium's Advanced Blocking app's: blocks, empty
/// answers, NXDOMAIN, REFUSED, SERVFAIL, the health probe, SafeSearch aliases and filter lists' custom answers. Answers
/// last 10 s (an alias up to 5 minutes); none names a rule or list, except the explain answer, which only the box gets.
/// </summary>
public sealed class ResponseFactory
{
    public const uint AnswerTtl = 10;

    /// <summary>The longest a device may keep a SafeSearch alias; the target's own records cap it further.</summary>
    public const uint SafeSearchMaxTtl = 300;

    /// <summary>How long a device may keep a local name's answer: a changed name reaches devices within a minute.</summary>
    public const uint LocalTtl = 60;

    /// <summary>How many further local names an alias may pass through; one more, or a loop, is SERVFAIL.</summary>
    public const int MaxLocalHops = 3;

    /// <summary>The TTL of the box's own answers (the probe, the explain query): 0, so each check is fresh.</summary>
    public const uint BoxTextTtl = 0;

    readonly IDnsServer _server;
    readonly BackupLookup _backup;
    readonly DnsSOARecordData _soa;

    internal ResponseFactory(IDnsServer server, BackupLookup backup)
    {
        _server = server;
        _backup = backup;
        _soa = new DnsSOARecordData(server.ServerDomain, server.ResponsiblePerson.Address, 1, 14400, 3600, 604800, AnswerTtl);
    }

    /// <summary>The plugin's answer for a decision that needs no lookup; null lets Technitium resolve the query. ForAsync answers the rest.</summary>
    public DnsDatagram? For(DnsDatagram request, Decision decision)
    {
        switch (decision.Kind)
        {
            case DecisionKind.Allow:
            case DecisionKind.AllowBypass:
                return null;

            case DecisionKind.Block:
                return Block(request, decision);

            case DecisionKind.NoData:
                return NoData(request);

            case DecisionKind.NxDomain:
                return NxDomain(request);

            case DecisionKind.ServFail:
                return ServFail(request);

            case DecisionKind.Refused:
                return Respond(request, DnsResponseCode.Refused, null, null);

            default:
                throw new NotSupportedException($"This plugin version has no answer for {decision.Kind}.");
        }
    }

    /// <summary>
    /// The plugin's answer for any decision, looking up what it must (a SafeSearch target, a local alias's outside
    /// target); null lets Technitium resolve the query. `engine` is the policy that made the decision: a local alias
    /// is followed through its local names.
    /// </summary>
    public Task<DnsDatagram?> ForAsync(DnsDatagram request, Decision decision, PolicyEngine engine)
    {
        return decision.Kind switch
        {
            DecisionKind.Local => LocalAsync(request, decision, engine),
            DecisionKind.SafeSearch => SafeSearchAsync(request, decision.Target!, engine.Backup),
            DecisionKind.Rewrite => RewriteAsync(request, decision, engine),
            _ => Task.FromResult(For(request, decision)),
        };
    }

    /// <summary>The health probe's answer: TXT "policy=&lt;version&gt;", or "policy=none" before a policy loads. Never cached.</summary>
    public DnsDatagram Probe(DnsDatagram request, string? policyVersion)
    {
        return BoxText(request, new DnsTXTRecordData("policy=" + (policyVersion ?? "none")));
    }

    /// <summary>The explain query's answer: one TXT record holding the answer's strings, one character-string each. Never cached.</summary>
    public DnsDatagram Explain(DnsDatagram request, ExplainAnswer answer)
    {
        return BoxText(request, new DnsTXTRecordData(answer.Strings));
    }

    // The box's own questions (the probe, the explain query): one authoritative TXT record that is never cached.
    DnsDatagram BoxText(DnsDatagram request, DnsTXTRecordData data)
    {
        DnsQuestionRecord question = request.Question[0];
        DnsResourceRecord text = new(question.Name, DnsResourceRecordType.TXT, question.Class, BoxTextTtl, data);

        return Respond(request, DnsResponseCode.NoError, [text], null, authoritative: true, tag: DnsServerResponseType.Authoritative);
    }

    // A local name (decision order step 9). An address answers A queries and leaves every other type empty
    // (OptiGate is IPv4 only). An alias is followed through further local names, at most MaxLocalHops of them,
    // then resolved by Technitium; the answer is the CNAME chain plus the last name's records.
    async Task<DnsDatagram?> LocalAsync(DnsDatagram request, Decision decision, PolicyEngine engine)
    {
        DnsQuestionRecord question = request.Question[0];
        List<DnsResourceRecord> chain = [];
        string owner = question.Name;
        Decision current = decision;

        for (int hops = 0; current.Target is string target; hops++)
        {
            chain.Add(new DnsResourceRecord(owner, DnsResourceRecordType.CNAME, question.Class, LocalTtl, new DnsCNAMERecordData(target)));

            if (engine.LocalName(target) is not Decision next)
                return await OutsideAliasAsync(request, chain, target, engine.Backup);

            if (hops == MaxLocalHops)
                return ServFail(request);

            owner = target;
            current = next;
        }

        if (question.Type == DnsResourceRecordType.A)
        {
            chain.Add(new DnsResourceRecord(owner, DnsResourceRecordType.A, question.Class, LocalTtl, new DnsARecordData(current.Address!)));

            return Respond(request, DnsResponseCode.NoError, chain, null, tag: DnsServerResponseType.Authoritative);
        }

        if (chain.Count == 0)
            return NoData(request);

        return Respond(request, DnsResponseCode.NoError, chain, Soa(owner, question.Class), tag: DnsServerResponseType.Authoritative);
    }

    // An alias chain ending outside the local names: the target's records (LookUpAsync) follow the CNAMEs. A
    // negative answer keeps the target's SOA, so the device caches it for the target zone's time.
    async Task<DnsDatagram?> OutsideAliasAsync(DnsDatagram request, List<DnsResourceRecord> chain, string target, BackupResolver backup)
    {
        DnsQuestionRecord question = request.Question[0];
        DnsDatagram? resolved = await LookUpAsync(new DnsQuestionRecord(target, question.Type, question.Class), backup);

        if (resolved is null)
            return ServFail(request);

        List<DnsResourceRecord> answer = [.. chain, .. resolved.Answer];
        IReadOnlyList<DnsResourceRecord>? authority = resolved.Answer.Count == 0 ? resolved.Authority : null;

        return Respond(request, resolved.RCODE, answer, authority, tag: DnsServerResponseType.Authoritative);
    }

    // A filter list's custom answer: an alias is answered as a local alias is (LocalAsync: through the local names, then
    // the target's own answer); records are the decision's, all of the query's type, or an empty answer when there are none.
    async Task<DnsDatagram?> RewriteAsync(DnsDatagram request, Decision decision, PolicyEngine engine)
    {
        DnsQuestionRecord question = request.Question[0];

        if (decision.Target is string alias)
            return await LocalAsync(request, Decision.Local(alias), engine);

        if (decision.Records.Count == 0)
            return NoData(request);

        List<DnsResourceRecord> answer = [.. decision.Records.Select(record => Record(question, RecordData(record)))];

        return Respond(request, DnsResponseCode.NoError, answer, null, tag: DnsServerResponseType.Authoritative);
    }

    // A record's data from the text the Core already checked (CustomAnswer): an address, a name, "<preference> <name>"
    // (MX), "<priority> <weight> <port> <name>" (SRV) or the text (TXT).
    internal static DnsResourceRecordData RecordData(AnswerRecord record)
    {
        string[] parts = record.Value.Split(' ');

        return record.Type switch
        {
            QueryType.A => new DnsARecordData(IPAddress.Parse(record.Value)),
            QueryType.AAAA => new DnsAAAARecordData(IPAddress.Parse(record.Value)),
            QueryType.PTR => new DnsPTRRecordData(record.Value),
            QueryType.MX => new DnsMXRecordData(Number(parts[0]), parts[1]),
            QueryType.SRV => new DnsSRVRecordData(Number(parts[0]), Number(parts[1]), Number(parts[2]), parts[3]),
            QueryType.TXT => new DnsTXTRecordData(record.Value),
            _ => throw new NotSupportedException($"A custom answer has no {record.Type} record."),
        };
    }

    static ushort Number(string text) => ushort.Parse(text, System.Globalization.CultureInfo.InvariantCulture);

    /// <summary>SERVFAIL with no records. Static so it works with no runtime and can't fail; Technitium adds the OPT record.</summary>
    public static DnsDatagram ServFail(DnsDatagram request)
    {
        return new DnsDatagram(
            request.Identifier,
            true,
            DnsOpcode.StandardQuery,
            false,
            false,
            request.RecursionDesired,
            true,
            false,
            false,
            DnsResponseCode.ServerFailure,
            request.Question)
        {
            Tag = DnsServerResponseType.Authoritative,
        };
    }

    // A: the block page's address, or 0.0.0.0. AAAA: :: without a block page; empty with one (the page is IPv4 only).
    // Any other type: empty.
    DnsDatagram Block(DnsDatagram request, Decision decision)
    {
        DnsQuestionRecord question = request.Question[0];

        if (question.Type == DnsResourceRecordType.A)
            return Respond(
                request,
                DnsResponseCode.NoError,
                [Record(question, new DnsARecordData(decision.BlockPage ? decision.Address! : IPAddress.Any))],
                null);

        if (question.Type == DnsResourceRecordType.AAAA && !decision.BlockPage)
            return Respond(request, DnsResponseCode.NoError, [Record(question, new DnsAAAARecordData(IPAddress.IPv6Any))], null);

        return Respond(request, DnsResponseCode.NoError, null, Soa(question.Name, question.Class));
    }

    DnsDatagram NoData(DnsDatagram request)
    {
        DnsQuestionRecord question = request.Question[0];

        return Respond(request, DnsResponseCode.NoError, null, Soa(question.Name, question.Class), tag: DnsServerResponseType.Authoritative);
    }

    DnsDatagram NxDomain(DnsDatagram request)
    {
        DnsQuestionRecord question = request.Question[0];

        return Respond(request, DnsResponseCode.NxDomain, null, Soa(ParentOf(question.Name), question.Class));
    }

    // A and AAAA: "<name> CNAME <target>" followed by the target's own answer (LookUpAsync). Any other type gets an
    // empty answer, so an HTTPS record can't hand the browser the engine's unfiltered addresses. Tagged Recursive: an
    // ordinary lookup for Technitium's statistics and the Report, not a block (internal #54).
    async Task<DnsDatagram?> SafeSearchAsync(DnsDatagram request, string target, BackupResolver backup)
    {
        DnsQuestionRecord question = request.Question[0];

        if (question.Type is not (DnsResourceRecordType.A or DnsResourceRecordType.AAAA))
            return NoData(request);

        DnsDatagram? resolved = await LookUpAsync(new DnsQuestionRecord(target, question.Type, question.Class), backup);

        if (resolved is null || resolved.RCODE != DnsResponseCode.NoError)
            return ServFail(request);

        DnsResourceRecord alias = new(
            question.Name,
            DnsResourceRecordType.CNAME,
            question.Class,
            AliasTtl(resolved.Answer),
            new DnsCNAMERecordData(target));

        return Respond(request, DnsResponseCode.NoError, [alias, .. resolved.Answer], resolved.Authority, tag: DnsServerResponseType.Recursive);
    }

    /// <summary>
    /// Another resolver's completed answer (NOERROR or NXDOMAIN) as the response to the request. Tagged Recursive, so
    /// the answer steps and the query log treat it as Technitium's own resolution.
    /// </summary>
    public DnsDatagram Resolved(DnsDatagram request, DnsDatagram resolved)
    {
        return Respond(request, resolved.RCODE, resolved.Answer, resolved.Authority, tag: DnsServerResponseType.Recursive);
    }

    // Technitium resolves the question for the box (DirectQueryAsync comes from 0.0.0.0, so the plugin never filters
    // it; its cache included); when that fails, the backup servers are asked. A completed answer (NOERROR or
    // NXDOMAIN), or null. A slow upstream or a dropped lookup is a failure, not a plugin error to log.
    async Task<DnsDatagram?> LookUpAsync(DnsQuestionRecord question, BackupResolver backup)
    {
        DnsDatagram? resolved;

        try
        {
            resolved = await _server.DirectQueryAsync(question);
        }
        catch (TimeoutException)
        {
            resolved = null;
        }

        if (resolved is not null && BackupLookup.IsCompleted(resolved))
            return resolved;

        return await _backup.AnswerAsync(backup, question);
    }

    // At most SafeSearchMaxTtl, never longer than the target's shortest record, at least 1 s. When the target has no
    // record of the type (no AAAA, say), the answer is the alias alone, kept as long as the plugin's empty answers.
    static uint AliasTtl(IReadOnlyList<DnsResourceRecord> targetAnswer)
    {
        if (targetAnswer.Count == 0)
            return AnswerTtl;

        return Math.Clamp(targetAnswer.Min(record => record.TTL), 1u, SafeSearchMaxTtl);
    }

    DnsDatagram Respond(
        DnsDatagram request,
        DnsResponseCode code,
        IReadOnlyList<DnsResourceRecord>? answer,
        IReadOnlyList<DnsResourceRecord>? authority,
        bool authoritative = false,
        DnsServerResponseType? tag = null)
    {
        ushort payloadSize = request.EDNS is null ? ushort.MinValue : _server.UdpPayloadSize;

        DnsDatagram response = new(
            request.Identifier,
            true,
            DnsOpcode.StandardQuery,
            authoritative,
            false,
            request.RecursionDesired,
            true,
            false,
            false,
            code,
            request.Question,
            answer,
            authority,
            null,
            payloadSize,
            EDnsHeaderFlags.None,
            null);

        if (tag is not null)
            response.Tag = tag.Value;

        return response;
    }

    static DnsResourceRecord Record(DnsQuestionRecord question, DnsResourceRecordData data)
    {
        return new DnsResourceRecord(question.Name, question.Type, question.Class, AnswerTtl, data);
    }

    DnsResourceRecord[] Soa(string owner, DnsClass recordClass)
    {
        return [new DnsResourceRecord(owner, DnsResourceRecordType.SOA, recordClass, AnswerTtl, _soa)];
    }

    static string ParentOf(string name)
    {
        int dot = name.IndexOf('.');

        return dot < 0 ? string.Empty : name[(dot + 1)..];
    }
}
