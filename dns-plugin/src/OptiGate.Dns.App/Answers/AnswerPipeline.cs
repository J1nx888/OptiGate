using System.Net;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;

namespace OptiGate.Dns.App.Answers;

/// <summary>
/// The answer steps (docs/backend/dns-plugin.md, "Answer steps"), run on every answer Technitium resolved: the backup
/// step first, for the box too, then the others in order for a client that isn't the box; each step sees the previous
/// one's replacement. A replacement that ends resolution
/// carries Tag Blocked or Authoritative, so later steps leave it alone. Any exception answers SERVFAIL: Technitium
/// would otherwise send the answer from before the failing step.
/// </summary>
internal sealed class AnswerPipeline
{
    readonly IReadOnlyList<IAnswerStep> _boxSteps;
    readonly IReadOnlyList<IAnswerStep> _steps;
    readonly PolicyStore _policies;
    readonly PluginCounters _counters;
    readonly ServerLog _log;

    public AnswerPipeline(IAnswerStep backup, IReadOnlyList<IAnswerStep> steps, PolicyStore policies, PluginCounters counters, ServerLog log)
    {
        _boxSteps = [backup];
        _steps = [backup, .. steps];
        _policies = policies;
        _counters = counters;
        _log = log;
    }

    /// <summary>The steps in the order they run; the box's answers get only the first.</summary>
    public IReadOnlyList<IAnswerStep> Steps => _steps;

    /// <summary>The response to send; the one given for answers Technitium didn't resolve. Never null.</summary>
    public Task<DnsDatagram?> RunAsync(DnsDatagram request, IPEndPoint remoteEP, DnsDatagram response)
    {
        // Technitium's own resolution, fresh or cached, is examined; blocks, zones and the plugin's answers pass.
        if (!ResponseChecks.IsResolved(response))
            return Task.FromResult<DnsDatagram?>(response);

        ClientAddress client = new(remoteEP.Address);
        IReadOnlyList<IAnswerStep> steps = client.IsBox ? _boxSteps : _steps;

        return ApplyStepsAsync(request, client.Address, response, steps);
    }

    async Task<DnsDatagram?> ApplyStepsAsync(DnsDatagram request, IPAddress client, DnsDatagram response, IReadOnlyList<IAnswerStep> steps)
    {
        try
        {
            AnswerContext context = new(request, client, response, _policies.Current);

            foreach (IAnswerStep step in steps)
            {
                DnsDatagram? replacement = await step.ApplyAsync(context);

                if (replacement is not null)
                    context = context with { Response = replacement };
            }

            return context.Response;
        }
        catch (Exception error)
        {
            _log.HookFailed(error);
            _counters.CountAnswer(DecisionKind.ServFail);

            return ResponseFactory.ServFail(request);
        }
    }
}
