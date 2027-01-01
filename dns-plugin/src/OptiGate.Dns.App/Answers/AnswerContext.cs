using System.Net;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;

namespace OptiGate.Dns.App.Answers;

/// <summary>
/// What a step gets: the request, the client (an IPv4-mapped address unmapped), the current response (the previous
/// step's replacement, if any) and the engine in force. Decision is the engine's decision for the request's question,
/// computed the first time a step asks and shared by the steps after it, so an answer no step acts on costs no second
/// decision (the question was already decided before resolution).
/// </summary>
internal sealed record AnswerContext(DnsDatagram Request, IPAddress Client, DnsDatagram Response, PolicyEngine Engine)
{
    Decision? _decision;

    public Decision Decision
    {
        get
        {
            DnsQuestionRecord question = Request.Question[0];

            return _decision ??= Engine.Decide(Client, question.Name, QueryTypes.FromValue((ushort)question.Type));
        }
    }
}
