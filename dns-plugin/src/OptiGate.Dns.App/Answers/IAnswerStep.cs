using TechnitiumLibrary.Net.Dns;

namespace OptiGate.Dns.App.Answers;

/// <summary>One step App.PostProcessAsync runs on an answer Technitium resolved for a client that isn't the box.</summary>
internal interface IAnswerStep
{
    /// <summary>A replacement for context.Response, or null to leave it as it is.</summary>
    Task<DnsDatagram?> ApplyAsync(AnswerContext context);
}
